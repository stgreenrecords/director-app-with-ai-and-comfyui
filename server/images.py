"""Image shelf: pictures the user can put into a shot's image set (ComfyUI output and input, character sheets)."""
from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

from store import IMAGE_EXT


class ImageShelf:
    def __init__(self, cfg, data_dir: Path):
        root = Path(cfg["project_root"])
        self.roots = {
            "output": ("ComfyUI output", Path(cfg["comfy_output_dir"])),
            "input": ("ComfyUI input", Path(cfg["comfy_input_dir"])),
            "characters": ("Character sheets", root / "reference_images" / "characters"),
            "library": ("Project reference images", root / "reference_images"),
        }
        self.hidden = {"reviews": Path(cfg["take_reviews_dir"])}  # usable by token, not offered in the picker
        self.thumbs = Path(data_dir) / "thumbs"

    def sources(self):
        return [{"id": key, "label": label} for key, (label, path) in self.roots.items() if path.is_dir()]

    def list(self, source: str, limit: int = 160) -> list[dict]:
        if source not in self.roots:
            raise KeyError(f"Unknown image source {source}")
        root = self.roots[source][1]
        files = []
        if root.is_dir():
            for path in root.rglob("*"):
                if path.suffix.lower() in IMAGE_EXT and path.is_file() and ".placeholder" not in path.name \
                        and "_superseded" not in path.parts:
                    files.append((path.stat().st_mtime, path))
        files.sort(key=lambda item: item[0], reverse=True)
        return [{"token": f"{source}:{path.relative_to(root).as_posix()}", "name": path.name,
                 "folder": path.parent.relative_to(root).as_posix(),
                 "modified": datetime.fromtimestamp(mtime).isoformat(timespec="seconds")}
                for mtime, path in files[:limit]]

    def path(self, token: str) -> Path:
        source, _, rel = (token or "").partition(":")
        if source in self.hidden and rel:
            root = self.hidden[source].resolve()
        elif source not in self.roots or not rel:
            raise KeyError("Unknown image")
        else:
            root = self.roots[source][1].resolve()
        path = (root / rel).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.suffix.lower() not in IMAGE_EXT:
            raise KeyError("Unknown image")
        return path

    def comfy_input_name(self, token: str) -> str | None:
        """Name ComfyUI's LoadImage understands when the picture already sits in its input folder."""
        source, _, rel = token.partition(":")
        return rel if source == "input" else None

    def thumb(self, token: str, width: int = 360) -> Path:
        from PIL import Image
        path = self.path(token)
        key = hashlib.sha1(f"{path}|{path.stat().st_mtime_ns}|{width}".encode()).hexdigest()
        target = self.thumbs / f"{key}.jpg"
        if not target.is_file():
            self.thumbs.mkdir(parents=True, exist_ok=True)
            with Image.open(path) as image:
                image = image.convert("RGB")
                image.thumbnail((width, width))
                image.save(target, "JPEG", quality=82)
        return target
