"""Portable Director archive. Read a single workspace, never enumerate the shared ComfyUI output."""
from __future__ import annotations

import hashlib
import json
import re
from copy import copy, deepcopy
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import soundtrack
from export_index import render_index
from pipeline import BUNDLED_DIR, ROLES, parse_api
from store import IMAGE_EXT, VIDEO_EXT
from takes import clean_label, default_shot, main_prompt, negative_prompt

MEDIA = IMAGE_EXT | VIDEO_EXT | set(soundtrack.AUDIO_EXT)
JOB_FIELDS = ("id", "kind", "role", "shot_id", "shot", "need", "created", "finished", "status", "params",
              "changes", "refs", "base", "base_name", "model", "workflow_file", "workflow_sha256", "outputs")
SECRET_KEYS = {"api_key", "apikey", "access_token", "auth_token", "auth_token_comfy_org", "api_key_comfy_org",
               "authorization", "password", "secret", "client_secret", "cookie", "refresh_token"}


def public_data(value):
    if isinstance(value, dict):
        return {key: public_data(item) for key, item in value.items() if key.lower() not in SECRET_KEYS}
    if isinstance(value, list):
        return [public_data(item) for item in value]
    return value


def inside(root, relative):
    """Reject absolute names, traversal, links outside the root and Windows alternate streams."""
    name = str(relative).replace("\\", "/")
    if ":" in name or name.startswith("/") or ".." in name.split("/") or "\0" in name:
        return None
    root = Path(root).resolve()
    path = (root / name).resolve()
    return path if path.is_relative_to(root) else None


def read_json(path, default=None):
    if path is None or not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise ValueError(f"Cannot export invalid JSON in {path.name}.") from exc


def project_fields(fields):
    for name, value in fields.items():
        try:
            parts = json.loads(name)
        except ValueError:
            continue
        if not isinstance(parts, list) or not parts:
            continue
        if parts[0] in ("story", "plan", "asset", "library", "review", "generate", "queue", "pick", "script-review"):
            yield {"field": parts, "value": value}
        elif parts[0] == "dialog" and len(parts) == 3 and parts[2] in (
                "name", "look", "blurb", "title", "action", "purpose", "seconds", "note", "script") and parts[1] != "New project":
            yield {"field": parts, "value": value}


def idea_from_brief(brief):
    _, _, text = brief.partition("### Idea (the director's words)\n\n")
    idea, marker, _ = text.partition("\n\n### Script (the director's current text)")
    return idea if marker and idea != "(empty)" else ""


def video_metadata(path):
    """Read container tags and stream descriptors without network protocols or video decoding."""
    import av
    try:
        with av.open(str(path), options={"protocol_whitelist": "file"}) as container:
            tags = {key.lower(): value for key, value in container.metadata.items()}
            video = audio = None
            if container.streams.video:
                stream = container.streams.video[0]
                video = {"width": stream.width, "height": stream.height, "codec": stream.codec_context.name,
                         "fps": float(stream.average_rate) if stream.average_rate else None,
                         "duration_s": container.duration / av.time_base if container.duration else None}
            if container.streams.audio:
                stream = container.streams.audio[0]
                audio = {"codec": stream.codec_context.name, "sample_rate": stream.sample_rate,
                         "channels": stream.channels}
    except (OSError, ValueError, av.error.FFmpegError):
        return {}, None, None
    graphs = {}
    for key in ("prompt", "workflow"):
        try:
            value = json.loads(tags.get(key, "null"))
            if isinstance(value, dict):
                graphs[key] = value
        except ValueError:
            continue
    return graphs, video, audio


