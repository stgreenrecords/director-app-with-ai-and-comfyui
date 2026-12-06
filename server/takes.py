"""Take inbox: every video ComfyUI writes, measured by take_review, sorted for review and decided by the user.

The inbox never moves or deletes ComfyUI output. Automatic checks only sort takes and point at
frames; they do not accept anything. A take is approved only through the decision endpoint,
which the user's click calls.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import prompting
from store import VIDEO_EXT, JsonFile

log = logging.getLogger("takes")
DECISIONS = ("pending", "approved", "maybe", "rejected")
REASONS = ("identity", "glitch", "wrong action", "wrong camera", "audio", "look", "other")
CHECKS = {
    "last_guide_ssim": 0.5,      # below this the last frame is flagged as differing from its guide
    "first_guide_ssim": 0.6,
    "stops_early_seconds": 0.5,  # no motion for at least this long at the very end
    "unmatched_face_share": 0.4,  # share of detected faces that match no character sheet
}
ALIASES: dict = {}   # per project: extra names under which a character sheet may appear in a prompt


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main_prompt(generation: dict) -> str:
    prompts = generation.get("prompts") or []
    positive = [p for p in prompts if p.get("role") == "positive"]
    pool = positive or [p for p in prompts if p.get("role") != "negative"] or prompts
    return max((p["text"] for p in pool), key=len, default="")


def negative_prompt(generation: dict) -> str:
    return max((p["text"] for p in generation.get("prompts") or [] if p.get("role") == "negative"),
               key=len, default="")


def expected_cuts(prompt: str) -> int:
    words = len(re.findall(r"\b(?:hard|smash|match|jump)\s+cut\b|\bcuts?\s+to\b|\bdissolves?\b", prompt, re.I))
    blocks = len(re.findall(r"\[Shot \d+\]", prompt))
    return max(words, blocks - 1, 0)


def expected_characters(generation: dict, prompt: str, known, aliases_by_name=None) -> list[str]:
    """Character sheets connected as inputs, or named in the prompt."""
    found = []
    files = " ".join(entry.get("file", "") for entry in generation.get("inputs") or []).lower()
    for name in known:
        aliases = (aliases_by_name if aliases_by_name is not None else ALIASES).get(name, (name.lower(),))
        if f"{name.lower()}.png" in files or any(re.search(rf"\b{re.escape(a)}\b", prompt, re.I) for a in aliases):
            found.append(name)
    return found


def folder_list(values) -> list[str]:
    return [e.strip("/\\").lower().replace("\\", "/") for e in values or [] if e.strip("/\\")]


def clean_label(label: str, prefix: str = "Director") -> str:
    """Shot label from a save prefix or path: no project folder, seed suffix, counters or empty parts."""
    label = label.replace("\\", "/").replace(f"{prefix}/", "")
    label = re.sub(r"[_-]*seed\d*$", "", label, flags=re.I)
    parts = [part.strip("_- ") for part in label.split("/")]
    parts = [part for part in parts if part and part != prefix]
    if len(parts) >= 2 and parts[-1].lower() == parts[-2].lower():
        parts.pop()  # director/SHOT_01/video/video -> director/SHOT_01/video
    return "/".join(parts) or "Unsorted"


def default_shot(report: dict, project_prefix: str = "Director") -> str:
    gen = report.get("generation") or {}
    prefix = gen.get("save_prefix")
    if gen.get("found") and prefix:
        values = {p["title"]: p["value"] for p in gen.get("parameters", [])}
        prefix = re.sub(r"%([^.%]+)\.value%", lambda m: str(values.get(m.group(1), "")), prefix)
        return clean_label(re.sub(r"[_-]*%[^%]*%", "", prefix), project_prefix)
    path = Path(report["take"]["path"])
    stem = re.sub(r"_\d{3,6}_?$", "", path.stem)
    return clean_label(f"{path.parent.name}/{stem}", project_prefix)


def triage(report: dict, aliases=None) -> dict:
    """Things to look at, from the technical review. Sorting aid only: no verdict, no score."""
    gen = report.get("generation") or {}
    prompt = main_prompt(gen) if gen.get("found") else ""
    fps = report["video"]["fps"] or 24
    issues, notes = [], []

    def add(target, code, text, frame=None):
        target.append({"code": code, "text": text, "frame": frame,
                       "time": None if frame is None else round(frame / fps, 2)})

    events = report.get("events") or []
    cuts = [e for e in events if e["kind"] == "abrupt_change" and "cut or transition" in e["hint"]]
    wanted = expected_cuts(prompt)
    extra = cuts[wanted:] if len(cuts) > wanted else []
    for event in extra:
        add(issues, "cut", f"Cut or jump at {event['start_time_s']:.2f} s"
            + (f" ({len(cuts)} found, prompt asks for {wanted})" if prompt else ""), event["peak_frame"])
    if prompt and len(cuts) < wanted:
        add(notes, "missing_cut", f"Prompt asks for {wanted} cut(s); {len(cuts)} detected")
    for event in events:
        v = event["values"]
        if event["kind"] == "abrupt_change" and event not in cuts:
            label = "Flash or glitch frame" if "returns" in event["hint"] else "Abrupt jump"
            add(issues, "jump", f"{label} at {event['start_time_s']:.2f} s", event["peak_frame"])
        elif event["kind"] == "static":
            if v.get("at_end") and v["seconds"] >= CHECKS["stops_early_seconds"]:
                add(issues, "stops_early", f"No motion for the last {v['seconds']} s", event["start_frame"])
            elif v.get("exact_repeats", 0) >= 3 and not v.get("at_start"):
                add(issues, "frozen", f"Frozen for {v['seconds']} s at {event['start_time_s']:.2f} s",
                    event["start_frame"])
            else:
                add(notes, "still", f"Still for {v['seconds']} s at {event['start_time_s']:.2f} s", event["start_frame"])
        elif event["kind"] == "flicker":
            add(issues, "flicker", f"Brightness flicker at {event['start_time_s']:.2f} s", event["peak_frame"])
        elif event["kind"] == "soft":
            add(notes, "soft", f"Softer picture at {event['start_time_s']:.2f}–{event['end_time_s']:.2f} s",
                event["peak_frame"])

    endpoints = report.get("endpoints") or {}
    scores = {}
    for position in ("first", "last"):
        match = (endpoints.get(position) or {}).get("match")
        if match:
            scores[position] = match["ssim"]
            if match["ssim"] < CHECKS[f"{position}_guide_ssim"]:
                frame = 0 if position == "first" else report["video"]["frame_count"] - 1
                add(issues, f"{position}_guide", f"{position.title()} frame differs from its guide image "
                    f"(similarity {match['ssim']:.2f})", frame)

    faces = report.get("faces") or {}
    face_rows, face_median = {}, None
    if faces.get("status") == "ran":
        summary = faces["summary"]
        rows = summary["characters"]
        wanted_names = expected_characters(gen, prompt, rows, aliases) if gen.get("found") else []
        for name, row in rows.items():
            if row.get("median") is not None:
                face_rows[name] = {"median": row["median"], "min": row["min"], "min_frame": row["min_frame"],
                                   "present": row["frames_present"], "sampled": row["sampled_frames"],
                                   "expected": name in wanted_names}
                if name not in wanted_names and wanted_names:
                    add(notes, "other_character", f"Some faces match the {name} sheet", row["min_frame"])
        for name in wanted_names:
            if name not in face_rows:
                add(notes, "not_recognised", f"{name} not recognised in any sampled frame")
        detected, unmatched = summary["detected_faces"], summary["unmatched_faces"]
        if detected >= 5 and unmatched / detected > CHECKS["unmatched_face_share"]:
            frames = summary.get("unmatched_frames") or [None]
            add(issues, "identity", f"{unmatched} of {detected} faces match no character sheet", frames[0])
        expected = [face_rows[n]["median"] for n in wanted_names if n in face_rows]
        face_median = min(expected) if expected else None
    else:
        add(notes, "faces_off", "Face comparison did not run")
    audio = report.get("audio")
    if not audio:
        add(notes, "no_audio", "No audio track")
    elif (audio.get("clipped_sample_fraction") or 0) > 0.001:
        add(notes, "audio_clip", "Audio clips")
    return {"issues": issues, "notes": notes, "faces": face_rows, "endpoint_ssim": scores,
            "expected_cuts": wanted, "rank": [len(issues), -(face_median or 0), -(scores.get("last") or 0)],
            "covers": "glitches, frozen spans, flicker, endpoints and faces; not whether the action matches the prompt"}


class TakeInbox:
    def __init__(self, cfg, data_dir: Path):
        self.cfg = cfg
        self.output = Path(cfg["comfy_output_dir"])
        self.reviews = Path(cfg["take_reviews_dir"])
        self.tool = Path(cfg["take_review_tool"])
        self.approved_dir = Path(cfg["approved_video_dir"])
        self.exclude = [e.strip("/\\").lower().replace("\\", "/") for e in cfg.get("inbox_exclude", [])]
        self.only = [e.strip("/\\").lower().replace("\\", "/") for e in cfg.get("inbox_roots") or [] if e.strip("/\\")]
        self.prefix = cfg.get("take_prefix") or "Director"
        self.workflow_source = None
        self.recovered_owner = None
        self.aliases = {k: tuple(v) for k, v in (cfg.get("aliases") or {}).items()} or None
        self.db = JsonFile(Path(data_dir) / "takes.json", {"takes": {}, "hashes": {}})
        self.db.data.setdefault("takes", {})
        self.db.data.setdefault("hashes", {})
        self.status = {"scanned_at": None, "analysing": [], "waiting": 0, "error": None}
        self._cache: dict[str, tuple[float, dict]] = {}
        self._meta: dict[str, dict] = {}
        self._fit: dict[str, tuple[float, dict | None]] = {}
        self._failed: dict[str, str] = {}
        self._task = None

    # ------------------------------------------------------------------ lifecycle
    async def start(self):
        if self._task and not self._task.done():
            return
        self.reviews.mkdir(parents=True, exist_ok=True)
        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task:
            self._task.cancel()
            self._task = None

    async def _loop(self):
        while True:
            try:
                await asyncio.to_thread(self.scan)
                await self.analyse_pending()
            except asyncio.CancelledError:
                raise
            except Exception as error:  # keep the inbox alive
                log.exception("take inbox: %s", error)
                self.status["error"] = f"{type(error).__name__}: {error}"
            await asyncio.sleep(self.cfg.get("inbox_poll_seconds", 20))

    # ------------------------------------------------------------------ discovery
    def scan(self) -> int:
        with self.db.lock:
            return self._scan()

    def _scan(self) -> int:
        takes, hashes = self.db.data["takes"], self.db.data["hashes"]
        seen, changed = set(), False
        if self.output.is_dir():
            for path in self.output.rglob("*"):
                if path.suffix.lower() not in VIDEO_EXT or not path.is_file():
                    continue
                rel = path.relative_to(self.output).as_posix()
                if not self.owns_output(rel):
                    continue  # another project's output
                stat = path.stat()
                if time.time() - stat.st_mtime < 5 or stat.st_size == 0:
                    continue  # still being written
                key = f"{rel}|{stat.st_size}|{stat.st_mtime_ns}"
                sha = hashes.get(key)
                if not sha:
                    sha = hashes[key] = sha256_file(path)
                    changed = True
                seen.add(sha)
                record = takes.get(sha)
                if record is None:
                    takes[sha] = {"sha256": sha, "path": str(path), "rel": rel, "name": path.name,
                                  "size": stat.st_size, "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(
                                      timespec="seconds"), "decision": "pending", "found": now()}
                    changed = True
                elif record.get("missing") or not Path(record["path"]).is_file():
                    record.update(path=str(path), rel=rel, name=path.name, missing=False)
                    changed = True
                record = takes[sha]
                expected = self.db.data.get("expected", {})
                if record["rel"] == rel and rel in expected:
                    self._file_expected(record, expected.pop(rel))
                    changed = True
        for sha, record in list(takes.items()):
            missing = sha not in seen and not Path(record["path"]).is_file()
            if bool(record.get("missing")) != missing:
                record["missing"] = missing
                changed = True
        if changed:
            self.db.save()
        self.status["scanned_at"] = now()
        return len(seen)

    def owns_output(self, rel: str) -> bool:
        rel = rel.lower()
        if self.recovered_owner is not None and (owner := self.recovered_owner(rel)):
            return owner == self.cfg.get("project_id")
        return (not any(rel.startswith(root + "/") for root in self.exclude)
                and (not self.only or any(rel.startswith(root + "/") for root in self.only)))

    def review_dir(self, record: dict) -> Path:
        return self.reviews / f"{Path(record['name']).stem}__{record['sha256'][:8]}"

    def _needs_review(self, record: dict) -> bool:
        if record.get("missing") or record["sha256"] in self._failed:
            return False
        report = self.review_dir(record) / "review.json"
        if not report.is_file():
            return True
        return self.report(record) is None

    async def analyse_pending(self):
        records = sorted((r for r in list(self.db.data["takes"].values()) if self._needs_review(r)),
                         key=lambda r: r["modified"], reverse=True)
        while records:
            batch, records = records[:4], records[4:]
            self.status.update(analysing=[r["name"] for r in batch], waiting=len(records))
            await asyncio.to_thread(self._run_tool, batch)
        self.status.update(analysing=[], waiting=0)

    def _run_tool(self, batch):
        python = self.cfg.get("review_python") or sys.executable
        command = [python, str(self.tool), "review", *[r["path"] for r in batch], "--out", str(self.reviews),
                   "--comfy-input", str(self.cfg.get("comfy_input_dir") or "")]
        if self.cfg.get("character_dir"):
            command += ["--character-dir", str(self.cfg["character_dir"])]
        try:
            proc = subprocess.run(command, capture_output=True, text=True, timeout=900, encoding="utf-8",
                                  errors="replace")
            error = None if proc.returncode == 0 else (proc.stderr or proc.stdout or "review failed")[-600:]
        except (OSError, subprocess.TimeoutExpired) as failure:
            error = str(failure)
        for record in batch:
            if not (self.review_dir(record) / "review.json").is_file():
                self._failed[record["sha256"]] = error or "no review was written"
        self.status["error"] = error

    # ------------------------------------------------------------------ reading reviews
    def report(self, record: dict) -> dict | None:
        path = self.review_dir(record) / "review.json"
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return None
        cached = self._cache.get(record["sha256"])
        if cached and cached[0] == mtime:
            return cached[1]
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            return None
        if report.get("take", {}).get("sha256") != record["sha256"] or "summary" not in report \
                or "thumb" not in report.get("files", {}):
            return None  # another take, or written by an older take_review: analyse again
        report.pop("measurements", None)
        report["_triage"] = triage(report, self.aliases)
        self._cache[record["sha256"]] = (mtime, report)
        return report

    def summary(self, record: dict) -> dict:
        report = self.report(record)
        base = {k: record.get(k) for k in ("sha256", "name", "rel", "modified", "size", "decision", "reasons",
                                           "note", "decided_at", "missing", "approved_path")}
        base["video_url"] = f"/api/takes/{record['sha256']}/video"
        if report is None:
            # Same label the save prefix will give once the take is analysed, so shots do not jump around.
            stem = re.sub(r"_\d{3,6}_?$", "", Path(record["name"]).stem)
            label = clean_label(f"{Path(record['rel']).parent.as_posix()}/{stem}", self.prefix)
            base.update(analysed=False, setup="?", error=self._failed.get(record["sha256"]),
                        **self._place(record, record.get("shot") or label))
            return base
        gen = report["generation"]
        prompt = main_prompt(gen) if gen.get("found") else ""
        inputs = [{"index": i, "file": e["file"], "exists": e["exists"],
                   "role": "; ".join(r["role"] + (f" {r['frame_idx']}" if r.get("frame_idx") is not None else "")
                                     for r in e["roles"])}
                  for i, e in enumerate(gen.get("inputs") or [])] if gen.get("found") else []
        setup = hashlib.sha1((prompt + "|" + "|".join(sorted(i["file"] for i in inputs))).encode()).hexdigest()[:8]
        folder = self.review_dir(record).name
        video, tri = report["video"], report["_triage"]
        fit = prompting.fit_counts(self.fit(record), prompt)
        rank = list(tri["rank"])
        if fit and not fit["stale"]:
            rank[0] += fit["mismatch"] + fit["defects"]
        base.update(fit=fit)
        base.update(
            analysed=True, setup=setup, **self._place(record, record.get("shot") or default_shot(report, self.prefix)),
            model=gen.get("model_family") if gen.get("found") else None,
            transformer=gen.get("transformer") if gen.get("found") else None,
            seed=(gen.get("seeds") or [None])[0] if gen.get("found") else None,
            width=video["width"], height=video["height"], fps=video["fps"], duration=video["duration_s"],
            frames=video["frame_count"], audio=bool(report.get("audio")),
            prompt=prompt, inputs=inputs, issues=tri["issues"], notes=tri["notes"], faces=tri["faces"],
            endpoint_ssim=tri["endpoint_ssim"], rank=rank,
            thumb=f"/reviews/{folder}/thumb.jpg",
            sheets={k: f"/reviews/{folder}/{v}" for k, v in report["files"].items()
                    if k in ("overview", "flagged", "endpoints", "faces", "timeline")})
        return base

    # ------------------------------------------------------------------ the shot sequence
    def sequence(self) -> list[dict]:
        if self.workflow_source is not None:
            return [{"id": f"workflow-{shot.number}", "number": shot.number, "name": f"SHOT {shot.number}",
                     "note": shot.description or "", "workflow": shot.file, "workflow_sha256": shot.sha256,
                     "seconds": shot.branches["video"].duration if "video" in shot.branches else None,
                     "branches": list(shot.branches)} for shot in self.workflow_source.scan()]
        return self.db.data.setdefault("sequence", [])

    def sequence_shot(self, shot_id: str) -> dict:
        for position, shot in enumerate(self.sequence(), 1):
            if shot["id"] == shot_id:
                return {"number": position, **shot}
        raise KeyError("That shot is no longer in the sequence")

    @staticmethod
    def slug(name: str) -> str:
        """Folder-safe form of a shot's name. A name written in another script has no Latin letters to keep, so it
        gets a short code of its own; two shots must never share a folder."""
        plain = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")
        if re.search(r"[^\x00-\x7f]", name) and len(re.sub(r"[^A-Za-z]", "", plain)) < 3:
            return "shot_" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
        return plain or "shot"

    def _place(self, record: dict, source: str) -> dict:
        """Where a take is shown: its sequence shot when it has one, otherwise the folder it came from."""
        shot_id = record.get("shot_id")
        ids = {shot["id"]: (shot.get("number", number), shot) for number, shot in enumerate(self.sequence(), 1)}
        if shot_id not in ids:
            shot_id = None
            match = re.match(r"shots/([^/]+)/", source + "/")
            if match and not record.get("assigned_manually"):
                key = match.group(1)
                stable_id, found, _ = key.partition("--")
                if found:
                    shot_id = stable_id if stable_id in ids else None
                else:
                    candidates = [s["id"] for _, s in ids.values() if self.slug(s["name"]) == key]
                    shot_id = candidates[0] if len(candidates) == 1 else None
        hidden = bool(record.get("hidden"))
        if shot_id:
            number, shot = ids[shot_id]
            return {"shot_id": shot_id, "shot": f"{number} · {shot['name']}", "source": source, "hidden": hidden}
        return {"shot_id": None, "shot": source, "source": source, "hidden": hidden}

    def add_shot(self, name: str, note: str = "") -> dict:
        self._editable_sequence()
        name = re.sub(r"\s+", " ", name or "").strip()
        if not name:
            raise ValueError("Give the shot a name")
        shot = {"id": "s" + hashlib.sha1(f"{name}{time.time()}".encode()).hexdigest()[:8], "name": name,
                "note": (note or "").strip(), "created": now()}
        self.sequence().append(shot)
        self.db.save()
        return shot

    def update_shot(self, shot_id: str, name=None, note=None) -> dict:
        self._editable_sequence()
        shot = next((s for s in self.sequence() if s["id"] == shot_id), None)
        if shot is None:
            raise KeyError("That shot is no longer in the sequence")
        if name is not None:
            name = re.sub(r"\s+", " ", name).strip()
            if not name:
                raise ValueError("Give the shot a name")
            shot["name"] = name
        if note is not None:
            shot["note"] = note.strip()
        self.db.save()
        return shot

    def remove_shot(self, shot_id: str) -> int:
        self._editable_sequence()
        """Take a shot out of the sequence. Its takes go back to Unsorted; nothing is deleted."""
        self.sequence_shot(shot_id)
        self.db.data["sequence"] = [s for s in self.sequence() if s["id"] != shot_id]
        freed = 0
        for record in list(self.db.data["takes"].values()):
            if not self.owns_output(record["rel"]):
                continue
            if record.get("shot_id") == shot_id:
                record["shot_id"] = None
                freed += 1
        self.db.save()
        return freed

    def reorder(self, ids) -> list[dict]:
        self._editable_sequence()
        current = {shot["id"]: shot for shot in self.sequence()}
        if sorted(ids) != sorted(current):
            raise ValueError("The new order must list every shot exactly once")
        self.db.data["sequence"] = [current[i] for i in ids]
        self.db.save()
        return self.sequence()

    def hide(self, shas, hidden: bool) -> int:
        for sha in shas:
            self.get(sha)["hidden"] = bool(hidden)
        self.db.save()
        return len(shas)

    def listing(self) -> dict:
        views: dict[str, dict] = {}
        for number, shot in enumerate(self.sequence(), 1):
            views[shot["id"]] = {"key": shot["id"], "kind": "shot", "number": shot.get("number", number), "label": shot["name"],
                                 "note": shot.get("note", ""), "setups": {}, "hidden": 0,
                                 "counts": dict.fromkeys(DECISIONS, 0),
                                 **{key: shot[key] for key in ("workflow", "workflow_sha256", "branches", "seconds") if key in shot}}
        for record in list(self.db.data["takes"].values()):
            if record.get("missing") and record.get("decision", "pending") == "pending":
                continue
            item = self.summary(record)
            key = item["shot_id"] or "src:" + item["source"]
            view = views.setdefault(key, {"key": key, "kind": "source", "label": item["source"], "setups": {},
                                          "hidden": 0, "counts": dict.fromkeys(DECISIONS, 0)})
            if item["hidden"]:
                view["hidden"] += 1
            else:
                view["counts"][item["decision"]] += 1
            setup = view["setups"].setdefault(item["setup"], {"key": item["setup"], "takes": []})
            setup["takes"].append(item)
        result = []
        for view in views.values():
            setups = []
            for setup in view["setups"].values():
                takes = setup["takes"]
                first = next((t for t in takes if t.get("analysed")), takes[0])
                setup.update(prompt=first.get("prompt"), model=first.get("model"), inputs=first.get("inputs") or [],
                             sample=first["sha256"], newest=max(t["modified"] for t in takes))
                setups.append(setup)
            setups.sort(key=lambda s: s["newest"], reverse=True)
            view["setups"] = setups
            view["newest"] = setups[0]["newest"] if setups else ""
            approved = [t for s in setups for t in s["takes"] if t["decision"] == "approved" and not t.get("missing")]
            approved.sort(key=lambda t: t.get("decided_at") or "", reverse=True)
            view["approved_take"] = ({"sha256": approved[0]["sha256"], "video_url": approved[0]["video_url"],
                                      "thumb": approved[0].get("thumb"), "duration": approved[0].get("duration")}
                                     if approved else None)
            result.append(view)
        shots = [v for v in result if v["kind"] == "shot"]
        sources = sorted((v for v in result if v["kind"] == "source"), key=lambda v: v["newest"], reverse=True)
        return {"status": self.status, "shots": shots + sources, "reasons": REASONS, "checks": CHECKS,
                "workflow_backed": self.workflow_source is not None}

    def _editable_sequence(self):
        if self.workflow_source is not None:
            raise ValueError("This project's shot structure comes from its installed workflow files")

    def get(self, sha: str) -> dict:
        record = self.db.data["takes"].get(sha)
        if not record or not self.owns_output(record["rel"]):
            raise KeyError(f"Unknown take {sha}")
        return record

    def detail(self, sha: str) -> dict:
        record = self.get(sha)
        item = self.summary(record)
        report = self.report(record)
        if report:
            gen = report["generation"]
            item.update(events=report["events"], audio_info=report.get("audio"),
                        negative_prompt=negative_prompt(gen) if gen.get("found") else "",
                        models=gen.get("models") if gen.get("found") else [],
                        settings=gen.get("parameters") if gen.get("found") else [],
                        review_md=f"/reviews/{self.review_dir(record).name}/review.md",
                        fit_detail=self.fit(record),
                        covers=report["_triage"]["covers"])
        return item

    def input_file(self, sha: str, index: int) -> Path:
        report = self.report(self.get(sha))
        try:
            entry = report["generation"]["inputs"][index]
        except (TypeError, KeyError, IndexError):
            raise KeyError("Unknown input") from None
        path = Path(entry["path"])
        if not entry.get("exists") or not path.is_file():
            raise KeyError("Input image is no longer on disk")
        return path

    # ------------------------------------------------------------------ user decisions
    def decide(self, sha: str, decision: str, reasons=None, note=None) -> dict:
        if decision not in DECISIONS:
            raise ValueError(f"decision must be one of {', '.join(DECISIONS)}")
        record = self.get(sha)
        reasons = [r for r in (reasons or []) if r in REASONS]
        previous = record.get("decision", "pending")
        if previous == "approved" and decision != "approved":
            self._withdraw(record)
        if decision == "approved" and previous != "approved":
            self._publish(record)
        record.update(decision=decision, reasons=reasons if decision == "rejected" else [],
                      note=(note or "").strip() or None, decided_at=now(), decided_by="user (Director takes)")
        record.setdefault("history", []).append({"decision": decision, "at": record["decided_at"],
                                                 "reasons": record["reasons"]})
        self.db.save()
        return self.summary(record)

    def _publish(self, record: dict):
        source = Path(record["path"])
        if not source.is_file():
            raise FileNotFoundError("The take's file is no longer on disk")
        item = self.summary(record)
        label = re.sub(r"[^A-Za-z0-9._-]+", "_", item["shot"]).strip("_") or "take"
        dest = self.approved_dir / f"{label}__{source.stem}__{record['sha256'][:8]}{source.suffix}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            shutil.copy2(source, dest)
        side = {"approved_by": "user (Director takes)", "approved_at": now(), "sha256": record["sha256"],
                "source": str(source), "shot": item["shot"], "model": item.get("model"), "seed": item.get("seed"),
                "prompt": item.get("prompt"), "inputs": item.get("inputs"),
                "review": str(self.review_dir(record) / "review.md")}
        dest.with_name(dest.name + ".director.json").write_text(json.dumps(side, indent=1, ensure_ascii=False),
                                                              encoding="utf-8")
        record["approved_path"] = str(dest)

    def _withdraw(self, record: dict):
        dest = Path(record.get("approved_path") or "")
        if dest.is_file() and sha256_file(dest) == record["sha256"]:
            keep = dest.parent / "_withdrawn"
            keep.mkdir(exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            shutil.move(str(dest), str(keep / f"{dest.stem}_{stamp}{dest.suffix}"))
            side = dest.with_name(dest.name + ".director.json")
            if side.exists():
                shutil.move(str(side), str(keep / f"{dest.stem}_{stamp}{dest.suffix}.director.json"))
        record["approved_path"] = None

    # ------------------------------------------------------------------ bases for new generation
    def base(self, sha: str) -> dict:
        """The embedded ComfyUI prompt and workflow of a take, with its analysed generation settings."""
        record = self.get(sha)
        report = self.report(record)
        if report is None or not report["generation"].get("found"):
            raise KeyError("This take has no generation settings Director can reuse")
        if sha not in self._meta:
            python = self.cfg.get("review_python") or sys.executable
            proc = subprocess.run([python, str(self.tool), "metadata", record["path"]], capture_output=True,
                                  timeout=180)
            try:
                data = json.loads(proc.stdout.decode("utf-8"))
            except ValueError:
                raise KeyError("Could not read the workflow stored in this take") from None
            if not isinstance(data.get("prompt"), dict):
                raise KeyError("This take's file holds no ComfyUI prompt")
            self._meta[sha] = data
        return {"api": self._meta[sha]["prompt"], "workflow": self._meta[sha].get("workflow"),
                "generation": report["generation"], "shot": self.summary(record)["shot"],
                "shot_id": self.summary(record)["shot_id"], "name": record["name"]}

    def templates(self) -> list[dict]:
        """Newest analysed take for each kind of workflow Director can start a new setup from."""
        labels = {("LTX", "first_last"): "LTX · first + last frame", ("LTX", "first"): "LTX · first frame only",
                  ("MiniMax H3", "pictures"): "MiniMax · reference pictures"}
        best: dict[tuple, dict] = {}
        for record in list(self.db.data["takes"].values()):
            if record.get("missing"):
                continue
            report = self.report(record)
            gen = (report or {}).get("generation") or {}
            if not gen.get("found"):
                continue
            roles = [role for entry in gen.get("inputs") or [] for role in entry["roles"]]
            guides = {r.get("frame_idx") for r in roles if r["role"] == "frame guide"}
            pictures = [r for r in roles if r["role"].startswith("semantic reference")]
            others = [r for r in roles if r["role"] != "frame guide" and not r["role"].startswith("semantic reference")]
            if pictures and not guides and not others:
                kind = "pictures"
            elif guides == {0, -1} and not pictures and not others:
                kind = "first_last"
            elif guides == {0} and not pictures and not others:
                kind = "first"
            else:
                continue
            key = (gen.get("model_family"), kind)
            if key in labels and (key not in best or record["modified"] > best[key]["modified"]):
                best[key] = record
        chosen = dict(self.cfg.get("templates") or {})
        result = []
        for key, label in labels.items():
            sha = chosen.get(label) or (best.get(key) or {}).get("sha256")
            if sha and sha in self.db.data["takes"]:
                result.append({"id": sha, "label": label, "family": key[0], "kind": key[1],
                               "from": self.db.data["takes"][sha]["name"]})
        return result

    # ------------------------------------------------------------------ take against prompt (assistant)
    def fit(self, record: dict) -> dict | None:
        path = self.review_dir(record) / "prompt_fit.json"
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return None
        cached = self._fit.get(record["sha256"])
        if not cached or cached[0] != mtime:
            cached = self._fit[record["sha256"]] = (mtime, prompting.load_fit(path.parent))
        return cached[1]

    def check_fit(self, assistant, sha: str, provider: str) -> dict:
        """Ask the chosen assistant what the take's frames show for each beat of its prompt. Blocking."""
        record = self.get(sha)
        report = self.report(record)
        gen = (report or {}).get("generation") or {}
        prompt = main_prompt(gen) if gen.get("found") else ""
        if not prompt:
            raise KeyError("This take has no prompt recorded to check against")
        folder = self.review_dir(record)
        video = report["video"]
        sheets = [(folder / "overview.jpg", f"contact sheet of evenly spaced frames from the take ({video['frame_count']} "
                   f"frames, {video['duration_s']} s at {video['fps']} fps); each tile is labelled with its frame "
                   "number and time")]
        if (folder / "flagged.jpg").is_file():
            sheets.append((folder / "flagged.jpg", "frames around moments a technical check flagged (cuts or jumps, "
                           "frozen spans, soft spans, flicker), in rows labelled with the event"))
        sheets = [(path, text) for path, text in sheets if path.is_file()]
        if not sheets:
            raise KeyError("This take has no contact sheet yet")
        request = prompting.fit_request(prompt, gen.get("model_family"), [text for _, text in sheets],
                                        self.cfg.get("project_blurb") or "this project")
        result = assistant.run(provider, request, [path for path, _ in sheets], prompting.FIT_SCHEMA)
        return prompting.save_fit(folder, result, prompt)

    async def check_many(self, assistant, shas, provider: str):
        state = self.status.setdefault("fit", {"current": None, "waiting": 0, "error": None, "done": 0})
        if state["current"]:
            raise ValueError("A prompt check is already running; wait for it to finish")
        shas = [sha for sha in shas if sha in self.db.data["takes"]]
        state.update(waiting=len(shas), error=None, done=0)
        try:
            for sha in shas:
                state.update(current=self.db.data["takes"][sha]["name"], waiting=state["waiting"] - 1)
                try:
                    await asyncio.to_thread(self.check_fit, assistant, sha, provider)
                    state["done"] += 1
                except Exception as error:  # usage limit, missing prompt: report and stop the batch
                    state["error"] = str(error)[:400]
                    break
        finally:
            state.update(current=None, waiting=0)

    def expect(self, rel: str, shot_id: str):
        """Associate a late history result or remember it for the next inbox scan."""
        key = rel.replace("\\", "/").lstrip("/")
        if not self.owns_output(key):
            return
        with self.db.lock:
            record = next((record for record in self.db.data["takes"].values() if record["rel"] == key), None)
            if record is None:
                self.db.data.setdefault("expected", {})[key] = shot_id
            else:
                self._file_expected(record, shot_id)
            self.db.save()

    def _file_expected(self, record, shot_id):
        if not record.get("assigned_manually") and not record.get("shot_id"):
            record["shot_id"] = shot_id

    def assign(self, shas, shot_id) -> int:
        """Put takes into a sequence shot, or back into Unsorted with shot_id None."""
        if shot_id is not None:
            self.sequence_shot(shot_id)
        with self.db.lock:
            records = [self.get(sha) for sha in shas]
            for record in records:
                record.update(shot_id=shot_id, assigned_manually=True)
            self.db.save()
        return len(shas)
