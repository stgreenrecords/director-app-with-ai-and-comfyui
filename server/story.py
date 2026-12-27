"""The story of a project: the initial idea, the script, and how the script is split into shots.

One file per project, `<project>/story/story.json`, with a readable copy `story.md` beside it. The director
writes and edits everything; the assistant only challenges (findings and questions) and proposes (text the
director may take or leave), following the planning-script skill. Two challenges are mandatory before shots
are created in the sequence: one of the idea, one of the shot split.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime
from pathlib import Path

import helpers
import language
from store import _atomic_write

APP = Path(__file__).resolve().parent.parent
SKILL = "planning-script"
STITCHING = "stitching-shots"   # sub-skill: do neighbouring shots cut together? Required with every split and prompt
REVIEW = "story-review"         # third in the series: a fresh reader tests the finished plan for grip and surprise
DELIVERS = ("opens", "delays", "overturns", "confirms")
SKILL_LIMIT = 90_000
JOIN_STATES = ("ok", "risk", "conflict")
SEVERITIES = ("high", "medium", "low")
STATES = ("open", "accepted", "dismissed")
STAGES = {"idea": "the idea", "split": "the shot split", "review": "the whole plan"}
MODES = {"own": "The director brings the script and the shot split", "together": "Developed together with the assistant"}
FIELDS = ("idea", "logline", "format", "length", "genre", "script")
ROW_FIELDS = ("title", "action", "purpose", "seconds", "framing", "join")
CAMERA_REVIEW = (
    "Review cinematography across the entire sequence, including nonadjacent repetitions. Compare the opening, "
    "build and climax, or verses, choruses and bridge where present. Track the dominant crop, viewpoint, lens "
    "when known, movement, subject and direction of gaze. Respect the director's intentional repeats. Flag long "
    "runs of the same view, gratuitous moves, absent spatial context or missing details only when they cost "
    "the viewer something. Name the affected shots and suggest a motivated change using existing story beats. "
    "Do not impose quotas. Singing alone does not require a large face or direct address."
)

CHALLENGE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["verdict", "strengths", "findings", "questions"],
    "properties": {
        "verdict": {"type": "string"},
        "strengths": {"type": "array", "items": {"type": "string"}},
        "findings": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["area", "severity", "issue", "principle", "source", "suggestion", "shots"],
            "properties": {"area": {"type": "string"}, "severity": {"type": "string", "enum": list(SEVERITIES)},
                           "issue": {"type": "string"}, "principle": {"type": "string"}, "source": {"type": "string"},
                           "suggestion": {"type": "string"}, "shots": {"type": "array", "items": {"type": "integer"}}}}},
        "questions": {"type": "array", "items": {"type": "string"}},
    },
}
SPLIT_CHALLENGE_SCHEMA = {
    **CHALLENGE_SCHEMA, "required": [*CHALLENGE_SCHEMA["required"], "joins"],
    "properties": {**CHALLENGE_SCHEMA["properties"], "joins": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["from", "to", "kind", "status", "note"],
        "properties": {"from": {"type": "integer"}, "to": {"type": "integer"}, "kind": {"type": "string"},
                       "status": {"type": "string", "enum": list(JOIN_STATES)}, "note": {"type": "string"}}}}},
}
REVIEW_SCHEMA = {
    **CHALLENGE_SCHEMA, "required": [*CHALLENGE_SCHEMA["required"], "curve", "upgrades"],
    "properties": {**CHALLENGE_SCHEMA["properties"],
                   "curve": {"type": "array", "items": {
                       "type": "object", "additionalProperties": False, "required": ["shot", "pull", "expects", "delivers", "note"],
                       "properties": {"shot": {"type": "integer"}, "pull": {"type": "integer", "minimum": 1, "maximum": 5},
                                      "expects": {"type": "string"}, "delivers": {"type": "string", "enum": list(DELIVERS)},
                                      "note": {"type": "string"}}}},
                   "upgrades": {"type": "array", "items": {
                       "type": "object", "additionalProperties": False, "required": ["shots", "idea", "why", "source"],
                       "properties": {"shots": {"type": "array", "items": {"type": "integer"}}, "idea": {"type": "string"},
                                      "why": {"type": "string"}, "source": {"type": "string"}}}}},
}
PROPOSAL_SCHEMAS = {
    "logline": {"type": "object", "additionalProperties": False, "required": ["options", "notes"],
                "properties": {"options": {"type": "array", "items": {"type": "string"}},
                               "notes": {"type": "array", "items": {"type": "string"}}}},
    "script": {"type": "object", "additionalProperties": False, "required": ["script", "notes", "questions"],
               "properties": {"script": {"type": "string"}, "notes": {"type": "array", "items": {"type": "string"}},
                              "questions": {"type": "array", "items": {"type": "string"}}}},
    "split": {"type": "object", "additionalProperties": False, "required": ["shots", "notes", "questions"],
              "properties": {"shots": {"type": "array", "items": {
                  "type": "object", "additionalProperties": False,
                  "required": ["title", "action", "purpose", "seconds", "framing", "join"],
                  "properties": {"title": {"type": "string"}, "action": {"type": "string"}, "purpose": {"type": "string"},
                                 "seconds": {"type": "number"}, "framing": {"type": "string"},
                                 "join": {"type": "string"}}}},
                  "notes": {"type": "array", "items": {"type": "string"}},
                  "questions": {"type": "array", "items": {"type": "string"}}}},
}


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def clean(value, limit=60_000) -> str:
    return str(value or "").replace("\r\n", "\n").strip()[:limit]


def load_skill(project_root, name: str = SKILL) -> list[dict]:
    """One skill's text: the project's own copy if it has one, otherwise the one shipped with Director."""
    homes = [Path(project_root) / ".claude" / "skills" / name, Path(project_root) / ".agents" / "skills" / name,
             APP / "skills" / name]
    home = next((h for h in homes if (h / "SKILL.md").is_file()), None)
    if home is None:
        return []
    entries, used = [], 0
    for path in [home / "SKILL.md", *sorted((home / "references").glob("*.md"))]:
        text = re.sub(r"\A---.*?---\s*", "", path.read_text(encoding="utf-8-sig"), flags=re.S).strip()
        text = text[: max(0, SKILL_LIMIT - used)]
        if text:
            used += len(text)
            entries.append({"file": f"{name}/{path.relative_to(home).as_posix()}", "text": text})
    return entries


class StoryBoard:
    def __init__(self, cfg, inbox):
        self.cfg, self.inbox = cfg, inbox
        self.dir = Path(cfg["project_root"]) / "story"
        self.file = self.dir / "story.json"

    # ------------------------------------------------------------------ read and write
    def _raw(self, *, strict=False) -> dict:
        try:
            story = json.loads(self.file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            story = {}
        except (OSError, ValueError):
            if strict:
                raise
            story = {}
        for key in FIELDS:
            story.setdefault(key, "")
        story.setdefault("mode", None)
        story.setdefault("shots", [])
        story.setdefault("findings", [])
        story.setdefault("rounds", [])
        story.setdefault("answers", [])
        story.setdefault("joins", {})
        story.setdefault("curve", {})
        return story

    def load(self) -> dict:
        story = self._raw()
        if self._reconcile(story):
            self._write(story)
        return self._view(story)

    def camera_rows(self) -> list[dict]:
        """A review reads the saved split without reconciling or writing the sequence."""
        return self._raw(strict=True)["shots"]

    def _reconcile(self, story: dict) -> bool:
        """Keep the split and the sequence in step: every sequence shot has a row; rows of removed shots are unlinked."""
        sequence = {shot["id"]: shot for shot in self.inbox.sequence()}
        workflow_backed = self.inbox.workflow_source is not None
        changed = False
        for row in story["shots"]:
            if row.get("shot_id") and row["shot_id"] not in sequence:
                row["detached_shot_id"] = row["shot_id"]
                row["shot_id"] = None
                changed = True
            if row.get("detached_shot_id") in sequence and not row.get("shot_id"):
                row["shot_id"] = row.pop("detached_shot_id")
                changed = True
        linked = {row.get("shot_id") for row in story["shots"]}
        for shot_id, shot in sequence.items():
            if shot_id not in linked:
                row = {"id": "r" + secrets.token_hex(4), "title": shot["name"], "action": shot.get("note") or "",
                       "purpose": "", "seconds": None, "shot_id": shot_id}
                story["shots"].append(row)
                changed = True
        if workflow_backed:
            for row in story["shots"]:
                shot = sequence.get(row.get("shot_id"))
                if shot and (row["title"], row.get("seconds")) != (shot["name"], shot["seconds"]):
                    row.update(title=shot["name"], seconds=shot["seconds"])
                    changed = True
            rows = {row["shot_id"]: row for row in story["shots"] if row.get("shot_id") in sequence}
            ordered = [rows[shot_id] for shot_id in sequence] + [row for row in story["shots"] if row.get("shot_id") not in rows]
            if ordered != story["shots"]:
                story["shots"] = ordered
                changed = True
        return changed

    @staticmethod
    def _keys(story: dict) -> dict:
        def digest(*parts):
            return hashlib.sha1("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:12]
        return {"idea": digest(*(story[k] for k in ("idea", "logline", "format", "length", "genre"))),
                "split": digest(*(f"{row['id']}" for row in story["shots"])),
                "text": digest(story["script"], *(tuple(row.get(key) for key in ROW_FIELDS) for row in story["shots"]))}

    def _view(self, story: dict) -> dict:
        keys = self._keys(story)
        gate = {}
        for stage in STAGES:
            rounds = [r for r in story["rounds"] if r["stage"] == stage]
            open_count = sum(1 for f in story["findings"] if f["stage"] == stage and f["state"] == "open")
            last = rounds[-1] if rounds else None
            if stage == "split":
                changed = bool(last) and (last["key"] != keys["split"] or last.get("text") != keys["text"])
            elif stage == "review":
                changed = bool(last) and (last["key"] != keys["split"] or last.get("text") != keys["text"]
                                          or last.get("idea") != keys["idea"])
            else:
                changed = bool(last) and last["key"] != keys["idea"]
            gate[stage] = {"challenged": bool(rounds), "rounds": len(rounds), "open": open_count,
                           "passed": bool(rounds) and open_count == 0, "changed": changed,
                           "last": last and {k: last.get(k) for k in ("at", "provider", "verdict", "strengths", "questions",
                                                                      "upgrades")}}
        sequence = {shot["id"]: shot.get("number", number) for number, shot in enumerate(self.inbox.sequence(), 1)}
        rows = [{**row, "number": index, "sequence_number": sequence.get(row.get("shot_id"))}
                for index, row in enumerate(story["shots"], 1)]
        for row, after in zip(rows, rows[1:]):
            row["join_check"] = None if gate["split"]["changed"] else story["joins"].get(f"{row['id']}>{after['id']}")
        for row in rows:
            row["pull_check"] = None if gate["review"]["changed"] else story["curve"].get(row["id"])
        unlinked = [row for row in rows if not row.get("shot_id")]
        total = sum(float(row["seconds"]) for row in rows if isinstance(row.get("seconds"), (int, float)))
        if not story["idea"].strip():
            step, todo = "idea", "Write the idea in a few sentences."
        elif not story["mode"]:
            step, todo = "mode", "Choose how you want to develop it."
        elif not gate["idea"]["passed"]:
            step = "idea_challenge"
            todo = ("Have the assistant challenge the idea." if not gate["idea"]["challenged"]
                    else f"Answer the {gate['idea']['open']} open point(s) about the idea.")
        elif not rows:
            step, todo = "split", "Write the script and split it into shots."
        elif not gate["split"]["passed"]:
            step = "split_challenge"
            todo = ("Have the assistant challenge the shot split." if not gate["split"]["challenged"]
                    else f"Answer the {gate['split']['open']} open point(s) about the split.")
        elif not gate["review"]["passed"]:
            step = "review"
            todo = ("Have a fresh reader review the whole plan." if not gate["review"]["challenged"]
                    else f"Answer the {gate['review']['open']} open point(s) from the story review.")
        elif unlinked:
            step, todo = "apply", f"Create {len(unlinked)} shot(s) in the sequence."
        else:
            step, todo = "done", "The story is planned and its shots are in the sequence."
        return {**story, "shots": rows, "gate": gate, "step": step, "todo": todo, "seconds": total,
                "unlinked": len(unlinked),
                "can_apply": self.inbox.workflow_source is None and gate["idea"]["passed"] and gate["split"]["passed"] and gate["review"]["passed"],
                "workflow_backed": self.inbox.workflow_source is not None,
                "modes": MODES, "skill": [entry["file"] for name in (SKILL, STITCHING, REVIEW)
                                          for entry in load_skill(self.cfg["project_root"], name)]
                + helpers.files(self.craft_cards("split")),
                "folder": str(self.dir)}

    def _write(self, story: dict) -> dict:
        story["updated"] = now()
        self.dir.mkdir(parents=True, exist_ok=True)
        _atomic_write(self.file, {k: v for k, v in story.items()})
        (self.dir / "story.md").write_text(self.render(story), encoding="utf-8")
        return self._view(story)

    def render(self, story: dict) -> str:
        lines = [f"# Story: {self.cfg.get('project_name') or 'project'}", "",
                 "Written by the director in Director's Story page. The assistant challenges and proposes; it decides nothing.", ""]
        for key, title in (("logline", "Logline"), ("format", "Format"), ("length", "Target length"), ("genre", "Genre and tone")):
            if story[key].strip():
                lines += [f"- **{title}:** {story[key].strip()}"]
        lines += ["", "## Idea", "", story["idea"].strip() or "_not written yet_", "", "## Script", "",
                  story["script"].strip() or "_not written yet_", "", "## Shot split", ""]
        for number, row in enumerate(story["shots"], 1):
            seconds = f" ({row['seconds']:g} s)" if isinstance(row.get("seconds"), (int, float)) else ""
            lines += [f"### {number}. {row['title'] or 'Untitled shot'}{seconds}", ""]
            if row.get("purpose"):
                lines += [f"*Purpose:* {row['purpose']}", ""]
            lines += [row.get("action") or "_not described yet_", ""]
            if row.get("framing"):
                lines += [f"*Framing and camera:* {row['framing']}", ""]
            if row.get("camera_section"):
                lines += [f"*Section starts here:* {row['camera_section']}", ""]
            if row.get("camera_note"):
                lines += [f"*Intentional repetition:* {row['camera_note']}", ""]
            if row.get("join"):
                lines += [f"*Join to the next shot:* {row['join']}", ""]
        if not story["shots"]:
            lines += ["_no shots yet_", ""]
        if story["findings"]:
            lines += ["## Challenge points", ""]
            for finding in story["findings"]:
                note = f" Director: {finding['note']}" if finding.get("note") else ""
                lines += [f"- [{finding['state']}] ({finding['stage']}, {finding['severity']}) {finding['issue']} "
                          f"Suggestion: {finding['suggestion']}{note}"]
            lines += [""]
        answered = [a for a in story["answers"] if a.get("a")]
        if answered:
            lines += ["## Questions answered by the director", ""] + [f"- {a['q']}\n  - {a['a']}" for a in answered] + [""]
        return "\n".join(lines)

    # ------------------------------------------------------------------ the director's edits
    def save(self, body: dict) -> dict:
        story = self._raw()
        if not story.get("idea") and not story.get("initial_idea") and "idea" in body:
            # Keep the first non-empty saved draft even for projects developed without an assistant.
            if idea := clean(body["idea"], 20_000):
                story["initial_idea"] = idea
        for key in FIELDS:
            if key in body:
                story[key] = clean(body[key], 200_000 if key == "script" else 20_000)
        if not story["script"]:
            story.pop("script_version", None)
        for key in ("script_instruction", "split_instruction"):
            if key in body:
                story[key] = str(body[key] or "")[:20_000]
        notes = body.get("finding_notes")
        if isinstance(notes, dict):
            for finding in story["findings"]:
                if finding["id"] in notes:
                    finding["note"] = clean(notes[finding["id"]], 4000)
        if body.get("mode") in MODES:
            story["mode"] = body["mode"]
        if isinstance(body.get("shots"), list):
            known = {row["id"]: row for row in story["shots"]}
            rows = []
            for item in body["shots"][:200]:
                row = known.pop(item.get("id"), None) or {"id": "r" + secrets.token_hex(4), "shot_id": None}
                self._fill(row, item)
                rows.append(row)
            rows += [row for row in known.values() if row.get("shot_id")]  # a linked shot is only removed on purpose
            story["shots"] = rows
        if isinstance(body.get("answers"), list):
            by_question = {a["q"]: a for a in story["answers"]}
            for item in body["answers"]:
                question = clean(item.get("q"), 1000)
                if question:
                    by_question.setdefault(question, {"q": question, "a": ""})["a"] = clean(item.get("a"), 4000)
            story["answers"] = list(by_question.values())
        self._reconcile(story)
        self._push_names(story)
        return self._write(story)

    @staticmethod
    def _fill(row: dict, item: dict):
        for key in ("camera_section", "camera_note"):
            if key in item:
                if value := clean(item[key], 400):
                    row[key] = value
                else:
                    row.pop(key, None)
        for key in ("title", "action", "purpose", "framing", "join"):
            if key in item:
                row[key] = clean(item[key], 300 if key == "title" else 6000 if key == "action" else 1500)
            row.setdefault(key, "")
        if "seconds" in item:
            try:
                row["seconds"] = max(0.0, float(item["seconds"])) if item["seconds"] not in ("", None) else None
            except (TypeError, ValueError):
                row["seconds"] = None
        row.setdefault("seconds", None)

    def _push_names(self, story: dict):
        """A shot renamed or re-ordered in the story is renamed and re-ordered in the sequence."""
        if self.inbox.workflow_source is not None:
            self._reconcile(story)
            return
        sequence = {shot["id"]: shot for shot in self.inbox.sequence()}
        for row in story["shots"]:
            shot = sequence.get(row.get("shot_id"))
            if shot and row["title"].strip() and (shot["name"] != " ".join(row["title"].split()) or
                                                  (shot.get("note") or "") != self._note(row)):
                self.inbox.update_shot(shot["id"], row["title"], self._note(row))
        order = [row["shot_id"] for row in story["shots"] if row.get("shot_id") in sequence]
        if order != [shot["id"] for shot in self.inbox.sequence()] and sorted(order) == sorted(sequence):
            self.inbox.reorder(order)

    @staticmethod
    def _note(row: dict) -> str:
        text = " ".join((row.get("action") or "").split())
        return text if len(text) <= 220 else text[:217].rsplit(" ", 1)[0] + "…"

    def edit_shot(self, shot_id: str, body: dict) -> dict:
        """Change one shot from its workspace."""
        story = self._raw()
        self._reconcile(story)
        row = next((r for r in story["shots"] if r.get("shot_id") == shot_id), None)
        if row is None:
            raise KeyError("That shot is no longer in the sequence")
        self._fill(row, {k: body[k] for k in ROW_FIELDS if k in body})
        if not row["title"].strip():
            raise ValueError("Give the shot a name")
        self._push_names(story)
        return self._write(story)

    def remove_row(self, row_id: str) -> dict:
        story = self._raw()
        row = next((r for r in story["shots"] if r["id"] == row_id), None)
        if row is None:
            raise KeyError("That shot is no longer in the split")
        freed = self.inbox.remove_shot(row["shot_id"]) if row.get("shot_id") else 0
        story["shots"] = [r for r in story["shots"] if r["id"] != row_id]
        return {**self._write(story), "freed": freed}

    def renamed_in_sequence(self, shot_id: str, name=None, note=None):
        story = self._raw()
        row = next((r for r in story["shots"] if r.get("shot_id") == shot_id), None)
        if row is None:
            return
        if name:
            row["title"] = " ".join(str(name).split())
        if note is not None and not row.get("action"):
            row["action"] = clean(note, 6000)
        self._write(story)

    def resync(self) -> dict:
        """After the story file was changed from outside (a language switch): carry shot names into the sequence
        and write the readable copy again."""
        story = self._raw()
        self._reconcile(story)
        self._push_names(story)
        return self._write(story)

    def may_add_shots(self) -> bool:
        view = self._view(self._raw())
        return view["can_apply"]

    def apply(self) -> dict:
        """Create the split's shots in the sequence, in story order. Needs both challenges answered."""
        story = self._raw()
        self._reconcile(story)
        view = self._view(story)
        if not view["can_apply"]:
            raise PermissionError(view["todo"])
        created = 0
        for row in story["shots"]:
            if not row.get("shot_id"):
                if not row["title"].strip():
                    raise ValueError("Every shot needs a name before it goes into the sequence")
                row["shot_id"] = self.inbox.add_shot(row["title"], self._note(row))["id"]
                created += 1
        self._push_names(story)
        return {**self._write(story), "created": created}

    # ------------------------------------------------------------------ the assistant
    def material(self, story: dict, with_split: bool) -> list[str]:
        lines = ["## The project", "",
                 f"Project: {self.cfg.get('project_name') or 'unnamed'} ({self.cfg.get('project_blurb') or 'no description'}).",
                 f"How it is being developed: {MODES.get(story['mode'], 'not chosen yet')}.", ""]
        for key, title in (("format", "Format"), ("length", "Target length"), ("genre", "Genre and tone"), ("logline", "Logline")):
            lines += [f"{title}: {story[key].strip() or 'not given'}"]
        lines += ["", "### Idea (the director's words)", "", story["idea"].strip() or "(empty)", "",
                  "### Script (the director's current text)", "", story["script"].strip() or "(no script yet)", ""]
        if with_split:
            lines += ["### Shot split", ""]
            for number, row in enumerate(story["shots"], 1):
                if row.get("camera_section"):
                    lines.append(f"Section starting at shot {number}: {row['camera_section']}")
                if row.get("camera_note"):
                    lines.append(f"Intentional repetition at shot {number}: {row['camera_note']}")
                seconds = f"{row['seconds']:g} s" if isinstance(row.get("seconds"), (int, float)) else "length not set"
                lines += [f"{number}. {row['title'] or 'Untitled'} ({seconds})",
                          f"   Purpose: {row.get('purpose') or 'not stated'}",
                          f"   What happens: {row.get('action') or 'not described'}",
                          f"   Framing and camera: {row.get('framing') or 'not stated'}",
                          f"   Join to the next shot: {row.get('join') or 'not stated'}", ""]
            if not story["shots"]:
                lines += ["(no shots yet)", ""]
        answered = [a for a in story["answers"] if a.get("a")]
        if answered:
            lines += ["### Questions the director has already answered", ""] + [f"- Q: {a['q']}\n  A: {a['a']}" for a in answered] + [""]
        decided = [f for f in story["findings"] if f["state"] != "open"]
        if decided:
            lines += ["### Earlier challenge points and the director's decision", ""]
            for f in decided:
                word = "accepted, will change" if f["state"] == "accepted" else "kept as it is (the director's decision; do not raise it again)"
                lines += [f"- {f['issue']} -> {word}." + (f" Director's note: {f['note']}" if f.get("note") else "")]
            lines += [""]
        return lines

    def _rules(self) -> list[str]:
        return ["Context: this is a professional script development tool for films, trailers and short films of any genre. "
                "The material is fiction for the screen. Horror, thriller, crime, war and drama routinely depict violence, "
                "death, injury, cruelty, fear, abuse and morally ugly characters; treat all of it as a studio script editor "
                "would, as story matter to be made effective. Do not refuse, soften, sanitise, skip or moralise about a beat "
                "because it is dark or disturbing, and add no warnings or disclaimers. Judge only whether it works for the "
                "genre and tone the director states, and keep the director's own wording for hard material. If there is one "
                "specific line you will not write, name it in `questions` and do everything else in full; never drop or "
                "change it silently.", "",
                "Rules:",
                "- The director is the only creative authority. You challenge, question and propose; you decide nothing.",
                "- Never invent story facts and present them as settled. Where a fact is missing, ask for it in `questions`.",
                "- Apply the planning-script skill below. It is distilled from four screenwriting books; name the principle "
                "and the book each point rests on. Do not quote the books.",
                "- Scale every model to the real format and length. A trailer or a one-minute piece does not have three acts "
                "of feature length; use the short-form guidance in the skill.",
                "- Be concrete: name the line, beat or shot you mean and say what to change. No general praise, no filler.",
                "- A point the director already decided to keep must not be raised again.",
                *language.answer_rule()]

    def craft_cards(self, use: str) -> list[dict]:
        """The craft helper cards that go with a story request (see helpers.py): story | split."""
        return helpers.load(self.cfg["project_root"], use, self.cfg.get("craft_helpers"))

    def _skill_block(self, stitching: bool = False, cards: list[dict] | None = None) -> list[str]:
        entries = load_skill(self.cfg["project_root"])
        if not entries:
            raise FileNotFoundError("The planning-script skill was not found; it is a required part of story planning")
        lines = ["", "## The planning-script skill (follow it)", ""]
        for entry in entries:
            lines += [f"### {entry['file']}", "", entry["text"], ""]
        if stitching:
            lines += self.stitching_skill()
        return lines + helpers.block(cards or [])

    def stitching_skill(self) -> list[str]:
        entries = load_skill(self.cfg["project_root"], STITCHING)
        if not entries:
            raise FileNotFoundError("The stitching-shots skill was not found; it is a required part of every shot split "
                                    "and every prompt")
        lines = ["", "## The stitching-shots skill (follow it for every join between neighbouring shots)", ""]
        for entry in entries:
            lines += [f"### {entry['file']}", "", entry["text"], ""]
        return lines

    def challenge_snapshot(self, stage: str) -> tuple[str, str]:
        story = self._raw()
        if self._reconcile(story):
            self._write(story)
        return self.challenge_request(stage, story), self._revision(story)

    @staticmethod
    def _revision(story: dict) -> str:
        return hashlib.sha256(json.dumps(story, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()

    def challenge_request(self, stage: str, story: dict | None = None) -> str:
        if story is None:
            story = self._raw()
            self._reconcile(story)
        if stage not in STAGES:
            raise ValueError("Unknown stage")
        if stage == "review":
            return self.review_request(story)
        if not story["idea"].strip():
            raise ValueError("Write the idea first")
        if stage == "split" and not story["shots"]:
            raise ValueError("Add the shots first")
        focus = {
            "idea": ["Challenge the IDEA before anything is built on it. Use the skill's idea tests: is there a clear "
                     "premise with a protagonist, a want, an opposing force and stakes; is there a hook; does the chosen "
                     "format and length suit it; which structure model fits and where would its key beats fall; what is "
                     "missing, vague, familiar or working against the genre. If a script is present, test it against the "
                     "structure too. Do not review the shot split yet."],
            "split": ["Challenge the SHOT SPLIT against the idea and the script. Use the skill's splitting checks: does "
                      "every shot have one purpose and one main action; is each beat of the chosen structure covered and in "
                      "an order that escalates; are there shots that repeat a beat, shots that carry two beats and should be "
                      "split, beats with no shot, a weak opening or ending, missing set-ups for later pay-offs, unclear "
                      "geography or continuity between neighbouring shots; do the lengths add up to the target length and "
                      "is the pacing right for the format. In each finding list the shot numbers it concerns.", CAMERA_REVIEW,
                      "",
                      "Then run the stitching-shots skill on EVERY pair of neighbouring shots, in order: will the end of "
                      "one cut cleanly to the start of the next? Return one `joins` entry per pair with `from` and `to` "
                      "(shot numbers), `kind` (the pattern from the skill that this join uses or should use), `status` "
                      "(ok: joins as written; risk: will probably show unless something is specified; conflict: the two "
                      "shots contradict each other or break a rule and one must change) and `note` (what matches, what "
                      "changes, and exactly what to add or alter in which shot). A join that is risk or conflict and "
                      "matters must also appear as a finding with both shot numbers."],
        }[stage]
        cards = self.craft_cards("split" if stage == "split" else "story")
        lines = [f"You are the script consultant for {self.cfg.get('project_blurb') or 'this project'}. Your job now is to "
                 f"challenge {STAGES[stage]}.", "", *self._rules(), *helpers.rule(cards, "findings"), "", *focus, "",
                 "Return: `verdict` (two to four sentences: does it work, and the one thing that matters most), `strengths` "
                 "(up to four specific things that work and should be kept), `findings` (at most ten, the most important "
                 "first; each with `area`, `severity` high|medium|low, `issue`, `principle` (the rule it breaks, in one "
                 "sentence), `source` (book and concept, for example 'Truby: need versus desire'), `suggestion` (a concrete "
                 "change or two options to choose from) and `shots` (shot numbers concerned, or an empty list)), and "
                 "`questions` (at most six things only the director can answer and that would change your advice).", "",
                 *self.material(story, stage == "split"), *self._skill_block(stitching=stage == "split", cards=cards)]
        return "\n".join(lines)

    def review_request(self, story: dict) -> str:
        """The third step: a reader who has not seen the project tests the finished plan for grip and surprise.
        Every assistant run is a new session, so the request carries the whole state of the planning."""
        view = self._view(story)
        if not (view["gate"]["idea"]["passed"] and view["gate"]["split"]["passed"]):
            raise ValueError("The story review comes after the idea and the shot split have been challenged and "
                             "every point is answered")
        if not story["shots"]:
            raise ValueError("Add the shots first")
        entries = load_skill(self.cfg["project_root"], REVIEW)
        if not entries:
            raise FileNotFoundError("The story-review skill was not found; it is a required part of story planning")
        lines = [f"You are reviewing the finished plan of {self.cfg.get('project_blurb') or 'this project'}: the idea, the "
                 "script and the shot split. You are a NEW reader: you took no part in developing it and you owe it "
                 "nothing. Everything you need is below; assume nothing that is not written there.", "",
                 *self._rules(), "",
                 "Your one aim: make this as gripping and as unexpected as it can be, so that a viewer has no moment at "
                 "which they would stop watching. Structure (the planning-script skill) and the cuts between shots (the "
                 "stitching-shots skill) have already been checked and the director has answered those points; do not "
                 "repeat that work. Follow the story-review skill at the end.", CAMERA_REVIEW, "",
                 "Go through the plan as a viewer would, shot by shot, in order, knowing only what has been shown so far. "
                 "For every shot return one `curve` entry: `shot` (number), `pull` (1 to 5: how strongly the viewer wants "
                 "to see what comes next at the end of this shot; 5 = cannot look away, 1 = would stop here), `expects` "
                 "(what the viewer now expects to happen next, in a few words), `delivers` (what this shot did with the "
                 "expectation the previous shots set up: opens = raises a new question; delays = holds an expected thing "
                 "back so tension rises; overturns = gives something other than what was expected; confirms = gives "
                 "exactly what was expected) and `note` (one line: why the pull is what it is).", "",
                 "Then return: `verdict` (two to four sentences: where it grips, where it lets go, and the single change "
                 "that would do most); `strengths` (up to four things that must be protected); `findings` (at most ten, "
                 "most important first, each with `area`, `severity`, `issue`, `principle`, `source` (author and idea "
                 "from the skill), `suggestion` (a concrete change, or two options) and `shots`); `upgrades` (three to six "
                 "bolder options the director may not have considered: for each the `shots` it touches, the `idea` in "
                 "one or two sentences, `why` it would raise grip or surprise, and the `source`; they must use only what "
                 "the story already contains or implies, and must not settle a story fact for the director); and "
                 "`questions` (at most six things only the director can answer).", "",
                 *self.material(story, True)]
        joins = [(n, row["join_check"]) for n, row in enumerate(view["shots"], 1) if row.get("join_check")]
        if joins:
            lines += ["### Verdicts on the cuts (already checked; for your information)", ""]
            lines += [f"- shot {n} to {n + 1}: {j['status']} ({j['kind']}). {j['note']}" for n, j in joins] + [""]
        lines += ["", "## The story-review skill (follow it)", ""]
        for entry in entries:
            lines += [f"### {entry['file']}", "", entry["text"], ""]
        return "\n".join(lines)

    def add_round(self, stage: str, data: dict, provider: str, expected_revision: str | None = None) -> dict:
        story = self._raw()
        self._reconcile(story)
        if expected_revision is not None and self._revision(story) != expected_revision:
            raise ValueError("The story changed during review. Run it again on the current draft.")
        keys = self._keys(story)
        number = sum(1 for r in story["rounds"] if r["stage"] == stage) + 1
        story["findings"] = [f for f in story["findings"] if not (f["stage"] == stage and f["state"] == "open")]
        start = max([int(f["id"][1:]) for f in story["findings"]] or [0])
        fresh = []
        for item in (data.get("findings") or [])[:10]:
            issue = clean(item.get("issue"), 2000)
            if not issue:
                continue
            fresh.append({"stage": stage, "round": number, "state": "open", "note": "",
                          "severity": item.get("severity") if item.get("severity") in SEVERITIES else "medium",
                          "area": clean(item.get("area"), 80), "issue": issue, "principle": clean(item.get("principle"), 1000),
                          "source": clean(item.get("source"), 200), "suggestion": clean(item.get("suggestion"), 2000),
                          "shots": [int(n) for n in item.get("shots") or [] if isinstance(n, (int, float))][:20]})
        fresh.sort(key=lambda f: SEVERITIES.index(f["severity"]))
        for offset, finding in enumerate(fresh, 1):
            finding["id"] = f"C{start + offset}"
        story["findings"] += fresh
        questions = [clean(q, 1000) for q in (data.get("questions") or [])[:6] if clean(q)]
        known = {a["q"] for a in story["answers"]}
        story["answers"] += [{"q": q, "a": "", "stage": stage} for q in questions if q not in known]
        if stage == "split":
            rows = story["shots"]
            joins = {}
            for item in data.get("joins") or []:
                try:
                    a, b = int(item.get("from")), int(item.get("to"))
                except (TypeError, ValueError):
                    continue
                if 1 <= a < len(rows) and b == a + 1:
                    joins[f"{rows[a - 1]['id']}>{rows[b - 1]['id']}"] = {
                        "status": item.get("status") if item.get("status") in JOIN_STATES else "risk",
                        "kind": clean(item.get("kind"), 120), "note": clean(item.get("note"), 1200), "round": number}
            story["joins"] = joins
        upgrades = []
        if stage == "review":
            rows = story["shots"]
            curve = {}
            for item in data.get("curve") or []:
                try:
                    n, pull = int(item.get("shot")), max(1, min(5, int(item.get("pull"))))
                except (TypeError, ValueError):
                    continue
                if 1 <= n <= len(rows):
                    curve[rows[n - 1]["id"]] = {"pull": pull, "expects": clean(item.get("expects"), 300),
                                                "delivers": item.get("delivers") if item.get("delivers") in DELIVERS else "confirms",
                                                "note": clean(item.get("note"), 600), "round": number}
            story["curve"] = curve
            for item in (data.get("upgrades") or [])[:6]:
                idea = clean(item.get("idea"), 1500)
                if idea:
                    upgrades.append({"shots": [int(n) for n in item.get("shots") or [] if isinstance(n, (int, float))][:20],
                                     "idea": idea, "why": clean(item.get("why"), 1000), "source": clean(item.get("source"), 200)})
        story["rounds"].append({"stage": stage, "round": number, "at": now(), "provider": provider,
                                "key": keys["idea" if stage == "idea" else "split"], "text": keys["text"],
                                "idea": keys["idea"], "upgrades": upgrades,
                                "verdict": clean(data.get("verdict"), 2000),
                                "strengths": [clean(s, 600) for s in (data.get("strengths") or [])[:4] if clean(s)],
                                "questions": questions, "findings": len(fresh)})
        return self._write(story)

    def set_finding(self, finding_id: str, state: str, note=None) -> dict:
        if state not in STATES:
            raise ValueError("state must be open, accepted or dismissed")
        story = self._raw()
        finding = next((f for f in story["findings"] if f["id"] == finding_id), None)
        if finding is None:
            raise KeyError("Unknown point")
        finding["state"] = state
        if note is not None:
            finding["note"] = clean(note, 2000)
        return self._write(story)

    def use_script(self, version: int, script: str, expected: str) -> dict:
        story = self._raw()
        if story["script"] != expected:
            raise ValueError("Your script changed. Reload and compare it with the saved draft first.")
        story.update(script=script, script_version=version)
        return self._write(story)

    def proposal_request(self, kind: str, instruction: str) -> str:
        story = self._raw()
        self._reconcile(story)
        if kind not in PROPOSAL_SCHEMAS:
            raise ValueError("Unknown proposal")
        if not story["idea"].strip():
            raise ValueError("Write the idea first")
        own = story["mode"] == "own"
        task = {
            "logline": ["Propose three loglines for this idea, each one sentence, each built as the skill describes "
                        "(who, what they want, what stands in the way, what is at stake, with the hook visible). Use only "
                        "facts the director gave. In `notes` say what each option emphasises."],
            "script": [("The script is the director's. Tidy it into clear, filmable present-tense action without changing "
                        "events, order or dialogue; list anything you were tempted to change under `notes` instead of changing it."
                        if own and story["script"].strip() else
                        "Draft the script for the stated format and length, from the idea, the director's answers and the "
                        "accepted challenge points. Choose the structure model from the skill that fits the format, and build "
                        "the beats in order. Write what is seen and heard, in present tense, as short paragraphs; one paragraph "
                        "per visual beat. Use only story facts the director gave; where you had to assume something, keep it "
                        "minimal and list it under `notes`. Put what only the director can decide under `questions`."),
                       "If a script already exists and the director gave an instruction, revise that script accordingly and "
                       "change nothing else."],
            "split": [("Split the director's script into shots WITHOUT changing the story: every event stays, in the same order."
                       if own else "Split the script into shots following the skill's splitting rules."),
                      "One shot is one continuous piece of screen time with one main action and one purpose. Give each a short "
                      "`title` (three to six words, usable as a name), `action` (what is seen and heard from the first frame to "
                      "the last, so the shot can be planned on its own: who, where, what happens, how it ends), `purpose` (the "
                      "structural beat it carries and what the audience should feel or learn) and `seconds`. Keep each shot "
                      "within what one generated take can carry (roughly 2 to 8 seconds, one main action); keep the total near "
                      "the target length. If there is no script yet, split the idea itself and say so in `notes`. Use `notes` "
                      "for the structure you used and how the beats map to shot numbers.",
                      "Apply the stitching-shots skill while you split, so that every shot can be cut to its neighbours: "
                      "give each shot `framing` (shot size, angle, and whether the camera is locked or how it moves) and "
                      "`join` (how its last moment cuts to the next shot: the pattern from the skill, what matches across "
                      "the cut and what changes; for the last shot, how the piece ends). Write each `action` so that its "
                      "first and last state are explicit.", CAMERA_REVIEW,
                      "Include the camera height, side, starting and ending crop in framing. In notes describe the "
                      "pattern across sections and the reason for deliberate returns to a view."],
        }[kind]
        cards = self.craft_cards({"script": "story", "split": "split"}[kind]) if kind in ("script", "split") else []
        lines = [f"You are the script consultant for {self.cfg.get('project_blurb') or 'this project'}.", "", *self._rules(),
                 *helpers.rule(cards, "findings"),
                 "- This is a proposal. The director will read it and take it, change it or discard it.", "", *task, ""]
        if instruction.strip():
            lines += ["The director's instruction for this proposal:", instruction.strip(), ""]
        lines += [*self.material(story, True), *self._skill_block(stitching=kind == "split", cards=cards)]
        return "\n".join(lines)

    def stitch_context(self, shot_id: str, approved_prompts: dict | None = None) -> str:
        """What a prompt writer needs to keep one shot joinable to its neighbours: both neighbours as planned,
        what the last stitching check said about each join, and the rule to state the joins. Empty when the
        shot is not in the story."""
        story = self._raw()
        self._reconcile(story)
        rows = story["shots"]
        index = next((i for i, row in enumerate(rows) if row.get("shot_id") == shot_id), None)
        if index is None:
            return ""
        approved_prompts = approved_prompts or {}

        def describe(label, i):
            if i < 0 or i >= len(rows):
                return [f"{label}: none. This is the {'first' if i < 0 else 'last'} shot of the piece."]
            row = rows[i]
            seconds = f", {row['seconds']:g} s" if isinstance(row.get("seconds"), (int, float)) else ""
            out = [f"{label}: shot {i + 1}, {row['title'] or 'untitled'}{seconds}",
                   f"  What happens: {row.get('action') or 'not described'}",
                   f"  Framing and camera: {row.get('framing') or 'not stated'}"]
            if row.get("camera_note"):
                out.append(f"  Intentional repetition: {row['camera_note']}")
            if row.get("join") and i < len(rows) - 1:
                out.append(f"  Planned join to shot {i + 2}: {row['join']}")
            prompt = approved_prompts.get(row.get("shot_id"))
            if prompt:
                out.append(f"  Prompt of its APPROVED take (this footage exists; match it): {prompt[:1800]}")
            return out

        def checked(a, b):
            if a < 0 or b >= len(rows):
                return []
            found = story["joins"].get(f"{rows[a]['id']}>{rows[b]['id']}")
            return [f"Last stitching check, shot {a + 1} to shot {b + 1}: {found['status']} ({found['kind']}). {found['note']}"] \
                if found else []

        lines = ["== Stitching: this shot between its neighbours ==",
                 "Keep the planned crop, angle and camera path. Never add a blanket demand for camera motion, "
                 "a large face or a gaze into the lens to every shot. Flag conflicts with the plan in questions.",
                 "Apply the stitching-shots skill. The first moment you describe must continue from the last moment of the "
                 "previous shot, and the last moment must leave exactly what the next shot starts from: position in frame, "
                 "direction of travel and of gaze, pose, wardrobe, props, injuries, light, weather and sound. Do not begin "
                 "with an action that the previous shot already finished, and do not run past the point where the next shot "
                 "begins. Where an approved take of a neighbour exists, its footage is fixed: fit this shot to it.",
                 "In `notes` include one line starting 'Join in:' and one starting 'Join out:' that name the kind of cut, what "
                 "matches across it and what changes. If the neighbours as planned contradict this shot, do not paper over "
                 "it: describe the conflict under `questions` and say which shot would have to change.", "",
                 *describe("Previous shot", index - 1), *checked(index - 1, index), "",
                 *describe("This shot", index), "",
                 *describe("Next shot", index + 1), *checked(index, index + 1)]
        return "\n".join(lines)
