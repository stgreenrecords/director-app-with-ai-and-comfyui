"""Integration regressions with temporary projects and stubbed ComfyUI and assistants."""
import asyncio
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import wave
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import httpx

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / "server"))

from director import Director
from pipeline import MUSIC_WORKFLOW, Pipeline


class StartupTests(unittest.TestCase):
    def test_occupied_port_exits_once_before_initializing_project_state(self):
        with tempfile.TemporaryDirectory() as folder, socket.create_server(("127.0.0.1", 0)) as busy:
            path = Path(folder)
            config = path / "config.json"
            config.write_text(json.dumps({"host": "127.0.0.1", "port": busy.getsockname()[1],
                                          "data_dir": str(path / "data"), "assets_dir": str(path / "assets")}),
                              encoding="utf-8")
            result = subprocess.run([sys.executable, str(APP / "server/main.py"), "--no-browser"],
                                    env={**os.environ, "DIRECTOR_CONFIG": str(config)},
                                    capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("Director could not start on", result.stderr)
            self.assertEqual(result.stderr.count("Director could not start on"), 1)
            self.assertFalse((path / "data").exists())
            self.assertFalse((path / "assets").exists())


class DirectorRegressions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        config = self.root / "director.json"
        keys = ("project_root", "data_dir", "assets_dir", "workflows_dir", "comfy_output_dir", "comfy_input_dir",
                "comfy_custom_nodes_dir")
        config.write_text(json.dumps({key: str(self.root / key) for key in keys}), encoding="utf-8")
        spec = importlib.util.spec_from_file_location("director_regression_app", APP / "server/main.py")
        self.main = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, {"DIRECTOR_CONFIG": str(config)}):
            spec.loader.exec_module(self.main)
        self.addAsyncCleanup(self.main.DIRECTOR.comfy.close)
        self.first = self.main.workspace()
        self.client = await self.connect()

    async def connect(self):
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.main.app), base_url="http://127.0.0.1:8777",
                                   headers={"X-Director-Request": "1"})
        self.addAsyncCleanup(client.aclose)
        self.assertEqual((await client.get("/")).status_code, 200)
        return client

    def add_project(self, name="Second"):
        project = self.main.PROJECTS.add(name, str(self.root / f"project_{len(self.main.PROJECTS.list())}"))
        return self.main.workspace(project["id"])

    def add_shot(self, name="Shot A"):
        return self.first.inbox.add_shot(name)["id"]

    async def test_project_request_is_pinned_before_prompt_translation(self):
        other = self.add_project()
        origin = self.first.project["id"]
        queued = AsyncMock(return_value={"queued": 1})
        wrong = AsyncMock()

        async def translate(text, *_):
            self.main.PROJECTS.switch(other.project["id"])
            return text

        with patch.object(self.first.studio, "generate_library", queued), patch.object(other.studio, "generate_library", wrong), \
                patch.object(self.main, "_english", translate):
            response = await self.client.post(f"/api/assets/library/generate?project={origin}", json={"prompt": "A test image"})
        self.assertEqual(response.status_code, 200, response.text)
        queued.assert_awaited_once()
        wrong.assert_not_awaited()

    async def test_two_tabs_review_stays_with_originating_project(self):
        origin = self.first.project["id"]
        shot = self.add_shot()
        other = self.add_project()
        second_tab = await self.connect()
        started, released = threading.Event(), threading.Event()

        def review(*_):
            started.set()
            if not released.wait(5):
                raise TimeoutError("review was not released")
            return {"provider": "codex", "data": {"findings": []}}

        with patch.object(self.main.ASSISTANT, "run", review):
            task = asyncio.create_task(self.client.post(f"/api/sequence/{shot}/plan/review?project={origin}",
                                                        json={"provider": "codex"}))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 5))
                info = await second_tab.get(f"/api/board?project={other.project['id']}")
                self.assertEqual(info.json()["shots"], [])
                self.main.PROJECTS.switch(other.project["id"])
            finally:
                released.set()
            response = await task
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.first.plans.load(shot)["status"], "reviewed")

    async def test_results_cannot_review_an_edited_story_or_plan(self):
        shot = self.add_shot()
        self.first.story.save({"idea": "Original idea", "mode": "own"})
        started, released = threading.Event(), threading.Event()

        def review(*_):
            started.set()
            if not released.wait(5):
                raise TimeoutError("review was not released")
            return {"provider": "codex", "data": {"findings": []}}

        for path, body, edit in (
            ("/api/story/challenge", {"stage": "idea"}, lambda: self.first.story.save({"idea": "New idea"})),
            (f"/api/sequence/{shot}/plan/review", {}, lambda: self.first.plans.save(
                shot, {"summary": {"text": "Replacement plan"}})),
        ):
            with self.subTest(path=path), patch.object(self.main.ASSISTANT, "run", review):
                started.clear()
                released.clear()
                task = asyncio.create_task(self.client.post(path, json={**body, "provider": "codex"}))
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 5))
                    edit()
                finally:
                    released.set()
                response = await task
                self.assertEqual(response.status_code, 409, response.text)
        self.assertFalse(self.first.story.load()["gate"]["idea"]["passed"])
        self.first.plans.add_findings(shot, {"main": []}, "codex")
        self.first.plans.save(shot, {"summary": {"text": "Edited after review"}})
        self.assertFalse((await self.client.get("/api/board")).json()["shots"][0]["plan"]["reviewed"])

    async def test_cancel_only_affects_current_project_and_reports_unconfirmed_jobs(self):
        other = self.add_project()
        mine = self.first.project["id"]
        director = self.main.DIRECTOR
        director.jobs.data.extend([
            {"id": "ours", "kind": "take", "status": "awaiting_client", "project": mine, "params": {"seed": 1}},
            {"id": "theirs", "kind": "asset", "status": "awaiting_client", "project": other.project["id"], "params": {"seed": 2}},
            {"id": "unknown", "kind": "take", "status": "submission_unknown", "project": mine, "params": {"seed": 3}},
        ])
        queue = await self.client.get(f"/api/takes/queue?project={mine}")
        self.assertEqual({job["id"] for job in queue.json()["jobs"]}, {"ours", "unknown"})
        response = await self.client.post(f"/api/takes/queue/cancel?project={mine}", json={})
        self.assertEqual(response.json()["cancelled"], 1)
        self.assertEqual(director.jobs.data[1]["status"], "awaiting_client")
        self.assertIn("error", response.json()["jobs"][1])

    async def test_native_claim_survives_reload_and_reconciles_using_comfy_history(self):
        original = self.main.DIRECTOR
        original.bridge.heartbeat("first-tab", False)
        job = {"id": "job1", "status": "awaiting_client", "kind": "take", "params": {"seed": 1}}
        original.bridge.prepare(job, {"20": {"class_type": "SaveVideo", "inputs": {}}}, {"extra": {"existing": True}})
        await original.stage_jobs([job])

        director = Director(self.main.CFG)
        self.addAsyncCleanup(director.comfy.close)
        director.bridge.heartbeat("replacement-tab", False)
        request = await director.claim_native_job("replacement-tab")
        self.assertEqual(request["workflow"]["extra"], {"existing": True, "director_job_id": "job1"})
        self.assertIsNone(await director.claim_native_job("replacement-tab"))

        restarted = Director(self.main.CFG)
        self.addAsyncCleanup(restarted.comfy.close)
        restored = restarted.jobs.data[0]
        self.assertEqual(restored["status"], "client_submitting")
        restored["claimed_at"] = 0
        with patch.object(restarted.comfy, "ping", AsyncMock(return_value=None)):
            await restarted.poll_once()
        self.assertEqual(restored["status"], "submission_unknown")
        self.assertIsNotNone(restored["native"]["claim"])
        prompt = [1, "comfy-1", request["output"], {"extra_pnginfo": {"workflow": request["workflow"]}}, ["20"]]
        with patch.object(restarted.comfy, "ping", AsyncMock(return_value={"queue_pending": [prompt]})), \
                patch.object(restarted.comfy, "recent_history", AsyncMock(return_value={})), \
                patch.object(restarted.comfy, "refresh_object_info", AsyncMock()):
            await restarted.poll_once()
        self.assertEqual((restored["status"], restored["prompt_id"]), ("queued", "comfy-1"))
        receipt = {"client_id": "replacement-tab", "claim": request["claim"], "result": {"prompt_id": "comfy-1"}}
        self.assertEqual((await restarted.native_receipt("job1", receipt))["prompt_id"], "comfy-1")

    async def test_finish_checks_terminal_and_media_and_reconciles_existing_take(self):
        shot = self.add_shot()
        output = self.first.inbox.output
        output.mkdir()
        (output / "movie.mp4").write_bytes(b"fixture for inbox discovery")
        os.utime(output / "movie.mp4", (time.time() - 10, time.time() - 10))
        self.assertEqual(self.first.inbox.scan(), 1)
        record = next(iter(self.first.inbox.db.data["takes"].values()))
        job = {"id": "render", "kind": "take", "shot_id": shot, "project": self.first.project["id"], "save_node": "20"}
        history = {"status": {"completed": True}, "outputs": {
            "19": {"images": [{"filename": "other.mp4", "type": "output"}]},
            "20": {"images": [{"filename": "preview.png", "type": "output"}]},
        }}
        await self.main.DIRECTOR._finish(job, history)
        self.assertEqual(job["status"], "error")
        history["outputs"]["20"]["videos"] = [{"filename": "movie.mp4", "type": "output"}]
        await self.main.DIRECTOR._finish(job, history)
        self.assertEqual((job["status"], job["outputs"], record["shot_id"]), ("done", ["movie.mp4"], shot))
        self.first.inbox.assign([record["sha256"]], None)
        self.first.inbox.expect("movie.mp4", shot)
        self.assertIsNone(record["shot_id"])
        second = self.add_shot("Shot A")
        self.assertEqual(self.first.inbox._place({}, f"shots/{second}--Shot_A/video")["shot_id"], second)
        self.assertIsNone(self.first.inbox._place({}, "shots/Shot_A/video")["shot_id"])

    async def test_failed_generation_does_not_replace_setup_and_retry_is_idempotent(self):
        shot = self.add_shot()
        self.first.setups.save(shot, {"base": "wf:working", "prompt": "Original"})
        request = {"shot_id": shot, "base": "wf:new", "prompt": "New", "count": 1, "operation_id": "request-123"}
        with patch.object(self.main.DIRECTOR, "queue_takes", AsyncMock(side_effect=self.main.ComfyError("offline"))):
            response = await self.client.post("/api/takes/generate", json=request)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.first.setups.load(shot)["base"], "wf:working")
        stub = AsyncMock(return_value=[{"shot": "Shot A"}])
        with patch.object(self.main.DIRECTOR, "queue_takes", stub):
            replies = await asyncio.gather(*(self.client.post("/api/takes/generate", json=request) for _ in range(2)))
        self.assertTrue(all(r.status_code == 200 for r in replies), [r.text for r in replies])
        stub.assert_awaited_once()
        self.assertEqual(self.first.setups.load(shot)["base"], "wf:new")

    async def test_batch_is_validated_before_queue_and_invalid_session_is_rejected(self):
        a, b = self.add_shot("A"), self.add_shot("B")
        self.first.setups.save(a, {"base": "wf:A", "prompt": "A"})
        self.first.setups.save(b, {"base": "wf:B", "prompt": "B"})
        body = {"operation_id": "batch-001", "shots": [{"id": a, "count": 1}, {"id": b, "count": "invalid"}]}
        stub = AsyncMock(return_value=[{"shot": "Shot"}])
        with patch.object(self.main.DIRECTOR, "queue_takes", stub):
            self.assertEqual((await self.client.post("/api/sequence/queue", json=body)).status_code, 422)
            stub.assert_not_awaited()
            body["shots"][1]["count"] = 1
            result = await self.client.post("/api/sequence/queue", json=body)
            repeat = await self.client.post("/api/sequence/queue", json=body)
        self.assertEqual((result.json(), stub.await_count), (repeat.json(), 2))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.main.app),
                                     base_url="http://127.0.0.1:8777") as anonymous:
            self.assertEqual((await anonymous.post("/api/sequence/queue", json=body)).status_code, 401)
        headers = {"origin": self.main._bridge_origins[0]}
        self.assertEqual((await self.client.post("/api/native-client/heartbeat", json={"client_id": "local"},
                                                 headers=headers)).status_code, 403)
        headers["X-Director-Bridge"] = self.main.ACCESS.bridge
        self.assertEqual((await self.client.post("/api/native-client/heartbeat", json={"client_id": "local"},
                                                 headers=headers)).status_code, 200)

    async def test_installed_workflows_define_order_duration_and_native_video_branch(self):
        director = self.main.DIRECTOR
        director.bridge.heartbeat("frontend", False)
        branch = SimpleNamespace(ports=[], duration=13, prompt="Installed prompt", save_id=20, generator_id=10)
        video = {"10": {"class_type": "VideoGen", "inputs": {"seed": 7}},
                 "20": {"class_type": "SaveVideo", "inputs": {"video": ["10", 0], "filename_prefix": "source"}}}
        shot = SimpleNamespace(number=4, file="SHOT 4.json", key="SHOT_04", description="", sha256="fixture-digest",
                               branches={"video": branch, "first": {}}, data={"nodes": [{"id": 10, "type": "LTX"}]})
        source = Mock()
        source.scan.return_value = [shot]
        source.get.return_value = shot
        source.build.return_value = {"api": video, "workflow": shot.data}
        self.first.inbox.workflow_source = source

        board = (await self.client.get("/api/board")).json()
        self.assertTrue(board["workflow_backed"])
        self.assertEqual([(row["number"], row["story"]["seconds"]) for row in board["shots"]], [(4, 13)])
        self.assertNotEqual((await self.client.post("/api/sequence", json={"name": "New shot"})).status_code, 200)
        setup = await self.client.get("/api/takes/installed:workflow-4/base")
        self.assertEqual((setup.json()["family"], setup.json()["duration_locked"]), ("LTX", True))
        request = {"base": "installed:workflow-4", "shot_id": "workflow-4", "count": 1, "prompt": "Director override"}
        with patch.object(director, "paid_nodes", return_value=[]):
            rejected = await self.client.post("/api/takes/generate", json={**request, "duration": 8})
            accepted = await self.client.post("/api/takes/generate", json=request)
        self.assertEqual((rejected.status_code, accepted.status_code), (409, 200), accepted.text)
        job = director.jobs.data[0]
        self.assertEqual((job["workflow_file"], job["save_node"], job["params"]["duration"]), ("SHOT 4.json", "20", 13))
        self.assertEqual(source.build.call_args.args[1], "video")
        self.assertNotIn("duration", source.build.call_args.args[2])
        claimed = await director.claim_native_job("frontend")
        self.assertEqual(claimed["job_id"], job["id"])
        self.assertEqual(set(claimed["output"]), {"10", "20"})

    async def test_music_video_uses_one_full_pre_cut_clip_per_shot(self):
        source = self.add_shot("Opening performance")
        neighbour = self.add_shot("Next angle")
        widgets = {
            "LoadImage": ("image", "STRING"),
            "LoadAudio": ("audio", "STRING"),
            "PrimitiveStringMultiline": ("value", "STRING"),
            "PrimitiveFloat": ("value", "FLOAT"),
            "PrimitiveBoolean": ("value", "BOOLEAN"),
            "RandomNoise": ("noise_seed", "INT"),
            "SaveVideo": ("filename_prefix", "STRING"),
            "UNETLoader": ("unet_name", "STRING"),
            "ComfyMathExpression": ("expression", "STRING"),
        }
        definitions = {kind: {"input": {"required": {name: [widget, {}]}}}
                       for kind, (name, widget) in widgets.items()}
        pipeline = Pipeline(self.first.cfg, SimpleNamespace(object_info=lambda: definitions))
        self.assertEqual(pipeline.chosen("video_ltx_audio"), MUSIC_WORKFLOW)
        loaded = pipeline.load(MUSIC_WORKFLOW)
        self.assertEqual(loaded["describe"]["kind"], "first_audio")
        self.assertTrue(loaded["describe"]["soundtrack"])
        self.assertFalse(any("API" in node["class_type"] for node in loaded["api"].values()))
        request = {"base": "wf:video_ltx_audio", "shot_id": source, "count": 1,
                   "prompt": "The camera tracks the performer sideways."}
        first_frame = Path(self.first.cfg["comfy_input_dir"]) / "opening.png"
        first_frame.parent.mkdir(parents=True)
        first_frame.write_bytes(b"fixture path for first-frame binding")
        self.main.DIRECTOR.bridge.heartbeat("frontend", False)
        def wav_samples(frames):
            with io.BytesIO() as raw:
                with wave.open(raw, "wb") as file:
                    file.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
                    file.writeframes(bytes(frames * 2))
                return raw.getvalue()

        samples = wav_samples(98880)

        async def store(path, name, subfolder):
            relative = f"{subfolder}/{name}"
            destination = first_frame.parent / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(path.read_bytes())
            return relative

        upload = AsyncMock(side_effect=store)
        with patch.object(self.main.DIRECTOR.comfy, "upload_audio", upload), \
                patch.object(self.first.pipeline, "require", return_value=loaded), \
                patch.object(self.main.DIRECTOR, "paid_nodes", return_value=[]):
            missing = await self.client.post("/api/takes/generate", json=request)
            self.assertEqual(missing.status_code, 409)
            self.assertIn("pre-cut soundtrack", missing.text)
            long_clip = await self.client.post(f"/api/audio/upload?shot_id={source}&filename=whole-track.wav",
                                               content=wav_samples(31 * 24000))
            self.assertEqual(long_clip.status_code, 422)
            self.assertIn("pre-cut soundtrack", long_clip.text)
            result = await self.client.post(f"/api/audio/upload?shot_id={source}&filename=opening.wav", content=samples)
            self.assertEqual(result.status_code, 200, result.text)
            clip = result.json()
            self.assertAlmostEqual(clip["duration"], 4.12)
            preview = await self.client.get("/api/audio/file", params={"shot_id": source, "token": clip["token"]})
            self.assertEqual(preview.content, samples)
            foreign = await self.client.get("/api/audio/file", params={"shot_id": neighbour, "token": clip["token"]})
            self.assertEqual(foreign.status_code, 404)
            missing_frame = await self.client.post("/api/takes/generate", json={**request, "audio": clip["token"]})
            self.assertEqual(missing_frame.status_code, 409)
            complete = {**request, "audio": clip["token"], "images": {"first": "input:opening.png"}}
            wrong_duration = await self.client.post("/api/takes/generate", json={**complete, "duration": 3})
            self.assertEqual(wrong_duration.status_code, 409)
            response = await self.client.post("/api/takes/generate", json=complete)
        upload.assert_awaited_once()
        self.assertEqual(response.status_code, 200, response.text)
        saved = self.first.setups.load(source)
        self.assertEqual(saved["audio"], clip["token"])
        self.assertAlmostEqual(saved["duration"], clip["duration"])
        claimed = await self.main.DIRECTOR.claim_native_job("frontend")
        graph = claimed["output"]
        nodes = {node["class_type"]: (node_id, node["inputs"]) for node_id, node in graph.items()}
        first = nodes["LoadImage"][1]
        self.assertEqual(first["image"], "opening.png")
        trim_id, trim = nodes["TrimAudioDuration"]
        start = graph[trim["start_index"][0]]["inputs"]["value"]
        length = graph[trim["duration"][0]]["inputs"]["value"]
        self.assertEqual(start, 0)
        self.assertAlmostEqual(length, 4.12)
        self.assertEqual(nodes["LTXVAudioVAEEncode"][1]["audio"], [trim_id, 0])
        self.assertEqual(nodes["CreateVideo"][1]["audio"], [trim_id, 0])
        self.assertEqual(nodes["ComfyMathExpression"][1]["expression"], "1 + ceil((a*b-1)/8)*8")


if __name__ == "__main__":
    unittest.main()
