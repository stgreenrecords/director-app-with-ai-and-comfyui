"""Take inbox behaviour: discovery, automatic checks, decisions. Uses a stub review tool; no video decoding.

    .venv/Scripts/python.exe tests/test_takes.py
"""
import asyncio
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

import takes  # noqa: E402

STUB = r'''
import hashlib, json, sys
from pathlib import Path
args = sys.argv[1:]
out = Path(args[args.index("--out") + 1])
for video in [a for a in args[1:args.index("--out")]]:
    path = Path(video)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    folder = out / f"{path.stem}__{sha[:8]}"
    folder.mkdir(parents=True, exist_ok=True)
    report = json.loads(Path(__file__).with_name("template.json").read_text(encoding="utf-8"))
    report["take"] = {"name": path.name, "path": str(path), "sha256": sha}
    if "glitch" in path.name:
        report["events"].append({"kind": "abrupt_change", "start_frame": 60, "end_frame": 60, "peak_frame": 60,
            "start_time_s": 2.5, "end_time_s": 2.5, "values": {},
            "hint": "same colour content changes abruptly: fast action, a snap or a glitch"})
    (folder / "review.json").write_text(json.dumps(report), encoding="utf-8")
'''


def report(**overrides):
    base = {
        "tool_version": "2", "take": {}, "summary": {"event_counts": {}},
        "video": {"width": 1152, "height": 640, "fps": 24.0, "duration_s": 5.0, "frame_count": 120},
        "audio": {"clipped_sample_fraction": 0.0},
        "generation": {"found": True, "model_family": "MiniMax H3", "transformer": "minimax.safetensors",
                       "seeds": [7], "save_prefix": "Director/SHOT03/Images_Only", "parameters": [],
                       "prompts": [{"title": "Prompt", "role": "positive",
                                    "text": "A young man named Tom walks along the road. No cuts."},
                                   {"title": "Negative", "role": "negative", "text": "blurry, low quality"}],
                       "inputs": [{"file": "Tom.png", "exists": False, "path": "x",
                                   "roles": [{"role": "semantic reference Picture 1"}]}]},
        "events": [], "endpoints": {"first": {"guide": None}, "last": {"guide": None}},
        "faces": {"status": "ran", "summary": {"threshold": 0.363, "detected_faces": 10, "unmatched_faces": 1,
                                               "unmatched_frames": [40], "characters": {
                                                   "Tom": {"reference_faces": 7, "frames_present": 9,
                                                           "sampled_frames": 30, "median": 0.6, "min": 0.5,
                                                           "min_frame": 20}}}},
        "files": {"overview": "overview.jpg", "thumb": "thumb.jpg"},
    }
    base.update(overrides)
    return base


def event(kind, start, end, hint="", **values):
    return {"kind": kind, "start_frame": start, "end_frame": end, "peak_frame": start,
            "start_time_s": start / 24, "end_time_s": end / 24, "values": values, "hint": hint}


CUT = "colour content changes: likely a cut or transition (intended hard cuts also appear here)"


