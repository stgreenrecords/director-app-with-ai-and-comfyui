"""Blind software fixtures. These tests do not measure an observer's performance on media."""
from pathlib import Path
import copy
import json
import sys
import unittest

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "server"))
import quality
import loop


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.pilot = json.loads((APP / "docs/quality-review-pilot.json").read_text("utf8"))
        self.labels = self.pilot.pop("evaluation_only")
        self.contract = quality.validate_contract(self.pilot)

    def test_pilot_references_order_and_isolation(self):
        self.assertNotIn("evaluation_only", self.contract)
        self.assertNotIn("prompt_gap", json.dumps(self.contract))
        requirements = self.contract["requirements"]
        self.assertEqual(len(requirements), 14)
        self.assertEqual(len(self.contract["exceptions"]), 3)
        self.assertEqual(self.pilot["duration_s"], 25)
        self.assertEqual(len({case[0] for case in self.labels["cases"]}), 16)
        for key, shot, rid, scenario, diagnostic in self.labels["cases"]:
            self.assertEqual(shot, requirements[rid]["shot"])
            self.assertTrue(scenario)
            self.assertIn(diagnostic, ("prompt_gap", "unknown", "supported", "contradicted", "inspect_detail"))
        for change in (lambda p: p["ordered_events"].reverse(),
                       lambda p: p["critical_ids"].append("lost"),
                       lambda p: p["shots"][0]["requirements"][0].__setitem__(0, "R2"),
                       lambda p: p["shots"][0].update(interval_s=[0, 7]),
                       lambda p: p["shots"][0]["requirements"][0].__setitem__(0, "")):
            bad = copy.deepcopy(self.pilot)
            change(bad)
            with self.assertRaises(ValueError):
                quality.validate_contract(bad)

    def test_missing_pull_cannot_pass_even_with_matched_prompt(self):
        result = quality.reduce_evidence(self.contract, "S3", [], [])
        self.assertIn("R6", result["critical_unknown"])
        self.assertEqual(quality.review_next_step(result, False), "request_evidence")
        self.assertEqual(quality.review_next_step(result, True), "inspect")
        match = dict(beats=[dict(status="OBSERVED")], quality=result)
        self.assertEqual(loop.result_of(match), "unclear")
        self.assertIn("R6", quality.compare_prompt(self.contract, "S3", "The lamp lights up.", [])["unverified"])

    def test_exact_quote_scope_and_conflicting_evidence(self):
        obs = [{"id": "o1", "shot": "S3", "text": "The chain moves down."},
               {"id": "o2", "shot": "S3", "text": "The chain stays still."}]
        down = dict(requirement="R6", observation="o1", quote="moves down", status="supported")
        still = dict(requirement="R6", observation="o2", quote="stays still", status="contradicted")
        for findings in ([down, still], [still, down]):
            result = quality.reduce_evidence(self.contract, "S3", obs, findings)
            self.assertEqual(result["checks"]["R6"], "contradicted")
            self.assertEqual(quality.review_next_step(result, False), "inspect")
        for bad in [dict(down, quote="moves up"), dict(down, observation="absent"), dict(down, quote="")]:
            result = quality.reduce_evidence(self.contract, "S3", obs, [bad])
            self.assertEqual(result["checks"]["R6"], "unknown")
            self.assertTrue(result["invalid"])
        with self.assertRaises(ValueError):
            quality.reduce_evidence(self.contract, "S3", obs + [obs[0]], [])
        result = quality.reduce_evidence(self.contract, "S3", [dict(obs[0], occluded=True)], [down])
        self.assertEqual(result["checks"]["R6"], "unknown")

    def test_waivers_are_human_scoped_and_revision_bound(self):
        waiver = dict(requirement="R6", shot="S3", revision=self.contract["revision"], human=True,
                      reason="The hand is deliberately off screen.")
        for invalid in [dict(waiver, human=False), dict(waiver, revision="stale"), dict(waiver, shot="S2")]:
            self.assertEqual(quality.reduce_evidence(self.contract, "S3", [], [], [invalid])["checks"]["R6"], "unknown")
        result = quality.reduce_evidence(self.contract, "S3", [], [], [waiver])
        self.assertEqual(result["checks"]["R6"], "waived")
        self.assertNotIn("R6", result["supported"])


if __name__ == "__main__":
    unittest.main()
