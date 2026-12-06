"""Guided setup: state, questions, and the actions that change things. No assistant, ComfyUI or network is used.

    python tests/test_onboarding.py
"""
import asyncio
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "server"))

import onboarding  # noqa: E402


class FakeAssistant:
    def __init__(self):
        self.found = {"claude": "/programs/claude", "codex": None}
        self.agent_calls = []

    def providers(self):
        return [{"id": k, "label": k, "available": bool(v), "path": v} for k, v in self.found.items()]

    def paths(self, refresh=False):
        return dict(self.found)

    def run(self, provider, prompt, images, schema, timeout):
        return {"data": {"ok": True, "model": "test-model"}}

    def agent(self, provider, prompt, cwd, timeout=0, env=None):
        self.agent_calls.append(prompt)
        return "done"


class FakeProjects:
    def __init__(self):
        self.items = [{"id": "first_project", "name": "First project", "root": "x", "workflows": {}}]

    def list(self):
        return self.items

    def update(self, project_id, **fields):
        project = next(p for p in self.items if p["id"] == project_id)
        project.update({k: v for k, v in fields.items() if v is not None})
        return project


class Bridge:
    @staticmethod
    def status():
        return {"connected": False, "client_id": None}


class Director:
    bridge = Bridge()


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        comfy = self.root / "comfy"
        (comfy / "workflows").mkdir(parents=True)
        (comfy / "custom_nodes").mkdir()

        class Ctx:
            cfg = {"data_dir": str(self.root / "data"), "comfy_url": "http://127.0.0.1:9",
                   "workflows_dir": str(comfy / "workflows"), "comfy_custom_nodes_dir": str(comfy / "custom_nodes"),
                   "comfy_input_dir": str(comfy / "input"), "comfy_output_dir": str(comfy / "output"),
                   "project_root": str(self.root / "project")}
            assistant = FakeAssistant()
            director = Director()
            projects = FakeProjects()
            config_path = str(self.root / "config.json")
            port = 8777
            bridge_token = "test-pairing"

        self.ctx = Ctx
        self.setup = onboarding.Onboarding(Ctx)

    def do(self, name, **args):
        return asyncio.run(self.setup.action(name, args))

    def test_nothing_opens_until_an_assistant_is_connected(self):
        self.assertFalse(self.setup.finished())
        with self.assertRaises(ValueError):
            self.setup.start_run()
        with self.assertRaises(ValueError) as missing:
            self.setup.connect("codex")
        self.assertIn("not found", str(missing.exception))
        self.assertIn("npm install", str(missing.exception))   # says how to get it
        view = self.setup.connect("claude")
        self.assertTrue(view["assistant"]["connected"])
        self.assertEqual(view["steps"][0]["state"], "done")
        self.assertEqual((view["done"], view["total"]), (1, len(onboarding.STEPS)))
        again = onboarding.Onboarding(self.ctx)   # survives a restart
        self.assertEqual(again.state["assistant"]["provider"], "claude")

    def test_steps_and_questions_are_recorded_for_the_page(self):
        self.setup.connect("claude")
        with self.assertRaises(ValueError):
            self.setup.set_step("nonsense", "done")
        with self.assertRaises(ValueError):
            self.setup.set_step("python", "perfect")
        view = self.setup.set_step("python", "running", "Checking the libraries")
        self.assertIn("Checking the libraries", view["now"])
        self.setup.ask("comfyui", "Please start ComfyUI.", ["It is running now", "Later"], None)
        self.assertEqual(self.setup.state["steps"]["comfyui"]["state"], "needs_user")
        with self.assertRaises(ValueError):   # no run while a question is open
            self.setup.start_run()
        self.setup.answer("It is running now")
        self.assertIsNone(self.setup.state["question"])
        self.assertEqual(self.setup.state["answers"][-1]["answer"], "It is running now")
        self.assertEqual(self.setup.state["steps"]["comfyui"]["state"], "pending")
        with self.assertRaises(ValueError):
            self.setup.answer("again")

    def test_an_answer_given_while_a_run_is_ending_starts_the_next_run(self):
        self.setup.connect("claude")
        self.setup.ask("project", "Name?", [], "Name of your film")
        self.setup.state["run"] = {"state": "running", "runs": 1}
        view = self.setup.answered("Harbour Lights")
        self.assertTrue(view["run"]["again"])
        async def guide(provider):
            self.ctx.assistant.agent_calls.append(self.setup.agent_request())
            return "done"
        self.setup._guide = guide
        self.setup._run_agent()   # the run that was still going ends, and starts the next one
        for _ in range(50):
            if self.ctx.assistant.agent_calls and self.setup.state["run"]["state"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual(len(self.ctx.assistant.agent_calls), 2)
        self.assertIn("Harbour Lights", self.ctx.assistant.agent_calls[-1])

    def test_guided_actions_can_only_use_the_current_steps_allowed_operations(self):
        with self.assertRaisesRegex(ValueError, "outside the current setup step"):
            asyncio.run(self.setup._guided_action("language", {"action": "install_workflows"}, {}))
        with self.assertRaisesRegex(ValueError, "detected setting"):
            asyncio.run(self.setup._guided_action("comfyui_folders", {
                "action": "write_config", "key": "workflows_dir", "value": "invented",
            }, {"found_from_comfyui": {}}))
        self.assertFalse(Path(self.ctx.config_path).exists())

    def test_the_request_carries_the_skill_the_state_and_the_client(self):
        self.setup.connect("claude")
        text = self.setup.agent_request()
        for part in ("director-onboarding", "onboard.py", "references/requirements.md", "install_workflows",
                     '"id": "bridge"', "end your run"):
            self.assertIn(part, text)

    def test_settings_are_written_only_for_known_keys(self):
        result = self.do("write_config", key="comfy_output_dir", value="D:/out")
        self.assertEqual(result["saved"], "comfy_output_dir")
        saved = json.loads(Path(self.ctx.config_path).read_text(encoding="utf-8"))
        self.assertEqual(saved, {"comfy_output_dir": "D:/out"})
        self.assertTrue(self.setup.state["restart_needed"])
        with self.assertRaises(ValueError):
            self.do("write_config", key="host", value="0.0.0.0")
        with self.assertRaises(ValueError):
            self.do("format_disk")

    def test_guided_setup_recognizes_folders_saved_before_restart(self):
        comfy = self.root / "detected-comfy"
        folders = {"comfy_custom_nodes_dir": comfy / "custom_nodes", "comfy_input_dir": comfy / "input",
                   "comfy_output_dir": comfy / "output", "workflows_dir": comfy / "user/default/workflows"}
        for folder in folders.values():
            folder.mkdir(parents=True)
        self.setup._comfy = Mock(side_effect={
            "/api/system_stats": {"system": {"argv": []}},
            "/internal/folder_paths": {"custom_nodes": [str(folders["comfy_custom_nodes_dir"])]},
        }.__getitem__)
        for step in onboarding.STEP_IDS[:-1]:
            self.setup.set_step(step, "done")
        self.setup.set_step("comfyui_folders", "failed")
        self.ctx.assistant.run = Mock(side_effect=[
            {"data": {"decision": "action", "action": "write_config", "key": key, "value": str(folder)}}
            for key, folder in folders.items()
        ])

        self.assertFalse(self.setup.check("comfyui_folders")["ready"])
        self.assertEqual(asyncio.run(self.setup._guide("claude")), "Guided setup finished.")
        self.assertEqual(self.ctx.assistant.run.call_count, len(folders))
        self.assertTrue(self.setup.finished())
        self.assertTrue(self.setup.state["restart_needed"])
        facts = self.setup.check("comfyui_folders")
        self.assertEqual(facts["configured"], {key: str(folder) for key, folder in folders.items()})
        self.assertNotEqual(self.ctx.cfg["workflows_dir"], facts["configured"]["workflows_dir"])

        folders["workflows_dir"].rmdir()
        facts = self.setup.check("comfyui_folders")
        self.assertTrue(facts["matches"]["workflows_dir"])
        self.assertFalse(facts["ready"])

    def test_workflows_are_copied_once_and_a_changed_file_is_kept(self):
        target = Path(self.ctx.cfg["workflows_dir"])
        mine = target / onboarding.PACKAGED_WORKFLOWS["video_ltx"]
        mine.write_text('{"mine": true}', encoding="utf-8")
        result = self.do("install_workflows")
        self.assertEqual(len(result["copied"]), len(onboarding.PACKAGED_WORKFLOWS) - 1)
        self.assertIn(onboarding.PACKAGED_WORKFLOWS["video_ltx_audio"], result["copied"])
        self.assertEqual(result["already_there_and_changed_kept"], [mine.name])
        self.assertEqual(mine.read_text(encoding="utf-8"), '{"mine": true}')
        for name in onboarding.PACKAGED_WORKFLOWS.values():
            self.assertTrue((target / name).is_file())
        chosen = self.ctx.projects.items[0]["workflows"]
        self.assertEqual(chosen, onboarding.PACKAGED_WORKFLOWS)
        states = {row["job"]: row["state"] for row in self.setup._packaged()}
        self.assertEqual(states["image"], "installed")
        self.assertTrue(states["video_ltx"].startswith("installed, changed"))
        again = self.do("install_workflows")   # a second run copies nothing and keeps the project's own choice
        self.assertEqual(again["copied"], [])
        self.ctx.projects.items[0]["workflows"]["image"] = "my own.json"
        self.do("install_workflows")
        self.assertEqual(self.ctx.projects.items[0]["workflows"]["image"], "my own.json")

    def test_every_packaged_workflow_is_in_the_package(self):
        for name in onboarding.PACKAGED_WORKFLOWS.values():
            data = json.loads((APP / "workflows" / name).read_text(encoding="utf-8"))
            self.assertTrue(data.get("nodes"), name)

    def test_the_bridge_is_copied_and_points_at_this_director(self):
        result = self.do("install_bridge")
        target = Path(self.ctx.cfg["comfy_custom_nodes_dir"]) / "Director_Bridge"
        self.assertEqual(Path(result["installed"]), target)
        self.assertTrue((target / "__init__.py").is_file())
        self.assertTrue((target / "web" / "director_bridge.js").is_file())
        self.assertEqual(json.loads((target / "web" / "director.json").read_text(encoding="utf-8")),
                         {"director": "http://127.0.0.1:8777", "pairing": "test-pairing"})
        check = self.setup.check("bridge")
        self.assertEqual((check["installed"], check["points_at"], check["connected"]),
                         (True, "http://127.0.0.1:8777", False))

    def test_finish_waits_for_the_required_steps_and_the_setup_can_be_run_again(self):
        self.setup.connect("claude")
        with self.assertRaises(ValueError) as early:
            self.setup.finish()
        self.assertIn("ComfyUI installed and running", str(early.exception))
        for step in ("python", "comfyui", "comfyui_folders", "project"):
            self.setup.set_step(step, "done", "ok")
        self.setup.set_step("bridge", "later", "ComfyUI not restarted yet")   # knowingly left for later is allowed
        view = self.setup.finish()
        self.assertTrue(view["finished"])
        self.assertTrue(self.setup.finished())
        reopened = self.setup.reopen()
        self.assertFalse(reopened["finished"])
        states = {step["id"]: step["state"] for step in reopened["steps"]}
        self.assertEqual(states["assistant"], "done")
        self.assertEqual(states["python"], "pending")


if __name__ == "__main__":
    unittest.main()
