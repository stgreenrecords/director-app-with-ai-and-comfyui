"""Composing new generation requests from a take's embedded ComfyUI prompt.

    .venv/Scripts/python.exe tests/test_compose.py
"""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

import compose  # noqa: E402

LTX = {
    "31": {"class_type": "LoadImage", "inputs": {"image": "first.png"}, "_meta": {"title": "Load First Frame"}},
    "39": {"class_type": "LoadImage", "inputs": {"image": "last.png"}, "_meta": {"title": "Load Last Frame"}},
    "1:206": {"class_type": "LTXVAddGuide", "inputs": {"frame_idx": 0, "image": ["31", 0]}},
    "1:204": {"class_type": "LTXVAddGuide", "inputs": {"frame_idx": -1, "image": ["39", 0]}},
    "1:196": {"class_type": "RandomNoise", "inputs": {"noise_seed": 111}},
    "1:197": {"class_type": "RandomNoise", "inputs": {"noise_seed": ["1:300", 0]}},
    "1:300": {"class_type": "PrimitiveInt", "inputs": {"value": 222}, "_meta": {"title": "Stage 2 seed"}},
    "1:198": {"class_type": "PrimitiveInt", "inputs": {"value": 8}, "_meta": {"title": "Duration"}},
    "1:252": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": "Old LTX prompt."}, "_meta": {"title": "Prompt"}},
    "1:222": {"class_type": "CLIPTextEncode", "inputs": {"text": ["1:252", 0]}},
    "68": {"class_type": "SaveVideo", "inputs": {"filename_prefix": "video/ltx2.5_flf2v"}},
}
LTX_GEN = {
    "model_family": "LTX",
    "prompts": [{"node": "1:217", "title": "Negative", "text": "blurry, bad, " * 20, "role": "negative"},
                {"node": "1:252", "title": "Prompt", "text": "Old LTX prompt.", "role": None}],
    "inputs": [{"node": "31", "file": "first.png", "exists": True, "roles": [{"role": "frame guide", "frame_idx": 0}]},
               {"node": "39", "file": "last.png", "exists": False, "roles": [{"role": "frame guide", "frame_idx": -1}]}],
}
MINIMAX = {
    "136": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {
        "prompt": ["138", 0], "ref_images.ref_image_0": ["164", 0], "ref_images.ref_image_1": ["159", 0]}},
    "138": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": "subject_definitions: old"}},
    "164": {"class_type": "LoadImage", "inputs": {"image": "road.png"}},
    "159": {"class_type": "LoadImage", "inputs": {"image": "Tom.png"}},
    "132": {"class_type": "PrimitiveFloat", "inputs": {"value": 5.875}, "_meta": {"title": "DURATION / 5.875 s at 24 fps"}},
    "203:129": {"class_type": "RandomNoise", "inputs": {"noise_seed": 5}},
    "92": {"class_type": "SaveVideo", "inputs": {"filename_prefix": "MyFilm/SHOT03/Images_Only"}},
}
MINIMAX_GEN = {
    "model_family": "MiniMax H3",
    "prompts": [{"node": "138", "title": "Prompt", "text": "subject_definitions: old", "role": "positive"}],
    "inputs": [{"node": "164", "file": "road.png", "exists": True, "roles": [{"role": "semantic reference Picture 1"}]},
               {"node": "159", "file": "Tom.png", "exists": True, "roles": [{"role": "semantic reference Picture 2"}]}],
}


