"""Shot plans: answers, dependency check against the library, the plan file and review findings. No assistant is called.

    .venv/Scripts/python.exe tests/test_plans.py
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "server"))

import plans  # noqa: E402
import takes  # noqa: E402

BANK = APP / "defaults" / "questions.json"


class Shelf:
    def thumb(self, token, width=360):
        raise KeyError(token)


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        (root / ".claude/skills/shot-planning/references").mkdir(parents=True)
        shutil.copyfile(BANK, root / ".claude/skills/shot-planning/references/questions.json")
        (root / "reference_images/characters").mkdir(parents=True)
        (root / "reference_images/locations/road/views").mkdir(parents=True)
        (root / "reference_images/characters/Tom.png").write_bytes(b"sheet")
        (root / "reference_images/locations/road/views/front.png").write_bytes(b"view")
        (root / "reference_images/REFERENCE_LIBRARY.json").write_text(json.dumps({
            "characters": {"Tom": {"path": "reference_images/characters/Tom.png", "status": "provided", "role": "sheet"},
                           "Lena": {"path": "reference_images/characters/Lena.png", "status": "provided"}},
            "locations": {"road": {"name": "Forest road", "views": {
                "front": {"path": "reference_images/locations/road/views/front.png", "status": "provided"},
                "reverse": {"path": "reference_images/locations/road/views/reverse.png", "status": "missing"}}}},
            "props": {}}), encoding="utf-8")
        (root / "AGENTS.md").write_text("## 4. Maximum shot duration\nSix seconds.\n## 9. Story authority\nUser decides.\n",
                                        encoding="utf-8")
        cfg = {"project_root": str(root), "comfy_output_dir": str(root / "out"), "take_reviews_dir": str(root / "rev"),
               "take_review_tool": "x", "approved_video_dir": str(root / "ok")}
        self.inbox = takes.TakeInbox(cfg, root / "data")
        self.plans = plans.ShotPlans(cfg, self.inbox, Shelf())
        self.first = self.inbox.add_shot("Tom on the road")
        self.second = self.inbox.add_shot("The house")
        self.root = root

    def answers(self):
        return {"summary": {"text": "Tom stands on the road and hears a footstep."},
                "characters": {"choice": ["Tom", "Lena", "Stranger"], "text": "a tall figure far away"},
                "location": {"choice": ["Forest road"]}, "angle": {"choice": ["From behind"]},
                "objects": {"text": "*Tom's phone\na puddle"}, "dialogue": {"text": "Tom: \"Hello?\""},
                "duration": {"choice": ["4-5 seconds"]}, "bogus": "not a dict"}

    def test_question_bank_has_recommended_options_and_library_choices(self):
        bank = self.plans.bank()
        self.assertEqual(len(bank["topics"]), 8)
        questions = {q["id"]: q for t in bank["topics"] for q in t["questions"]}
        self.assertTrue(any(o.get("recommended") for o in questions["duration"]["options"]))
        self.assertEqual([o["label"] for o in questions["characters"]["options"]], ["Tom", "Lena"])
        self.assertTrue(questions["characters"]["options"][1]["missing"])  # Lena's sheet is not on disk
        self.assertEqual(questions["location"]["options"][0]["label"], "Forest road")

    def test_dependencies_come_from_the_answers_and_the_library(self):
        plan = self.plans.save(self.first["id"], self.answers())
        needs = {(n["kind"], n["need"]): n for n in plan["dependencies"]}
        self.assertEqual(needs[("character", "Tom")]["status"], "ready")
        self.assertIn("behind", needs[("character", "Tom")]["note"])
        self.assertEqual(needs[("character", "Lena")]["status"], "missing")       # indexed, file absent
        self.assertEqual(needs[("character", "Stranger")]["status"], "missing")   # not in the library
        self.assertEqual(needs[("location", "Forest road")]["status"], "ready")
        self.assertIn("reverse view", needs[("location", "Forest road")]["note"])
        self.assertEqual(needs[("prop", "Tom's phone")]["status"], "missing")
        self.assertNotIn(("prop", "a puddle"), needs)                              # not starred
        self.assertEqual(needs[("frame", "First frame")]["status"], "missing")
        self.assertFalse([key for key in needs if key[0] == "voice"])  # voices are not tracked as assets
        self.assertEqual(plan["suggestion"]["model"], "MiniMax")
        self.assertNotIn("bogus", plan["answers"])
        self.assertEqual(plan["progress"]["overview"], {"answered": 2, "of": 4})

    def test_plan_file_follows_the_template_and_survives_reload(self):
        self.plans.save(self.first["id"], self.answers(), "MiniMax")
        folder = self.plans.folder(self.first["id"])
        text = (folder / "plan.md").read_text(encoding="utf-8")
        for part in ("# Shot plan: Tom on the road", "- Status: draft", "- Model: MiniMax",
                     '- Sequence position: 1, first in the sequence, before "The house"',
                     "## The shot in one paragraph", "Tom stands on the road", "## Dependencies",
                     "| character: Tom | reference_images/characters/Tom.png | ready |", "## Assets to make",
                     "## Open questions", "## Review findings", "## Review log"):
            self.assertIn(part, text)
        again = plans.ShotPlans(self.plans.cfg, takes.TakeInbox(self.plans.cfg, self.root / "data"), Shelf())
        loaded = again.load(self.first["id"])
        self.assertEqual(loaded["model"], "MiniMax")
        self.assertEqual(loaded["answers"]["location"]["choice"], ["Forest road"])
        self.assertTrue(loaded["plan_md"].endswith("/plan.md"))
        with self.assertRaises(ValueError):
            self.plans.save(self.first["id"], model="Sora")
        with self.assertRaises(KeyError):
            self.plans.load("s-missing")

    def test_review_material_carries_plan_neighbours_library_and_rules(self):
        self.plans.save(self.first["id"], self.answers())
        self.plans.save(self.second["id"], {"summary": {"text": "Tom reaches the house."}})
        body, images, captions = self.plans.review_material(self.first["id"])
        for part in ("== The shot plan ==", "Previous shot: none.", "Next shot: The house - Tom reaches the house.",
                     "Location Forest road: views on file front; missing reverse", "## 9. Story authority"):
            self.assertIn(part, body)
        self.assertEqual((images, captions), ([], []))
        request = self.plans.review_request("edge", body, [])
        self.assertIn("reviewer 2", request)
        self.assertIn("no verdict on the plan as a whole", request)

    def test_findings_are_merged_tracked_and_verified(self):
        self.plans.save(self.first["id"], self.answers())
        plan = self.plans.add_findings(self.first["id"], {
            "main": [{"severity": "medium", "section": "Camera", "issue": "No camera movement is stated.", "fix": "State locked.",
                      "needs_director": False},
                     {"severity": "low", "section": "Look", "issue": "Texture is not answered.", "fix": "Choose one.",
                      "needs_director": True}],
            "edge": [{"severity": "high", "section": "Characters", "issue": "Tom is seen from behind but the sheet has no back view.",
                      "fix": "Make a back view.", "needs_director": False},
                     {"severity": "medium", "section": "Camera", "issue": "No camera movement is stated", "fix": "x",
                      "needs_director": False},
                     {"severity": "weird", "section": "", "issue": " ", "fix": "", "needs_director": False}]}, "claude")
        findings = plan["findings"]
        self.assertEqual([(f["id"], f["severity"], f["layer"]) for f in findings],
                         [("F1", "high", "edge"), ("F2", "medium", "main+edge"), ("F3", "low", "main")])
        self.assertEqual(plan["status"], "draft")
        self.assertIn("round 1 by claude: 3 findings (1 high, 1 medium, 1 low)", plan["review_log"][0])
        self.plans.set_finding(self.first["id"], "F1", "fixed")
        self.plans.set_finding(self.first["id"], "F2", "fixed")
        plan = self.plans.set_finding(self.first["id"], "F3", "dismissed")
        self.assertEqual(plan["status"], "reviewed")
        request = self.plans.verify_request("body", [f for f in plan["findings"] if f["state"] == "fixed"])
        self.assertIn("id F1", request)
        self.assertNotIn("id F3", request)
        plan = self.plans.apply_verification(self.first["id"], [{"id": "F1", "resolved": True, "comment": "back view listed"},
                                                                {"id": "F2", "resolved": False, "comment": "still not stated"},
                                                                {"id": "F3", "resolved": False, "comment": "ignored"}], "claude")
        states = {f["id"]: (f["state"], f.get("verify", "")[:12]) for f in plan["findings"]}
        self.assertEqual(states, {"F1": ("fixed", "confirmed - "), "F2": ("open", "not resolved"), "F3": ("dismissed", "")})
        self.assertEqual(plan["status"], "draft")
        text = (self.plans.folder(self.first["id"]) / "plan.md").read_text(encoding="utf-8")
        self.assertIn("- [x] [Review][high][edge] Tom is seen from behind", text)
        self.assertIn("- [ ] [Review][medium][main+edge] No camera movement is stated.", text)
        self.assertIn("(dismissed)", text)
        with self.assertRaises(ValueError):
            self.plans.set_finding(self.first["id"], "F1", "approved")

    def test_changing_a_reviewed_plan_reopens_it(self):
        self.plans.save(self.first["id"], self.answers())
        self.plans.add_findings(self.first["id"], {"main": [], "edge": []}, "codex")
        self.assertEqual(self.plans.load(self.first["id"])["status"], "reviewed")
        self.assertEqual(self.plans.save(self.first["id"], self.answers())["status"], "draft")


if __name__ == "__main__":
    unittest.main()
