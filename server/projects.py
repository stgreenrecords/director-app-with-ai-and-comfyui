"""Projects: Director is one app; each film or trailer is a project with its own folder, library, plans and takes.

The registry lives in Director's data folder. A project's own files (reference_images, shot_plans, take_reviews,
approved takes) live in the project folder. The first project is created from Director's config, so an existing
setup keeps working unchanged.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from pipeline import IMAGE_WORKFLOW, LEGACY_IMAGE_WORKFLOW
from store import JsonFile

LIBRARY_SKELETON = {"version": 2, "about": "Index of this project's shared asset library, managed by Director.",
                    "locations": {}, "characters": {}, "props": {}, "frames": {}}


FIRST_PROJECT = "first_project"  # jobs queued before projects existed belong to it


def owner(job: dict) -> str:
    return job.get("project") or FIRST_PROJECT


def slugify(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_") or "project"


def folder_key(path: str | Path) -> str:
    return os.path.normcase(str(Path(path).resolve()))


class Projects:
    def __init__(self, base_cfg, data_dir: Path, first: dict):
        self.base = base_cfg
        self.file = JsonFile(Path(data_dir) / "projects.json", {"current": None, "projects": []})
        if not self.file.data.get("projects"):
            self.file.data = {"current": first["id"], "projects": [first]}
            self.file.save()
        self._upgrade_default_image_workflow()
        self._isolate_legacy_outputs()
        self._mark_shared_folders()

    def _upgrade_default_image_workflow(self):
        if self.file.data.get("nano_banana_3_default"):
            return
        for project in self.list():
            workflows = project.get("workflows") or {}
            if workflows.get("image") == LEGACY_IMAGE_WORKFLOW:
                workflows["image"] = IMAGE_WORKFLOW
                project.pop("image_output", None)
        self.file.data["nano_banana_3_default"] = True
        self.file.save()

    def _mark_shared_folders(self):
        primary = {}
        changed = False
        for project in self.list():
            path = folder_key(project["root"])
            registered = primary.setdefault(path, project["id"])
            if registered != project["id"] and project.get("shared_root_with") != registered:
                project["shared_root_with"] = registered
                changed = True
            elif registered == project["id"] and project.pop("shared_root_with", None):
                changed = True
        if self.current().get("shared_root_with"):
            self.file.data["current"] = self.current()["shared_root_with"]
            changed = True
        if changed:
            self.file.save()

    def _isolate_legacy_outputs(self):
        projects = self.list()
        roots = {}
        for project in projects:
            for root in set(project.get("inbox_roots") or []):
                roots.setdefault(root.casefold(), []).append(project)
        changed = False
        for root, owners in roots.items():
            if len(owners) < 2:
                continue
            for project in owners:
                project.setdefault("unassigned_output_roots", []).append(root)
                project["inbox_roots"] = [p for p in project["inbox_roots"] if p.casefold() != root]
                prefix = self._available_prefix(project["id"])
                project["output_prefix"] = prefix
                project["inbox_roots"].append(prefix)
            changed = True
        if changed:
            self.file.save()

    def _available_prefix(self, base: str) -> str:
        reserved = {
            str(root).casefold()
            for project in self.list()
            for root in [project.get("output_prefix"), *(project.get("inbox_roots") or []),
                         *(project.get("unassigned_output_roots") or [])]
            if root
        }
        reserved.update(folder.casefold() for folder in self.file.data.get("retired_output_roots", []))
        prefix = base
        while prefix.casefold() in reserved:
            prefix += "_2"
        return prefix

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
        if project.get("shared_root_with"):
            raise ValueError("This project shares another project's folder. Open the original registration.")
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
        folder = folder.resolve()
        if any(folder_key(p["root"]) == folder_key(folder) for p in self.list()):
            raise ValueError("This folder is already registered as a project")
        slug = slugify(name)
        ids = {p["id"] for p in self.list()}
        project_id = slug.lower()
        while project_id in ids:
            project_id += "_2"
        prefix = self._available_prefix(slug)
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
                   "data_dir": (folder / ".director").as_posix(), "output_prefix": prefix,
                   "inbox_roots": [prefix], "inbox_exclude": [], "approved_video_dir": (folder / "approved").as_posix(),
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
        retired = self.file.data.setdefault("retired_output_roots", [])
        retired[:] = list(dict.fromkeys([*retired, *(project.get("inbox_roots") or []),
                                         *(project.get("unassigned_output_roots") or [])]))
        self.list().remove(project)
        if self.file.data.get("current") == project_id:
            self.file.data["current"] = self.list()[0]["id"]
        self._mark_shared_folders()
        self.file.save()
        return project

    def update(self, project_id: str, **fields) -> dict:
        project = self.get(project_id)
        for key in ("name", "blurb", "look", "workflows", "image_output", "shot_source"):
            if key in fields and fields[key] is not None:
                project[key] = fields[key]
        self.file.save()
        return project

    def cfg_for(self, project: dict):
        """Director's config with this project's folders and names."""
        cfg = type(self.base)(self.base)
        root = Path(project["root"])
        exclude = list(project.get("inbox_exclude") or [])
        exclude += self.file.data.get("retired_output_roots", [])
        exclude += [r for other in self.list() for r in other.get("unassigned_output_roots") or []]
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

    def recovered_owner(self, rel: str) -> str | None:
        return self.file.data.get("recovered_outputs", {}).get(rel.casefold())

    def recover_output(self, project: dict, rel: str):
        prefix = rel.split("/", 1)[0].casefold()
        if prefix not in set(project.get("unassigned_output_roots") or []):
            raise ValueError("This file is outside the project's unassigned output folders")
        files = self.file.data.setdefault("recovered_outputs", {})
        current = files.get(rel.casefold())
        if current and current != project["id"]:
            raise ValueError("This take is already assigned to another project")
        files[rel.casefold()] = project["id"]
        try:
            self.file.save()
        except OSError:
            if current is None:
                files.pop(rel.casefold(), None)
            raise
