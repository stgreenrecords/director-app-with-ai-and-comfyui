"""Independent viewer, screen audit and repeat contracts, without a provider."""
from pathlib import Path
import json
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import deep_read as deep
import first_read as fr


class DeepReads(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(id=str(n), action=f"Cue {n}", purpose="PRIVATE", framing="Close", seconds=2.5,
                          viewer_text=f"Visible {n}") for n in range(1, 10)]
        self.rows[0]["viewer_text"] += " [SECRET]"
        self.story = dict(script="HIDDEN", shots=self.rows)
        self.calls = []

    def run_stage(self, stage, prompt, schema):
        self.calls.append(stage)
        if stage == "select_stops":
            data = dict(points=[dict(stop=n, reason="EDITOR", kind="return") for n in (1, 3, 5)])
        elif stage == "boundaries":
            data = dict(last_action=7, title=8, required=[dict(shot=4, question="SHIFT")])
        elif stage == "screen_audit":
            self.assertNotIn("HIDDEN", prompt)
            self.assertNotIn("PRIVATE", prompt)
            material = json.loads(prompt.splitlines()[-1])
            self.assertEqual(material[-1]["seconds"], 2.5)
            data = dict(notes=[])
            if len(material) == 1:
                data["notes"].append(dict(shot=1, quote="Cue", issue="LEAK", replacement="Bell rings"))
        elif stage.startswith("viewer_"):
            for text in ("HIDDEN", "PRIVATE", "SHIFT", "EDITOR", "LEAK", "SECRET", "ANSWER", "REPAIR"):
                self.assertNotIn(text, prompt)
            material = json.loads(prompt.splitlines()[-1])
            self.assertEqual(material[0]["action"], getattr(self, "expected", "Bell rings"))
            self.assertTrue(all(set(r) == {"shot", "seconds", "action", "framing"} for r in material))
            data = dict(observed="bell", inference="ANSWER", expects="door", unresolved="who",
                        contamination="", evidence=[dict(shot=1, quote=material[0]["action"].split()[0])])
        else:
            self.assertIn("SHIFT", prompt)
            self.assertNotIn("REPAIR", prompt)
            self.assertEqual(self.calls.count("viewer_1"), self.calls.count("viewer_2"))
            data = dict(comparisons=[dict(stop=x["stop"], shot=1, intended="visitor", difference="knock",
                         suggestion="REPAIR", status="ambiguous" if stage=="editor_1" else "supported")
                                    for x in json.loads(prompt.splitlines()[-1])])
        return dict(data=data, provider="Codex")

    def test_pins_ending_two_fresh_observations_and_repeat(self):
        result = deep.review(self.story, self.run_stage, [6], False, lambda: None, use_suggestions=True)
        self.assertEqual(self.rows[0]["viewer_text"], "Visible 1 [SECRET]")
        self.assertEqual([x["stop"] for x in result["checks"]], [1, 3, 4, 5, 6, 7, 8, 9])
        self.assertTrue(all(x["status"] == "mixed" for x in result["checks"]))
        self.assertIn("title", result["checks"][-2]["roles"])
        self.assertEqual(self.calls.count("viewer_2"), 8)
        self.story["reading_history"] = [result]
        self.calls.clear()
        self.rows[4]["viewer_text"] = "Change"
        repeated = deep.review(self.story, self.run_stage, None, True, lambda: None)
        self.assertNotIn("boundaries", self.calls)
        self.assertEqual(self.calls.count("screen_audit"), 1)
        self.assertEqual(self.calls.count("viewer_1"), 8)
        paired, removed = fr.paired([result, repeated])
        self.assertEqual(removed, [])
        self.assertFalse(any(x["comparable"] for x in paired))
        self.assertTrue(all(x["screen_changed"] == (x["stop"] >= 5) for x in paired))

    def test_default_masks_private_text_without_accepting_proposals(self):
        self.expected = "Visible 1 …"
        original = deep.review(self.story, self.run_stage, None, False, lambda: None)
        self.assertFalse(original["use_suggestions"])
        self.assertEqual(original["screen_track"][0]["action"], self.expected)
        self.story["reading_history"] = [original]
        self.calls.clear()
        self.expected = "Bell rings"
        copy = deep.review(self.story, self.run_stage, None, True, lambda: None, use_suggestions=True)
        self.assertTrue(copy["use_suggestions"])
        self.assertEqual(copy["screen_track"][0]["action"], self.expected)
        self.assertNotIn("screen_audit", self.calls)
        self.assertTrue(all(x["screen_changed"] for x in fr.paired([original, copy])[0]))
        self.assertEqual(self.rows[0]["viewer_text"], "Visible 1 [SECRET]")
        self.rows[0]["viewer_text"] = "Updated"
        with self.assertRaisesRegex(ValueError, "current draft"):
            deep.review(self.story, self.run_stage, None, True, lambda: None, use_suggestions=True)

    def test_insert_rebuilds_predecessor_and_ending_without_losing_private_question(self):
        first = deep.review(self.story, self.run_stage, [6], False, lambda: None, {"6":"AUTHORED"}, True)
        self.story["reading_history"] = [first]
        self.rows.insert(5, dict(self.rows[5], id="new"))
        repeated = deep.review(self.story, self.run_stage, None, True, lambda: None)
        points = {p["stop"]:p for p in repeated["checks"]}
        self.assertIn("lead", points[6]["roles"])
        self.assertIn("required", points[7]["roles"])
        self.assertIn("AUTHORED", points[7]["reason"])
        self.assertNotIn("title", points[9]["roles"] if 9 in points else [])
        self.assertEqual([n for n,p in points.items() if "end" in p["roles"]], [10])
        self.assertEqual(points[7]["row_id"], "6")

    def test_refuse_fabricated_quote_and_lost_dialogue(self):
        def fake(quote, replacement):
            return lambda *args: dict(data=dict(notes=[dict(shot=1, issue="Lost speech", quote=quote,
                                                           replacement=replacement)]))
        with self.assertRaises(ValueError):
            deep.segment(self.rows, 0, 1, fake("Cue 2", "Door"))
        self.rows[0]["viewer_text"] = '«Hold on.»'
        for candidate in ("Hold", "«Hold on.» [role]"):
            self.assertEqual(deep.segment(self.rows, 0, 1, fake("Cue 1", candidate))[0]["replacement"], "")
        self.assertEqual(deep.mask(dict(action="A [private]"))["action"], "A …")

    def test_invalid_ending_is_rejected(self):
        with self.assertRaises(ValueError):
            deep.boundaries(self.story, [], lambda *args: dict(data=dict(last_action=9, title=8, required=[])))

    def test_leak_warning_blocks_apparent_agreement_and_questions_stay_private(self):
        def marked(stage, prompt, schema):
            self.assertEqual("AUTHORED" in prompt, stage.startswith("editor"))
            response = self.run_stage(stage, prompt, schema)
            if stage == "viewer_2":
                response["data"]["contamination"] = "The role appears without evidence."
            if stage.startswith("editor"):
                for entry in response["data"]["comparisons"]:
                    entry["status"] = "supported"
            return response
        result = deep.review(self.story, marked, [6], False, lambda: None, {"6": "AUTHORED"}, True)
        self.assertTrue(all(x["limited"] for x in result["checks"]))
        self.assertTrue(all(not x["comparable"] for x in fr.paired([result, result])[0]))
        with self.assertRaises(ValueError):
            deep.review(self.story, marked, [6], False, lambda: None, {"9": "AUTHORED"})

    def test_stop_after_audit_on_concurrent_change(self):
        def stale():
            raise ValueError("changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            deep.review(self.story, self.run_stage, None, False, stale)
        self.assertNotIn("viewer_1", self.calls)


if __name__ == "__main__":
    unittest.main()
