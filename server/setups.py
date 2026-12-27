"""What each shot is generated with: its workflow, prompt, images, length and number of takes.

Saved per shot when the director queues takes or saves the setup, so that every shot can use its own workflow
and model, and so that several shots can be queued together later without opening each one.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from store import _atomic_write

KEYS = ("base", "prompt", "duration", "images", "pictures", "audio", "reference_video", "reference_voice", "count", "shown", "bindings")


class ShotSetups:
    def __init__(self, plans):
        self.plans = plans

    def _file(self, shot_id: str, create: bool = False) -> Path:
        return self.plans.folder(shot_id, create=create) / "setup.json"

    def load(self, shot_id: str) -> dict | None:
        try:
            return json.loads(self._file(shot_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def save(self, shot_id: str, body: dict) -> dict:
        saved = {key: body.get(key) for key in KEYS if body.get(key) is not None}
        saved["count"] = max(1, min(30, int(saved.get("count") or 8)))
        saved["saved"] = datetime.now().isoformat(timespec="seconds")
        path = self._file(shot_id, create=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(path, saved)
        return saved
