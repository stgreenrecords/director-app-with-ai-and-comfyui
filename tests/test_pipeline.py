"""Workflow health and projects: what Director checks before it generates, and how projects are kept apart.
Nothing is generated and ComfyUI is not contacted.

    .venv/Scripts/python.exe tests/test_pipeline.py
"""
import copy
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "server"))

import compose  # noqa: E402
import pipeline  # noqa: E402
import prompting  # noqa: E402
import takes  # noqa: E402
from config import Config  # noqa: E402
from converter import dangling_links, missing_required  # noqa: E402
from projects import Projects  # noqa: E402
from workflows import BlockedError  # noqa: E402

IMAGE_API = {
    "35": {"class_type": "GeminiImage2Node", "inputs": {"prompt": "old text", "model": "gemini", "seed": 1,
                                                        "aspect_ratio": "16:9", "images": ["36", 0]}},
    "11": {"class_type": "LoadImage", "inputs": {"image": "a.png"}},
    "12": {"class_type": "LoadImage", "inputs": {"image": "b.png"}},
    "36": {"class_type": "BatchImagesNode", "inputs": {"images.image0": ["11", 0], "images.image1": ["12", 0]}},
    "30": {"class_type": "SaveImage", "inputs": {"filename_prefix": "old", "images": ["35", 0]}},
}
INFO = {
    "GeminiImage2Node": {"api_node": True, "input": {"required": {"prompt": ["STRING", {}], "model": [["gemini"], {}],
                                                                  "seed": ["INT", {}], "aspect_ratio": [["16:9", "9:16"], {}]}}},
    "LoadImage": {"input": {"required": {"image": [["a.png", "b.png"], {}]}}},
    "BatchImagesNode": {"input": {"required": {}}},
    "SaveImage": {"input": {"required": {"images": ["IMAGE", {}], "filename_prefix": ["STRING", {}]}}},
    "CheckpointLoaderSimple": {"input": {"required": {"ckpt_name": [["installed.safetensors"], {}]}}},
}


class Comfy:
    def __init__(self, info=INFO):
        self.info = info

    def object_info(self):
        if self.info is None:
            raise RuntimeError("offline")
        return self.info


