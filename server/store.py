"""App state (overrides, approvals, descriptions) and the asset file store (candidates / archive)."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_EXT = {".mp4", ".webm", ".mov", ".mkv"}
ASSET_RE = re.compile(r"^(SHOT_\d+)__([a-z_]+)__(\d{8}-\d{6})-([0-9a-f]{4})$")


def _atomic_write(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


class JsonFile:
    def __init__(self, path: Path, default):
        self.path = Path(path)
        self.lock = threading.RLock()
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = default

    def save(self):
        with self.lock:
            _atomic_write(self.path, self.data)


class State(JsonFile):
    """data/state.json: {"shots": {SHOT_01: {"description", "items": {role: settings}}},
                         "approved": {SHOT_01: {role: {"current", "history": [...]}}}}"""

    def __init__(self, path: Path):
        super().__init__(path, {"shots": {}, "approved": {}})
        self.data.setdefault("shots", {})
        self.data.setdefault("approved", {})

    def shot(self, key: str) -> dict:
        return self.data["shots"].setdefault(key, {"description": None, "items": {}})

    def item(self, key: str, role: str) -> dict:
        return self.shot(key)["items"].setdefault(role, {})

    def approved(self, key: str, role: str) -> dict:
        return self.data["approved"].setdefault(key, {}).setdefault(role, {"current": None, "history": []})


class AssetStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.cand = self.root / "candidates"
        self.arch = self.root / "archive"

    @staticmethod
    def new_id(shot_key: str, role: str) -> str:
        return f"{shot_key}__{role}__{datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"

    @staticmethod
    def parse(asset_id: str):
        m = ASSET_RE.match(asset_id)
        if not m:
            raise KeyError(f"Bad asset id {asset_id}")
        return m.group(1), m.group(2)

    def dir(self, area: str, shot_key: str, role: str) -> Path:
        return (self.cand if area == "candidates" else self.arch) / shot_key / role

    def find(self, asset_id: str):
        """-> (area, media_path, sidecar_path)"""
        shot, role = self.parse(asset_id)
        for area in ("candidates", "archive"):
            d = self.dir(area, shot, role)
            side = d / f"{asset_id}.json"
            if side.exists():
                meta = json.loads(side.read_text(encoding="utf-8"))
                return area, d / meta["file"], side
        raise KeyError(f"Asset {asset_id} not found")

    def write(self, shot_key: str, role: str, asset_id: str, src_name: str, meta: dict) -> Path:
        d = self.dir("candidates", shot_key, role)
        d.mkdir(parents=True, exist_ok=True)
        ext = Path(src_name).suffix.lower() or ".bin"
        meta = {**meta, "id": asset_id, "file": asset_id + ext, "shot": shot_key, "role": role}
        _atomic_write(d / f"{asset_id}.json", meta)
        return d / (asset_id + ext)

    def list(self, area: str, shot_key: str | None = None, role: str | None = None) -> list[dict]:
        base = self.cand if area == "candidates" else self.arch
        out = []
        if not base.exists():
            return out
        for shot_dir in sorted(base.iterdir()):
            if shot_key and shot_dir.name != shot_key or not shot_dir.is_dir():
                continue
            for role_dir in sorted(shot_dir.iterdir()):
                if role and role_dir.name != role or not role_dir.is_dir():
                    continue
                for side in role_dir.glob("*.json"):
                    try:
                        meta = json.loads(side.read_text(encoding="utf-8"))
                    except ValueError:
                        continue
                    media = role_dir / meta.get("file", "")
                    if not media.exists():
                        continue
                    meta["area"] = area
                    meta["url"] = f"/media/{area}/{shot_dir.name}/{role_dir.name}/{meta['file']}"
                    thumb = role_dir / f"{meta['id']}.thumb.jpg"
                    meta["thumb"] = (f"/media/{area}/{shot_dir.name}/{role_dir.name}/{thumb.name}" if thumb.exists() else None)
                    meta["kind"] = "video" if media.suffix.lower() in VIDEO_EXT else "image"
                    out.append(meta)
        out.sort(key=lambda m: m.get("created", ""), reverse=True)
        return out

    def move(self, asset_id: str, to_area: str) -> dict:
        area, media, side = self.find(asset_id)
        if area == to_area:
            return json.loads(side.read_text(encoding="utf-8"))
        shot, role = self.parse(asset_id)
        dest = self.dir(to_area, shot, role)
        dest.mkdir(parents=True, exist_ok=True)
        meta = json.loads(side.read_text(encoding="utf-8"))
        meta["archived_at" if to_area == "archive" else "restored_at"] = datetime.now().isoformat(timespec="seconds")
        for p in [media, media.parent / f"{asset_id}.thumb.jpg"]:
            if p.exists():
                shutil.move(str(p), str(dest / p.name))
        _atomic_write(dest / side.name, meta)
        side.unlink()
        return meta

    def update_meta(self, asset_id: str, **fields):
        _, _, side = self.find(asset_id)
        meta = json.loads(side.read_text(encoding="utf-8"))
        meta.update(fields)
        _atomic_write(side, meta)
        return meta


def make_thumb(media: Path, thumb: Path, width: int = 480):
    try:
        from PIL import Image
    except ImportError:
        return False
    try:
        with Image.open(media) as im:
            im = im.convert("RGB")
            im.thumbnail((width, width))
            im.save(thumb, "JPEG", quality=82)
        return True
    except Exception:
        return False


def safe_copy(src: Path, dest: Path, supersede: bool = True) -> Path | None:
    """Copy src to dest. If dest exists and supersede, move the old file to _superseded/ first."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    moved = None
    if dest.exists() and supersede:
        sup = dest.parent / "_superseded"
        sup.mkdir(exist_ok=True)
        moved = sup / f"{dest.stem}_{time.strftime('%Y%m%d-%H%M%S')}{dest.suffix}"
        shutil.move(str(dest), str(moved))
        old_side = dest.with_name(dest.name + ".director.json")
        if old_side.exists():
            shutil.move(str(old_side), str(moved.with_name(moved.name + ".director.json")))
    shutil.copy2(src, dest)
    return moved