class ProjectExport:
    def __init__(self, ws, archive):
        self.ws, self.zip = ws, archive
        self.created = datetime.now().astimezone().isoformat(timespec="seconds")
        self.warnings = []
        self.project = {k: deepcopy(ws.project.get(k)) for k in (
            "id", "name", "blurb", "look", "language", "shot_source", "workflows", "image_output", "aliases")}
        self.project["shot_source"] = self.project["shot_source"] or "sequence"
        self.inputs = Path(ws.cfg["comfy_input_dir"])
        self.inbox = copy(ws.inbox)
        if self.inbox.workflow_source:
            source = copy(self.inbox.workflow_source)
            self.workflows = {item.number: item for item in source.scan()}
            source.scan = lambda: list(self.workflows.values())
            self.inbox.workflow_source = source
        with ws.inbox.db.lock:
            self.sequence = deepcopy(self.inbox.sequence())
            self.records = [deepcopy(r) for r in ws.inbox.db.data["takes"].values()
                            if ws.inbox.owns_output(r["rel"].replace("\\", "/"))]
            self.inbox.db = copy(ws.inbox.db)
            self.inbox.db.data = {"takes": {r["sha256"]: r for r in self.records}}
        # Pin the order used by plan folders and take placement throughout the export.
        self.inbox.sequence = lambda: self.sequence
        self.plans = copy(ws.plans)
        self.plans.inbox = self.inbox
        self.studio = copy(ws.studio)
        self.studio.inbox, self.studio.plans = self.inbox, self.plans
        board = copy(ws.story)
        board.inbox = self.inbox
        self.story = board._raw(strict=True)
        board._reconcile(self.story)
        self.bank = self.plans.bank()
        fields, self.versions, self.requests = ws.drafts.export_snapshot()
        self.fields = list(project_fields(fields))
        self.jobs = [{key: deepcopy(job[key]) for key in JOB_FIELDS if key in job} for job in ws.studio._my_jobs()]
        self.job_by_file = {name.replace("\\", "/"): job for job in self.jobs for name in job.get("outputs") or []}
        self.assets = {}
        self.shots = []
        self.count = 0

    def text(self, name, value):
        self.zip.writestr(name, value.encode("utf-8"), compress_type=ZIP_DEFLATED)

    def json(self, name, value):
        self.text(name, json.dumps(public_data(value), ensure_ascii=False, indent=2) + "\n")

    def optional_json(self, path, label):
        try:
            return read_json(path)
        except (ValueError, OSError):
            self.warnings.append(f"{label} — could not read this file.")
            return None

    def copy_file(self, path, name, expected=None):
        digest = hashlib.sha256() if expected else None
        with path.open("rb") as source, self.zip.open(name, "w", force_zip64=True) as target:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                target.write(chunk)
                if digest:
                    digest.update(chunk)
        if digest and digest.hexdigest() != expected:
            self.warnings.append(f"{name} differs from the video originally indexed by Director.")

    def material(self, folder, token, shot_id=None):
        if not isinstance(token, str) or not token:
            return None
        mapping = self.assets.setdefault(folder, {})
        if token in mapping:
            return mapping[token]
        source, _, name = token.partition(":")
        path = None
        if source == "input":
            path = inside(self.inputs, name)
            if path and path.suffix.lower() in soundtrack.AUDIO_EXT:
                relative = path.relative_to(self.inputs.resolve()).as_posix().casefold()
                base = self.ws.cfg["comfy_input_subfolder"].casefold() + "/"
                if relative.startswith(base):
                    scope = (soundtrack.folder(self.ws.cfg, shot_id) + "/" if shot_id
                             else base + self.project["id"] + "/soundtracks/")
                    if not relative.startswith(scope.casefold()):
                        path = None
        elif source == "soundtrack" and shot_id:
            try:
                path = inside(self.inputs, soundtrack.selected_name(self.ws.cfg, shot_id, token))
            except ValueError:
                pass
        elif source in ("library", "characters", "output", "reviews"):
            if source != "output" or self.inbox.owns_output(name.replace("\\", "/")):
                try:
                    path = self.ws.shelf.path(token)
                    if source == "output" and not self.inbox.owns_output(
                            path.relative_to(self.inbox.output.resolve()).as_posix()):
                        path = None
                except (KeyError, ValueError, OSError):
                    pass
        if not path or path.suffix.lower() not in MEDIA or not path.is_file():
            mapping[token] = None
            self.warnings.append(f"{folder} — unavailable reference: {token}")
            return None
        local = f"inputs/{len(mapping) + 1:03d}{path.suffix.lower()}"
        self.copy_file(path, f"{folder}/{local}")
        mapping[token] = local
        return local

    def references(self, folder, value, shot_id=None):
        """Resolve tokens in plan images, chosen revisions, candidates and their reference lists."""
        if isinstance(value, list):
            for item in value:
                self.references(folder, item, shot_id)
        elif isinstance(value, dict):
            for key, item in value.items():
                if key in ("token", "source") and isinstance(item, str) and ":" in item:
                    self.material(folder, item, shot_id)
                elif key == "path" and isinstance(item, str) and item.startswith("reference_images/"):
                    self.material(folder, "library:" + item[len("reference_images/"):], shot_id)
                elif key == "rel" and isinstance(item, str) and Path(item).suffix.lower() in IMAGE_EXT:
                    self.material(folder, "output:" + item, shot_id)
                elif key == "built_from" and isinstance(item, list):
                    for rel in item:
                        self.references(folder, {"path": rel}, shot_id)
                elif key == "refs" and isinstance(item, list):
                    for ref in item:
                        self.material(folder, ref, shot_id)
                elif isinstance(item, (dict, list)):
                    self.references(folder, item, shot_id)

    def story_files(self):
        story = self.story
        self.json("project.json", self.project)
        self.json("story/story.json", story)
        self.text("story/story.md", self.ws.story.render(story))
        self.text("story/script.md", story["script"])
        if story.get("trailer_outline"):
            self.text("story/trailer-outline.md", story["trailer_outline"])
        self.text("story/idea.md", story["idea"])
        self.json("story/form-drafts.json", self.fields)
        self.json("story/shot-questions.json", self.bank)
        self.json("story/reviews.json", {k: story[k] for k in
                  ("answers", "findings", "rounds", "joins", "curve", "reading_history") if k in story})
        lines = ["# Questions and decisions", ""]
        for item in story["answers"]:
            lines += [f"## {item.get('stage', 'idea')} · {item['q']}", "", item["a"] or "_Unanswered_", ""]
        for item in story["findings"]:
            lines += [f"## {item['id']} · {item['stage']} · {item['state']}", "", item["issue"], "",
                      item.get("principle", ""), item.get("source", ""), "", item.get("suggestion", ""), "",
                      item.get("note", ""), ""]
        self.text("story/decisions.md", "\n".join(lines))
        briefs = []
        versions = {v["id"]: v for v in self.versions}
        for version in self.versions:
            root = f"story/versions/v{version['id']:03d}"
            self.json(root + "/version.json", version)
            self.text(root + "/script.md", version["answer"]["script"])
            if version["answer"].get("trailer_outline"):
                self.text(root + "/trailer-outline.md", version["answer"]["trailer_outline"])
            self.text(root + "/brief.md", version["original"])
            if parent := versions.get(version["parent"]):
                request = self.ws.drafts.review_request(version["original"], parent["answer"], version["reviewed_text"])
                self.text(root + "/reconstructed-review-request.md", request)
            briefs.append((version["created"], version["original"], root + "/brief.md"))
        for item in self.requests:
            name = f"story/requests/{item['id']:03d}.json"
            self.json(name, item)
            briefs.append((item["created"], item["brief"], name))
        self.idea_source = "story/idea.md"
        self.initial = story["idea"]
        for _, brief, source in sorted(briefs, key=lambda x: x[0]):
            if idea := idea_from_brief(brief):
                self.initial, self.idea_source = idea, source
                break
        if story.get("initial_idea"):
            self.initial, self.idea_source = story["initial_idea"], "story/story.json#initial_idea"
        self.text("story/initial-idea.md", self.initial)

    def library_files(self):
        library = read_json(self.studio.index, {})
        work = read_json(Path(self.ws.cfg["data_dir"]) / "library_work.json", {})
        self.json("library/REFERENCE_LIBRARY.json", library)
        self.json("library/work.json", work)
        self.references("library", [library, work])
        self.json("library/inputs.json", self.assets.get("library", {}))
        self.json("jobs.json", self.jobs)
        for role, name in (self.project.get("workflows") or {}).items():
            if role in ROLES and name:
                self.workflow("workflows/" + role, name)

    def workflow(self, folder, name):
        if not isinstance(name, str) or Path(name).suffix.lower() != ".json" or Path(name).name != name:
            self.warnings.append(f"{folder} — invalid workflow name.")
            return
        path = self.ws.pipeline.path(name)
        if path.resolve().parent not in (self.ws.pipeline.dir.resolve(), BUNDLED_DIR.resolve()) or not path.is_file():
            self.warnings.append(f"{folder} — workflow unavailable: {name}")
            return
        try:
            self.json(folder + "/workflow.json", read_json(path))
        except ValueError:
            self.warnings.append(f"{folder} — unreadable workflow: {name}")

    def setup_files(self, folder, shot, setup):
        sid = shot["id"]
        for token in [*(setup.get("images") or {}).values(), *(setup.get("pictures") or []), setup.get("audio")]:
            self.material(folder, token, sid)
        base = setup.get("base") or ""
        if shot.get("workflow"):
            self.workflow(folder, shot["workflow"])
            workflow = self.workflows[shot["number"]]
            self.json(folder + "/branches.json", {role: asdict(branch) for role, branch in workflow.branches.items()})
            library = self.ws.shelf.roots["library"][1].resolve()
            approved = {}
            for role in self.ws.cfg.get("approved_image_targets", {}):
                path = self.ws.cfg.target_for(role, f'{shot["number"]:02d}').resolve()
                if path.is_relative_to(library) and path.is_file():
                    token = "library:" + path.relative_to(library).as_posix()
                    approved[role] = self.material(folder, token, sid)
            if approved:
                self.json(folder + "/approved-images.json", approved)
            for branch in workflow.branches.values():
                for port in branch.ports:
                    name = port.source_file or port.fallback_file
                    if name:
                        self.material(folder, "input:" + name, sid)
        elif base.startswith("wf:") and base[3:] in ROLES:
            name = self.ws.pipeline.chosen(base[3:])
            if name:
                self.workflow(folder, name)
            else:
                self.warnings.append(f"{folder} — no workflow available for {base}.")

    def shot(self, folder, number, shot, row):
        sid = shot.get("id")
        story_rows = self.story["shots"]
        position = next((i for i, item in enumerate(story_rows) if item["id"] == row.get("id")), None)
        join = None
        if position is not None and position + 1 < len(story_rows):
            join = self.story["joins"].get(f"{row['id']}>{story_rows[position + 1]['id']}")
        details = {"sequence": shot, "story": row, "join_check": join, "pull_check": self.story["curve"].get(row.get("id"))}
        if sid:
            details["form_drafts"] = [f for f in self.fields if len(f["field"]) > 1 and f["field"][1] == sid]
        name = shot.get("name") or row.get("title") or "Untitled"
        action = row.get("action") or shot.get("note") or ""
        seconds = shot.get("seconds", row.get("seconds"))
        entry = {"number": number, "name": name, "id": sid, "folder": folder, "seconds": seconds,
                 "purpose": row.get("purpose"), "framing": row.get("framing"), "join": row.get("join"),
                 "action": action, "takes": [], "preview": None}
        self.shots.append(entry)
        lines = [f"# {number} · {name}", "", f"Duration · {seconds} s" if seconds is not None else "", "",
                 "## Action", "", action, "", "## Purpose", "", row.get("purpose", ""), "",
                 "## Camera", "", row.get("framing", ""), "", "## Transition", "", row.get("join", ""), ""]
        relevant = [f for f in self.story["findings"] if position is not None and position + 1 in f.get("shots", [])]
        details["findings"] = relevant
        if sid:
            location = self.plans.folder(sid)
            if location.resolve().parent != self.plans.dir.resolve():
                raise ValueError("A shot plan points outside this project's shot folders.")
            for filename in ("plan.json", "setup.json", "assets.json"):
                if not inside(location, filename):
                    raise ValueError("A shot file points outside its plan folder.")
            plan = self.plans.load(sid)
            setup = self.optional_json(location / "setup.json", folder + "/setup.json") or {}
            assets = self.optional_json(location / "assets.json", folder + "/assets.json") or {}
            needs = self.studio.needs(sid)["needs"]
            plan.pop("plan_md", None)
            self.json(folder + "/plan.json", plan)
            self.json(folder + "/setup.json", setup)
            self.json(folder + "/assets.json", {"saved": assets, "needs": needs})
            jobs = [j for j in self.jobs if j.get("shot_id") == sid]
            self.json(folder + "/jobs.json", jobs)
            self.setup_files(folder, shot, setup)
            self.references(folder, [plan["answers"], assets, needs], sid)
            for job in jobs:
                if job.get("kind") == "asset":
                    self.references(folder, {"refs": job.get("refs")}, sid)
                    for rel in job.get("outputs") or []:
                        self.material(folder, "output:" + rel, sid)
            if setup.get("prompt"):
                self.text(folder + "/prompt.txt", setup["prompt"])
            lines += ["## Shot planning", ""]
            for topic in self.bank["topics"]:
                for question in topic["questions"]:
                    key = question["id"]
                    answer = plan["answers"].get(key, {})
                    if answer.get("choice") or answer.get("text") or answer.get("image"):
                        lines += [f"### {question['text']}", "", self.plans.answer(plan["answers"], key), ""]
            lines += ["## Materials", ""]
            for token, local in self.assets.get(folder, {}).items():
                lines.append(f"- [{token}]({local})" if local else f"- {token} (unavailable)")
            first = (setup.get("images") or {}).get("first") or next(
                (n["token"] for n in needs if n["kind"] == "frame" and n["variant"] == "first"), None)
            entry["preview"] = self.assets.get(folder, {}).get(first)
        self.json(folder + "/inputs.json", self.assets.get(folder, {}))
        self.json(folder + "/shot.json", details)
        self.text(folder + "/shot.md", "\n".join(lines))
        return entry

    def take(self, entry, record, report, review_root):
        self.count += 1
        number = len(entry["takes"]) + 1
        folder = f"{entry['folder']}/takes/take-{number:03d}"
        rel, sid = record["rel"].replace("\\", "/"), entry["id"]
        job = self.job_by_file.get(rel) or {}
        path = inside(self.inbox.output, rel)
        if path and path.is_file() and not self.inbox.owns_output(path.relative_to(self.inbox.output.resolve()).as_posix()):
            path = None
        if record.get("approved_path"):
            approved = Path(record["approved_path"]).name
            side = self.optional_json(inside(self.inbox.approved_dir, approved + ".director.json"),
                                      folder + "/approval.json")
            if side and side.get("sha256") == record["sha256"]:
                self.json(folder + "/approval.json", side)
            if not path or not path.is_file():
                path = inside(self.inbox.approved_dir, approved)
        video = video_info = audio_info = None
        graphs = {}
        if path and path.is_file() and path.suffix.lower() in VIDEO_EXT:
            video = "video" + path.suffix.lower()
            self.copy_file(path, folder + "/" + video, record["sha256"])
            graphs, video_info, audio_info = video_metadata(path)
        else:
            self.warnings.append(f"{folder} — video unavailable: {rel}")
        preview = None
        if review_root:
            for name in ("review.json", "review.md", "prompt_fit.json", "generation_prompt.json", "overview.jpg",
                         "thumb.jpg", "timeline.png", "endpoints.jpg", "flagged.jpg", "faces.jpg",
                         "frames/first.jpg", "frames/last.jpg"):
                source = inside(review_root, name)
                if not source or not source.is_file():
                    continue
                dest = f"{folder}/review/{name}"
                if name.endswith(".json"):
                    value = report if name == "review.json" else self.optional_json(source, dest)
                    if value is None:
                        continue
                    self.json(dest, value)
                    if name == "generation_prompt.json":
                        graphs.setdefault("prompt", value)
                else:
                    self.copy_file(source, dest)
                    if name == "thumb.jpg":
                        preview = "review/thumb.jpg"
        for key, graph in graphs.items():
            self.json(f"{folder}/{key}.json", graph)
        generation = (report or {}).get("generation") or {}
        if not generation.get("found") and graphs.get("prompt"):
            try:
                generation = parse_api(graphs["prompt"])
            except (TypeError, ValueError, KeyError, AttributeError, IndexError):
                self.warnings.append(f"{folder} — could not interpret the embedded prompt.")
        params = job.get("params") or {}
        prompt = main_prompt(generation) or params.get("prompt") or ""
        changes = job.get("changes") or {}
        files = [item.get("file") for item in generation.get("inputs") or []]
        files += [*(changes.get("images") or {}).values(), *(changes.get("pictures") or []), changes.get("audio")]
        for filename in files:
            if isinstance(filename, str) and filename:
                self.material(folder, "input:" + filename, sid)
        self.text(folder + "/prompt.txt", prompt)
        self.text(folder + "/negative-prompt.txt", negative_prompt(generation))
        model = generation.get("model_family") or job.get("model")
        seed = (generation.get("seeds") or [params.get("seed")])[0]
        take = {"folder": folder, "number": number, "name": record["name"], "sha256": record["sha256"],
                "decision": record.get("decision", "pending"), "hidden": bool(record.get("hidden")),
                "note": record.get("note"), "review": bool(report),
                "video": video, "preview": preview, "model": model, "seed": seed}
        drafts = [f for f in self.fields if len(f["field"]) > 1 and f["field"][1] == record["sha256"]]
        self.json(folder + "/take.json", {**take, "record": record, "job": job, "generation": generation,
                  "form_drafts": drafts,
                  "shot": entry["folder"], "shot_id": sid, "video_info": (report or {}).get("video") or video_info,
                  "audio_info": (report or {}).get("audio") or audio_info, "inputs": self.assets.get(folder, {})})
        lines = [f"# {entry['name']} · Take {number}", "", f"Decision · {take['decision']}", record.get("note") or "",
                 "", f"Model · {model or 'Unknown'}", f"Seed · {seed if seed is not None else 'Unknown'}", "",
                 f"[Video]({video})" if video else "Video unavailable", "", "[Shot and shared materials](../../shot.md)",
                 "", "## Prompt", "", prompt, "", "## Inputs", ""]
        lines.extend(f"- [{token}]({local})" if local else f"- {token} (unavailable)"
                     for token, local in self.assets.get(folder, {}).items())
        self.text(folder + "/take.md", "\n".join(lines))
        entry["takes"].append(take)

    def build(self):
        self.story_files()
        self.library_files()
        rows = self.story["shots"]
        linked = {row["shot_id"]: row for row in rows if row.get("shot_id")}
        by_id = {}
        for index, shot in enumerate(self.sequence, 1):
            number = shot.get("number", index)
            by_id[shot["id"]] = self.shot(f"storyboard/shot-{number:03d}", number, shot, linked.get(shot["id"], {}))
        for index, row in enumerate(rows, 1):
            if row.get("shot_id") not in by_id:
                self.shot(f"storyboard/planned-{index:03d}", index, {}, row)
        if self.inbox.workflow_source:
            self.warnings.extend(self.inbox.workflow_source.errors)
        unsorted = None
        for record in sorted(self.records, key=lambda r: (r.get("modified", ""), r["rel"])):
            name = self.inbox.review_dir(record).name
            review = inside(self.inbox.reviews, name)
            report = self.optional_json(inside(review, "review.json"), name + "/review.json") if review else None
            if report and report.get("take", {}).get("sha256") != record["sha256"]:
                self.warnings.append(f"{name} — review belongs to a different video.")
                report = review = None
            source = record.get("shot") or clean_label(record["rel"], self.inbox.prefix)
            if report and report.get("take", {}).get("path") and not record.get("shot"):
                source = default_shot(report, self.inbox.prefix)
            sid = self.inbox._place(record, source)["shot_id"]
            entry = by_id.get(sid)
            if entry is None:
                if unsorted is None:
                    unsorted = self.shot("storyboard/unsorted", "—", {}, {"title": "Unsorted"})
                entry = unsorted
            self.take(entry, record, report, review)
        totals = {"shots": len(self.shots) - int(unsorted is not None), "takes": self.count,
                  "versions": len(self.versions), "questions": len(self.story["answers"]),
                  "findings": len(self.story["findings"]), "warnings": len(self.warnings)}
        self.json("manifest.json", {"format": 1, "created": self.created, "project": self.project["name"],
                  "initial_idea_source": self.idea_source, "counts": totals, "storyboard": self.shots,
                  "warnings": self.warnings})
        self.text("index.html", render_index(self, totals))
        return totals


def build_export(workspace, destination):
    with ZipFile(destination, "w", compression=ZIP_STORED, allowZip64=True) as archive:
        return ProjectExport(workspace, archive).build()
