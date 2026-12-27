"""Local coverage checks. No video, model or server required."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import cinematography as camera


def shot(n, framing="", **extra):
    return {"id": f"row{n}", "shot_id": f"s{n}", "framing": framing, "seconds": 1.05, **extra}


class Coverage(unittest.TestCase):
    def test_runs_and_unknowns(self):
        shots = [shot(n, "Крупный план, сбоку, наезд, 50 мм") for n in range(7)]
        shots[3]["framing"] = ""
        shots[4]["camera_note"] = "Hold this return."
        shots[5]["seconds"] = None
        report = camera.review(shots)
        runs = [r for r in report["runs"] if r["key"] == "size"]
        self.assertEqual([(r["start"], r["end"], r["seconds"], r["noted"]) for r in runs],
                         [(1, 3, 3.15, False), (5, 7, None, True)])
        self.assertEqual(report["rows"][0]["lens"], "50")
        self.assertEqual(report["missing"], ["wide", "detail", "static"])
        self.assertEqual(camera.review([shot(n) for n in range(9)])["missing"], [])

    def test_lens_and_action_are_not_shot_sizes(self):
        for text in ("wide-angle lens", "eyes wide open", "open wide on long vowels", "wide 18mm lens",
                     "close the door", "no close-up", "the screen goes from static to red"):
            self.assertFalse(camera.describe(text)["size"], text)
            self.assertFalse(camera.describe(text)["motion"], text)
        self.assertEqual(camera.describe("Extreme close-up with a wide-angle lens")["size"], ["detail"])
        self.assertEqual(camera.describe("Camera is fixed to his chest")["motion"], ["mounted"])
        self.assertEqual(camera.describe("Close, frontal, locked")["motion"], ["static"])
        self.assertEqual(camera.describe("Close, frontal, locked")["size"], ["close"])

    def test_provenance(self):
        rows = [shot(1, "Wide shot, low angle, static shot, 35mm")]
        plans = {"s1": {"size": {"choice": ["Close"]}, "movement": {"text": "Push in, 85mm"}}}
        prompts = {"s1": {"setup": "Full length. Static camera.", "take": "Front view. detailed_description: Side view."}}
        row = camera.review(rows, plans, prompts)["rows"][0]
        self.assertEqual(row["size"], "close")
        self.assertEqual(set(row["flags"]), {"size", "lens", "motion", "angle"})
        self.assertEqual(row["sources"]["take"]["angle"], ["side"])

    def test_competing_prompt_instructions(self):
        shots = [shot(n, "Wide shot, camera stays still") for n in range(3)]
        prompts = {s["shot_id"]: {"take": "Her face is large while she sings. Everything is in motion."} for s in shots}
        report = camera.review(shots, prompts=prompts)
        self.assertEqual(report["rows"][0]["flags"], ["face", "moving"])
        self.assertEqual({r["key"] for r in report["runs"]}, {"face", "moving", "motion", "size"})

    def test_sections_and_unlinked_rows(self):
        shots = [shot(n, "Medium shot, overhead, locked off", shot_id=None) for n in range(4)]
        shots[0]["camera_section"] = "Verse"
        shots[2]["camera_section"] = "Chorus"
        self.assertTrue(camera.review(shots)["sections"][1]["same"])
        shots[-1]["framing"] = "Wide shot, overhead, locked off"
        self.assertFalse(camera.review(shots)["sections"][1]["same"])

    def test_exact_take_in_this_project_even_if_manually_assigned(self):
        takes = {"a": dict(shot_id="s1", rel="u/a.mp4", decision="approved"),
                 "b": dict(shot_id="s2", rel="u/b.mp4", decision="pending")}
        workspace = NS(project={"id": "p"}, inbox=NS(db=NS(data={"takes": takes})),
                       story=NS(camera_rows=lambda: [shot(1), shot(2)]),
                       plans=NS(load=lambda k: {"answers": {}}), setups=NS(load=lambda k: None))
        job = dict(kind="take", status="done", project="p", outputs=["u/a.mp4"], params={"prompt": "Medium shot"})
        jobs = [job, dict(job, project="other", params={"prompt": "Close shot"}), dict(job, outputs=["u/b.mp4"])]
        rows = camera.project_review(workspace, jobs)["rows"]
        self.assertEqual([r["size"] for r in rows], ["medium", None])
        self.assertNotIn("take", rows[1]["sources"])


if __name__ == "__main__":
    unittest.main()
