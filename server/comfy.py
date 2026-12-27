"""Minimal async ComfyUI client: REST + WebSocket progress."""
from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import uuid
from pathlib import Path

import httpx

log = logging.getLogger("director.comfy")


class ComfyError(Exception):
    pass


class ComfyClient:
    def __init__(self, base_url: str, cache_dir: Path):
        self.base = base_url.rstrip("/")
        self.client_id = "director-" + uuid.uuid4().hex[:12]
        self.http = httpx.AsyncClient(base_url=self.base, timeout=httpx.Timeout(30.0, connect=3.0))
        self.cache_file = Path(cache_dir) / "object_info.cache.json"
        self._object_info: dict | None = None
        self.online = False
        self.progress: dict[str, dict] = {}  # prompt_id -> {"value", "max", "node"}
        self.executing: dict[str, str | None] = {}
        self._ws_task: asyncio.Task | None = None

    # ------------------------------------------------------------------ object info
    def object_info(self) -> dict:
        if self._object_info is None and self.cache_file.exists():
            self._object_info = json.loads(self.cache_file.read_text(encoding="utf-8"))
        if self._object_info is None:
            raise ComfyError("ComfyUI node definitions are not available yet (is ComfyUI running?)")
        return self._object_info

    async def refresh_object_info(self) -> bool:
        try:
            r = await self.http.get("/object_info", timeout=60)
            r.raise_for_status()
            self._object_info = r.json()
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            self.cache_file.write_text(json.dumps(self._object_info), encoding="utf-8")
            self.online = True
            return True
        except Exception as e:
            log.warning("object_info refresh failed: %s", e)
            return False

    # ------------------------------------------------------------------ REST
    async def ping(self) -> dict | None:
        try:
            r = await self.http.get("/queue", timeout=3)
            r.raise_for_status()
            self.online = True
            return r.json()
        except Exception:
            self.online = False
            return None

    async def queue_prompt(self, api: dict, extra_workflow: dict | None = None) -> dict:
        raise ComfyError('Direct submission is disabled. Use the existing ComfyUI frontend through the Director bridge.')

    async def history(self, prompt_id: str) -> dict | None:
        r = await self.http.get(f"/history/{prompt_id}")
        r.raise_for_status()
        return r.json().get(prompt_id)

    async def recent_history(self) -> dict:
        r = await self.http.get("/history", params={"max_items": 100}, timeout=5)
        r.raise_for_status()
        return r.json()

    async def delete_from_queue(self, prompt_id: str):
        (await self.http.post("/queue", json={"delete": [prompt_id]})).raise_for_status()

    async def interrupt(self, prompt_id: str):
        (await self.http.post("/interrupt", json={"prompt_id": prompt_id})).raise_for_status()

    async def download(self, filename: str, subfolder: str, type_: str, dest: Path):
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        async with self.http.stream("GET", "/view", params={"filename": filename, "subfolder": subfolder, "type": type_},
                                    timeout=300) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                async for chunk in r.aiter_bytes(1 << 20):
                    f.write(chunk)
        tmp.replace(dest)

    async def input_exists(self, name: str) -> bool:
        sub, _, fn = name.replace("\\", "/").rpartition("/")
        try:
            async with self.http.stream("GET", "/view", params={"filename": fn, "subfolder": sub, "type": "input"},
                                        timeout=10) as r:
                return r.status_code == 200
        except httpx.HTTPError:
            return True  # cannot tell; let ComfyUI validate

    async def upload_image(self, path: Path, name: str, subfolder: str) -> str:
        return await self._upload_input(path, name, subfolder, "image/png")

    async def upload_video(self, path: Path, name: str, subfolder: str) -> str:
        return await self._upload_input(path, name, subfolder, "video/mp4")

    async def upload_audio(self, path: Path, name: str, subfolder: str) -> str:
        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        return await self._upload_input(path, name, subfolder, content_type)

    async def _upload_input(self, path: Path, name: str, subfolder: str, content_type: str) -> str:
        with open(path, "rb") as f:
            # ComfyUI's multipart media upload uses the field name "image" for all input files.
            files = {"image": (name, f, content_type)}
            data = {"subfolder": subfolder, "type": "input", "overwrite": "true"}
            r = await self.http.post("/upload/image", files=files, data=data, timeout=120)
        r.raise_for_status()
        j = r.json()
        return f"{j['subfolder']}/{j['name']}" if j.get("subfolder") else j["name"]

    # ------------------------------------------------------------------ websocket
    def start_ws(self):
        if self._ws_task is None:
            self._ws_task = asyncio.create_task(self._ws_loop())

    async def _ws_loop(self):
        import websockets
        url = self.base.replace("http://", "ws://").replace("https://", "wss://") + f"/ws?clientId={self.client_id}"
        while True:
            try:
                async with websockets.connect(url, max_size=None, open_timeout=5) as ws:
                    async for msg in ws:
                        if isinstance(msg, bytes):
                            continue  # preview images
                        try:
                            m = json.loads(msg)
                        except ValueError:
                            continue
                        t, d = m.get("type"), m.get("data") or {}
                        pid = d.get("prompt_id")
                        if t == "progress" and pid:
                            self.progress[pid] = {"value": d.get("value"), "max": d.get("max"), "node": d.get("node")}
                        elif t == "executing" and pid:
                            self.executing[pid] = d.get("node")
                        elif t == "execution_start" and pid:
                            self.progress.pop(pid, None)
            except asyncio.CancelledError:
                raise
            except Exception:
                await asyncio.sleep(3)

    async def close(self):
        if self._ws_task:
            self._ws_task.cancel()
        await self.http.aclose()


def _format_prompt_error(err: dict) -> str:
    e = err.get("error") or {}
    parts = [e.get("message") or "ComfyUI rejected the prompt"]
    if e.get("details"):
        parts.append(str(e["details"]))
    for nid, ne in (err.get("node_errors") or {}).items():
        for x in ne.get("errors", [])[:3]:
            parts.append(f"node {nid} ({ne.get('class_type')}): {x.get('message')} {x.get('details', '')}".strip())
    return " — ".join(parts)[:800]
