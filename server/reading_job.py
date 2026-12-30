"""One recoverable deep check per project. Only explicit resumes reuse a provider response."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from threading import RLock

import language
import usage_log
from assistant import PROVIDERS


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class ReadingJob:
    def __init__(self, drafts):
        self.drafts = drafts
        self.lock = RLock()
        self.running = self.stopping = False
        self.active = Counter()

    def _saved(self):
        with self.drafts.connect() as db:
            row = db.execute("SELECT state FROM reading_job WHERE slot=1").fetchone()
        return json.loads(row[0]) if row else None

    def status(self):
        with self.lock:
            job = self._saved()
            if not job:
                return None
            with self.drafts.connect() as db:
                counts = dict(db.execute("""SELECT r.kind, COUNT(*) FROM reading_steps s
                    JOIN story_requests r ON s.request=r.id WHERE s.job=? GROUP BY r.kind""", (job["id"],)))
            return dict(id=job["id"], provider=job["provider"], model=job["profile"]["model"],
                        effort=job["profile"]["reasoning_effort"], repeat=job["repeat"],
                        running=self.running, stopping=self.stopping, saved=counts, active=dict(+self.active))

    def control(self, action, job_id):
        with self.lock:
            job = self._saved()
            if not job or job["id"] != job_id:
                raise ValueError("This check is no longer available.")
            if action == "pause":
                if self.running:
                    self.stopping = True
            elif action == "release" and not self.running:
                # Forget only the resume pointers. The original requests and answers remain in the project archive.
                with self.drafts.connect() as db:
                    db.execute("DELETE FROM reading_steps WHERE job=?", (job_id,))
                    db.execute("DELETE FROM reading_job WHERE slot=1")
            else:
                raise ValueError("Pause the check and wait for active sessions to finish first.")
            return self.status()

    def execute(self, board, project, assistant, provider, body):
        with self.lock:
            if self.running:
                raise ValueError("A deep check is already running for this project.")
            story = board.challenge_story()
            board._require_screen(story)
            profile = assistant.settings(provider)
            settings = {k: profile[k] for k in ("model", "reasoning_effort")}
            config = digest([story, provider, settings, language.answer_rule(), usage_log.BUILD])
            job = self._saved()
            if body.get("resume"):
                if not job or job["id"] != body["resume"] or job["config"] != config:
                    raise ValueError("The story, assistant settings, language or application changed. Start a fresh check.")
            elif job:
                raise ValueError("Resume the paused check or close it before starting a fresh check.")
            else:
                repeat = body.get("repeat") is True
                job = dict(id=usage_log.new_run(), config=config, profile=settings, provider=provider,
                           repeat=repeat, stops=body.get("stops"), questions=body.get("questions"),
                           suggestions=body.get("use_suggestions") if repeat else None)
                with self.drafts.connect() as db:
                    db.execute("INSERT INTO reading_job VALUES (1,?)", (json.dumps(job),))
            self.running = True

        def run(kind, prompt, schema):
            # Include the arm, so two readers of the very same prefix cannot share a session.
            key = (job["id"], digest([kind, prompt, schema]))
            with self.lock:
                if self.stopping:
                    raise ValueError("The check is paused. Resume it to finish the remaining sessions.")
                with self.drafts.connect() as db:
                    old = db.execute("""SELECT r.answer FROM reading_steps s JOIN story_requests r ON s.request=r.id
                                        WHERE s.job=? AND s.signature=?""", key).fetchone()
                if old:
                    return dict(data=json.loads(old[0]), provider=PROVIDERS[provider])
                self.active[kind] += 1
            try:
                with usage_log.scope(project, kind, job["id"]):
                    result = assistant.run(provider, prompt, [], schema, 900, profile=profile)
                self.drafts.remember_story_request(kind, prompt, result, checkpoint=key)
                return {**result, "provider": PROVIDERS[provider]}
            except Exception:
                with self.lock:
                    self.stopping = True
                raise
            finally:
                with self.lock:
                    self.active[kind] -= 1

        completed = False
        try:
            record, revision = board.run_readings(run, job["stops"], job["repeat"], story, True,
                                                  job["questions"], job["suggestions"])
            view = board.save_readings(record, revision)
            completed = True
            return view
        finally:
            with self.lock:
                self.running = self.stopping = False
                if completed or not self.status()["saved"]:
                    self.control("release", job["id"])
