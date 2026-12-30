"""Integration regressions with temporary projects and stubbed ComfyUI and assistants."""
import asyncio
import hashlib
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
import zipfile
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

    async def test_fact_proposals_have_exact_plan_sources_and_never_change_the_take(self):
        sid = self.add_shot()
        board = self.first.story
        rows = board.load()["shots"]
        rows[0]["action"] = "The key turns."
        board.save({"shots": rows})
        setup = self.first.setups.save(sid, dict(base="wf:video_ltx", prompt="A key.", images={"first": "private.png"}))
        def fake(provider, request, images, schema):
            self.assertIn("The key turns.", request)
            self.assertNotIn("private.png", request)
            self.assertEqual(images, [])
            item = dict(fact="Key turns", kind="explicit", source="action", quote="key turns",
                        coverage="supported", prompt_quote="invented")
            return dict(data=dict(items=[item, dict(item, quote="not there")]))
        with patch.object(self.main.ASSISTANT, "run", fake):
            result = await self.client.post(f"/api/sequence/{sid}/requirements", json={"provider": "codex"})
        self.assertEqual(result.status_code, 200, result.text)
        item, = result.json()["items"]
        self.assertEqual(item["coverage"], "unverified")
        self.assertEqual(self.first.setups.load(sid), setup)
        self.assertIsNone(self.first.loops.load(sid))

    async def test_usage_is_project_bound(self):
        u = self.main.usage_log
        with u.scope(self.first.project["id"], "editor"):
            with u.attempt(self.main.CFG["data_dir"], "codex", "demo", "high", False):
                u.capture("codex", '{"type":"turn.completed","usage":{"input_tokens":19}}')
        report = await self.client.get("/api/assistant/usage")
        self.assertEqual(report.json()["total"][0]["input"], 19)
        other = self.add_project()
        report = await self.client.get("/api/assistant/usage", params={"project": other.project["id"]})
        self.assertEqual(report.json()["total"], [])

    async def test_inspection_is_read_only_and_resolves_shelf_tokens(self):
        from PIL import Image
        folder = self.first.shelf.roots["input"][1]
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "first.png"
        Image.new("RGB", (192, 128), (30, 30, 30)).save(path)
        original = path.read_bytes()
        req = dict(tokens=["input:first.png"], rect=[.2, .2, .8, .8])
        report = await self.client.post("/api/images/inspect", json=req)
        self.assertEqual(report.status_code, 200, report.text[:100])
        self.assertEqual(report.json()["images"][0]["size"], [192, 128])
        self.assertEqual(path.read_bytes(), original)
        for tokens, status in [([], 422), (["input:../first.png"], 404), (["input:first.png"]*3, 422)]:
            response = await self.client.post("/api/images/inspect", json=dict(req, tokens=tokens))
            self.assertEqual(response.status_code, status)

    async def test_wardrobe_references_reach_the_image_writer_in_picker_order(self):
        from PIL import Image
        folder = self.first.shelf.roots["input"][1]
        folder.mkdir(parents=True, exist_ok=True)
        for name, colour in (("rider", "grey"), ("weave", "green")):
            Image.new("RGB", (36, 36), colour).save(folder / f"{name}.png")
        refs = ["input:rider.png", "input:weave.png"]
        common = {"provider": "codex", "refs": refs,
                  "reference_roles": {refs[0]: "identity", refs[1]: "fabric"}}
        shot = self.add_shot("Crossing")
        self.first.plans.save(shot, {"characters": {"choice": ["Rider"]},
                                     "wardrobe": {"text": "Plaid only on the cuffs."}}, "LTX")
        needs = self.first.studio.needs(shot)["needs"]
        targets = [{"kind": "character", "asset": "Rider", "variant": "coat", "description": "Plaid cuffs."},
                   {"kind": "prop", "asset": "Clasp", "variant": "detail"}]
        targets.extend({"shot_id": shot, "need": n["id"]} for n in needs if n["kind"] == "frame")
        self.assertEqual(len(targets), 4)
        url = "/api/assets/write?project=" + self.first.project["id"]
        writer = Mock(return_value={"provider": "codex", "data": {"prompt": "The rider waits."}})
        with patch.object(self.main.ASSISTANT, "run", writer):
            for engine, page in (("nano_banana", "nano-banana.md"), ("seedream", "seedream.md"), ("ideogram", "ideogram.md")):
                for target in targets:
                    response = await self.client.post(url, json={**common, **target, "engine": engine})
                    self.assertEqual(response.status_code, 200, response.text)
                    guidance = response.json()["guidance"]
                    self.assertIn("costume-design/references/decisions.md", guidance)
                    self.assertTrue(any(g.endswith("/" + page) for g in guidance))
                    provider, prompt, files, _ = writer.call_args.args
                    self.assertEqual(provider, "codex")
                    self.assertEqual(files, [self.first.shelf.thumb(t, 1024) for t in refs])
                    self.assertIn("image 1: rider.png | Explicit reference role.", prompt)
                    self.assertIn("image 2: weave.png | Explicit reference role.", prompt)
                    self.assertIn("**WD16 ", prompt)
                    self.assertNotIn("Images 1 and 2 supply the identity only", prompt)
                    if "shot_id" in target:
                        self.assertIn("Plaid only on the cuffs.", prompt)
            wrong = {**common, **targets[0], "reference_roles": {"input:removed.png": "fabric"}}
            self.assertEqual((await self.client.post(url, json=wrong)).status_code, 409)
            self.assertEqual(writer.call_count, 12)

    async def download_export(self, other=None):
        project = "?project=" + self.first.project["id"]
        response = await self.client.post("/api/export" + project, json={})
        self.assertEqual(response.status_code, 200, response.text)
        info = response.json()
        url = info["download"]
        if other:
            self.assertEqual((await self.client.get(url + "?project=" + other.project["id"])).status_code, 404)
        result = await self.client.get(url + project)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers["content-type"], "application/zip")
        self.assertEqual(len(result.content), info["bytes"])
        self.assertEqual((await self.client.get(url + project)).status_code, 404)
        archive = zipfile.ZipFile(io.BytesIO(result.content))
        self.addCleanup(archive.close)
        self.assertIsNone(archive.testzip())
        self.assertEqual(len(archive.namelist()), len(set(archive.namelist())))
        return archive, info

    async def test_export_story_history_pending_rows_and_project_isolation(self):
        ws = self.first
        ws.story.save({"idea": "Первая идея", "shots": [{"title": "Свет", "action": "Восход"}]})
        ws.drafts.import_script(ws.story, {"script": "Версия 1", "provider": "codex", "instruction": "Без слов"})
        reply = {"questions": ["Когда?", "Кто?"], "findings": [{"issue": "Хронология"}]}
        ws.story.add_round("idea", reply, "Codex")
        ws.story.set_finding("C1", "accepted", "Сначала утро")
        ws.story.save({"script": "Сценарий", "idea": "Новая <script>", "answers": [{"q": "Когда?", "a": "Утром"}]})
        ws.drafts.remember_story_request("logline", "a brief", {"provider": "claude", "data": {"lines": ["A"]}})
        for field in ("plan", "settings"):
            ws.drafts.edit({"name": json.dumps([field, "field"]), "value": field, "stamp": 1})
        before = ws.story.file.read_bytes()
        other = self.add_project()
        other.story.save({"idea": "Private idea"})
        archive, info = await self.download_export(other)
        self.assertEqual((info["shots"], info["versions"], info["questions"], info["findings"]), (1, 1, 2, 1))
        self.assertEqual(archive.read("story/initial-idea.md").decode(), "Первая идея")
        self.assertEqual(archive.read("story/script.md").decode(), "Сценарий")
        self.assertEqual(archive.read("story/versions/v001/script.md").decode(), "Версия 1")
        self.assertIn("Без слов", archive.read("story/versions/v001/brief.md").decode())
        self.assertEqual(json.loads(archive.read("story/requests/001.json"))["answer"]["lines"], ["A"])
        self.assertEqual([x["value"] for x in json.loads(archive.read("story/form-drafts.json"))], ["plan"])
        self.assertIn("Восход", archive.read("storyboard/planned-001/shot.md").decode())
        page = archive.read("index.html").decode()
        for term in ("Утром", "Кто?", "Сначала утро", "accepted", "Новая &lt;script&gt;"):
            self.assertIn(term, page)
        self.assertNotIn("Private idea", page)
        self.assertEqual(before, ws.story.file.read_bytes())

    async def test_export_preserves_installed_workflow_order_and_inputs_without_generation(self):
        from workflows import Branch, Port
        ws = self.first
        path = Path(ws.cfg["workflows_dir"]) / "SHOT 4.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"nodes":[],"api_key_comfy_org":"omit"}', encoding="utf-8")
        image = Path(ws.cfg["comfy_input_dir"]) / "first.png"
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(b"first")
        port = Port(1, "image", "First", True, source_file=image.name)
        branch = Branch("video", "video", 20, 10, [port], "Installed prompt", 42, 640, 480, duration=13)
        shot = SimpleNamespace(number=4, file=path.name, description="Shot", sha256="test",
                               branches={"video": branch})
        ws.inbox.workflow_source = SimpleNamespace(scan=lambda: [shot], errors=[])
        archive, info = await self.download_export()
        self.assertEqual((info["shots"], info["warnings"]), (1, 0))
        folder = "storyboard/shot-004/"
        self.assertEqual(json.loads(archive.read(folder + "workflow.json")), {"nodes": []})
        self.assertEqual(json.loads(archive.read(folder + "branches.json"))["video"]["duration"], 13)
        self.assertEqual(archive.read(folder + "inputs/001.png"), b"first")
        self.assertFalse(ws.story.file.exists())
        self.assertEqual(self.main.DIRECTOR.jobs.data, [])

    async def test_export_rejects_foreign_origin_and_releases_lock_after_error(self):
        url = "/api/export"
        denied = await self.client.post(url, headers={"Origin": "https://example.org"})
        self.assertEqual(denied.status_code, 403)
        async with self.first.export_lock:
            self.assertEqual((await self.client.post(url)).status_code, 409)
        with patch.object(self.main, "build_export", side_effect=OSError("Disk full")):
            self.assertEqual((await self.client.post(url)).status_code, 409)
        self.assertFalse(self.first.downloads)
        self.assertFalse(self.first.export_lock.locked())

    async def test_export_before_review_reads_video_metadata_and_approved_backup(self):
        import av
        ws = self.first
        sid = self.add_shot()
        ws.inbox.approved_dir.mkdir(parents=True, exist_ok=True)
        path = ws.inbox.approved_dir / "approved.mp4"
        graph = {"1": {"class_type": "LoadImage", "inputs": {"image": "frame.png"}},
                 "2": {"class_type": "VideoGen", "inputs": {"seed": 77, "prompt": "The door opens."}}}
        with av.open(str(path), "w", options={"movflags": "use_metadata_tags"}) as container:
            container.metadata["prompt"] = json.dumps(graph)
            container.metadata["workflow"] = '{"nodes":[]}'
            stream = container.add_stream("mpeg4", rate=24)
            stream.width = stream.height = 32
            stream.pix_fmt = "yuv420p"
            frame = av.VideoFrame(32, 32, "yuv420p")
            for plane in frame.planes:
                plane.update(bytes(plane.buffer_size))
            for packet in stream.encode(frame) + stream.encode():
                container.mux(packet)
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        side = {"approved_by": "user", "sha256": sha}
        path.with_name(path.name + ".director.json").write_text(json.dumps(side), encoding="utf-8")
        image = Path(ws.cfg["comfy_input_dir"]) / "frame.png"
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(b"input")
        ws.inbox.db.data["takes"][sha] = {"name": "gone.mp4", "rel": "gone.mp4", "sha256": sha,
            "decision": "approved", "shot_id": sid, "approved_path": str(path), "missing": True}
        archive, info = await self.download_export()
        root = "storyboard/shot-001/takes/take-001/"
        self.assertEqual(info["warnings"], 0)
        self.assertEqual(archive.read(root + "video.mp4"), path.read_bytes())
        self.assertEqual(json.loads(archive.read(root + "approval.json")), side)
        self.assertEqual(json.loads(archive.read(root + "prompt.json")), graph)
        self.assertEqual(archive.read(root + "prompt.txt"), b"The door opens.")
        self.assertEqual(archive.read(root + "inputs/001.png"), b"input")
        take = json.loads(archive.read(root + "take.json"))
        self.assertEqual((take["seed"], take["video_info"]["width"]), (77, 32))

    async def test_export_per_take_materials_and_missing_video(self):
        ws = self.first
        sid = self.add_shot()
        inputs = Path(ws.cfg["comfy_input_dir"])
        audio = inputs / self.main.soundtrack.folder(ws.cfg, sid) / "clip.wav"
        audio.parent.mkdir(parents=True)
        audio.write_bytes(b"clip")
        (inputs / "frame.png").write_bytes(b"frame")
        (inputs.parent / "outside.png").write_bytes(b"private")
        ws.plans.save(sid, {"summary": {"text": "Opening"}})
        ws.setups.save(sid, {"prompt": "new shot", "images": {"first": "input:frame.png"},
                             "pictures": ["input:../outside.png"], "audio": "soundtrack:clip.wav"})
        ws.inbox.output.mkdir(parents=True, exist_ok=True)
        for i, decision in enumerate(("approved", "rejected", "pending")):
            path = ws.inbox.output / f"clip{i}.mp4"
            data = f"test video {i}".encode()
            sha = hashlib.sha256(data).hexdigest()
            record = {"name": path.name, "path": str(path), "rel": path.name, "sha256": sha,
                      "decision": decision, "shot_id": sid if i < 2 else None, "hidden": i == 1, "note": "note"}
            ws.inbox.db.data["takes"][sha] = record
            if i == 2:
                continue
            path.write_bytes(data)
            (inputs / f"{i}.jpg").write_bytes(bytes([i]))
            review = ws.inbox.review_dir(record)
            (review / "frames").mkdir(parents=True)
            (review / "frames/first.jpg").write_bytes(b"first")
            report = {"take": record, "generation": {"found": True, "seeds": [i], "inputs": [{"file": f"{i}.jpg"}],
                      "prompts": [{"role": "positive", "text": f"prompt{i}"}]}, "api_key": "private"}
            (review / "review.json").write_text(json.dumps(report), encoding="utf-8")
        archive, info = await self.download_export()
        self.assertEqual((info["shots"], info["takes"], info["warnings"]), (1, 3, 2))
        root = "storyboard/shot-001/"
        self.assertIn("Opening", archive.read(root + "plan.json").decode())
        self.assertEqual(archive.read(root + "inputs/001.png"), b"frame")
        self.assertEqual(archive.read(root + "inputs/003.wav"), b"clip")
        self.assertNotIn(b"private", b"".join(archive.read(name) for name in archive.namelist()))
        for i in range(2):
            folder = root + f"takes/take-{i + 1:03d}/"
            take = json.loads(archive.read(folder + "take.json"))
            self.assertEqual((take["seed"], take["hidden"]), (i, bool(i)))
            self.assertEqual(archive.read(folder + "video.mp4"), f"test video {i}".encode())
            self.assertEqual(archive.read(folder + "review/frames/first.jpg"), b"first")
            self.assertEqual(archive.read(folder + "inputs/001.jpg"), bytes([i]))
            self.assertEqual(archive.read(folder + "prompt.txt"), f"prompt{i}".encode())
        self.assertIsNone(json.loads(archive.read("storyboard/unsorted/takes/take-001/take.json"))["video"])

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

    async def test_independent_review_freezes_prefixes_before_showing_intent(self):
        board = self.first.story
        board.save(dict(format="Teaser", mode="own", idea="HIDDEN_WORLD", script="HIDDEN_SCRIPT",
                        trailer_outline="B1 HIDDEN_GOAL",
                        shots=[dict(title="HIDDEN_NAME", purpose="HIDDEN_INTENT", join="HIDDEN_CUT",
                                    action="A bell rings.", framing="Wide"),
                               dict(title="Door", action="HIDDEN_ROLE", framing="HIDDEN_LENS",
                                    viewer_text="Someone opens the door."),
                               dict(title="Last", action="LATER_EVENT")]))
        for stage in ("idea", "split"):
            board.add_round(stage, {"findings": []}, "Codex")
        calls = []
        def fake(provider, prompt, images, schema, timeout, profile):
            self.assertEqual(images, [])
            if "observed" in schema["required"]:
                self.assertNotIn("HIDDEN_", prompt)
                self.assertNotIn("LATER_EVENT", prompt)
                prefix = json.loads(prompt.splitlines()[-1])
                stop = len(prefix)
                calls.append(stop)
                self.assertEqual(stop == 2, "opens the door" in prompt)
                data = dict(observed="sound", inference=f"READ_{stop}", expects="someone", unresolved="who",
                            contamination="", evidence=[dict(shot=1, quote="bell rings")])
            else:
                self.assertEqual(sorted(calls), [1, 2])
                for marker in ["READ_1", "READ_2", "HIDDEN_WORLD", "HIDDEN_SCRIPT", "HIDDEN_INTENT", "LATER_EVENT"]:
                    self.assertIn(marker, prompt)
                data = dict(findings=[], curve=[], comparisons=[
                    dict(stop=i, shot=i, status="ambiguous", intended="visitor", difference="still unknown",
                         suggestion="") for i in [1, 2]])
            return dict(provider=provider, data=data)
        with patch.object(self.main.ASSISTANT, "run", fake):
            result = await self.client.post("/api/story/challenge", json=dict(stage="review", provider="codex", stops=[2, 1]))
        self.assertEqual(result.status_code, 200, result.text)
        checks = result.json()["gate"]["review"]["readings"]
        self.assertEqual([x["inference"] for x in checks], ["READ_1", "READ_2"])
        self.assertIn("READ_2", board.file.with_suffix(".md").read_text("utf8"))
        self.assertEqual([r["kind"] for r in self.first.drafts.export_snapshot()[2]], ["first_read", "first_read", "review"])
        rows = board.load()["shots"]
        rows[1]["viewer_text"] = ""
        changed = board.save({"shots": rows})
        self.assertTrue(changed["gate"]["review"]["changed"])
        self.assertNotIn("readings", changed["gate"]["review"])
        self.assertNotIn("viewer_text", changed["shots"][1])
        self.assertEqual(changed["rounds"][-1]["readings"], checks)
        calls.clear()
        with patch.object(self.main.ASSISTANT, "run", fake):
            board.save({"shots": [rows[0], dict(rows[1], viewer_text="Someone else opens the door."), rows[2]]})
            saved = await self.client.post("/api/story/challenge", json=dict(stage="readings", provider="codex", repeat=True))
        self.assertEqual(saved.status_code, 200, saved.text)
        review = saved.json()["gate"]["review"]
        self.assertTrue(review["changed"])
        self.assertFalse(review["independent"]["changed"])
        self.assertEqual([x["screen_changed"] for x in review["independent"]["checks"]], [False, True])
        self.assertEqual(review["rounds"], 1)

    async def test_deep_check_resumes_only_saved_arm_and_closes_on_success(self):
        board = self.first.story
        board.save(dict(idea="A locked room", script="Bell", shots=[dict(title="Bell", action="Bell rings")]))
        calls = []
        job = self.first.reading_job
        async def submit(**extra):
            return await self.client.post("/api/story/challenge", json=dict(stage="deep", provider="codex", **extra))

        def fake(provider, prompt, images, schema, timeout, profile):
            step = schema["required"][0]
            calls.append(step)
            if step == "last_action":
                data = dict(last_action=1, title=0, required=[])
            elif step == "notes":
                data = dict(notes=[])
            elif step == "observed":
                self.assertNotIn("PRIVATE", prompt)
                data = dict(observed="bell", inference="visitor", expects="door", unresolved="who",
                            contamination="", evidence=[dict(shot=1, quote="Bell")])
                if calls.count("observed") == 1:
                    busy = job.status()
                    self.assertEqual(busy["active"], {"viewer_1": 1})
                    job.control("pause", busy["id"])
                    with self.assertRaisesRegex(ValueError, "already running"):
                        job.execute(board, "project", None, "codex", {})
            else:
                self.assertIn("PRIVATE", prompt)
                data = dict(comparisons=[dict(stop=1, shot=1, intended="visitor", difference="unknown",
                                              suggestion="", status="ambiguous")])
            return dict(provider=provider, data=data)

        with patch.object(self.main.ASSISTANT, "run", fake):
            paused = await submit(stops=[1], questions={"1": "PRIVATE"})
            self.assertEqual(paused.status_code, 409, paused.text)
            saved = (await self.client.get("/api/story/deep")).json()
            self.assertFalse(saved["running"])
            self.assertEqual(saved["saved"], {"boundaries": 1, "viewer_1": 1, "screen_audit": 1})
            self.assertEqual((await submit()).status_code, 409)
            self.assertEqual((await submit(resume="wrong")).status_code, 409)
            self.first.reading_job = type(job)(self.first.drafts)
            result = await submit(resume=saved["id"])
            self.assertEqual(result.status_code, 200, result.text)
            self.assertIsNone((await self.client.get("/api/story/deep")).json())
            self.assertEqual(calls, ["last_action", "notes", "observed", "observed", "comparisons", "comparisons"])
            self.assertEqual(len(self.first.drafts.export_snapshot()[2]), 6)
            again = await submit(repeat=True)
            self.assertEqual(again.status_code, 200, again.text)
            self.assertEqual(calls.count("observed"), 4)
            self.assertEqual(calls.count("comparisons"), 4)

    async def test_trailer_script_outline_version_review_and_export(self):
        board, assistant = self.first.story, self.main.ASSISTANT
        board.save({"format": "Teaser", "idea": "A silent clock.", "mode": "together"})
        calls = []

        def respond(provider, request, files, schema, timeout, profile):
            calls.append((request, schema))
            data = {"script": "The bell rings.", "notes": [], "questions": []}
            if len(calls) > 1:
                data["trailer_outline"] = "B1 Sound <first>"
            return {"provider": provider, "data": data, "model": "mock", "effort": "high"}

        api = "/api/story/scripts"
        with patch.object(assistant, "run", respond):
            body = {"provider": "codex", "kind": "script"}
            self.assertEqual((await self.client.post("/api/story/propose", json=body)).status_code, 409)
            self.assertEqual(self.first.drafts.view()["versions"], [])
            result = await self.client.post("/api/story/propose", json=body)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertIn("trailer_outline", calls[-1][1]["required"])
            self.assertEqual(board.load()["script"], "")
            use = {"version": 1, "expected": ""}
            board.save({"trailer_outline": "Existing"})
            self.assertEqual((await self.client.post(api + "/use", json=use)).status_code, 409)
            use["expected_outline"] = "Existing"
            self.assertEqual((await self.client.post(api + "/use", json=use)).status_code, 200)
            self.assertIn("B1 Sound <first>", board.proposal_request("split", ""))
            board.save({"trailer_outline": "B1 Edited"})
            review = {"version": 1, "main": True, "script": "The bell rings."}
            self.assertEqual((await self.client.post(api + "/review", json=review)).status_code, 409)
            review["trailer_outline"] = "B1 Edited"
            result = await self.client.post(api + "/review", json=review)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertIn("B1 Edited", calls[-1][0])
            self.assertEqual(calls[-1][1], calls[0][1])
        archive, _ = await self.download_export(self.add_project())
        self.assertEqual(archive.read("story/trailer-outline.md").decode(), "B1 Edited")
        self.assertEqual(archive.read("story/versions/v001/trailer-outline.md").decode(), "B1 Sound <first>")
        self.assertIn("B1 Sound &lt;first&gt;", archive.read("index.html").decode())
        self.assertIn("B1 Edited", archive.read("story/versions/v002/reconstructed-review-request.md").decode())

    async def test_script_roundtrip_freezes_skills_and_switches_reviewers_without_changing_defaults(self):
        board, assistant = self.first.story, self.main.ASSISTANT
        board.save({"mode": "together", "idea": "Original idea", "script": "Director text",
                    "answers": [{"q": "Where?", "a": "Station"}]})
        skill = Path(board.cfg["project_root"]) / ".agents/skills/planning-script/SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("Special project rule.", encoding="utf-8")
        assistant.cfg.update(assistant_models={"codex": "my-writer", "claude": "sonnet"},
                             codex_reasoning_effort="high", claude_reasoning_effort="medium")
        assistant._paths = {"codex": "mock", "claude": "mock"}
        calls = []

        def respond(path, job, prompt, names, schema, model, timeout, effort):
            calls.append((model, effort, prompt))
            return {"script": f"Draft {len(calls)}", "notes": [f"Fix {len(calls)}"], "questions": ["Where next?"]}

        api = "/api/story/scripts"
        with patch.object(assistant, "_codex", respond), patch.object(assistant, "_claude", respond):
            first = await self.client.post("/api/story/propose", json={"kind": "script", "provider": "codex",
                                                                      "instruction": "Keep the ending."})
            self.assertEqual(first.status_code, 200, first.text)
            original = calls[0][2]
            for part in ("Keep the ending.", "Station", "Special project rule.", "Original idea"):
                self.assertIn(part, original)
            skill.write_text("Later rule", encoding="utf-8")
            board.save({"idea": "Later idea"})
            for version in (1, 2):
                response = await self.client.post(api + "/review", json={"version": version, "provider": "claude"})
                self.assertEqual(response.status_code, 200, response.text)
                prompt = calls[version][2]
                for part in (original, f"Draft {version}", f"Fix {version}", "Where next?", "COMPLETE revised script"):
                    self.assertIn(part, prompt)
                self.assertNotIn("Later rule", prompt)
                self.assertNotIn("Later idea", prompt)
            self.assertEqual([x[:2] for x in calls], [("my-writer", "high"), ("claude-fable-5-2", "xhigh"),
                                                      ("gpt-6.3-astra", "ultra")])
            self.assertEqual(assistant.settings("claude")["model"], "sonnet")
            self.assertEqual(assistant.settings("codex")["reasoning_effort"], "high")
            self.assertEqual(board.load()["script"], "Director text")
            reopened = self.main.Drafts(self.first.drafts.path).view()
            self.assertIn(reopened["reviewers"]["codex"]["model"], reopened["codex_models"])
            self.assertNotIn("gpt-5.3-astra", reopened["codex_models"])
            self.assertEqual(reopened["proposal"]["script"], "Draft 3")
            self.assertEqual([v["parent"] for v in reopened["versions"]], [2, 1, None])
            self.assertNotIn("Special project rule", json.dumps(reopened))
            await self.client.post(api + "/select", json={"version": 2})
            unsupported = await self.client.post(api + "/review", json={"version": 2, "codex_model": "gpt-5.3-astra"})
            self.assertEqual(unsupported.status_code, 409)
            self.assertIn("Reload Director", unsupported.json()["detail"])
            self.assertEqual(len(calls), 3)
            self.assertEqual(self.first.drafts.view()["proposal"]["id"], 2)
            stale = await self.client.post(api + "/use", json={"version": 2, "expected": "stale"})
            self.assertEqual(stale.status_code, 409)
            used = await self.client.post(api + "/use", json={"version": 2, "expected": "Director text"})
            self.assertIsNone(used.json()["proposal"])
            self.assertEqual(board.load()["script"], "Draft 2")
            board.save({"script": "User edit"})
            result = await self.client.post(api + "/review", json={"version": 2, "main": True, "script": "User edit",
                                                                   "codex_model": "gpt-6.2-astra"})
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(calls[-1][:2], ("gpt-6.2-astra", "ultra"))
            self.assertIn("User edit", calls[-1][2])
            self.assertEqual(board.load()["script"], "User edit")
            self.assertEqual(self.first.drafts.version(4)["parent"], 2)
            self.assertEqual(self.first.drafts.version(2)["answer"]["script"], "Draft 2")

    async def test_script_review_busy_and_invalid_reply_preserve_previous_draft(self):
        api = "/api/story/scripts"
        self.first.story.save({"idea": "Idea"})
        old = await self.client.post(api + "/import", json={"script": "Old draft", "provider": "claude"})
        self.assertEqual(old.status_code, 200, old.text)
        started, released = threading.Event(), threading.Event()

        def respond(*args, **kwargs):
            started.set()
            released.wait(5)
            return {"data": {"script": " ", "notes": [], "questions": []}}

        with patch.object(self.main.ASSISTANT, "run", respond):
            task = asyncio.create_task(self.client.post(api + "/review", json={"version": 1}))
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 5))
                self.assertEqual((await self.client.get(api)).json()["busy"]["provider"], "codex")
                for action in ("/review", "/select"):
                    busy = await self.client.post(api + action, json={"version": 1})
                    self.assertEqual(busy.status_code, 409)
            finally:
                released.set()
            self.assertEqual((await task).status_code, 409)
        self.assertEqual((await self.client.get(api)).json(), old.json())
        self.assertEqual((await self.client.post(api + "/review", json={"version": 42})).status_code, 409)
        self.assertEqual(self.add_project().drafts.view()["versions"], [])

    async def test_field_drafts_survive_restart_and_ignore_late_requests(self):
        path = "/api/drafts?project=" + self.first.project["id"]
        other = self.add_project()
        for stamp, value in ((2, "Сцена\n" * 15000), (1, "late")):
            response = await self.client.post(path, json={"name": "dialog/shot", "value": value, "stamp": stamp})
            self.assertEqual(response.status_code, 200, response.text)
        disk = self.main.Drafts(self.first.drafts.path)
        self.assertEqual(disk.fields(), {"dialog/shot": "Сцена\n" * 15000})
        self.assertEqual((await self.client.get("/api/drafts?project=" + other.project["id"])).json(), {})
        for stamp, value in ((4, None), (3, "too late")):
            await self.client.post(path, json={"name": "dialog/shot", "value": value, "stamp": stamp})
        self.assertEqual((await self.client.get(path)).json(), {})
        self.assertEqual((await self.client.post(path, json={"stamp": 6})).status_code, 400)
        self.assertEqual((await self.client.post(path, json={}, headers={"X-Director-Request": ""})).status_code, 403)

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

    async def test_render_batch_waits_for_previous_window_without_blocking_other_jobs(self):
        director = self.main.DIRECTOR
        director.bridge.heartbeat("frontend", False)
        first = {"id": "first", "render_batch": "batch", "status": "running"}
        second = {"id": "second", "render_batch": "batch", "status": "awaiting_client"}
        other = {"id": "other", "status": "awaiting_client"}
        for job in (second, other):
            director.bridge.prepare(job, {}, None)
        await director.stage_jobs([first, second, other])
        self.assertEqual((await director.claim_native_job("frontend"))["job_id"], "other")
        for status in ("client_submitting", "submission_unknown", "queued", "running", "cancelling"):
            first["status"] = status
            self.assertIsNone(await director.claim_native_job("frontend"))
        first["status"] = "done"
        self.assertEqual((await director.claim_native_job("frontend"))["job_id"], "second")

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
        number = self.first.inbox.sequence_shot(source)["number"]
        prefix = nodes["SaveVideo"][1]["filename_prefix"]
        self.assertEqual(prefix, f"{self.first.inbox.prefix}/shots/{number:02d}/LTX")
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