class ComposeTests(unittest.TestCase):
    def test_describe_finds_kind_prompt_slots_and_duration(self):
        ltx = compose.describe(LTX, LTX_GEN)
        self.assertEqual((ltx["kind"], ltx["prompt"], ltx["duration"], ltx["seeds"]), ("first_last", "Old LTX prompt.", 8, 2))
        self.assertEqual([s["slot"] for s in ltx["slots"]], ["first", "last"])
        minimax = compose.describe(MINIMAX, MINIMAX_GEN)
        self.assertEqual((minimax["kind"], minimax["duration"]), ("pictures", 5.875))
        self.assertEqual([s["slot"] for s in minimax["slots"]], ["picture1", "picture2"])

    def test_new_seed_only_leaves_everything_else_and_the_base_untouched(self):
        before = copy.deepcopy(LTX)
        new, record = compose.compose(LTX, LTX_GEN, seed=1000)
        self.assertEqual(LTX, before)
        self.assertEqual(new["1:196"]["inputs"]["noise_seed"], 1000)
        self.assertEqual(new["1:300"]["inputs"]["value"], 1001)
        self.assertEqual(new["1:197"]["inputs"]["noise_seed"], ["1:300", 0])
        self.assertEqual(record, {"seed": 1000})
        changed = {k for k in new if new[k] != LTX[k]}
        self.assertEqual(changed, {"1:196", "1:300"})

    def test_random_seeds_differ(self):
        seeds = {compose.compose(LTX, LTX_GEN)[1]["seed"] for _ in range(6)}
        self.assertEqual(len(seeds), 6)

    def test_prompt_duration_images_and_prefix(self):
        new, record = compose.compose(LTX, LTX_GEN, seed=1, prompt="New prompt.", duration="5",
                                      images={"last": "director/abc_last.png"}, prefix="MyFilm/Shot A/LTX")
        self.assertEqual(new["1:252"]["inputs"]["value"], "New prompt.")
        self.assertEqual(new["1:198"]["inputs"]["value"], 5)
        self.assertIsInstance(new["1:198"]["inputs"]["value"], int)
        self.assertEqual(new["39"]["inputs"]["image"], "director/abc_last.png")
        self.assertEqual(new["31"]["inputs"]["image"], "first.png")
        self.assertEqual(new["68"]["inputs"]["filename_prefix"], "MyFilm/Shot A/LTX")
        self.assertEqual(record["images"], {"last": "director/abc_last.png"})

    def test_unchanged_prompt_is_not_recorded_as_a_change(self):
        _, record = compose.compose(LTX, LTX_GEN, seed=1, prompt="Old LTX prompt.")
        self.assertNotIn("prompt", record)

    def test_minimax_pictures_are_rebuilt_in_order(self):
        new, record = compose.compose(MINIMAX, MINIMAX_GEN, seed=9, prompt="subject_definitions: new", duration=4.5,
                                      pictures=["a.png", "b.png", "c.png"])
        inputs = new["136"]["inputs"]
        refs = {k: v for k, v in inputs.items() if k.startswith("ref_images.")}
        self.assertEqual(list(refs), ["ref_images.ref_image_0", "ref_images.ref_image_1", "ref_images.ref_image_2"])
        self.assertEqual([new[v[0]]["inputs"]["image"] for v in refs.values()], ["a.png", "b.png", "c.png"])
        self.assertNotIn("164", new)  # the base take's own picture loaders are gone
        self.assertNotIn("159", new)
        self.assertEqual(new["138"]["inputs"]["value"], "subject_definitions: new")
        self.assertEqual(new["132"]["inputs"]["value"], 4.5)
        self.assertEqual(new["203:129"]["inputs"]["noise_seed"], 9)
        fewer, _ = compose.compose(MINIMAX, MINIMAX_GEN, pictures=["only.png"])
        self.assertEqual([k for k in fewer["136"]["inputs"] if k.startswith("ref_images.")], ["ref_images.ref_image_0"])

    def test_invalid_requests_are_refused(self):
        with self.assertRaises(compose.ComposeError):
            compose.compose(MINIMAX, MINIMAX_GEN, pictures=[])
        with self.assertRaises(compose.ComposeError):
            compose.compose(MINIMAX, MINIMAX_GEN, pictures=["x.png"] * 6)
        with self.assertRaises(compose.ComposeError):
            compose.compose(LTX, LTX_GEN, pictures=["x.png"])
        with self.assertRaises(compose.ComposeError):
            compose.compose(MINIMAX, MINIMAX_GEN, images={"first": "x.png"})
        with self.assertRaises(compose.ComposeError):
            compose.compose(LTX, LTX_GEN, duration=0)
        no_seed = {k: v for k, v in LTX.items() if "Noise" not in v["class_type"]}
        with self.assertRaises(compose.ComposeError):
            compose.compose(no_seed, LTX_GEN)

    def test_explicit_bindings_limit_changes_to_the_selected_branch(self):
        graph = {
            "a": {"class_type": "PrimitiveString", "inputs": {"value": "short"}},
            "b": {"class_type": "PrimitiveString", "inputs": {"value": "the longer prompt"}},
            "d1": {"class_type": "PrimitiveInt", "_meta": {"title": "Duration A"}, "inputs": {"value": 4}},
            "d2": {"class_type": "PrimitiveInt", "_meta": {"title": "Duration B"}, "inputs": {"value": 5}},
            "gen": {"class_type": "VideoGeneration", "inputs": {"seed": 5, "a": ["a", 0], "b": ["b", 0],
                                                               "d1": ["d1", 0], "d2": ["d2", 0]}},
            "take": {"class_type": "SaveVideo", "inputs": {"video": ["gen", 0], "filename_prefix": "video"}},
            "preview": {"class_type": "SaveVideo", "inputs": {"video": ["other", 0], "filename_prefix": "preview"}},
            "other": {"class_type": "VideoGeneration", "inputs": {"seed": 8}},
        }
        generation = {"prompts": [{"node": key, "text": graph[key]["inputs"]["value"], "role": "positive"}
                                  for key in ("a", "b")]}
        with self.assertRaisesRegex(compose.ComposeError, "output"):
            compose.compose(graph, generation, prompt="replacement", prefix="new")
        with self.assertRaisesRegex(compose.ComposeError, "prompt, duration"):
            compose.compose(graph, generation, prompt="replacement", prefix="new", bindings={"output": "take"})
        edited, _ = compose.compose(graph, generation, prompt="replacement", duration=7, prefix="new",
                                    bindings={"output": "take", "prompt": "a", "duration": "d2"})
        self.assertNotIn("preview", edited)
        self.assertNotIn("other", edited)
        self.assertEqual(edited["a"]["inputs"]["value"], "replacement")
        self.assertEqual(edited["b"]["inputs"]["value"], "the longer prompt")
        self.assertEqual(edited["d1"]["inputs"]["value"], 4)
        self.assertEqual(edited["d2"]["inputs"]["value"], 7)
        self.assertEqual(graph["take"]["inputs"]["filename_prefix"], "video")


if __name__ == "__main__":
    unittest.main()