class TriageTests(unittest.TestCase):
    def codes(self, result, key="issues"):
        return [item["code"] for item in result[key]]

    def test_clean_take_has_no_issues(self):
        result = takes.triage(report())
        self.assertEqual(result["issues"], [])
        self.assertTrue(result["faces"]["Tom"]["expected"])
        self.assertEqual(result["rank"][0], 0)

    def test_cut_is_an_issue_only_when_the_prompt_does_not_ask_for_it(self):
        one_cut = [event("abrupt_change", 52, 52, CUT)]
        self.assertEqual(self.codes(takes.triage(report(events=one_cut))), ["cut"])
        wanted = report(events=one_cut)
        wanted["generation"]["prompts"][0]["text"] = "Title card holds. Hard cut to the operating room."
        self.assertEqual(takes.triage(wanted)["issues"], [])
        missing = report()
        missing["generation"]["prompts"][0]["text"] = "Title card holds. Hard cut to the operating room."
        self.assertIn("missing_cut", self.codes(takes.triage(missing), "notes"))

    def test_glitch_early_stop_frozen_flicker_and_guide_mismatch_are_issues(self):
        events = [event("abrupt_change", 60, 60, "same colour content changes abruptly: fast action, a snap or a glitch"),
                  event("static", 100, 119, seconds=0.8, exact_repeats=0, at_end=True, at_start=False),
                  event("static", 30, 40, seconds=0.45, exact_repeats=9, at_end=False, at_start=False),
                  event("static", 70, 78, seconds=0.4, exact_repeats=0, at_end=False, at_start=False),
                  event("flicker", 50, 50), event("soft", 80, 90)]
        endpoints = {"first": {"guide": {}, "match": {"ssim": 0.9}}, "last": {"guide": {}, "match": {"ssim": 0.3}}}
        result = takes.triage(report(events=events, endpoints=endpoints))
        self.assertEqual(sorted(self.codes(result)), ["flicker", "frozen", "jump", "last_guide", "stops_early"])
        self.assertEqual(sorted(self.codes(result, "notes")), ["soft", "still"])
        self.assertEqual(result["rank"][0], 5)

    def test_faces_off_model_and_missing_character(self):
        faces = {"status": "ran", "summary": {"threshold": 0.363, "detected_faces": 20, "unmatched_faces": 15,
                                              "unmatched_frames": [8], "characters": {
                                                  "Tom": {"reference_faces": 7, "frames_present": 0, "sampled_frames": 30},
                                                  "Doctor": {"reference_faces": 7, "frames_present": 5,
                                                             "sampled_frames": 30, "median": 0.4, "min": 0.38,
                                                             "min_frame": 9}}}}
        result = takes.triage(report(faces=faces))
        self.assertEqual(self.codes(result), ["identity"])
        self.assertEqual(sorted(self.codes(result, "notes")), ["not_recognised", "other_character"])

    def test_faces_not_run_is_a_note(self):
        result = takes.triage(report(faces={"status": "not_run", "reason": "models missing"}))
        self.assertIn("faces_off", self.codes(result, "notes"))

    def test_prompt_helpers(self):
        self.assertEqual(takes.expected_cuts("[Shot 1] a [Shot 2] b [Shot 3] c"), 2)
        self.assertEqual(takes.expected_cuts("One continuous shot, no cuts."), 0)
        self.assertEqual(takes.main_prompt(report()["generation"])[:13], "A young man n")
        self.assertEqual(takes.default_shot(report()), "SHOT03/Images_Only")


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.output, self.reviews, self.approved = root / "output", root / "reviews", root / "approved"
        (self.output / "Director" / "SHOT03").mkdir(parents=True)
        (self.output / "video" / "archive").mkdir(parents=True)
        tool = root / "tool" / "stub.py"
        tool.parent.mkdir()
        tool.write_text(STUB, encoding="utf-8")
        (tool.parent / "template.json").write_text(json.dumps(report()), encoding="utf-8")
        old = time.time() - 60
        for name, body in (("Director/SHOT03/take_00001_.mp4", b"take one"),
                           ("Director/SHOT03/glitch_00002_.mp4", b"take two"),
                           ("video/archive/old_00001_.mp4", b"archived"), ("Director/notes.txt", b"x")):
            path = self.output / name
            path.write_bytes(body)
            os.utime(path, (old, old))
        fresh = self.output / "Director" / "SHOT03" / "writing_00003_.mp4"
        fresh.write_bytes(b"still being written")
        cfg = {"comfy_output_dir": str(self.output), "take_reviews_dir": str(self.reviews),
               "take_review_tool": str(tool), "approved_video_dir": str(self.approved),
               "inbox_exclude": ["video/archive"], "review_python": sys.executable}
        self.inbox = takes.TakeInbox(cfg, root / "data")

    def analysed(self):
        self.inbox.scan()
        asyncio.run(self.inbox.analyse_pending())
        return self.inbox.listing()

    def test_discovers_analyses_and_sorts(self):
        listing = self.analysed()
        self.assertEqual([s["label"] for s in listing["shots"]], ["SHOT03/Images_Only"])
        shot = listing["shots"][0]
        self.assertEqual(shot["counts"]["pending"], 2)
        self.assertEqual(len(shot["setups"]), 1)
        by_name = {t["name"]: t for t in shot["setups"][0]["takes"]}
        self.assertEqual(set(by_name), {"take_00001_.mp4", "glitch_00002_.mp4"})
        self.assertEqual(by_name["take_00001_.mp4"]["issues"], [])
        self.assertEqual([i["code"] for i in by_name["glitch_00002_.mp4"]["issues"]], ["jump"])
        self.assertLess(by_name["take_00001_.mp4"]["rank"], by_name["glitch_00002_.mp4"]["rank"])
        self.assertEqual(listing["status"]["analysing"], [])

    def test_approve_copies_and_withdraw_removes_without_touching_the_source(self):
        listing = self.analysed()
        take = next(t for t in listing["shots"][0]["setups"][0]["takes"] if t["name"] == "take_00001_.mp4")
        source = Path(self.inbox.get(take["sha256"])["path"])
        approved = self.inbox.decide(take["sha256"], "approved")
        dest = Path(approved["approved_path"])
        self.assertTrue(dest.is_file())
        self.assertEqual(dest.read_bytes(), source.read_bytes())
        side = json.loads(dest.with_name(dest.name + ".director.json").read_text(encoding="utf-8"))
        self.assertEqual(side["sha256"], take["sha256"])
        self.assertEqual(side["approved_by"], "user (Director takes)")
        rejected = self.inbox.decide(take["sha256"], "rejected", ["identity", "made up"], "face drifts")
        self.assertFalse(dest.exists())
        self.assertTrue(source.is_file())
        self.assertEqual(rejected["reasons"], ["identity"])
        self.assertEqual(rejected["note"], "face drifts")
        self.assertEqual(len(list((self.approved / "_withdrawn").glob("*.mp4"))), 1)
        with self.assertRaises(ValueError):
            self.inbox.decide(take["sha256"], "PASS")

    def test_sequence_shots_hold_takes_in_order_and_survive_a_restart(self):
        listing = self.analysed()
        shas = [t["sha256"] for t in listing["shots"][0]["setups"][0]["takes"]]
        door = self.inbox.add_shot("  Through the   door ")
        road = self.inbox.add_shot("Empty road", "Tom alone on the road")
        self.inbox.reorder([road["id"], door["id"]])
        self.inbox.assign(shas[:1], door["id"])
        self.inbox.decide(shas[0], "approved")
        again = takes.TakeInbox(self.inbox.cfg, Path(self.temp.name) / "data")
        again.scan()
        views = again.listing()["shots"]
        self.assertEqual([(v["kind"], v.get("number"), v["label"]) for v in views],
                         [("shot", 1, "Empty road"), ("shot", 2, "Through the door"), ("source", None, "SHOT03/Images_Only")])
        self.assertEqual(views[0]["note"], "Tom alone on the road")
        self.assertIsNone(views[0]["approved_take"])
        self.assertEqual(views[1]["approved_take"]["sha256"], shas[0])
        self.assertEqual(views[1]["counts"]["approved"], 1)
        self.assertEqual(views[1]["setups"][0]["takes"][0]["shot"], "2 · Through the door")
        self.assertEqual(views[2]["counts"]["pending"], 1)
        with self.assertRaises(ValueError):
            again.reorder([door["id"]])
        with self.assertRaises(KeyError):
            again.assign(shas[1:], "s-missing")
        self.assertEqual(again.remove_shot(door["id"]), 1)  # takes go back to Unsorted, the approval stays
        views = again.listing()["shots"]
        self.assertEqual([v["label"] for v in views], ["Empty road", "SHOT03/Images_Only"])
        self.assertEqual(views[1]["counts"], {"pending": 1, "approved": 1, "maybe": 0, "rejected": 0})

    def test_hidden_takes_leave_the_counts_and_takes_queued_for_a_shot_find_it_by_folder(self):
        listing = self.analysed()
        shas = [t["sha256"] for t in listing["shots"][0]["setups"][0]["takes"]]
        self.inbox.hide(shas[:1], True)
        view = self.inbox.listing()["shots"][0]
        self.assertEqual((view["counts"]["pending"], view["hidden"]), (1, 1))
        shot = self.inbox.add_shot("Tom: on the phone!")
        self.assertEqual(self.inbox.slug(shot["name"]), "Tom_on_the_phone")
        record = self.inbox.get(shas[1])
        self.assertEqual(self.inbox._place(record, "shots/Tom_on_the_phone/LTX")["shot_id"], shot["id"])
        self.assertIsNone(self.inbox._place(record, "shots/Somewhere_else/LTX")["shot_id"])
        self.inbox.expect("Director\\\\shots\\\\x\\\\LTX_00001_.mp4".replace("\\\\", "/"), shot["id"])
        self.assertEqual(self.inbox.db.data["expected"], {"Director/shots/x/LTX_00001_.mp4": shot["id"]})

    def test_deleted_pending_take_disappears_but_decided_one_stays(self):
        listing = self.analysed()
        first, second = (t for t in listing["shots"][0]["setups"][0]["takes"])
        self.inbox.decide(first["sha256"], "rejected", ["glitch"])
        for take in (first, second):
            Path(self.inbox.get(take["sha256"])["path"]).unlink()
        self.inbox.scan()
        remaining = [t for s in self.inbox.listing()["shots"] for g in s["setups"] for t in g["takes"]]
        self.assertEqual([t["sha256"] for t in remaining], [first["sha256"]])
        self.assertTrue(remaining[0]["missing"])


if __name__ == "__main__":
    unittest.main()
