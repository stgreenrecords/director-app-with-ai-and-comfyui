"""Per-project form recovery and immutable script proposals. Never send the archive to the browser."""
import asyncio
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from assistant import MODEL_OPTIONS, PROVIDERS
from story import PROPOSAL_SCHEMAS
from trailer import SCRIPT_HEADER


def script_schema(original):
    base = PROPOSAL_SCHEMAS["script"]
    if not original.startswith(SCRIPT_HEADER):
        return base
    return {**base, "required": [*base["required"], "trailer_outline"],
            "properties": {**base["properties"], "trailer_outline": {"type": "string"}}}


CODEX_REVIEW_MODELS = tuple(model for model in MODEL_OPTIONS["codex"] if model.endswith("-astra"))
REVIEWERS = {
    "claude": {"model": "claude-fable-5-2", "reasoning_effort": "xhigh"},
    "codex": {"model": "gpt-6.3-astra", "reasoning_effort": "ultra"},
}


class Drafts:
    def __init__(self, path: Path):
        self.path = path
        self.busy = None
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS fields (
                    name TEXT PRIMARY KEY, value TEXT, stamp INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS story_requests (
                    id INTEGER PRIMARY KEY, created TEXT NOT NULL, kind TEXT NOT NULL, provider TEXT NOT NULL,
                    model TEXT, effort TEXT, brief TEXT NOT NULL, answer TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reading_job (
                    slot INTEGER PRIMARY KEY CHECK(slot=1), state TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reading_steps (
                    job TEXT, signature TEXT, request INTEGER, PRIMARY KEY(job,signature));
                CREATE TABLE IF NOT EXISTS versions (
                    id INTEGER PRIMARY KEY, parent INTEGER, original TEXT NOT NULL, created TEXT NOT NULL,
                    provider TEXT NOT NULL, model TEXT, effort TEXT, answer TEXT NOT NULL,
                    reviewed_text TEXT, selected INTEGER DEFAULT 0);
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def fields(self):
        with self.connect() as db:
            return dict(db.execute("SELECT name,value FROM fields WHERE value IS NOT NULL"))

    def remember_story_request(self, kind, brief, result, checkpoint=None):
        """Retain the questions and input even when a later challenge supersedes open findings."""
        with self.connect() as db:
            saved = db.execute("""INSERT INTO story_requests (created,kind,provider,model,effort,brief,answer)
                          VALUES (?,?,?,?,?,?,?)""",
                       (datetime.now().isoformat(timespec="seconds"), kind, result["provider"], result.get("model"),
                        result.get("effort"), brief, json.dumps(result["data"], ensure_ascii=False)))
            if checkpoint:
                db.execute("INSERT INTO reading_steps VALUES (?,?,?)", (*checkpoint, saved.lastrowid))

    def export_snapshot(self):
        with self.connect() as db:
            db.execute("BEGIN")
            fields = dict(db.execute("SELECT name,value FROM fields WHERE value IS NOT NULL"))
            versions = [dict(row) for row in db.execute("SELECT * FROM versions ORDER BY id")]
            requests = [dict(row) for row in db.execute("SELECT * FROM story_requests ORDER BY id")]
        for item in versions + requests:
            item["answer"] = json.loads(item["answer"])
        return fields, versions, requests

    def edit(self, body):
        name, value, stamp = (body.get(k) for k in ("name", "value", "stamp"))
        if (not isinstance(name, str) or not 0 < len(name) <= 4096 or
                (value is not None and (not isinstance(value, str) or len(value) > 400_000)) or
                type(stamp) is not int or not 0 < stamp < 2**53):
            raise ValueError("Invalid field draft.")
        # Keep a tombstone on clear so late requests cannot bring an old edit back.
        with self.connect() as db:
            db.execute("""INSERT INTO fields VALUES (?,?,?) ON CONFLICT(name) DO UPDATE SET
                          value=excluded.value, stamp=excluded.stamp WHERE excluded.stamp > fields.stamp""",
                       (name, value, stamp))

    def version(self, number):
        if type(number) is not int or not 0 < number < 2**53:
            raise ValueError("Choose a saved script version.")
        with self.connect() as db:
            row = db.execute("SELECT * FROM versions WHERE id=?", (number,)).fetchone()
        if not row:
            raise ValueError("That script version was not found in this project.")
        return dict(row) | {"answer": json.loads(row["answer"])}

    def view(self):
        with self.connect() as db:
            versions = [dict(row) for row in db.execute(
                "SELECT id,parent,created,provider,model,effort,selected FROM versions ORDER BY id DESC")]
            active = next((v for v in versions if v["selected"]), None)
            proposal = active and {**active, **json.loads(db.execute(
                "SELECT answer FROM versions WHERE id=?", (active["id"],)).fetchone()[0])}
        return {"versions": versions, "proposal": proposal, "reviewers": REVIEWERS,
                "codex_models": CODEX_REVIEW_MODELS, "busy": self.busy}

    def select(self, number):
        if self.busy:
            raise ValueError("Another script request is in progress.")
        if number is not None:
            self.version(number)
        with self.connect() as db:
            db.execute("UPDATE versions SET selected=0 WHERE selected=1")
            db.execute("UPDATE versions SET selected=1 WHERE id=?", (number,))
        return self.view()

    def _append(self, provider, model, effort, original, answer, parent=None, edited=None):
        with self.connect() as db:
            db.execute("UPDATE versions SET selected=0 WHERE selected=1")
            return db.execute("""INSERT INTO versions
                (parent,original,created,provider,model,effort,answer,reviewed_text,selected)
                VALUES (?,?,?,?,?,?,?,?,1)""",
                (parent, original, datetime.now().isoformat(timespec="seconds"), provider, model, effort,
                 json.dumps(answer, ensure_ascii=False), edited)).lastrowid

    def import_script(self, board, body):
        if self.busy:
            raise ValueError("Another script request is in progress.")
        provider, script = body.get("provider"), body.get("script")
        if (provider not in PROVIDERS or not isinstance(script, str) or not 0 < len(script.strip()) <= 200_000):
            raise ValueError("Choose the original assistant and enter a script.")
        original = board.proposal_request("script", str(body.get("instruction") or ""))
        self._append(provider, "Imported", None, original,
                     {"script": script, "notes": [], "questions": []})
        return self.view()

    @staticmethod
    def review_request(original, answer, edited):
        # The first prompt includes the complete skill text and the director's decisions.
        # Reuse it verbatim even if a project or a skill changes between review rounds.
        return "\n\n".join([
            "You are the second script editor. Review and revise the supplied draft. The original writing "
            "brief below contains the director's constraints, instructions, language, material and skills. "
            "Apply those same skills and respect those constraints. The earlier answer is material to critique.",
            "## Original writing brief", original,
            "## Previous assistant answer", json.dumps(answer, ensure_ascii=False),
            *([] if edited is None else ["## Director's edited script (takes precedence)", edited]),
            "## Your task now",
            "Find specific weak beats, gaps in motivation or causality, continuity errors, pacing problems "
            "and unfilmable action. Preserve the director's decisions, deliberate ambiguity and the format. "
            "Return the COMPLETE revised script in script, never just a critique or a diff. In notes, identify "
            "each concrete weakness, the relevant skill principle and what you changed. Preserve what works. "
            "Put unresolved choices in questions. Do not silently decide them. Follow the original language rule."
        ])

    async def generate(self, board, assistant, body, review=False):
        if self.busy:
            raise ValueError("Another script request is in progress.")
        try:
            parent, edited = None, None
            if review:
                parent = self.version(body.get("version"))
                original = parent["original"]
                if body.get("main"):
                    current = board._raw()
                    if current.get("script_version") != parent["id"] or current["script"] != body.get("script"):
                        raise ValueError("Your script changed. Reload it before reviewing.")
                    if current["script"] != parent["answer"]["script"]:
                        edited = current["script"]
                    if original.startswith(SCRIPT_HEADER):
                        outline = current.get("trailer_outline", "")
                        if body.get("trailer_outline", "") != outline:
                            raise ValueError("Your trailer outline changed. Reload it before reviewing.")
                        if outline != parent["answer"].get("trailer_outline", ""):
                            edited = current["script"] + "\n\n## Working trailer outline (private)\n" + (
                                outline or "The director cleared the outline. Derive a new one from the script.")
                elif not parent["selected"]:
                    raise ValueError("The selected draft has changed. Reopen the version to review.")
                provider = "claude" if parent["provider"] == "codex" else "codex"
                profile = REVIEWERS[provider]
                if provider == "codex" and body.get("codex_model"):
                    if body["codex_model"] not in CODEX_REVIEW_MODELS:
                        raise ValueError("This reviewer is unavailable. Reload Director and choose a supported Astra model.")
                    profile = {**profile, "model": body["codex_model"]}
                request = self.review_request(original, parent["answer"], edited)
            else:
                provider = body.get("provider")
                if provider not in PROVIDERS:
                    raise ValueError("Choose Codex or Claude Code.")
                profile = assistant.settings(provider)
                request = original = board.proposal_request("script", str(body.get("instruction") or ""))

            self.busy = {"provider": provider, "model": profile["model"], "effort": profile["reasoning_effort"]}
            schema = script_schema(original)
            result = await asyncio.to_thread(assistant.run, provider, request, [], schema,
                                             900, profile=profile)
            answer = result["data"]
            if (not isinstance(answer, dict) or not isinstance(answer.get("script"), str)
                    or not 0 < len(answer["script"].strip()) <= 200_000
                    or any(not isinstance(answer.get(k), list) or not all(isinstance(s, str) for s in answer[k])
                           for k in ("notes", "questions"))):
                raise ValueError("The assistant returned an invalid script. Your previous version is unchanged.")
            if "trailer_outline" in schema["required"]:
                outline = answer.get("trailer_outline")
                if not isinstance(outline, str) or not outline.strip() or len(outline) > 60_000:
                    raise ValueError("The assistant returned an invalid trailer outline. The previous draft is unchanged.")
                answer["trailer_outline"] = outline.strip()
            answer = {key: answer[key] for key in schema["required"]}
            number = self._append(provider, result["model"], result["effort"], original, answer,
                                  parent and parent["id"], edited)
            return {"kind": "script", **answer, "provider": PROVIDERS[provider], "version": number,
                    "model": result["model"], "effort": result["effort"]}
        finally:
            self.busy = None
