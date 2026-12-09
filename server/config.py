"""Director app configuration (director_app/config.json merged over defaults)."""
from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager
from pathlib import Path

from store import _atomic_write

APP_DIR = Path(__file__).resolve().parent.parent
_CONFIG_WRITE_LOCK = threading.Lock()

DEFAULTS = {
    "project_root": "{app_dir}/data/first-project",
    "project_name": "First project",
    "comfy_url": "http://127.0.0.1:8188",
    # ComfyUI's folders are found and written into config.json by the onboarding. Until then they point at
    # folders that do not exist, so nothing is read from the wrong place.
    "workflows_dir": "{app_dir}/data/comfy-not-set/workflows",
    "workflow_pattern": r"^SHOT\s*(\d+)\.json$",
    "assets_dir": "{app_dir}/data/assets",
    "approved_video_dir": "{project_root}/approved",
    "approved_image_targets": {
        "env_first": "{project_root}/reference_images/locations/approved_shots/workflow_{nn}/first.png",
        "env_last": "{project_root}/reference_images/locations/approved_shots/workflow_{nn}/last.png",
        "first": "{project_root}/reference_images/frames/approved_shots/workflow_{nn}/first_frame.png",
        "last": "{project_root}/reference_images/frames/approved_shots/workflow_{nn}/last_frame.png",
    },
    "output_prefix": "director/SHOT_{nn}/{role}/{role}_seed{seed}",
    "comfy_input_subfolder": "director",
    "data_dir": "{app_dir}/data",
    "host": "127.0.0.1",
    "port": 8777,
    "default_seed_mode": "random",
    "alignment": {"image": 16, "video": 32},
    "resolution_presets": [
        {"key": "default", "label": "Workflow default"},
        {"key": "hd", "label": "HD", "width": 1280, "height": 720},
        {"key": "fullhd", "label": "FullHD", "width": 1920, "height": 1080},
        {"key": "2k", "label": "2K", "width": 2560, "height": 1440},
        {"key": "4k", "label": "4K", "width": 3840, "height": 2160},
    ],
    "poll_seconds": 1.0,
    # Take inbox: every video under comfy_output_dir is measured by take_review and listed on /takes.
    "comfy_output_dir": "{app_dir}/data/comfy-not-set/output",
    "comfy_input_dir": "{app_dir}/data/comfy-not-set/input",
    "comfy_custom_nodes_dir": "{app_dir}/data/comfy-not-set/custom_nodes",
    "take_reviews_dir": "{project_root}/take_reviews",
    "take_review_tool": "{app_dir}/tools/take_review.py",
    "character_dir": "",
    "inbox_exclude": [],
    "inbox_poll_seconds": 20,
}


def _expand(value, ctx):
    if isinstance(value, str):
        try:
            return value.format(**ctx)
        except (KeyError, IndexError, ValueError):
            return value
    if isinstance(value, dict):
        return {k: _expand(v, ctx) for k, v in value.items()}
    return value


class Config(dict):
    @property
    def path(self) -> Path:
        return Path(self["_path"])

    def target_for(self, role: str, nn: str) -> Path:
        tmpl = self["approved_image_targets"][role]
        return Path(tmpl.replace("{nn}", nn))

    def resolution(self, key: str, kind: str):
        """(width, height) for a preset aligned UP to the branch's step, or None for workflow default."""
        for p in self["resolution_presets"]:
            if p["key"] == key and "width" in p:
                step = int(self["alignment"].get(kind, 16))
                up = lambda v: -(-int(v) // step) * step  # noqa: E731
                return up(p["width"]), up(p["height"])
        return None


def load_config(path: str | os.PathLike | None = None) -> Config:
    p = Path(path or os.environ.get("DIRECTOR_CONFIG") or APP_DIR / "config.json")
    user = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    merged = {**DEFAULTS, **{k: v for k, v in user.items() if not k.startswith("_")}}
    base = {"home": Path.home().as_posix(), "app_dir": APP_DIR.as_posix()}
    merged["project_root"] = _expand(merged["project_root"], base)
    ctx = {"project_root": merged["project_root"].rstrip("/\\"), **base}
    # expand twice so values may reference project_root
    for key in ("assets_dir", "approved_video_dir", "approved_image_targets", "data_dir", "workflows_dir",
                "comfy_output_dir", "comfy_input_dir", "comfy_custom_nodes_dir", "take_reviews_dir", "take_review_tool"):
        merged[key] = _expand(merged[key], {**ctx, "nn": "{nn}"})
    cfg = Config(merged)
    cfg["_path"] = str(p)
    return cfg


@contextmanager
def edit_config(path: Path):
    """Edit the saved settings without overwriting another Director update."""
    with _CONFIG_WRITE_LOCK:
        settings = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        yield settings
        _atomic_write(path, settings)
