"""Assistant requests and stored prompt checks. No assistant is called.

    .venv/Scripts/python.exe tests/test_prompting.py
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "server"))

import assistant  # noqa: E402
import prompting  # noqa: E402
from config import load_config  # noqa: E402


class GuidanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_director_ships_guidance_for_both_models(self):
        ltx = prompting.load_guidance(self.root, "LTX", shared_root=APP)
        files = [e["file"] for e in ltx]
        self.assertEqual(files, ["skills/video-prompting/SKILL.md", "skills/video-prompting/references/ltx.md",
                                 "skills/video-prompting/references/sound-design.md"])
        self.assertTrue(ltx[0]["text"].startswith("# Video prompting"))  # front matter removed
        minimax = [e["file"] for e in prompting.load_guidance(self.root, "MiniMax H3", shared_root=APP)]
        self.assertIn("skills/video-prompting/references/minimax.md", minimax)
        self.assertNotIn("skills/video-prompting/references/ltx.md", minimax)

    def test_a_projects_own_copy_comes_first_also_from_the_codex_folder(self):
        own = self.root / ".agents/skills/video-prompting/SKILL.md"
        own.parent.mkdir(parents=True)
        own.write_text("---\nname: video-prompting\n---\n# House rules\nOne paragraph.", encoding="utf-8")
        ltx = prompting.load_guidance(self.root, "LTX", shared_root=APP)
        self.assertEqual(ltx[0]["file"], ".agents/skills/video-prompting/SKILL.md")
        self.assertTrue(ltx[0]["text"].startswith("# House rules"))
        self.assertEqual(ltx[1]["file"], "skills/video-prompting/references/ltx.md")   # the rest still from Director

    def test_director_ships_guidance_for_still_image_prompts(self):
        shipped = prompting.load_image_guidance(self.root, shared_root=APP)
        self.assertEqual([e["file"] for e in shipped], ["skills/still-prompt-composition/SKILL.md",
                                                        "skills/still-prompt-composition/references/decisions.md",
                                                        "skills/image-prompting/SKILL.md",
                                                        "skills/image-prompting/references/nano-banana.md",
                                                        "skills/image-prompting/references/photorealism.md"])
        self.assertFalse(shipped[0]["text"].startswith("---"))           # front matter removed
        self.assertTrue(shipped[2]["text"].startswith("# Image prompting"))
        self.assertLess(sum(len(e["text"]) for e in shipped), prompting.GUIDANCE_LIMIT)   # nothing cut by the limit
        model, photo = shipped[3]["text"], shipped[4]["text"]
        for part in ("image 1", "Keep the camera position", "Change nothing else", "No text, no watermark"):
            self.assertIn(part, model)                                   # references by number, the keep clause
        for part in ("plane", "source", "pores", "no retouching"):
            self.assertIn(part, photo)                                   # the photographer's brief
        self.assertNotIn(prompting.IMAGE, prompting.DEFAULT_GUIDANCE)    # not offered as a video model
        local = prompting.load_image_guidance(self.root, shared_root=APP, engine="ideogram")   # only the model's page differs
        self.assertEqual(local[3]["file"], "skills/image-prompting/references/ideogram.md")
        self.assertEqual([e["file"] for e in local[:3] + local[4:]], [e["file"] for e in shipped[:3] + shipped[4:]])
        self.assertLess(sum(len(e["text"]) for e in local), prompting.GUIDANCE_LIMIT)
        own = self.root / ".agents/skills/still-prompt-composition/SKILL.md"
        own.parent.mkdir(parents=True)
        own.write_text("---\nname: still-prompt-composition\n---\n# House picture rules", encoding="utf-8")
        mine = prompting.load_image_guidance(self.root, {"LTX": ["RULES.md"]}, shared_root=APP)
        self.assertEqual((mine[0]["file"], mine[0]["text"]),
                         (".agents/skills/still-prompt-composition/SKILL.md", "# House picture rules"))
        self.assertEqual(mine[1]["file"], "skills/still-prompt-composition/references/decisions.md")
        (self.root / "PICTURES.md").write_text("Project picture rules.", encoding="utf-8")
        chosen = prompting.load_image_guidance(self.root, {"Image": ["PICTURES.md"]}, shared_root=APP)
        self.assertEqual([e["file"] for e in chosen], ["PICTURES.md"])


class RequestTests(unittest.TestCase):
    def test_prompt_request_carries_images_draft_other_model_and_guidance(self):
        text = prompting.prompt_request(
            "MiniMax H3", "Road", [{"use": "<Picture 1> reference picture", "name": "Tom.png"}], 6, "Keep it calm.",
            "", {"family": "LTX", "text": "Tom walks."}, [{"file": "skill.md", "text": "Use <Picture N>."}])
        for part in ("MiniMax H3 Ref2VA", "image-1: <Picture 1> reference picture (file Tom.png)", "Keep it calm.",
                     "written for LTX", "Tom walks.", "### skill.md", "only creative authority"):
            self.assertIn(part, text)
        self.assertNotIn("Current prompt for", text)

    def test_fit_request_forbids_a_verdict(self):
        text = prompting.fit_request("Tom walks. Hard cut.", "LTX", ["contact sheet"])
        self.assertIn("Give no overall verdict", text)
        self.assertIn("always UNKNOWN", text)
        self.assertIn("image-1: contact sheet", text)


class FitStorageTests(unittest.TestCase):
    def test_saved_check_is_normalised_counted_and_marked_stale_for_a_new_prompt(self):
        answer = {"provider": "claude", "model": None, "data": {
            "beats": [{"beat": "Opening", "status": "observed", "observed": "road", "frames": "f0-f9"},
                      {"beat": "Turn", "status": "MISMATCH", "observed": "no turn", "frames": "f40"},
                      {"beat": "Voice", "status": "PASS", "observed": "", "frames": ""}],
            "defects": [{"defect": "hand has six fingers", "frames": "f33"}, {"defect": " ", "frames": ""}]}}
        with tempfile.TemporaryDirectory() as folder:
            saved = prompting.save_fit(Path(folder), answer, "Tom walks.")
            loaded = prompting.load_fit(Path(folder))
        self.assertEqual(loaded, saved)
        self.assertEqual([b["status"] for b in loaded["beats"]], ["OBSERVED", "MISMATCH", "UNKNOWN"])
        self.assertEqual(len(loaded["defects"]), 1)
        self.assertIn("not a verdict", loaded["role"])
        counts = prompting.fit_counts(loaded, "Tom walks.")
        self.assertEqual((counts["observed"], counts["mismatch"], counts["unknown"], counts["defects"]), (1, 1, 1, 1))
        self.assertFalse(counts["stale"])
        self.assertTrue(prompting.fit_counts(loaded, "Tom runs.")["stale"])
        self.assertIsNone(prompting.fit_counts(None))
        self.assertEqual(prompting.first_frame("f58-f125"), 58)


class AssistantTests(unittest.TestCase):
    def test_provider_settings_reach_the_cli_and_cli_defaults_omit_flags(self):
        def respond(command, **kwargs):
            if command[0] == "claude":
                return assistant.subprocess.CompletedProcess(command, 0, stdout=b'{"structured_output": {"ok": true}}')
            Path(command[command.index("--output-last-message") + 1]).write_text('{"ok": true}', encoding="utf-8")
            return assistant.subprocess.CompletedProcess(command, 0)

        cfg = {"assistant_models": {"codex": "gpt-6.2-sol", "claude": "sonnet"},
               "codex_reasoning_effort": "high", "claude_reasoning_effort": "medium"}
        helper = assistant.Assistant(cfg)
        helper._paths = {"codex": "codex", "claude": "claude"}
        with patch.object(assistant.subprocess, "run", side_effect=respond) as run:
            for provider, model, effort in (("codex", "gpt-6.2-sol", ["-c", 'model_reasoning_effort="high"']),
                                             ("claude", "sonnet", ["--effort", "medium"])):
                with self.subTest(provider=provider):
                    self.assertTrue(helper.run(provider, "check", [], {})["data"]["ok"])
                    command = run.call_args.args[0]
                    self.assertEqual(command[command.index("--model") + 1], model)
                    pos = command.index(effort[1])
                    self.assertEqual(command[pos - 1:pos + 1], effort)
            cfg.clear()
            for provider in helper._paths:
                helper.run(provider, "check", [], {})
                command = run.call_args.args[0]
                self.assertNotIn("--model", command)
                self.assertNotIn("--effort", command)
                self.assertFalse(any(arg.startswith("model_reasoning_effort=") for arg in command))

    def test_an_assistant_updated_while_director_runs_is_found_again(self):
        """Codex and Claude Code live in a folder named after their version; an update removes the old one."""
        def respond(command, **kwargs):
            if command[0] == "old-claude":
                raise FileNotFoundError(2, "The system cannot find the file specified")
            return assistant.subprocess.CompletedProcess(command, 0, stdout=b'{"structured_output": {"ok": true}}')

        helper = assistant.Assistant({})
        helper._paths = {"codex": None, "claude": "old-claude"}
        with patch.object(assistant.subprocess, "run", side_effect=respond) as run, \
                patch.object(assistant, "_find_claude", return_value="new-claude"), \
                patch.object(assistant, "_find_codex", return_value=None):
            self.assertTrue(helper.run("claude", "check", [], {})["data"]["ok"])
            self.assertEqual(run.call_args.args[0][0], "new-claude")
            self.assertEqual(helper.paths()["claude"], "new-claude")       # later requests use the new place
        helper._paths = {"codex": None, "claude": "old-claude"}
        with patch.object(assistant.subprocess, "run", side_effect=respond), \
                patch.object(assistant, "_find_claude", return_value="old-claude"), \
                patch.object(assistant, "_find_codex", return_value=None):
            with self.assertRaisesRegex(assistant.AssistantError, "Claude Code was not found on this computer"):
                helper.run("claude", "check", [], {})                      # a plain message, not a system error

    def test_image_prompt_guidance_reaches_both_assistants(self):
        """The assistants run in an empty folder, so the still-image skill has to travel inside the request."""
        import assets

        class Studio:
            cfg = {}

        sent = {}

        def respond(command, **kwargs):
            sent[command[0]] = kwargs["input"].decode("utf-8")
            if command[0] == "claude":
                return assistant.subprocess.CompletedProcess(command, 0, stdout=b'{"structured_output": {"ok": true}}')
            Path(command[command.index("--output-last-message") + 1]).write_text('{"ok": true}', encoding="utf-8")
            return assistant.subprocess.CompletedProcess(command, 0)

        with tempfile.TemporaryDirectory() as project:
            guidance = prompting.load_image_guidance(project, shared_root=APP)
        request = assets.AssetStudio.write_request(Studio(), "First frame", "frame", "LTX runs from this frame.",
                                                   "A still.", [], "## Camera\n- Size: Medium", "", guidance)
        helper = assistant.Assistant({})
        helper._paths = {"codex": "codex", "claude": "claude"}
        with patch.object(assistant.subprocess, "run", side_effect=respond):
            for provider in helper._paths:
                helper.run(provider, request, [], prompting.PROMPT_SCHEMA)
        for provider in ("codex", "claude"):
            with self.subTest(provider=provider):
                self.assertIn("== Image guidance ==", sent[provider])
                self.assertIn("### skills/still-prompt-composition/SKILL.md", sent[provider])
                self.assertIn(guidance[0]["text"][:200], sent[provider])
                self.assertIn(guidance[1]["text"][:200], sent[provider])
                self.assertIn("### skills/image-prompting/references/nano-banana.md", sent[provider])
                self.assertIn(guidance[-1]["text"][-200:], sent[provider])     # the last page arrives whole
                self.assertIn("the way the image model's own page", sent[provider])
        self.assertEqual(sent["codex"], sent["claude"])     # no images attached: both get the identical request

    def test_saving_assistant_settings_preserves_other_provider_and_allows_reset(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "config.json"
            path.write_text('{"codex_reasoning_effort": "high", "comfy_url": "http://127.0.0.1:8188"}', encoding="utf-8")
            helper = assistant.Assistant(load_config(path))
            self.assertEqual(helper.save_settings(path, "claude", "sonnet[1m]", "medium")["model"], "sonnet[1m]")
            self.assertEqual(helper.settings("claude")["reasoning_effort"], "medium")
            self.assertEqual(helper.settings("codex")["reasoning_effort"], "high")
            self.assertEqual(assistant.Assistant(load_config(path)).settings("claude")["model"], "sonnet[1m]")
            saved = path.read_bytes()
            for provider, model, effort in (("other", "", ""), ("claude", "--model", "high"), ("claude", "", "none")):
                with self.subTest(provider=provider, model=model, effort=effort):
                    with self.assertRaises(ValueError):
                        helper.save_settings(path, provider, model, effort)
                    self.assertEqual(path.read_bytes(), saved)
            helper.save_settings(path, "claude", "", "")
            self.assertEqual(helper.settings("claude")["reasoning_effort"], "")
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")),
                             {"codex_reasoning_effort": "high", "comfy_url": "http://127.0.0.1:8188", "assistant_models": {}})

    def test_unknown_or_missing_provider_is_refused(self):
        helper = assistant.Assistant({})
        helper._paths = {"codex": None, "claude": None}
        helper.paths = lambda refresh=False: helper._paths
        with self.assertRaises(assistant.AssistantError):
            helper.run("gemini", "x", [], {})
        with self.assertRaises(assistant.AssistantError):
            helper.run("codex", "x", [], {})


if __name__ == "__main__":
    unittest.main()
