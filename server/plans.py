"""Shot plans: the interview answers for a sequence shot, its dependencies in the shared asset library,
the plan file, and the findings of the two-reviewer plan review.

The same question bank drives the shot-planning skill and Director's Plan shot screen. Plans are written to
shot_plans/<folder>/plan.md in the layout the shot-planning-review skill reads.
"""
from __future__ import annotations

import json
import hashlib
import re
from datetime import datetime
from pathlib import Path

import helpers
import language
from store import _atomic_write

SEVERITIES = ("high", "medium", "low")
STATES = ("open", "fixed", "dismissed")
REVIEW_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["findings"],
    "properties": {"findings": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["severity", "section", "issue", "fix", "needs_director"],
        "properties": {"severity": {"type": "string", "enum": list(SEVERITIES)}, "section": {"type": "string"},
                       "issue": {"type": "string"}, "fix": {"type": "string"},
                       "needs_director": {"type": "boolean"}}}}},
}
VERIFY_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["results"],
    "properties": {"results": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["id", "resolved", "comment"],
        "properties": {"id": {"type": "string"}, "resolved": {"type": "boolean"}, "comment": {"type": "string"}}}}},
}
BRIEFS = {
    "main": (
        "You are reviewer 1: the main scenario. Walk the shot as written, second by second, and ask whether it can "
        "be generated and cut as described.\n"
        "- Is there a clear starting state, one primary action, and an ending state the next shot can start from?\n"
        "- Does the action fit the duration? Is anything expected to happen that the plan gives no time for?\n"
        "- Is every character given a visible description and a library asset that shows the needed angle and state?\n"
        "- Is the camera fully stated: size, angle, movement or locked, start and end composition?\n"
        "- Is dialogue exact, with a speaker? Is sound stated without invented cues?\n"
        "- Do the first and last frame agree with the action between them?\n"
        "- Does the model choice fit the number and kind of reference images?\n"
        "- Does it follow the project rules: one action, the duration limit, no invented story, continuity with "
        "the neighbouring shots?"),
    "edge": (
        "You are reviewer 2: edge cases and gaps. Assume the main line is fine and look for what is missing or "
        "will break.\n"
        "- Views the shot needs that no asset shows: a reverse angle, a back or profile view, a hand or prop close up.\n"
        "- Moments where identity is hard to hold: a face that turns away, is small in frame, is occluded, or "
        "changes state.\n"
        "- Conflicts between an image and the text, such as an end frame showing something the action never reaches.\n"
        "- Things video models commonly get wrong here: hands on objects, text in frame, doors, vehicles, several "
        "people touching, fast motion, a sudden appearance.\n"
        "- Ambiguous wording a model could read two ways; camera movement confused with character movement.\n"
        "- Continuity traps: screen direction, light, wardrobe, props, and what the next shot assumes.\n"
        "- Undecided story facts presented as decided; open questions that are not listed.\n"
        "- Sound: an action that makes a sound the plan never mentions, or a planned sound with no visible source."),
}


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _section(text: str, number: str) -> str:
    match = re.search(rf"^## {re.escape(number)}\..*?(?=^## \d+\.|\Z)", text, re.S | re.M)
    return match.group(0).strip() if match else ""


