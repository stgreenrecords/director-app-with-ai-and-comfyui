"""Local Director session and separate ComfyUI extension pairing."""
from __future__ import annotations

import secrets
from pathlib import Path

from store import JsonFile


class LocalAccess:
    def __init__(self, data_dir: Path):
        state = JsonFile(data_dir / "local-access.json", {})
        self.session = state.data.get("session") or secrets.token_urlsafe(32)
        self.bridge = state.data.get("bridge") or secrets.token_urlsafe(32)
        if state.data != {"session": self.session, "bridge": self.bridge}:
            state.data.update(session=self.session, bridge=self.bridge)
            state.save()

    @staticmethod
    def matches(received: str | None, expected: str) -> bool:
        return bool(received) and secrets.compare_digest(received.encode(), expected.encode())
