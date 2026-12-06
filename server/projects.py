"""Projects: Director is one app; each film or trailer is a project with its own folder, library, plans and takes.

The registry lives in Director's data folder. A project's own files (reference_images, shot_plans, take_reviews,
approved takes) live in the project folder. The first project is created from Director's config, so an existing
setup keeps working unchanged.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from store import JsonFile

LIBRARY_SKELETON = {"version": 2, "about": "Index of this project's shared asset library, managed by Director.",
                    "locations": {}, "characters": {}, "props": {}, "frames": {}}


FIRST_PROJECT = "first_project"  # jobs queued before projects existed belong to it


def owner(job: dict) -> str:
    return job.get("project") or FIRST_PROJECT


def slugify(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_") or "project"


class Projects:
    def __init__(self, base_cfg, data_dir: Path, first: dict):
        self.base = base_cfg
        self.file = JsonFile(Path(data_dir) / "projects.json", {"current": None, "projects": []})
        if not self.file.data.get("projects"):
            self.file.data = {"current": first["id"], "projects": [first]}
            self.file.save()

    def list(self) -> list[dict]:
        return self.file.data["projects"]

    def get(self, project_id: str | None) -> dict:
        wanted = project_id or self.file.data.get("current")
        for project in self.list():
            if project["id"] == wanted:
                return project
        return self.list()[0]

    def current(self) -> dict:
        return self.get(None)

    def switch(self, project_id: str) -> dict:
        project = next((p for p in self.list() if p["id"] == project_id), None)
        if project is None:
            raise KeyError("Unknown project")
        self.file.data["current"] = project_id
        self.file.save()
        return project

    def add(self, name: str, root: str, blurb: str = "") -> dict:
        name = re.sub(r"\s+", " ", name or "").strip()
        if not name:
            raise ValueError("Give the project a name")
        if not (root or "").strip():
            raise ValueError("Give the project a folder")
        folder = Path(root.strip().strip('"')).expanduser()
        if not folder.is_absolute():
            raise ValueError("Give the full path of the project folder, for example D:\\Films\\MyTrailer")
        slug = slugify(name)
        ids = {p["id"] for p in self.list()}
        project_id = slug.lower()
        while project_id in ids:
            project_id += "_2"
        try:
            for sub in ("reference_images/characters", "reference_images/locations", "reference_images/props",
                        "shot_plans", "take_reviews", "approved", ".director"):
                (folder / sub).mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise ValueError(f"The folder could not be created: {error}") from error
        index = folder / "reference_images" / "REFERENCE_LIBRARY.json"
        if not index.exists():
            index.write_text(json.dumps(LIBRARY_SKELETON, indent=2) + "\n", encoding="utf-8")
        project = {"id": project_id, "name": name, "root": folder.as_posix(),
                   "blurb": (blurb or "").strip() or f'the project "{name}"', "look": "a photorealistic film",
                   "data_dir": (folder / ".director").as_posix(), "output_prefix": slug,
                   "inbox_roots": [slug], "inbox_exclude": [], "approved_video_dir": (folder / "approved").as_posix(),
                   "aliases": {}, "workflows": {}}
        self.list().append(project)
        self.file.data["current"] = project_id
        self.file.save()
        return project

    def remove(self, project_id: str) -> dict:
        """Take a project off the list. Its folder and files are left exactly as they are."""
        if len(self.list()) < 2:
            raise ValueError("This is the only project; Director needs one open")
        project = next((p for p in self.list() if p["id"] == project_id), None)
        if project is None:
            raise KeyError("Unknown project")
        self.list().remove(project)
        if self.file.data.get("current") == project_id:
            self.file.data["current"] = self.list()[0]["id"]
        self.file.save()
        return project

    def update(self, project_id: str, **fields) -> dict:
        project = self.get(project_id)
        for key in ("name", "blurb", "look", "workflows"):
            if key in fields and fields[key] is not None:
                project[key] = fields[key]
        self.file.save()
        return project

    def cfg_for(self, project: dict):
        """Director's config with this project's folders and names."""
        cfg = type(self.base)(self.base)
        root = Path(project["root"])
        exclude = list(project.get("inbox_exclude") or [])
        if not project.get("inbox_roots"):  # a project that reads all of ComfyUI's output leaves the others' folders alone
            exclude += [r for other in self.list() if other["id"] != project["id"] for r in other.get("inbox_roots") or []]
        cfg.update(
            project_id=project["id"], project_name=project["name"], project_blurb=project.get("blurb") or project["name"],
            project_root=root.as_posix(), data_dir=project.get("data_dir") or (root / ".director").as_posix(),
            approved_video_dir=project.get("approved_video_dir") or (root / "approved").as_posix(),
            take_reviews_dir=(root / "take_reviews").as_posix(),
            take_prefix=project.get("output_prefix") or slugify(project["name"]),
            project_look=project.get("look") or "a photorealistic film",
            inbox_roots=project.get("inbox_roots"), inbox_exclude=exclude,
            aliases=project.get("aliases") or {}, character_dir=(root / "reference_images" / "characters").as_posix())
        return cfg
