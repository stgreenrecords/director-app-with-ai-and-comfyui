"""Exercise the optional graphs locally. No account, server or render is involved."""
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "server"))

import compose
import pipeline
import prompting
import soundtrack
from director import Director
from native_bridge import NativeBridge
from setups import ShotSetups
from workflows import BlockedError


def node(**fields):
    return {"input": {"required": {name: [kind, {}] for name, kind in fields.items()}}}


def partner(model, dynamic, **fields):
    spec = node(**fields)
    option = {"key": model, "inputs": node(**dynamic)["input"]}
    spec["input"]["required"]["model"] = ["COMFY_DYNAMICCOMBO_V3", {"options": [option]}]
    if model == compose.SEEDANCE:
        fields = spec["input"]["required"]
        spec["input"]["required"] = {"model": fields.pop("model"), **fields}
    else:
        option["inputs"]["required"]["seed"][1]["control_after_generate"] = True
    spec["api_node"] = True
    return spec


def schema():
    video = dict(prompt="STRING", resolution="COMBO", duration="INT", generate_audio="BOOLEAN",
                 output_format="COMBO")
    info = {
        "LoadImage": node(image="COMBO"),
        "PrimitiveInt": node(value="INT"),
        "SaveImage": node(images="IMAGE", filename_prefix="STRING"),
        "SaveVideo": node(video="VIDEO", filename_prefix="STRING", format="COMBO", codec="COMBO"),
        compose.SEEDANCE_REF: partner(compose.SEEDANCE, dict(prompt="STRING", resolution="COMBO", ratio="COMBO",
            duration="INT", generate_audio="BOOLEAN", task_type="COMBO", output_format="COMBO",
            auto_downscale="BOOLEAN", auto_upscale="BOOLEAN"), seed="INT", watermark="BOOLEAN"),
        compose.SEEDANCE_FRAMES: partner(compose.SEEDANCE, video, seed="INT", watermark="BOOLEAN"),
        pipeline.SEEDREAM: partner(pipeline.SEEDREAM_MODEL, dict(size_preset="COMBO", width="INT", height="INT",
            background="COMBO", seed="INT", watermark="BOOLEAN"), prompt="STRING"),
    }
    for kind in compose.SEEDANCE_ROLES.values():
        info[kind]["input"]["required"]["seed"][1]["control_after_generate"] = True
    return info


