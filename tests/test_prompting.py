"""Assistant requests and stored prompt checks. No assistant is called.

    .venv/Scripts/python.exe tests/test_prompting.py
"""
import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "server"))

import assistant  # noqa: E402
import prompting  # noqa: E402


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
