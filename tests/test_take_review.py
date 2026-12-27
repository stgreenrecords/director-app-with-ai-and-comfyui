"""Behavioural tests for take_review: measurements on synthetic clips and report bookkeeping.

They check that the measurements point at the planted events and nothing else; they do not
evaluate image quality. Run with Director's Python (it has numpy, OpenCV, PyAV and Pillow):
python tests/test_take_review.py
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import av  # noqa: E402
import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

import take_review as tr  # noqa: E402

W, H, FPS = 320, 192, 24


def texture(seed, sigma, tint, size=(H, W + 400)):
    rng = np.random.default_rng(seed)
    noise = cv2.GaussianBlur(rng.random(size).astype(np.float32), (0, 0), sigma)
    noise = (noise - noise.min()) / (noise.max() - noise.min())
    grey = 60 + noise * 120
    return np.clip(np.stack([grey * tint[0], grey * tint[1], grey * tint[2]], axis=-1), 0, 255)


def view(tex, offset, brightness=0.0):
    return np.clip(tex[:, offset:offset + W] + brightness, 0, 255).astype(np.uint8)


def write_clip(path, frames):
    with av.open(str(path), "w") as container:
        try:
            stream = container.add_stream("libx264", rate=FPS)
            stream.options = {"crf": "0", "preset": "ultrafast"}
        except Exception:  # pragma: no cover - builds without libx264
            stream = container.add_stream("mpeg4", rate=FPS)
            stream.bit_rate = 20_000_000
        stream.width, stream.height, stream.pix_fmt = W, H, "yuv420p"
        for array in frames:
            for packet in stream.encode(av.VideoFrame.from_ndarray(array, format="rgb24")):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    return path


def motion_freeze_jump_clip(path):
    """0-23 motion, 24-37 frozen on frame 23, 38-51 motion, 52-71 a different darker red scene in motion."""
    a = texture(1, 4, (0.9, 1.0, 0.9))
    b = texture(2, 4, (1.0, 0.45, 0.4))
    frames = [view(a, 3 * i) for i in range(24)]
    frames += [frames[-1]] * 14
    frames += [view(a, 3 * (24 + i)) for i in range(14)]
    frames += [view(b, 3 * i, brightness=-35) for i in range(20)]
    return write_clip(path, frames)


def flash_flicker_clip(path):
    """Smooth motion with a one-frame bright flash at 30 and a subtle one-frame brightening at 50."""
    a = texture(3, 4, (1.0, 1.0, 1.0))
    frames = []
    for i in range(72):
        lift = 45 if i == 30 else (4 if i == 50 else 0)
        frames.append(view(a, 2 * i, brightness=lift))
    return write_clip(path, frames)


def soft_span_clip(path):
    """Detailed texture in motion, blurred on frames 30-37."""
    a = texture(4, 1.2, (1.0, 0.95, 0.9))
    frames = []
    for i in range(72):
        frame = view(a, 2 * i)
        if 30 <= i <= 37:
            frame = cv2.GaussianBlur(frame, (0, 0), 3)
        frames.append(frame)
    return write_clip(path, frames)


def kinds(events):
    return [(e["kind"], e["start_frame"], e["end_frame"]) for e in events]


class ClipMeasurementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.dir = Path(cls.temp.name)
        cls.main = motion_freeze_jump_clip(cls.dir / "freeze_jump.mp4")
        cls.flash = flash_flicker_clip(cls.dir / "flash.mp4")
        cls.soft = soft_span_clip(cls.dir / "soft.mp4")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def events_for(self, clip):
        take = tr.analyse(clip)
        events, summary = tr.find_events(take["measurements"], take["fps"], take["thumbs"])
        return take, events, summary

    def test_frozen_run_and_jump_are_found_and_motion_is_not_flagged(self):
        take, events, summary = self.events_for(self.main)
        self.assertEqual(take["video"]["frame_count"], 72)
        self.assertEqual(take["video"]["fps"], 24)
        static = [e for e in events if e["kind"] == "static"]
        jumps = [e for e in events if e["kind"] == "abrupt_change"]
        self.assertEqual(len(static), 1, kinds(events))
        self.assertEqual((static[0]["start_frame"], static[0]["end_frame"]), (23, 37))
        self.assertGreaterEqual(static[0]["values"]["exact_repeats"], 12)
        self.assertEqual(len(jumps), 1, kinds(events))
        self.assertEqual(jumps[0]["peak_frame"], 52)
        self.assertIn("cut or transition", jumps[0]["hint"])
        self.assertEqual(len(events), 2, kinds(events))
        self.assertEqual([(s["start_frame"], s["end_frame"]) for s in summary["segments"]], [(0, 51), (52, 71)])

    def test_flash_returns_and_subtle_flicker_is_separate(self):
        _, events, _ = self.events_for(self.flash)
        jumps = [e for e in events if e["kind"] == "abrupt_change"]
        flicker = [e for e in events if e["kind"] == "flicker"]
        self.assertEqual(len(jumps), 1, kinds(events))
        self.assertEqual((jumps[0]["start_frame"], jumps[0]["end_frame"]), (30, 31))
        self.assertIn("returns", jumps[0]["hint"])
        self.assertEqual([(e["start_frame"], e["end_frame"]) for e in flicker], [(50, 50)], kinds(events))
        self.assertEqual(len(events), 2, kinds(events))

    def test_soft_span_is_found(self):
        _, events, _ = self.events_for(self.soft)
        soft = [e for e in events if e["kind"] == "soft"]
        self.assertEqual(len(soft), 1, kinds(events))
        self.assertEqual((soft[0]["start_frame"], soft[0]["end_frame"]), (30, 37))
        self.assertFalse([e for e in events if e["kind"] in ("abrupt_change", "static")], kinds(events))

    def test_review_writes_report_without_approval_or_faces(self):
        out = self.dir / "reviews"
        guide = self.dir / "first_guide.png"
        take = tr.analyse(self.main)
        Image.fromarray(take["first"]).save(guide)
        empty = self.dir / "empty"
        empty.mkdir(exist_ok=True)
        folder, fresh = tr.review_take(self.main, out, first_ref=guide, model_dir=empty, character_dir=empty,
                                       input_dir=empty)
        self.assertTrue(fresh)
        for name in ("review.json", "review.md", "overview.jpg", "endpoints.jpg", "timeline.png", "flagged.jpg",
                     "frames/first.jpg", "frames/last.jpg", "thumb.jpg"):
            self.assertTrue((folder / name).is_file(), name)
        report = json.loads((folder / "review.json").read_text(encoding="utf-8"))
        self.assertEqual(report["take"]["sha256"], tr.sha256_file(self.main))
        self.assertEqual(report["acceptance"], {"status": "pending_user"})
        self.assertEqual(report["observations"], [])
        self.assertEqual(report["faces"]["status"], "not_run")
        self.assertIn("not installed", report["faces"]["reason"])
        self.assertFalse(report["generation"]["found"])
        self.assertGreater(report["endpoints"]["first"]["match"]["ssim"], 0.95)
        self.assertIsNone(report["endpoints"]["last"]["guide"])
        self.assertEqual(len(report["measurements"]["diff"]), 72)
        markdown = (folder / "review.md").read_text(encoding="utf-8")
        self.assertTrue(markdown.rstrip().endswith("User decision: pending"))
        self.assertIn("## Observations", markdown)
        self.assertIn("Face comparison was not run", markdown)
        self.assertNotIn("PASS", markdown)
        with Image.open(folder / "overview.jpg") as sheet:
            self.assertGreater(sheet.width, 1000)
        self.assertFalse(tr.review_take(self.main, out, model_dir=empty, character_dir=empty, input_dir=empty)[1])
        index, count = tr.build_index(out)
        self.assertEqual(count, 1)
        self.assertIn("freeze_jump.mp4", index.read_text(encoding="utf-8"))
        self.assertEqual(json.loads((out / "index.json").read_text(encoding="utf-8"))["takes"][0]["decision"],
                         "pending_user")

    def test_frames_command_writes_chosen_frames(self):
        written = tr.extract_frames(self.main, [0, 52], self.dir / "picked")
        self.assertEqual([p.name for p in written], ["f0000.png", "f0052.png"])


class GenerationMetadataTests(unittest.TestCase):
    def test_ltx_guides_and_minimax_references_are_traced_to_files(self):
        prompt = {
            "31": {"class_type": "LoadImage", "inputs": {"image": "start.png"}, "_meta": {"title": "Load First Frame"}},
            "39": {"class_type": "LoadImage", "inputs": {"image": "end.png [input]"}, "_meta": {"title": "Load Last"}},
            "9": {"class_type": "LoadImage", "inputs": {"image": "Tom.png"}},
            "10": {"class_type": "LoadImage", "inputs": {"image": "road.png"}},
            "1:5": {"class_type": "PrimitiveInt", "inputs": {"value": 1920}, "_meta": {"title": "Width"}},
            "1:13": {"class_type": "ResizeImageMaskNode", "inputs": {"input": ["31", 0], "resize_type.width": ["1:5", 0]}},
            "1:14": {"class_type": "ResizeImageMaskNode", "inputs": {"input": ["39", 0]}},
            "1:206": {"class_type": "LTXVAddGuide", "inputs": {"frame_idx": 0, "strength": 0.7, "image": ["1:13", 0],
                                                               "positive": ["1:30", 0], "latent": ["1:31", 0]}},
            "1:204": {"class_type": "LTXVAddGuide", "inputs": {"frame_idx": -1, "strength": 0.7, "image": ["1:14", 0],
                                                               "positive": ["1:206", 0], "latent": ["1:206", 2]}},
            "1:30": {"class_type": "CLIPTextEncode", "inputs": {"text": ["1:52", 0], "clip": ["1:40", 0]}},
            "1:52": {"class_type": "PrimitiveStringMultiline", "_meta": {"title": "Prompt"},
                     "inputs": {"value": "A young man named Tom with short dark hair walks toward the house. " * 2}},
            "1:40": {"class_type": "CLIPLoader", "inputs": {"clip_name": "gemma.safetensors"}},
            "1:41": {"class_type": "UNETLoader", "inputs": {"unet_name": "ltx-2.5-22b-distilled.safetensors"}},
            "1:42": {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": "turbo.safetensors",
                                                                     "strength_model": 1.0}},
            "1:43": {"class_type": "RandomNoise", "inputs": {"noise_seed": 12345}},
            "136": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {
                "ref_images.ref_image_0": ["10", 0], "ref_images.ref_image_1": ["9", 0], "prompt": ["1:52", 0]}},
            "68": {"class_type": "SaveVideo", "inputs": {"filename_prefix": "video/test_%SHOT.value%"}},
        }
        with tempfile.TemporaryDirectory() as folder:
            Image.new("RGB", (32, 18), (90, 90, 90)).save(Path(folder) / "end.png")
            info = tr.parse_generation({"prompt": json.dumps(prompt)}, None, folder)
        self.assertTrue(info["found"])
        self.assertEqual(info["seeds"], [12345])
        self.assertEqual(info["model_family"], "LTX")
        self.assertEqual(info["transformer"], "ltx-2.5-22b-distilled.safetensors")
        self.assertIn({"node_type": "LoraLoaderModelOnly", "input": "lora_name", "file": "turbo.safetensors",
                       "strength": 1.0}, info["models"])
        by_file = {entry["file"]: entry for entry in info["inputs"]}
        self.assertEqual(by_file["start.png"]["roles"][0]["frame_idx"], 0)
        self.assertEqual(by_file["end.png"]["roles"][0]["frame_idx"], -1)
        self.assertEqual(len(by_file["end.png"]["roles"]), 1)
        self.assertTrue(by_file["end.png"]["exists"])
        self.assertFalse(by_file["start.png"]["exists"])
        self.assertEqual(by_file["road.png"]["roles"][0]["role"], "semantic reference Picture 1")
        self.assertEqual(by_file["Tom.png"]["roles"][0]["role"], "semantic reference Picture 2")
        self.assertEqual(len(info["prompts"]), 1)
        self.assertEqual(info["prompts"][0]["title"], "Prompt")
        self.assertEqual(tr.guide_for(info, "last")["file"], "end.png")
        self.assertIsNone(tr.guide_for(info, "first"))  # start.png is not on disk

    def test_a_song_given_to_a_guide_node_is_not_the_first_frame(self):
        prompt = {
            "1": {"class_type": "LoadAudio", "inputs": {"audio": "song.wav"}},
            "2": {"class_type": "LoadImage", "inputs": {"image": "face.png"}},
            "3": {"class_type": "LoadVideo", "inputs": {"file": "walk.mp4"}},
            "4": {"class_type": "MiniMaxH3AddGuide", "inputs": {"frame_idx": 0, "strength": 1.0, "audio": ["1", 0]}},
            "5": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {"ref_images.ref_image_0": ["2", 0]}},
            "6": {"class_type": "MiniMaxH3AddGuide", "inputs": {"frame_idx": -1, "video": ["3", 0]}},
        }
        with tempfile.TemporaryDirectory() as folder:
            for name in ("song.wav", "walk.mp4"):
                (Path(folder) / name).write_bytes(b"not a picture")
            Image.new("RGB", (32, 18), (90, 90, 90)).save(Path(folder) / "face.png")
            info = tr.parse_generation({"prompt": json.dumps(prompt)}, None, folder)
        by_file = {entry["file"]: entry for entry in info["inputs"]}
        self.assertTrue(by_file["song.wav"]["exists"])
        self.assertEqual(by_file["song.wav"]["roles"][0]["role"], "soundtrack guide")
        self.assertEqual(by_file["face.png"]["roles"][0]["role"], "semantic reference Picture 1")
        self.assertIsNone(tr.guide_for(info, "first"))
        self.assertIsNone(tr.guide_for(info, "last"))

    def test_missing_metadata_is_reported(self):
        self.assertFalse(tr.parse_generation({}, None)["found"])
        self.assertFalse(tr.parse_generation({"prompt": "{not json"}, None)["found"])


class FaceSummaryTests(unittest.TestCase):
    def test_per_character_scores_coverage_and_drift(self):
        tom_ref, lena_ref = np.array([1, 0, 0, 0], float), np.array([0, 1, 0, 0], float)
        refs = {"Tom": [{"embedding": tom_ref}], "Lena": [{"embedding": lena_ref}], "Doctor": []}

        def near_max(c):
            return np.array([c, 0, np.sqrt(1 - c * c), 0])

        faces = [{"frame": 0, "embedding": near_max(0.9)}, {"frame": 4, "embedding": near_max(0.8)},
                 {"frame": 8, "embedding": near_max(0.5)}, {"frame": 8, "embedding": np.array([0, 0.7, 0.714, 0])},
                 {"frame": 12, "embedding": np.array([0, 0, 0, 1.0])}]
        summary = tr.summarise_faces(faces, refs, [0, 4, 8, 12, 16])
        tom_row, lena_row = summary["characters"]["Tom"], summary["characters"]["Lena"]
        self.assertEqual(tom_row["frames_present"], 3)
        self.assertAlmostEqual(tom_row["median"], 0.8, places=3)
        self.assertAlmostEqual(tom_row["min"], 0.5, places=3)
        self.assertEqual(tom_row["min_frame"], 8)
        self.assertAlmostEqual(tom_row["coverage"], 0.6, places=3)
        self.assertEqual(tom_row["drift_vs_first_appearance"]["anchor_frame"], 0)
        self.assertEqual(tom_row["drift_vs_first_appearance"]["min_frame"], 8)
        self.assertEqual(lena_row["frames_present"], 1)
        self.assertEqual(summary["characters"]["Doctor"]["reference_faces"], 0)
        self.assertEqual(summary["unmatched_faces"], 1)
        self.assertEqual(summary["unmatched_frames"], [12])


class HelperTests(unittest.TestCase):
    def test_runs_join_small_gaps(self):
        mask = [False, True, True, False, True, False, False, False, True]
        self.assertEqual(tr.runs(mask), [(1, 2), (4, 4), (8, 8)])
        self.assertEqual(tr.runs(mask, gap=1), [(1, 4), (8, 8)])

    def test_crop_to_aspect_keeps_the_centre(self):
        image = np.zeros((100, 300, 3), np.uint8)
        self.assertEqual(tr.crop_to_aspect(image, 16 / 9).shape[:2], (100, 178))
        self.assertEqual(tr.crop_to_aspect(np.zeros((300, 100, 3), np.uint8), 1.0).shape[:2], (100, 100))


if __name__ == "__main__":
    unittest.main()