class Partners(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.info = schema()
        self.comfy = SimpleNamespace(object_info=lambda: self.info)
        self.flow = pipeline.Pipeline({"workflows_dir": folder.name}, self.comfy)

    def test_seedream_text_edit_and_order(self):
        data = self.flow.require("image_seedream")
        original, key = data["api"], data["generator"]

        def request(images, aspect="16:9"):
            return pipeline.set_image_request(original, key, "Keep the weave.", images, 123, aspect, "test")

        names = [f"ref{i}.png" for i in range(10)]
        graph = request(names)
        fields = graph[key]["inputs"]
        self.assertEqual(fields["model.seed"], 123)
        self.assertEqual(fields["model.background"], "opaque")
        self.assertEqual(fields["model.size_preset"], pipeline.SEEDREAM_SIZES["16:9"])
        for i, name in enumerate(names, 1):
            loader, _ = fields[f"model.images.image_{i}"]
            self.assertEqual(graph[loader]["inputs"]["image"], name)
        self.assertEqual(len(request([], "1:1")), 2)
        self.assertEqual(original[key]["inputs"]["prompt"], "")
        with self.assertRaises(compose.ComposeError):
            request(names + ["extra.png"])

    def test_unavailable_model_and_guidance(self):
        self.info[compose.SEEDANCE_REF]["input"]["required"]["model"][1]["options"][0]["key"] = "Seedance 2.5"
        with self.assertRaises(BlockedError):
            self.flow.require("video_seedance")
        pages = prompting.load_guidance(self.root, compose.SEEDANCE, {"LTX": []}, APP)
        self.assertTrue(any("@video1" in p["text"] for p in pages))
        self.assertTrue(any("weave" in p["text"] for p in prompting.load_image_guidance(
            self.root, shared_root=APP, engine="seedream")))

    def test_media_and_limits(self):
        data = self.flow.require("video_seedance")

        def build(**kwargs):
            return compose.compose(data["api"], data["generation"], **kwargs)[0]

        graph = build(prompt="Use @video1 for motion and @audio1 for voice.", pictures=[],
                      reference_video="turn.mp4", reference_voice="voice.wav", duration="4")
        classes = {n["class_type"]: n["inputs"] for n in graph.values()}
        self.assertNotIn("LoadImage", classes)
        self.assertEqual(classes["LoadVideo"]["file"], "turn.mp4")
        self.assertEqual(classes["LoadAudio"]["audio"], "voice.wav")
        self.assertEqual(classes["PrimitiveInt"]["value"], 4)
        self.assertIn("model.reference_videos.video_1", classes[compose.SEEDANCE_REF])
        self.assertIn("model.reference_audios.audio_1", classes[compose.SEEDANCE_REF])
        for bad in ({"duration": 3}, {"duration": 30.5}, {"duration": 4.1}, {"seed": 2**31},
                    {"prompt": "@image2"}, {"prompt": "@audio1"}, {"prompt": "@video1"}):
            with self.subTest(bad=bad), self.assertRaises(compose.ComposeError):
                build(pictures=["one.png"], **bad)

    async def test_confirmation_is_per_request_and_per_mode(self):
        director = Director.__new__(Director)
        director.bridge = SimpleNamespace(require=lambda: None, prepare=NativeBridge.prepare, selected="window")
        director.comfy = self.comfy
        director.stage_jobs = AsyncMock()
        director._shelf_input = AsyncMock(side_effect=lambda shelf, token: token)
        inbox = SimpleNamespace(workflow_source=None, prefix="test", cfg={})
        body = dict(base="wf:video_seedance", pictures=["coat.png", "wool.png"], prompt="Use @image2 for wool.",
                    duration=5, count=1, confirm_spend=True)

        async def submit(confirm=False, **changes):
            return await director.queue_takes(inbox, None, {**body, **changes}, self.flow, confirm_spend=confirm)

        for options in ({}, {"confirm": True, "count": 2}, {"confirm": True, "pictures": []}):
            with self.assertRaises(BlockedError):
                await submit(**options)
        director.stage_jobs.assert_not_awaited()
        job, = await submit(True)
        self.assertEqual(job["status"], "awaiting_client")
        graph = job["native"]["output"]
        fields = next(n["inputs"] for n in graph.values() if n["class_type"] == compose.SEEDANCE_REF)
        self.assertEqual(fields["model.prompt"], body["prompt"])
        self.assertEqual(graph[fields["model.reference_images.image_2"][0]]["inputs"]["image"], "wool.png")
        body = dict(base="wf:video_seedance_first_last", images={"first": "a.png", "last": "b.png"},
                    prompt="Slide the bolt.", duration=30)
        for changes in ({"images": {"first": "a.png"}}, {"reference_video": "video:x.mp4"}, {"prompt": "@image1"}):
            with self.assertRaises(BlockedError):
                await submit(True, **changes)
        job, = await submit(True)
        graph = job["native"]["output"]
        fields = next(n["inputs"] for n in graph.values() if n["class_type"] == compose.SEEDANCE_FRAMES)
        for slot, filename in body["images"].items():
            self.assertEqual(graph[fields[slot + "_frame"][0]]["inputs"]["image"], filename)

    def test_shot_local_media_and_saved_setup(self):
        import av
        cfg = {"project_id": "test", "comfy_input_subfolder": "Director", "comfy_input_dir": str(self.root)}
        path = self.root / soundtrack.video_folder(cfg, "shot")
        path.mkdir(parents=True)
        with av.open(str(path / "turn.mp4"), "w") as out:
            stream = out.add_stream("mpeg4", rate=4)
            stream.width = stream.height = 16
            for _ in range(8):
                out.mux(stream.encode(av.VideoFrame(16, 16, "yuv420p")))
            out.mux(stream.encode())
        with wave.open(str(path.parent / "voice.wav"), "wb") as out:
            out.setparams((1, 2, 8000, 0, "NONE", ""))
            out.writeframes(bytes(32000))
        setup = ShotSetups(SimpleNamespace(folder=lambda *a, **k: self.root))
        setup.save("shot", dict(reference_video="video:turn.mp4", reference_voice="soundtrack:voice.wav",
                                count=1, confirm_spend=True))
        saved = setup.load("shot")
        self.assertNotIn("confirm_spend", saved)
        for kind in ("video", "voice"):
            token = saved["reference_" + kind]
            self.assertIn("/shot/", soundtrack.reference_name(cfg, "shot", token, kind))
            with self.assertRaises(ValueError):
                soundtrack.reference_name(cfg, "other", token, kind)
        with self.assertRaises(ValueError):
            soundtrack.reference_name(cfg, "shot", "video:../turn.mp4", "video")


if __name__ == "__main__":
    unittest.main()