class Flows(pipeline.Pipeline):
    """A pipeline whose workflow files hold an API prompt directly, so no ComfyUI node list is needed to convert."""

    def load(self, name):
        api = json.loads((self.dir / name).read_text(encoding="utf-8"))
        generation = pipeline.parse_api(api)
        return {"file": name, "workflow": {"nodes": []}, "api": api, "unknown": {k: v["class_type"] for k, v in api.items()
                                                                              if v["class_type"] not in self.comfy.info},
                "generation": generation, "describe": compose.describe(api, generation),
                "generator": pipeline.image_generator(api, self.comfy.info), "modified": "2026-01-01T00:00:00"}


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name)

    def flows(self, files: dict, choices=None, info=INFO):
        for name, api in files.items():
            (self.dir / name).write_text(json.dumps(api), encoding="utf-8")
        return Flows({"workflows_dir": str(self.dir)}, Comfy(info), choices)

    def test_music_video_recommends_soundtrack_workflow_only_for_that_format(self):
        ready = {"video_ltx_audio": True, "video_ltx_first": True, "video_minimax_first": True}
        music = pipeline.recommend(True, False, 0, "LTX", ready, music_video=True)
        standard = pipeline.recommend(True, False, 0, "LTX", ready)
        minimax = pipeline.recommend(True, False, 0, "MiniMax", ready, music_video=True)
        self.assertEqual(music["role"], "video_ltx_audio")
        self.assertEqual(standard["role"], "video_ltx_first")
        self.assertEqual(minimax["role"], "video_minimax_first")

    def test_image_request_sets_only_text_images_seed_aspect_and_folder(self):
        new = pipeline.set_image_request(IMAGE_API, "35", "a new picture", ["one.png", "two.png"], 77, "9:16", "Proj/assets/x")
        node = new["35"]["inputs"]
        self.assertEqual((node["prompt"], node["seed"], node["aspect_ratio"], node["model"]), ("a new picture", 77, "9:16", "gemini"))
        self.assertEqual(new["30"]["inputs"]["filename_prefix"], "Proj/assets/x")
        loaded = sorted(n["inputs"]["image"] for n in new.values() if n["class_type"] == "LoadImage")
        self.assertEqual(loaded, ["one.png", "two.png"])           # the workflow's own example images are gone
        self.assertNotIn("36", new)
        self.assertEqual(IMAGE_API["35"]["inputs"]["prompt"], "old text")  # the source is not changed

    def test_image_request_without_references_has_no_image_input(self):
        new = pipeline.set_image_request(IMAGE_API, "35", "text only", [], 5, None, "p")
        self.assertNotIn("images", new["35"]["inputs"])
        self.assertFalse([n for n in new.values() if n["class_type"] in ("LoadImage", "BatchImagesNode")])
        one = pipeline.set_image_request(IMAGE_API, "35", "one", ["x.png"], 5, None, "p")
        self.assertEqual(one["35"]["inputs"]["images"], ["director_image_1", 0])

    def test_healthy_image_workflow_is_ready_and_marked_paid(self):
        report = self.flows({"image.json": IMAGE_API}, {"image": "image.json"}).check("image")
        self.assertEqual((report["status"], report["file"], report["problems"]), ("ok", "image.json", []))
        self.assertEqual(report["paid"], ["GeminiImage2Node"])
        self.assertTrue(all(wire["ok"] for wire in report["wires"]))

    IDEOGRAM_INFO = {**INFO, **{kind: {"input": {}} for kind in (
        "LoraLoader", "PrimitiveStringMultiline", "PrimitiveBoolean", "ComfySwitchNode", "CLIPTextEncode", "KSamplerSelect",
        "BasicGuider", "SamplerCustomAdvanced", "VAEDecode", "EmptyFlux2LatentImage", "PreviewAny",
        "GetImageSize", "Ideogram46Snapback", "UNETLoader", "CLIPLoader", "VAELoader", "ResizeImageMaskNode")},
        "PrimitiveStringMultiline": {"input": {"required": {"value": ["STRING", {}]}}},
        "RandomNoise": {"input": {"required": {"noise_seed": ["INT", {"control_after_generate": True}]}}},
        "Ideogram4Scheduler": {"input": {"required": {"steps": ["INT", {}], "width": ["INT", {}], "height": ["INT", {}]}}},
        "ResolutionSelector": {"input": {"required": {"aspect_ratio": ["COMBO", {}], "megapixels": ["FLOAT", {}]}}},
        "ReferenceMultiLatent": {"input": {"required": {"positive": ["CONDITIONING", {}]}}},
        "Ideogram46MagicPrompt": {"input": {"required": {"clip": ["CLIP", {}], "prompt": ["STRING", {}],
                                                         "seed": ["INT", {"control_after_generate": True}]}}}}

    def ideogram(self, role):
        flow = pipeline.Pipeline({"workflows_dir": str(self.dir)}, Comfy(self.IDEOGRAM_INFO))
        report = flow.check(role)
        self.assertEqual((report["status"], report["paid"]), ("ok", []), report["problems"])
        return flow, flow.require(role)

    def test_ideogram_makes_a_picture_from_text_alone(self):
        flow, loaded = self.ideogram("image_ideogram")
        self.assertEqual(flow.kind_of(loaded["file"]), "image_text")
        request = pipeline.set_image_request(loaded["api"], loaded["generator"], "a wet road", [], 9, "1:1", "P/x", loaded["save_node"])
        by_class = {n["class_type"]: n["inputs"] for n in request.values()}
        self.assertEqual(by_class["PrimitiveStringMultiline"]["value"], "a wet road")
        self.assertEqual((by_class["RandomNoise"]["noise_seed"], by_class["Ideogram46MagicPrompt"]["seed"]), (9, 9))
        self.assertEqual(by_class["ResolutionSelector"]["aspect_ratio"], "1:1 (Square)")
        self.assertEqual(by_class["SaveImage"]["filename_prefix"], "P/x")
        self.assertFalse(dangling_links(request))
        with self.assertRaisesRegex(ValueError, "no reference images"):
            pipeline.set_image_request(loaded["api"], loaded["generator"], "x", ["a.png"], 9, "1:1", "P/x", loaded["save_node"])

    def test_ideogram_edit_gives_every_reference_to_both_nodes_in_order(self):
        flow, loaded = self.ideogram("image_ideogram_edit")
        self.assertEqual(flow.kind_of(loaded["file"]), "image_edit")

        def make(names, sizes, aspect):
            request = pipeline.set_image_request(loaded["api"], loaded["generator"], "at night", names, 3, aspect, "P/x",
                                                 loaded["save_node"], sizes)
            self.assertFalse(dangling_links(request))
            by_class = {n["class_type"]: n["inputs"] for n in request.values()}

            def files(inputs):
                scaled = [request[inputs[key][0]]["inputs"] for key in sorted(
                    (k for k in inputs if k.startswith("images.")), key=pipeline.natural)]
                return [request[item["image"][0]]["inputs"]["image"] for item in scaled], \
                    [(item["width"], item["height"]) for item in scaled]
            seen, sent = files(by_class["Ideogram46MagicPrompt"]), files(by_class["ReferenceMultiLatent"])
            self.assertEqual(seen, sent)
            self.assertEqual(seen[0], names)
            self.assertEqual(sorted(n["inputs"]["image"] for n in request.values() if n["class_type"] == "LoadImage"), sorted(names))
            return request, by_class, seen[1]

        # a 4K picture of the wanted shape is scaled down and keeps its shape; what did not change is restored from it
        request, by_class, sizes = make(["road.png"], [(3840, 2160)], "16:9")
        self.assertEqual(sizes, [(1920, 1088)])
        self.assertEqual(request[by_class["Ideogram46Snapback"]["reference"][0]]["inputs"]["width"], 1920)
        self.assertNotIn("EmptyFlux2LatentImage", by_class)
        # another shape: the new picture gets its own canvas
        names = [f"ref_{i}.png" for i in range(10, 0, -1)]
        request, by_class, sizes = make(names, [(2048, 2048)] * 10, "16:9")
        self.assertEqual(sizes, [(1440, 1440)] + [(1024, 1024)] * 9)
        canvas = by_class["EmptyFlux2LatentImage"]
        self.assertEqual(request[by_class["SamplerCustomAdvanced"]["latent_image"][0]]["inputs"], canvas)
        self.assertEqual((canvas["width"], canvas["height"]), (1920, 1088))
        self.assertEqual((by_class["Ideogram4Scheduler"]["width"], by_class["Ideogram4Scheduler"]["height"]), (1920, 1088))
        # a small picture is not enlarged, and the result does not come out as small as it
        _, by_class, sizes = make(["thumb.png"], [(640, 360)], "16:9")
        self.assertEqual(sizes, [(640, 352)])
        self.assertIn("EmptyFlux2LatentImage", by_class)
        with self.assertRaisesRegex(ValueError, "at least one reference image"):
            make([], [], "16:9")

    def test_an_ideogram_workflow_is_refused_for_the_wrong_job(self):
        flow = pipeline.Pipeline({"workflows_dir": str(self.dir)}, Comfy(self.IDEOGRAM_INFO), {
            "image_ideogram": pipeline.IDEOGRAM_EDIT_WORKFLOW, "image_ideogram_edit": pipeline.IDEOGRAM_WORKFLOW})
        for role in ("image_ideogram", "image_ideogram_edit"):
            self.assertIn("does not have what", flow.check(role)["problems"][0]["text"])
        self.assertEqual([pipeline.image_role(*choice) for choice in (
            (None, 2), ("nano_banana", 0), ("ideogram", 0), ("ideogram", 1))],
            ["image", "image", "image_ideogram", "image_ideogram_edit"])
        with self.assertRaises(ValueError):
            pipeline.image_role("other", 0)

    def test_bundled_nano_banana_3_accepts_zero_one_or_ten_native_references(self):
        info = {**INFO, "GeminiNanoBanana3": {"api_node": True, "input": {"required": {
            "images": ["COMFY_AUTOGROW_V3", {}], "prompt": ["STRING", {}],
            "resolution": ["COMFY_DYNAMICCOMBO_V3", {"options": [{"key": size, "inputs": {
                "required": {"aspect_ratio": [["16:9", "1:1"], {}]},
            }} for size in ("2K", "4K")]}],
            "background": [["auto"], {}], "thinking_level": [["HIGH"], {}],
            "seed": ["INT", {"control_after_generate": True}], "response_modalities": [["IMAGE"], {}],
        }, "optional": {"system_prompt": ["STRING", {}]}}}}
        flow = pipeline.Pipeline({"workflows_dir": str(self.dir)}, Comfy(info))
        self.assertIn(pipeline.IMAGE_WORKFLOW, flow.files())
        self.assertEqual(flow.check("image")["paid"], ["GeminiNanoBanana3"])
        loaded = flow.require("image")
        self.assertEqual(loaded["file"], pipeline.IMAGE_WORKFLOW)
        for count in (0, 1, 10):
            with self.subTest(count=count):
                names = [f"ref_{i}.png" for i in range(count, 0, -1)]
                request = pipeline.set_image_request(loaded["api"], loaded["generator"], "new prompt", names,
                                                     12, "1:1", "project/image", loaded["save_node"])
                inputs = request[loaded["generator"]]["inputs"]
                self.assertEqual(list(key for key in inputs if key.startswith("images")),
                                 [f"images.image_{i}" for i in range(1, count + 1)])
                self.assertEqual(inputs["resolution.aspect_ratio"], "1:1")
                self.assertEqual(inputs["resolution"], "4K")
                self.assertEqual([request[inputs[f"images.image_{i}"][0]]["inputs"]["image"]
                                  for i in range(1, count + 1)], names)
                self.assertFalse(dangling_links(request))
                self.assertFalse(missing_required(request, info))
        saved = copy.deepcopy(loaded["api"])                    # a copy of the workflow saved at another size
        saved[loaded["generator"]]["inputs"]["resolution"] = "2K"
        request = pipeline.set_image_request(saved, loaded["generator"], "new prompt", [], 12, "16:9", "project/image",
                                             loaded["save_node"])
        self.assertEqual(request[loaded["generator"]]["inputs"]["resolution"], pipeline.IMAGE_RESOLUTION)
        self.assertEqual(pipeline.IMAGE_RESOLUTION, "4K")

    def test_missing_node_model_wire_and_save_are_reported_with_a_fix(self):
        broken = copy.deepcopy(IMAGE_API)
        broken["40"] = {"class_type": "NotInstalledNode", "inputs": {}}
        broken["41"] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "gone.safetensors"}}
        broken["35"]["inputs"].update(extra=["40", 0], model_in=["41", 0])
        broken["35"]["inputs"]["images"] = ["99", 0]              # points at a muted node
        flows = self.flows({"image.json": broken}, {"image": "image.json"})
        report = flows.check("image")
        text = " ".join(p["text"] for p in report["problems"])
        self.assertEqual(report["status"], "error")
        for expected in ("NotInstalledNode is not installed", "gone.safetensors is not in ComfyUI's models folder",
                         "muted or removed"):
            self.assertIn(expected, text)
        self.assertTrue(all(p["fix"] for p in report["problems"]))
        with self.assertRaises(BlockedError) as raised:
            flows.require("image")
        self.assertIn("has a problem", str(raised.exception))
        unplugged = copy.deepcopy(IMAGE_API)
        unplugged["30"]["inputs"].pop("images")                   # save node unplugged
        self.assertIn("'images' of SaveImage", " ".join(
            p["text"] for p in self.flows({"cut.json": unplugged}, {"image": "cut.json"}).check("image")["problems"]))

    def test_a_helper_that_leads_nowhere_is_not_a_fault(self):
        spare = copy.deepcopy(IMAGE_API)
        spare["50"] = {"class_type": "SaveImage", "inputs": {}}   # would be a fault if it mattered...
        spare["50"]["class_type"] = "CheckpointLoaderSimple"      # ...but nothing reads this loader
        spare["50"]["inputs"] = {"ckpt_name": "gone.safetensors"}
        spare["51"] = {"class_type": "NotInstalledNode", "inputs": {}}
        report = self.flows({"image.json": spare}, {"image": "image.json"}).check("image")
        self.assertEqual((report["status"], report["problems"]), ("ok", []))

    def test_video_jobs_are_told_apart_by_model_and_kind(self):
        self.assertEqual(pipeline.VIDEO_ROLES, ["video_ltx", "video_ltx_first", "video_ltx_audio", "video_minimax", "video_minimax_first_last",
                                                "video_minimax_first", "video_seedance", "video_seedance_first_last"])
        self.assertEqual({pipeline.ROLES[r]["kind"] for r in pipeline.VIDEO_ROLES},
                         {"first_last", "first", "first_audio", "pictures"})
        every = {role: True for role in pipeline.VIDEO_ROLES}
        self.assertEqual(pipeline.recommend(True, True, 0, None, every)["role"], "video_ltx")
        self.assertEqual(pipeline.recommend(True, True, 0, "MiniMax", every)["role"], "video_minimax_first_last")
        self.assertEqual(pipeline.recommend(True, False, 0, None, every)["role"], "video_ltx_first")
        self.assertEqual(pipeline.recommend(True, False, 0, "MiniMax", every)["role"], "video_minimax_first")
        pictures = pipeline.recommend(False, False, 3, "LTX", every)
        self.assertEqual(pictures["role"], "video_minimax")
        self.assertIn("LTX takes no reference pictures", pictures["why"])
        self.assertEqual(pipeline.recommend(True, False, 2, None, every)["role"], "video_minimax")   # refs and no frame pair
        # a plan that names LTX is followed as soon as its first frame exists, whatever references made that frame
        planned = pipeline.recommend(True, False, 2, "LTX", every)
        self.assertEqual(planned["role"], "video_ltx_first")
        self.assertIn("already used to make it", planned["why"])
        self.assertEqual(pipeline.recommend(True, False, 2, "MiniMax", every)["role"], "video_minimax")
        self.assertEqual(pipeline.recommend(False, False, 0, None, every)["role"], None)
        fallback = pipeline.recommend(True, True, 0, "MiniMax", {"video_ltx": True})
        self.assertEqual((fallback["role"], fallback["fallback"]), ("video_ltx", True))
        self.assertIn("offered instead", fallback["why"])

    def test_first_and_last_frame_inputs_of_image_to_video_nodes_are_found(self):
        api = {"1": {"class_type": "LoadImage", "inputs": {"image": "a.png"}},
               "2": {"class_type": "LoadImage", "inputs": {"image": "b.png"}},
               "3": {"class_type": "SomeImageToVideo", "inputs": {"prompt": "x", "first_frame": ["1", 0], "last_frame": ["2", 0]}},
               "4": {"class_type": "SaveVideo", "inputs": {"filename_prefix": "v", "video": ["3", 0]}}}
        both = compose.describe(api, pipeline.parse_api(api))
        self.assertEqual((both["kind"], [s["slot"] for s in both["slots"]]), ("first_last", ["first", "last"]))
        api["3"]["inputs"].pop("last_frame")
        self.assertEqual(compose.describe(api, pipeline.parse_api(api))["kind"], "first")
        inplace = {"1": {"class_type": "LoadImage", "inputs": {"image": "a.png"}},
                   "2": {"class_type": "ResizeNode", "inputs": {"input": ["1", 0]}},
                   "3": {"class_type": "LTXVImgToVideoInplace", "inputs": {"image": ["2", 0], "strength": 1}}}
        self.assertEqual(compose.describe(inplace, pipeline.parse_api(inplace))["kind"], "first")

    def test_a_song_given_to_a_guide_node_is_not_offered_as_the_first_frame(self):
        api = {"1": {"class_type": "LoadAudio", "inputs": {"audio": "song.wav"}},
               "2": {"class_type": "LoadImage", "inputs": {"image": "face.png"}},
               "3": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {"prompt": "x", "ref_images.ref_image_0": ["2", 0]}},
               "4": {"class_type": "MiniMaxH3AddGuide", "inputs": {"positive": ["3", 0], "audio": ["1", 0], "frame_idx": 0}},
               "5": {"class_type": "SaveVideo", "inputs": {"filename_prefix": "v", "video": ["4", 0]}}}
        info = compose.describe(api, pipeline.parse_api(api))
        self.assertEqual((info["kind"], [s["slot"] for s in info["slots"]]), ("pictures", ["picture1"]))

    def test_no_workflow_missing_file_and_comfy_offline(self):
        self.assertEqual(self.flows({}).check("video_ltx")["status"], "error")
        gone = self.flows({}, {"image": "deleted.json"}).check("image")
        self.assertIn("no longer in ComfyUI's workflows folder", gone["problems"][0]["text"])
        offline = self.flows({"image.json": IMAGE_API}, {"image": "image.json"}, info=None).check("image")
        self.assertEqual(offline["status"], "unknown")

    def test_wrong_kind_of_workflow_for_a_video_job_is_an_error(self):
        report = self.flows({"image.json": IMAGE_API}, {"video_ltx": "image.json"}).check("video_ltx")
        self.assertEqual(report["status"], "error")
        self.assertIn("first-frame image", " ".join(p["text"] for p in report["problems"]))


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        base = Config({"project_root": str(self.root / "first"), "data_dir": str(self.root / "data"), "inbox_exclude": ["video/archive"],
                       "approved_video_dir": str(self.root / "first/approved"), "take_reviews_dir": "x", "output_prefix": "legacy/{nn}"})
        self.projects = Projects(base, self.root / "data", {
            "id": "first", "name": "First", "root": str(self.root / "first"), "blurb": 'the film "First"',
            "data_dir": str(self.root / "data"), "output_prefix": "First", "inbox_roots": None, "inbox_exclude": ["video/archive"],
            "approved_video_dir": str(self.root / "first/approved"), "aliases": {"Tom": ["tom"]}, "workflows": {}})

    def test_only_the_previous_bundled_image_default_is_upgraded(self):
        legacy = self.projects.current()
        legacy.update(workflows={"image": pipeline.LEGACY_IMAGE_WORKFLOW, "video_ltx": "my-video.json"}, image_output="30")
        custom = self.projects.add("Custom", str(self.root / "custom"))
        custom.update(workflows={"image": "custom-image.json"}, image_output="12")
        self.projects.file.data.pop("nano_banana_3_default")
        self.projects.file.save()
        reopened = Projects(self.projects.base, self.root / "data", {})
        self.assertEqual(reopened.get(legacy["id"])["workflows"],
                         {"image": pipeline.IMAGE_WORKFLOW, "video_ltx": "my-video.json"})
        self.assertNotIn("image_output", reopened.get(legacy["id"]))
        self.assertEqual(reopened.get(custom["id"])["workflows"], {"image": "custom-image.json"})
        self.assertEqual(reopened.get(custom["id"])["image_output"], "12")

    def test_new_project_gets_its_own_folders_and_empty_library(self):
        project = self.projects.add("Night Ferry", str(self.root / "ferry"), "")
        folder = self.root / "ferry"
        self.assertEqual((project["id"], project["output_prefix"], project["inbox_roots"]), ("night_ferry", "Night_Ferry", ["Night_Ferry"]))
        self.assertTrue((folder / "reference_images/characters").is_dir() and (folder / "shot_plans").is_dir())
        library = json.loads((folder / "reference_images/REFERENCE_LIBRARY.json").read_text(encoding="utf-8"))
        self.assertEqual(library["characters"], {})
        self.assertEqual(self.projects.current()["id"], "night_ferry")
        cfg = self.projects.cfg_for(project)
        self.assertEqual((cfg["take_prefix"], cfg["project_blurb"]), ("Night_Ferry", 'the project "Night Ferry"'))
        self.assertEqual(Path(cfg["data_dir"]), folder / ".director")
        self.assertEqual(cfg["output_prefix"], "legacy/{nn}")      # the old board's setting is left alone

    def test_projects_do_not_see_each_others_output(self):
        ferry = self.projects.add("Night Ferry", str(self.root / "ferry"))
        first = self.projects.get("first")
        self.assertIn("Night_Ferry", self.projects.cfg_for(first)["inbox_exclude"])
        output = self.root / "output"
        for rel in ("First/shots/a/take_00001_.mp4", "Night_Ferry/shots/b/take_00001_.mp4", "video/old_00001_.mp4"):
            (output / rel).parent.mkdir(parents=True, exist_ok=True)
            (output / rel).write_bytes(rel.encode())
            os.utime(output / rel, (time.time() - 60, time.time() - 60))  # files newer than 5 s count as still being written

        def seen(project):
            cfg = self.projects.cfg_for(project)
            cfg.update(comfy_output_dir=str(output), take_review_tool="none", take_reviews_dir=str(self.root / project["id"] / "r"))
            inbox = takes.TakeInbox(cfg, Path(cfg["data_dir"]))
            inbox.scan()
            return sorted(record["rel"] for record in inbox.db.data["takes"].values())

        self.assertEqual(seen(ferry), ["Night_Ferry/shots/b/take_00001_.mp4"])
        self.assertEqual(seen(first), ["First/shots/a/take_00001_.mp4", "video/old_00001_.mp4"])

    def test_equivalent_names_get_unique_scopes_and_folders_cannot_be_registered_twice(self):
        first = self.projects.add("Night Ferry", str(self.root / "a"))
        second = self.projects.add("night-ferry", str(self.root / "b"))
        self.assertNotEqual(first["output_prefix"].casefold(), second["output_prefix"].casefold())
        with self.assertRaisesRegex(ValueError, "already registered"):
            self.projects.add("Other film", str(self.root / "a" / ".." / "a"))
        self.projects.remove(first["id"])
        third = self.projects.add("Night Ferry", str(self.root / "c"))
        self.assertNotIn(third["output_prefix"].casefold(),
                         (first["output_prefix"].casefold(), second["output_prefix"].casefold()))

    def test_legacy_shared_scope_is_retired_without_assigning_media_to_either_project(self):
        first = self.projects.add("One", str(self.root / "one"))
        second = self.projects.add("Two", str(self.root / "two"))
        for project in (first, second):
            project.update(output_prefix="Shared", inbox_roots=["Shared"])
        self.projects.file.save()
        registry = Projects(self.projects.base, self.root / "data", self.projects.list()[0])
        one = registry.get(first["id"])
        two = registry.get(second["id"])
        self.assertNotEqual(one["output_prefix"], two["output_prefix"])
        for project in (one, two):
            self.assertEqual(project["unassigned_output_roots"], ["shared"])
            self.assertIn("shared", registry.cfg_for(project)["inbox_exclude"])
            self.assertNotIn("Shared", project["inbox_roots"])
        registry.recover_output(one, "Shared/a.mp4")
        self.assertEqual(registry.recovered_owner("shared/A.mp4"), one["id"])
        with self.assertRaisesRegex(ValueError, "already assigned"):
            registry.recover_output(two, "Shared/a.mp4")

    def test_switch_remove_and_bad_input(self):
        self.projects.add("Night Ferry", str(self.root / "ferry"))
        self.assertEqual(self.projects.switch("first")["name"], "First")
        with self.assertRaises(ValueError):
            self.projects.add("", str(self.root / "x"))
        with self.assertRaises(ValueError):
            self.projects.add("Relative", "films/relative")
        self.projects.remove("first")                              # off the list; the folder is not touched
        self.assertEqual(self.projects.current()["id"], "night_ferry")
        with self.assertRaises(ValueError):
            self.projects.remove("night_ferry")                    # the last project stays
        reopened = Projects(self.projects.base, self.root / "data", {"id": "ignored"})
        self.assertEqual([p["id"] for p in reopened.list()], ["night_ferry"])

    def test_labels_and_aliases_follow_the_project(self):
        self.assertEqual(takes.clean_label("Night_Ferry/shots/Deck/LTX_00003_", "Night_Ferry"), takes.clean_label("Director/shots/Deck/LTX_00003_"))
        generation = {"inputs": []}
        self.assertEqual(takes.expected_characters(generation, "Mara walks in", ["Mara", "Tom"], {"Mara": ("mara",)}), ["Mara"])

    def test_a_project_without_skills_uses_the_skills_shipped_with_director(self):
        other = self.root / "other"
        other.mkdir()
        files = [e["file"] for e in prompting.load_guidance(other, "LTX", shared_root=APP)]
        self.assertEqual(len(files), 3)
        self.assertTrue(files[0].endswith("video-prompting/SKILL.md"))


if __name__ == "__main__":
    unittest.main()