class ShotPlans:
    def __init__(self, cfg, inbox, shelf):
        self.cfg, self.inbox, self.shelf = cfg, inbox, shelf
        self.root = Path(cfg["project_root"])
        self.dir = self.root / "shot_plans"

    # ------------------------------------------------------------------ sources
    def library(self) -> dict:
        try:
            return json.loads((self.root / "reference_images" / "REFERENCE_LIBRARY.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _exists(self, rel) -> bool:
        return bool(rel) and (self.root / rel).is_file()

    def bank(self) -> dict:
        """The question bank with library-driven options filled in."""
        candidates = [self.root / folder / "skills" / "shot-planning" / "references" / "questions.json"
                      for folder in (".claude", ".agents")]
        candidates.append(Path(__file__).resolve().parent.parent / "defaults" / "questions.json")  # shipped with Director
        path = next((p for p in candidates if p.is_file()), None)
        if path is None:
            raise FileNotFoundError("The shot-planning question bank (questions.json) was not found")
        bank = json.loads(path.read_text(encoding="utf-8"))
        library = self.library()
        characters = [{"label": name, "hint": f"{entry.get('status', '?')} · {entry.get('role', '')}"[:160],
                       "missing": not self._exists(entry.get("path"))}
                      for name, entry in (library.get("characters") or {}).items()]
        locations = []
        for key, entry in (library.get("locations") or {}).items():
            views = entry.get("views") or {}
            have = [name for name, view in views.items() if self._exists(view.get("path"))]
            locations.append({"label": entry.get("name", key), "key": key,
                              "hint": f"views on file: {', '.join(have) or 'none'}; {len(views) - len(have)} still missing"})
        for topic in bank["topics"]:
            for question in topic["questions"]:
                if question.get("source") == "characters":
                    question["options"] = characters
                elif question.get("source") == "locations":
                    question["options"] = locations
        return bank

    # ------------------------------------------------------------------ storage
    def _shot(self, shot_id: str) -> dict:
        shot = next((s for s in self.inbox.sequence() if s["id"] == shot_id), None)
        if shot is None:
            raise KeyError("That shot is no longer in the sequence")
        return shot

    def folder(self, shot_id: str, create=False) -> Path:
        shot = self._shot(shot_id)
        if self.inbox.workflow_source is not None:
            return self.dir / shot_id
        if not shot.get("plan_dir"):
            if not create:
                return self.dir / f"{self.inbox.slug(shot['name'])}_{shot_id}"
            shot["plan_dir"] = f"{self.inbox.slug(shot['name'])}_{shot_id}"
            self.inbox.db.save()
        return self.dir / shot["plan_dir"]

    def load(self, shot_id: str) -> dict:
        shot = self.inbox.sequence_shot(shot_id)
        path = self.folder(shot_id) / "plan.json"
        try:
            plan = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            plan = {"answers": {}, "model": None, "status": "draft", "findings": [], "review_log": [], "started": None}
        plan.update(shot_id=shot_id, name=shot["name"], number=shot["number"])
        plan["dependencies"] = self.dependencies(plan["answers"])
        plan["suggestion"] = self.suggest_model(plan["answers"])
        plan["progress"] = self.progress(plan["answers"])
        folder = self.folder(shot_id)
        plan["plan_md"] = f"/plans/{folder.name}/plan.md" if (folder / "plan.md").is_file() else None
        return plan

    def save(self, shot_id: str, answers=None, model=None) -> dict:
        plan = self.load(shot_id)
        if answers is not None:
            if not isinstance(answers, dict):
                raise ValueError("answers must map question ids to answers")
            clean = {}
            for key, value in answers.items():
                if not isinstance(value, dict):
                    continue
                choice = [str(c) for c in value.get("choice") or [] if str(c).strip()][:12]
                clean[str(key)] = {"choice": choice, "text": str(value.get("text") or "").strip()[:4000],
                                   "image": value.get("image") or None}
            plan["answers"] = clean
        if model is not None:
            if model not in ("", "LTX", "MiniMax"):
                raise ValueError("Model must be LTX or MiniMax")
            plan["model"] = model or None
        plan["started"] = plan.get("started") or now()
        plan["updated"] = now()
        if plan.get("status") == "reviewed" and (answers is not None or model is not None):
            plan["status"] = "draft"  # the plan changed after its review
            plan["reviewed_content"] = None
        return self._write(shot_id, plan)

    def _write(self, shot_id: str, plan: dict) -> dict:
        folder = self.folder(shot_id, create=True)
        folder.mkdir(parents=True, exist_ok=True)
        plan["dependencies"] = self.dependencies(plan["answers"])
        stored = {k: plan.get(k) for k in ("answers", "model", "status", "findings", "review_log", "started", "updated",
                                          "reviewed_content")}
        _atomic_write(folder / "plan.json", stored)
        (folder / "plan.md").write_text(self.render(shot_id, plan), encoding="utf-8")
        return self.load(shot_id)

    # ------------------------------------------------------------------ reading answers
    @staticmethod
    def answer(answers: dict, key: str) -> str:
        value = answers.get(key) or {}
        parts = [", ".join(value.get("choice") or []), value.get("text") or ""]
        if value.get("image"):
            parts.append(f"image: {value['image'].get('name')}")
        return " - ".join(p for p in parts if p)

    def progress(self, answers: dict) -> dict:
        try:
            bank = self.bank()
        except (OSError, ValueError):
            return {}
        result = {}
        for topic in bank["topics"]:
            required = [q for q in topic["questions"] if q["type"] != "image"]
            done = sum(bool(self.answer(answers, q["id"])) for q in required)
            result[topic["id"]] = {"answered": done, "of": len(required)}
        return result

    # ------------------------------------------------------------------ dependencies
    def dependencies(self, answers: dict) -> list[dict]:
        library = self.library()
        needs = []

        def add(kind, need, item, status, note=""):
            needs.append({"kind": kind, "need": need, "item": item, "status": status, "note": note})

        characters = library.get("characters") or {}
        camera = " ".join(self.answer(answers, key) for key in ("angle", "movement", "facing")).lower()
        for name in (answers.get("characters") or {}).get("choice") or []:
            entry = characters.get(name)
            if not entry:
                add("character", name, "not in the library", "missing", "Add an identity sheet for this character.")
                continue
            exists = self._exists(entry.get("path"))
            status = "ready" if exists and entry.get("status") in ("provided", "approved") else \
                "candidate" if exists else "missing"
            note = "Open the sheet and check it shows this shot's wardrobe and state."
            if any(word in camera for word in ("behind", "profile", "orbit", "back")):
                note = "The camera sees this character from behind or in profile: check the sheet has that view."
            add("character", name, entry.get("path"), status, note)
        extra = (answers.get("characters") or {}).get("text")
        if extra:
            add("character", f"New: {extra[:80]}", "not in the library", "missing",
                "Named in the details; needs an identity sheet if they are visible.")

        location = (answers.get("location") or {})
        for label in location.get("choice") or []:
            key, entry = next(((k, e) for k, e in (library.get("locations") or {}).items()
                               if e.get("name", k) == label or k == label), (None, None))
            if not entry:
                add("location", label, "not in the library", "missing", "Add at least one view of this place.")
                continue
            views = entry.get("views") or {}
            have = [name for name, view in views.items() if self._exists(view.get("path"))]
            status = "ready" if have else "missing"
            note = f"Views on file: {', '.join(have) or 'none'}. Check one matches this camera position"
            if "orbit" in camera or "behind" in camera:
                note += "; this camera also needs the reverse view"
            add("location", label, f"reference_images/locations/{key}/views/", status, note + ".")
        if location.get("text") and not location.get("choice"):
            add("location", location["text"][:80], "not in the library", "missing", "Add at least one view of this place.")

        props = {name.lower(): entry for name, entry in (library.get("props") or {}).items()}
        for line in ((answers.get("objects") or {}).get("text") or "").splitlines():
            line = line.strip()
            if not line.startswith("*"):
                continue
            name = line.lstrip("* ").strip()
            entry = props.get(name.lower())
            if entry and self._exists(entry.get("path")):
                add("prop", name, entry["path"], "ready" if entry.get("status") in ("provided", "approved") else "candidate")
            else:
                add("prop", name, "not in the library", "missing", "Must look identical in other shots: needs its own image.")

        for key, label in (("first_frame", "First frame"), ("last_frame", "Last frame")):
            image = (answers.get(key) or {}).get("image")
            if image:
                add("frame", label, image.get("name"), "candidate", "Chosen by you; make sure it matches the plan's opening "
                    "and closing compositions." if key == "first_frame" else "Chosen by you; the action must be able to reach it.")
            else:
                add("frame", label, "none chosen", "missing",
                    "To be made from the character and location assets, or not needed for a reference-picture model.")

        return needs

    def suggest_model(self, answers: dict) -> dict:
        first = bool((answers.get("first_frame") or {}).get("image"))
        last = bool((answers.get("last_frame") or {}).get("image"))
        people = len((answers.get("characters") or {}).get("choice") or [])
        if first and last:
            return {"model": "LTX", "why": "A first and a last frame are chosen, and LTX runs from one to the other."}
        if people or (answers.get("location") or {}).get("choice"):
            return {"model": "MiniMax", "why": "No first and last frame pair yet, so the character sheets and location "
                    "views go in as reference pictures, which MiniMax takes."}
        return {"model": None, "why": "Choose the characters and the location first."}

    # ------------------------------------------------------------------ the plan file
    def render(self, shot_id: str, plan: dict) -> str:
        shot = self.inbox.sequence_shot(shot_id)
        sequence = self.inbox.sequence()
        position = shot["number"] - 1
        before = sequence[position - 1]["name"] if position > 0 else None
        after = sequence[position + 1]["name"] if position + 1 < len(sequence) else None
        a = lambda key: self.answer(plan["answers"], key) or "not answered"  # noqa: E731
        place = f"{shot['number']}" + (f', after "{before}"' if before else ", first in the sequence") + \
            (f', before "{after}"' if after else ", last in the sequence so far")
        lines = [f"# Shot plan: {shot['name']}", "",
                 f"- Status: {plan.get('status', 'draft')}", f"- Sequence position: {place}",
                 f"- Model: {plan.get('model') or 'not confirmed'}", f"- Duration: {a('duration')}",
                 f"- Plan started: {(plan.get('started') or now())[:10]} (Director Plan shot screen)", "",
                 "## The shot in one paragraph", "", a("summary"), "",
                 "## Purpose", "", a("purpose"), "", f"Primary action: {a('primary_action')}", "",
                 "## Characters", "", f"- In frame: {a('characters')}", f"- Wardrobe and state: {a('wardrobe')}",
                 f"- Start and end positions: {a('positions')}", f"- Facing and gaze: {a('facing')}", "",
                 "## Action", "", a("steps"), "", f"- Speed: {a('speed')}",
                 f"- At the last frame / not yet: {a('end_state')}", f"- Other movement: {a('other_motion')}", "",
                 "## Emotion and performance", "", f"- Feeling and change: {a('feeling')}", f"- How it shows: {a('shows')}",
                 f"- Dialogue: {a('dialogue') if self.answer(plan['answers'], 'dialogue') else 'none'}",
                 f"- Sound design: {a('sound_design')}", f"- Sound: {a('sound')}", "",
                 "## Environment", "", f"- Location: {a('location')}", f"- Time and light: {a('time_light')}",
                 f"- Visible / out of frame: {a('visible')}", f"- Objects that matter: {a('objects')}", "",
                 "## Camera", "", f"- Size: {a('size')}", f"- Angle: {a('angle')}", f"- Movement: {a('movement')}",
                 f"- Cuts inside the shot: {a('cuts')}", "",
                 "## Look and mood", "", f"- Mood: {a('mood')}", f"- Colour grade: {a('grade')}", f"- Light: {a('light')}",
                 f"- Texture: {a('texture')}", "",
                 "## Continuity", "", f"- Taken over from the previous shot: {a('from_previous')}",
                 f"- Handed to the next shot: {a('to_next')}", f"- First frame image: {a('first_frame')}",
                 f"- Last frame image: {a('last_frame')}", f"- The director would reject a take that: {a('reject')}", "",
                 "## Dependencies", "", "| Need | Library item | Status | Note |", "|---|---|---|---|"]
        for need in plan.get("dependencies") or []:
            lines.append(f"| {need['kind']}: {need['need']} | {need['item']} | {need['status']} | {need['note']} |")
        lines += ["", "## Assets to make", ""]
        todo = [n for n in plan.get("dependencies") or [] if n["status"] != "ready"]
        lines += [f"- {n['kind']}: {n['need']} ({n['status']}) - {n['note']}" for n in todo] or ["Nothing: every need is ready."]
        lines += ["", "## Open questions", ""]
        unanswered = [q["text"] for t in self._topics() for q in t["questions"]
                      if q["type"] != "image" and not self.answer(plan["answers"], q["id"])]
        lines += [f"- {text} - the director" for text in unanswered] or ["None."]
        lines += ["", "## Review findings", ""]
        for finding in plan.get("findings") or []:
            tick = "x" if finding["state"] != "open" else " "
            tail = "" if finding["state"] != "dismissed" else " (dismissed)"
            lines.append(f"- [{tick}] [Review][{finding['severity']}][{finding['layer']}] {finding['issue']} - "
                         f"{finding['section']}{tail}")
            if finding.get("fix"):
                lines.append(f"  - Suggested: {finding['fix']}")
            if finding.get("verify"):
                lines.append(f"  - Round 2: {finding['verify']}")
        lines += ["", "## Review log", ""]
        lines += [f"- {entry}" for entry in plan.get("review_log") or []]
        return "\n".join(lines) + "\n"

    def _topics(self) -> list:
        try:
            return self.bank()["topics"]
        except (OSError, ValueError):
            return []

    # ------------------------------------------------------------------ review
    @staticmethod
    def content_revision(plan: dict) -> str:
        payload = [plan.get(k) for k in ("shot_id", "name", "number", "model", "answers")]
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()

    def review_snapshot(self, shot_id: str):
        state = self.load(shot_id)
        body, images, captions = self.review_material(shot_id)
        revision = hashlib.sha256(json.dumps([state, body, captions], sort_keys=True, ensure_ascii=False).encode("utf-8"))
        for path in images:
            revision.update(hashlib.sha256(path.read_bytes()).digest())
        return state, body, images, captions, revision.hexdigest()

    def review_material(self, shot_id: str) -> tuple[str, list[Path], list[str]]:
        """Plan text with project rules and neighbours, and the images a reviewer should see."""
        plan = self.load(shot_id)
        text = self.render(shot_id, plan)
        agents = (self.root / "AGENTS.md").read_text(encoding="utf-8") if (self.root / "AGENTS.md").is_file() else ""
        rules = "\n\n".join(filter(None, (_section(agents, n) for n in ("2", "4", "7", "8", "9"))))[:14000]
        library = self.library()
        summary = ["Characters: " + ", ".join(f"{n} ({e.get('status')})" for n, e in (library.get("characters") or {}).items())]
        for key, entry in (library.get("locations") or {}).items():
            views = entry.get("views") or {}
            have = [n for n, v in views.items() if self._exists(v.get("path"))]
            summary.append(f"Location {entry.get('name', key)}: views on file {', '.join(have) or 'none'}; "
                           f"missing {', '.join(n for n in views if n not in have) or 'none'}")
        summary.append("Props: " + (", ".join(library.get("props") or {}) or "none on file"))
        neighbours = []
        sequence = self.inbox.sequence()
        index = next(i for i, s in enumerate(sequence) if s["id"] == shot_id)
        for label, other in (("Previous shot", sequence[index - 1] if index else None),
                             ("Next shot", sequence[index + 1] if index + 1 < len(sequence) else None)):
            if other is None:
                neighbours.append(f"{label}: none.")
                continue
            their = self.load(other["id"])
            neighbours.append(f"{label}: {other['name']} - " + (self.answer(their["answers"], "summary") or "not planned yet."))
        images, captions = [], []
        for key, caption in (("first_frame", "the image chosen as the first frame"),
                             ("last_frame", "the image chosen as the last frame")):
            image = (plan["answers"].get(key) or {}).get("image")
            if image:
                try:
                    images.append(self.shelf.thumb(image["token"], 1024))
                    captions.append(caption)
                except (KeyError, OSError):
                    pass
        for name in ((plan["answers"].get("characters") or {}).get("choice") or [])[:3]:
            entry = (library.get("characters") or {}).get(name) or {}
            if self._exists(entry.get("path")):
                try:
                    images.append(self.shelf.thumb(f"library:{Path(entry['path']).relative_to('reference_images').as_posix()}", 1024))
                    captions.append(f"the library identity sheet of {name}")
                except (KeyError, OSError, ValueError):
                    pass
        body = "\n".join(["== The shot plan ==", text, "== Neighbouring shots ==", *neighbours, "",
                          "== Shared asset library ==", *summary, "", "== Project rules (AGENTS.md) ==", rules])
        return body, images, captions

    def review_cards(self, layer: str) -> list[dict]:
        """The craft helper cards one reviewer reads with the plan (see helpers.py)."""
        return helpers.load(self.root, helpers.PLAN[layer], self.cfg.get("craft_helpers"))

    def review_request(self, layer: str, body: str, captions: list[str]) -> str:
        cards = self.review_cards(layer)
        lines = [f"You are reviewing the plan for one shot of {self.cfg.get('project_blurb') or 'this project'} before "
                 "anything is generated. You only read; you generate nothing.", "", BRIEFS[layer], "",
                 *language.answer_rule(), ""]
        if captions:
            lines += ["Attached images:"] + [f"- image-{i + 1}: {c}" for i, c in enumerate(captions)] + [""]
        lines += [
            "Return findings only. For each: `severity` (high = the shot cannot be generated as planned, or contradicts "
            "the story rules or its neighbours; medium = likely wasted takes; low = wording or tidiness), `section` (the "
            "plan heading it concerns), `issue` (what is wrong, concretely), `fix` (the smallest change that resolves "
            "it), and `needs_director` (true when the fix changes what is seen or heard, or decides a story fact).",
            "Report at most ten findings, the most serious first, and put related points into one finding rather than "
            "several. No praise, no summary and no verdict on the plan as a whole. An unanswered question in the plan is a "
            "finding only when the shot cannot be generated without it. Creative choices are findings only when they "
            "contradict the director's own stated intent, a project rule, or a neighbouring shot. Return an empty list "
            "when you find nothing.", *helpers.rule(cards, "findings"), "", body, *helpers.block(cards)]
        return "\n".join(lines)

    def verify_request(self, body: str, findings: list[dict]) -> str:
        lines = [f"You are the second-round reviewer of a shot plan for {self.cfg.get('project_blurb') or 'this project'}. "
                 "The plan was changed after a first review. Check only whether each finding below is now resolved by the plan as "
                 "it stands, and that its fix broke nothing next to it. Raise no new unrelated issue.", "",
                 "For each finding return its `id`, `resolved` (true or false) and a one-line `comment`.",
                 *language.answer_rule(), "",
                 "== Findings marked fixed =="]
        lines += [f"- id {f['id']} [{f['severity']}][{f['layer']}] {f['section']}: {f['issue']} (suggested: {f['fix']})"
                  for f in findings]
        return "\n".join(lines + ["", body])

    def add_findings(self, shot_id: str, by_layer: dict, provider: str) -> dict:
        plan = self.load(shot_id)
        round_number = len(plan.get("review_log") or []) + 1
        fresh: list[dict] = []
        for layer, items in by_layer.items():
            for item in items:
                issue = str(item.get("issue") or "").strip()
                if not issue:
                    continue
                severity = item.get("severity") if item.get("severity") in SEVERITIES else "medium"
                words = self._words(issue)
                same = next((f for f in fresh if self._overlap(words, f["_words"]) >= 0.42), None)
                if same:  # both reviewers raised it: keep one, note both layers, keep the higher severity
                    if layer not in same["layer"]:
                        same["layer"] += f"+{layer}"
                    if SEVERITIES.index(severity) < SEVERITIES.index(same["severity"]):
                        same["severity"] = severity
                    same["needs_director"] = same["needs_director"] or bool(item.get("needs_director"))
                    continue
                fresh.append({"severity": severity, "layer": layer, "section": str(item.get("section") or "").strip(),
                              "issue": issue, "fix": str(item.get("fix") or "").strip(),
                              "needs_director": bool(item.get("needs_director")), "state": "open",
                              "round": round_number, "_words": words})
        for finding in fresh:
            del finding["_words"]
        existing = plan.get("findings") or []
        start = len(existing)
        fresh.sort(key=lambda f: SEVERITIES.index(f["severity"]))
        for offset, finding in enumerate(fresh, 1):
            finding["id"] = f"F{start + offset}"
        plan["findings"] = existing + fresh
        counts = ", ".join(f"{sum(f['severity'] == s for f in fresh)} {s}" for s in SEVERITIES)
        plan.setdefault("review_log", []).append(f"{now()} round {round_number} by {provider}: {len(fresh)} findings ({counts})")
        plan["status"] = "draft" if any(f["state"] == "open" for f in plan["findings"]) else "reviewed"
        plan["reviewed_content"] = self.content_revision(plan)
        return self._write(shot_id, plan)

    @staticmethod
    def _words(text: str) -> set:
        return {w for w in re.findall(r"[a-z]{4,}", text.lower())[:60]}

    @staticmethod
    def _overlap(a: set, b: set) -> float:
        return len(a & b) / max(1, min(len(a), len(b)))

    def set_finding(self, shot_id: str, finding_id: str, state: str) -> dict:
        if state not in STATES:
            raise ValueError("state must be open, fixed or dismissed")
        plan = self.load(shot_id)
        finding = next((f for f in plan.get("findings") or [] if f["id"] == finding_id), None)
        if finding is None:
            raise KeyError("Unknown finding")
        finding["state"] = state
        finding.pop("verify", None)
        pending = any(f["state"] == "open" for f in plan["findings"])
        plan["status"] = "reviewed" if not pending and plan.get("reviewed_content") == self.content_revision(plan) else "draft"
        return self._write(shot_id, plan)

    def apply_verification(self, shot_id: str, results: list, provider: str) -> dict:
        plan = self.load(shot_id)
        by_id = {f["id"]: f for f in plan.get("findings") or []}
        confirmed = reopened = 0
        for result in results:
            finding = by_id.get(str(result.get("id")))
            if finding is None or finding["state"] != "fixed":
                continue
            if result.get("resolved"):
                finding["verify"] = f"confirmed - {str(result.get('comment') or '').strip()}"[:300]
                confirmed += 1
            else:
                finding["state"] = "open"
                finding["verify"] = f"not resolved - {str(result.get('comment') or '').strip()}"[:300]
                reopened += 1
        plan.setdefault("review_log", []).append(
            f"{now()} round {len(plan['review_log']) + 1} (verification) by {provider}: {confirmed} fixes confirmed, "
            f"{reopened} reopened")
        pending = any(f["state"] == "open" or (f["state"] == "fixed" and not str(f.get("verify", "")).startswith("confirmed"))
                      for f in plan["findings"])
        plan["status"] = "draft" if pending else "reviewed"
        if not pending:
            plan["reviewed_content"] = self.content_revision(plan)
        return self._write(shot_id, plan)
