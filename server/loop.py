"""Find, for one shot, a take whose description matches its prompt, making new takes until one does.

One round is one take: it is described on this computer (evidence.py) and the assistant compares that text with
the take's prompt. The takes the shot already has are checked first, newest first. When none of them passes, new
takes are made; when the wording caused a mismatch, the assistant's corrected prompt is used for the next one.

The loop ends when a take passes, and then it names that take. It also ends when the new takes allowed for the run
are used up, or when several takes in a row went wrong because of an input image, which a new take cannot change.

Passing is never an approval: the description comes from a small local model and can be wrong. The director looks
at the take and decides. The shot's saved setup keeps its prompt until the director adopts the loop's.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path

import evidence
import prompting
import quality
from assistant import AssistantError
from comfy import ComfyError
from store import _atomic_write
from takes import main_prompt

ENDED = ("matched", "limit", "not_prompt", "stopped", "error", "inspect")
IMAGE_RUN = 3        # this many takes in a row spoiled by an input image, and a new take is pointless
# Differences a director may accept for a run. A take that differs only in these ways still passes, and the page
# says so beside the take. The key is what the page sends; the sentence is what the assistant reads.
ALLOW = {
    "small_text": "Writing on an object that is small in the frame (a label, a card, a page seen from a distance) does "
                  "not have to be readable. Writing that fills a close shot still has to be.",
    "sound": "When the prompt has no spoken line, the sound of the take does not count: stray speech, noise or music "
             "in it is not a mismatch, because the director replaces the sound in the edit. A line the prompt asks "
             "to be spoken still counts.",
    "placement": "Small differences in where an object or a hand lies, how the frame crops an object, or a detail of "
                 "an object's surface do not count, as long as the object is there and the action happens.",
}
WHY = {
    "matched": "The description of this take shows no mismatch with its prompt. Look at the take: the description "
               "comes from a local model and can be wrong.",
    "limit": "No take passed, and the new takes allowed for this run are used up.",
    "not_prompt": "Several takes in a row went wrong in a way that comes from an input image, not from the wording or "
                  "the seed. A new take would repeat it: the frame or reference picture needs changing.",
    "stopped": "Stopped by you.",
}
RESTARTED = ("Director was restarted while this check was running. Start it again: what was already described and "
             "compared is kept, so it goes on from where it stopped.")


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def result_of(match: dict | None) -> str | None:
    """What a comparison says about a take: passed, mismatch, or unclear when too little of the prompt is covered."""
    if not match:
        return None
    if "quality" in match:
        report = match.get("quality") or {}
        checks = report.get("checks") or {}
        if "contradicted" in checks.values():
            return "mismatch"
        prompt = report.get("prompt") or {}
        if not checks or report.get("invalid") or prompt.get("conflict") or prompt.get("unverified") or any(
                state not in ("supported", "waived", "not_applicable") for state in checks.values()):
            return "unclear"
    beats = match.get("beats") or []
    if any(b["status"] == "MISMATCH" for b in beats):
        return "mismatch"
    seen = sum(b["status"] in ("OBSERVED", "ACCEPTED") for b in beats)
    return "passed" if beats and seen * 2 >= len(beats) else "unclear"


class LoopError(Exception):
    pass


class TakeLoops:
    def __init__(self, cfg, inbox, plans, setups, shelf, pipeline, director, assistant, english=None, guidance=None):
        self.cfg, self.inbox, self.plans, self.setups, self.shelf = cfg, inbox, plans, setups, shelf
        self.pipeline, self.director, self.assistant = pipeline, director, assistant
        self.english = english            # async (text, provider) -> the prompt in English for the model
        self.guidance = guidance          # (family) -> [{"file", "text"}]
        self.talk = asyncio.Semaphore(3)  # a few assistant calls at a time: they are slow and share one tool
        self.alive = set()                # shots whose loop was started by this running Director

    # ------------------------------------------------------------------ what is stored
    def _file(self, shot_id: str, create: bool = False) -> Path:
        return self.plans.folder(shot_id, create=create) / "loop.json"

    def load(self, shot_id: str) -> dict | None:
        try:
            state = json.loads(self._file(shot_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if state.get("status") == "running" and shot_id not in self.alive:
            # nothing is working on it any more: say so, instead of showing a check that never ends
            state.update(status="stopped", reason=RESTARTED, step=None)
            self._save(shot_id, state)
        if state.get("status") == "matched" and not state.get("passed") and state.get("rounds"):
            last = state["rounds"][-1]      # written before a passing take was named
            state["passed"] = {"take": last.get("take"), "round": last.get("round")}
        return state

    def _save(self, shot_id: str, state: dict):
        state["updated"] = now()
        path = self._file(shot_id, create=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write(path, state)

    def models(self) -> dict:
        info = self.director.comfy.object_info
        info = info() if callable(info) else info
        try:
            names = info["CLIPLoader"]["input"]["required"]["clip_name"][0]
        except (KeyError, IndexError, TypeError):
            names = []
        chosen = evidence.choose_models(names, self.cfg.get("describe_vision_model"), self.cfg.get("describe_speech_model"))
        if not chosen["problem"] and not {"TextGenerateV2", "LoadVideo", "GetVideoComponents", "ImageFromBatch",
                                          "PreviewAny"} <= set(info or {}):
            chosen["problem"] = "This ComfyUI has no Generate Text node; update ComfyUI to describe takes locally."
        chosen["enlarge"] = {"ImageCropV2", "ImageScaleBy"} <= set(info or {})
        return chosen

    def _record(self, rel: str | None) -> dict | None:
        return next((r for r in self.inbox.db.data["takes"].values() if r.get("rel") == rel), None) if rel else None

    def _passed(self, state: dict | None) -> dict | None:
        """The take that passed, if it is still on disk."""
        passed = (state or {}).get("passed")
        if not passed or not passed.get("take"):
            return None
        if not (Path(self.cfg["comfy_output_dir"]) / passed["take"]).is_file():
            return None
        record = self._record(passed["take"])
        return {**passed, "name": Path(passed["take"]).name, "sha256": record["sha256"] if record else None}

    def view(self, shot_id: str) -> dict:
        """What the page shows: the loop's rounds, the take that passed, and whether a loop can run here."""
        self.inbox.sequence_shot(shot_id)
        state = self.load(shot_id)
        models = self.models()
        setup = self.setups.load(shot_id)
        problem = models["problem"]
        if not problem and (not setup or not setup.get("prompt")):
            problem = "Queue a take for this shot first, so that it has a saved setup to repeat."
        return {"shot_id": shot_id, "state": state, "passed": self._passed(state), "ready": problem is None,
                "problem": problem, "models": {"vision": models["vision"], "speech": models["speech"]}, "why": WHY,
                "allowances": ALLOW}

    def summary(self) -> list[dict]:
        """One line per shot of the sequence: where its loop stands and which take passed."""
        rows = []
        for number, shot in enumerate(self.inbox.sequence(), 1):
            state = self.load(shot["id"]) or {}
            rows.append({"id": shot["id"], "number": number, "name": shot["name"], "status": state.get("status"),
                         "allow": state.get("allow") or [],
                         "step": state.get("step"), "rounds": len(state.get("rounds") or []),
                         "new_takes": state.get("new_takes", 0), "passed": self._passed(state),
                         "reason": state.get("error") or state.get("reason")})
        return rows

    # ------------------------------------------------------------------ start and stop
    async def start(self, shot_id: str, provider: str, new_takes: int = 8, first: str = "existing", allow=(),
                    *, required=None) -> dict:
        self.inbox.sequence_shot(shot_id)
        contract = quality.checklist(shot_id, required) if required is not None else None
        if contract:
            new_takes, first = 0, "shot_again"
        old = self.load(shot_id)
        if old and old["status"] == "running":
            raise LoopError("This shot's loop is already running")
        models = self.models()
        if models["problem"]:
            raise LoopError(models["problem"])
        setup = self.setups.load(shot_id)
        if not setup or not setup.get("prompt") or not str(setup.get("base") or "").startswith("wf:"):
            raise LoopError("Queue a take for this shot first, so that it has a saved setup to repeat")
        self.director.bridge.require()
        if new_takes and self.pipeline_family(setup["base"]) == "Seedance 2.6":
            raise LoopError("For Seedance, allow zero new takes to check existing takes. Queue paid takes manually.")
        state = {"shot_id": shot_id, "status": "running", "provider": provider, "max_new": max(0, min(30, int(new_takes))),
                 "new_takes": 0, "family": self.pipeline_family(setup["base"]), "started": now(), "reason": None,
                 "models": {"vision": models["vision"], "speech": models["speech"]}, "error": None, "rounds": [],
                 "step": "starting", "checks": [], "waiting": [], "passed": None, "base_prompt": None,
                 "next_prompt": None, "next_because": None, "skipped": [], "described": {},
                 "allow": [key for key in ALLOW if key in (allow or ())]}
        existing = self._existing_takes(shot_id) if first in ("existing", "recheck", "shot", "shot_again") else []
        if contract:
            if not existing:
                raise LoopError("The checklist needs an existing take.")
            state["contract"] = contract
        if first in ("shot", "shot_again"):
            # The director changed what the shot asks for: its takes are judged by the shot's prompt as it stands now,
            # not by the prompt each was made from. What was said about a take stays true and is used again.
            existing = [{"rel": item["rel"], "prompt": None} for item in existing]
            state["against_shot"] = True
        earlier_rounds = [r for r in (old or {}).get("rounds") or [] if r.get("take")]
        # What the local models said about a take stays true, so a take is never described twice.
        # A recheck asks about every take again: it is how new questions reach takes that were described before.
        state["described"] = {} if first in ("recheck", "shot_again") else {
            **((old or {}).get("described") or {}),
            **{r["take"]: {"asked": r.get("asked") or [], "answers": r["answers"]} for r in earlier_rounds if r.get("answers")}}
        # A take an earlier run compared keeps its result, unless a recheck is asked or the director now accepts
        # other differences than that run did: then it is compared again from what was said about it.
        same_rules = (not (old or {}).get("contract") and
                      sorted((old or {}).get("allow") or []) == sorted(state["allow"]))
        known = {} if first in ("recheck", "shot", "shot_again") or not same_rules else {r["take"]: r for r in earlier_rounds if r.get("match")}
        for item in list(existing):
            earlier = known.get(item["rel"])
            if earlier is None:
                continue
            if result_of(earlier["match"]) == "passed":
                state["rounds"].append({**earlier, "round": 1, "result": "passed"})
                state.update(status="matched", passed={"take": item["rel"], "round": 1}, reason=WHY["matched"], step=None)
                self._save(shot_id, state)
                return state
            existing.remove(item)
            state["skipped"].append(item["rel"])
        self.alive.add(shot_id)
        if existing:
            state["base_prompt"] = existing[0]["prompt"]
            state["rounds"].append(self._round(1, existing[0]["prompt"], existing[0]["rel"]))
            state["waiting"] = existing[1:]
        elif state["max_new"] == 0:      # every take was compared before, and no new take is allowed
            state.update(status="limit", reason=WHY["limit"], step=None)
            self._save(shot_id, state)
            return state
        else:
            state["rounds"].append(self._round(1, None, None))
        self._save(shot_id, state)
        self._spawn(self._begin(shot_id))
        return state

    async def start_all(self, provider: str, new_takes: int = 8, first: str = "existing", allow=()) -> dict:
        """Start the loop for every shot that has no passing take yet. -> {"started", "skipped": [{"shot", "why"}]}"""
        started, skipped = [], []
        for shot in self.inbox.sequence():
            state = self.load(shot["id"])
            if state and state["status"] == "running":
                skipped.append({"shot": shot["name"], "why": "its loop is already running"})
                continue
            if self._passed(state):
                skipped.append({"shot": shot["name"], "why": "a take already passed"})
                continue
            try:
                await self.start(shot["id"], provider, new_takes, first, allow)
                started.append(shot["name"])
            except (KeyError, LoopError, ComfyError, ValueError) as error:
                skipped.append({"shot": shot["name"], "why": str(error).strip("'\"")})
        return {"started": started, "skipped": skipped}

    async def stop(self, shot_id: str) -> dict:
        state = self.load(shot_id)
        if not state:
            raise KeyError("This shot has no loop")
        if state["status"] == "running":
            for job_id in [r.get(key) for r in state["rounds"] for key in ("take_job", "describe_job")]:
                job = next((j for j in self.director.jobs.data if j["id"] == job_id), None) if job_id else None
                if job and job["status"] in ("awaiting_client", "queued", "running"):
                    try:
                        await self.director.cancel(job_id, self.cfg.get("project_id"))
                    except (KeyError, ComfyError):
                        pass
            state.update(status="stopped", reason=WHY["stopped"], step=None)
            self._save(shot_id, state)
        return state

    async def stop_all(self) -> int:
        count = 0
        for shot in self.inbox.sequence():
            state = self.load(shot["id"])
            if state and state["status"] == "running":
                await self.stop(shot["id"])
                count += 1
        return count

    def adopt(self, shot_id: str) -> dict:
        """The director takes the loop's prompt as the shot's prompt: the passing take's, or else the latest."""
        state = self.load(shot_id)
        setup = self.setups.load(shot_id)
        rounds = (state or {}).get("rounds") or []
        passed = next((r for r in rounds if r.get("result") == "passed"), None)
        prompt = (passed or {}).get("prompt") or next((r["prompt"] for r in reversed(rounds) if r.get("prompt")), None)
        if not prompt or not setup:
            raise LoopError("There is no prompt from a loop to use")
        saved = self.setups.save(shot_id, {**setup, "prompt": prompt})
        state["adopted"] = now()
        self._save(shot_id, state)
        return saved

    def pipeline_family(self, base: str) -> str:
        from pipeline import ROLES
        return (ROLES.get(str(base)[3:]) or {}).get("family") or "LTX"

    def _existing_takes(self, shot_id: str) -> list[dict]:
        """The shot's takes that carry their prompt, newest first: [{"rel", "prompt"}]."""
        self.inbox.scan()
        records = [r for r in self.inbox.db.data["takes"].values()
                   if r.get("shot_id") == shot_id and not r.get("missing") and not r.get("hidden")]
        found = []
        for record in sorted(records, key=lambda r: r.get("modified") or "", reverse=True):
            generation = (self.inbox.report(record) or {}).get("generation") or {}
            prompt = main_prompt(generation) if generation.get("found") else ""
            if prompt:
                found.append({"rel": record["rel"], "prompt": prompt})
        return found

    @staticmethod
    def _round(number: int, prompt, take, because=None) -> dict:
        entry = {"round": number, "prompt": prompt, "take": take, "reused": take is not None}
        if because:
            entry["because"] = because
        return entry

    def _spawn(self, coroutine):
        task = asyncio.get_running_loop().create_task(coroutine)
        task.add_done_callback(lambda done: done.exception())   # failures are written into the loop's state

    # ------------------------------------------------------------------ the rounds
    async def _guard(self, shot_id: str, work):
        """Run one step; whatever goes wrong ends the loop with the reason on the page."""
        try:
            await work
        except Exception as error:      # every failure, also one nobody foresaw: a run must never hang without a word
            state = self.load(shot_id)
            if state and state["status"] == "running":
                known = isinstance(error, (LoopError, AssistantError, ComfyError, evidence.EvidenceError, KeyError, OSError, ValueError))
                text = str(error).strip("'\"") or type(error).__name__
                state.update(status="error", error=(text if known else f"{type(error).__name__}: {text}")[:600], step=None)
                self._save(shot_id, state)

    def _running(self, shot_id: str) -> dict | None:
        state = self.load(shot_id)
        return state if state and state["status"] == "running" else None

    async def _ask(self, provider: str, request: str, schema: dict) -> dict:
        async with self.talk:
            return await asyncio.to_thread(self.assistant.run, provider, request, [], schema)

    async def _begin(self, shot_id: str):
        await self._guard(shot_id, self._first_round(shot_id))

    async def _first_round(self, shot_id: str):
        state = self._running(shot_id)
        if not state:
            return
        prompt = state["rounds"][-1]["prompt"]
        if not prompt:
            setup = self.setups.load(shot_id)
            state["step"] = "writing the prompt in English"
            self._save(shot_id, state)
            prompt = await self.english(setup["prompt"], state["provider"]) if self.english else setup["prompt"]
        state["step"] = "writing the questions for the local model"
        self._save(shot_id, state)
        answer = await self._ask(state["provider"], prompting.checks_request(
            prompt, state["family"], self.cfg.get("project_blurb") or "this project"), prompting.CHECKS_SCHEMA)
        state = self._running(shot_id)
        if not state:
            return
        state["rounds"][-1]["prompt"] = prompt
        state["base_prompt"] = state["base_prompt"] or prompt
        for item in state["waiting"]:
            item["prompt"] = item["prompt"] or prompt
        state["checks"] = evidence.clean_checks(answer["data"].get("checks"))
        self._save(shot_id, state)
        await self._next(shot_id)

    async def _next(self, shot_id: str):
        """Work on the round that is open: describe its take, or make the take first."""
        state = self._running(shot_id)
        if not state:
            return
        current = state["rounds"][-1]
        if not current.get("take"):
            await self._make_take(shot_id)
        elif current["take"] in state["described"]:
            await self._compare(shot_id, state["described"][current["take"]])
        else:
            await self._describe(shot_id, current["take"])

    async def _make_take(self, shot_id: str):
        state = self._running(shot_id)
        if not state:
            return
        current = state["rounds"][-1]
        setup = self.setups.load(shot_id)
        request = {**setup, "shot_id": shot_id, "count": 1, "prompt": current["prompt"], "_operation_key": None}
        jobs = await self.director.queue_takes(self.inbox, self.shelf, request, self.pipeline)
        async with self.director.lock:
            jobs[0]["loop"] = shot_id
            self.director.jobs.save()
        current["take_job"] = jobs[0]["id"]
        state["new_takes"] += 1
        state["step"] = "generating a new take"
        self._save(shot_id, state)

    async def on_take(self, job: dict):
        """Director calls this when a take the loop queued has finished, one way or the other."""
        await self._guard(job["loop"], self._after_take(job))

    async def _after_take(self, job: dict):
        shot_id = job["loop"]
        state = self._running(shot_id)
        if not state or state["rounds"][-1].get("take_job") != job["id"]:
            return
        if job["status"] != "done" or not job.get("outputs"):
            raise LoopError(f"The take was not made: {job.get('error') or job['status']}")
        state["rounds"][-1]["take"] = job["outputs"][0]
        self._save(shot_id, state)
        await self._describe(shot_id, job["outputs"][0])

    async def _describe(self, shot_id: str, rel: str):
        state = self._running(shot_id)
        if not state:
            return
        state["step"] = "measuring the take"
        self._save(shot_id, state)
        measured = await asyncio.to_thread(evidence.measure, Path(self.cfg["comfy_output_dir"]) / rel)
        # an older ComfyUI without the crop node still answers every question, from whole frames
        size = (measured["width"], measured["height"]) if self.models().get("enlarge") else None
        api, holds = evidence.graph(rel, measured["frames"], state["models"], state["checks"], measured["sound"], size,
                                    measured.get("brief"))
        shot = self.inbox.sequence_shot(shot_id)
        job = await self.director.queue_describe(self.cfg.get("project_id"), shot_id, f"{shot['number']} · {shot['name']}",
                                                 api, holds)
        state = self._running(shot_id)
        if not state:
            return
        state["rounds"][-1].update(measured=measured, describe_job=job["id"], asked=state["checks"])
        state["step"] = "describing the take with the local model"
        self._save(shot_id, state)

    async def on_described(self, job: dict):
        await self._guard(job["loop"], self._after_description(job))

    async def _after_description(self, job: dict):
        shot_id = job["loop"]
        state = self._running(shot_id)
        if not state or state["rounds"][-1].get("describe_job") != job["id"]:
            return
        if job["status"] == "error" and not state["rounds"][-1].get("described_twice"):
            # ComfyUI sometimes fails while it moves models in and out of memory; the same job then runs clean
            state["rounds"][-1]["described_twice"] = True
            self._save(shot_id, state)
            await self._describe(shot_id, state["rounds"][-1]["take"])
            return
        if job["status"] != "done":
            raise LoopError(f"The take could not be described: {job.get('error') or job['status']}")
        answers = job.get("answers") or {}
        if "general" not in answers:
            raise LoopError("The local model returned no description")
        current = state["rounds"][-1]
        state["described"][current["take"]] = {"asked": current.get("asked") or [], "answers": answers}
        self._save(shot_id, state)
        await self._compare(shot_id, state["described"][current["take"]])

    async def _compare(self, shot_id: str, said: dict):
        """Put what was said about the open round's take beside its prompt. `said`: {"asked", "answers"}."""
        state = self._running(shot_id)
        if not state:
            return
        current = state["rounds"][-1]
        answers = said["answers"]
        if not current.get("measured"):      # a take described in an earlier run: measure it again, it costs nothing
            state["step"] = "measuring the take"
            self._save(shot_id, state)
            current["measured"] = await asyncio.to_thread(evidence.measure, Path(self.cfg["comfy_output_dir"]) / current["take"])
            current["asked"] = said.get("asked") or []
        text = evidence.as_text(current["measured"], current.get("asked") or [], answers, state["models"])
        parts = evidence.described(current["measured"], answers)
        current.update(answers=answers, evidence=text, happens=parts["happens"], said=parts["said"], camera=parts["camera"])
        self._file_description(current, state["models"])
        state["step"] = "comparing the description with the prompt"
        self._save(shot_id, state)
        earlier = [{"round": r["round"], "changed": r.get("because"),
                    "mismatches": [b["beat"] for b in r["match"]["beats"] if b["status"] == "MISMATCH"]}
                   for r in state["rounds"][:-1] if r.get("match")][-4:]
        guidance = self.guidance(state["family"]) if self.guidance else []
        request = prompting.match_request(
            current["prompt"], state["family"], text, earlier, guidance,
            self.cfg.get("project_blurb") or "this project", [ALLOW[key] for key in state.get("allow") or []])
        schema = prompting.MATCH_SCHEMA
        contract = state.get("contract")
        observations = {k: v for k, v in answers.items() if isinstance(v, str) and v.strip()}
        if current.get("fact_recheck"):
            observations.update({"first_" + k: v for k, v in current["fact_recheck"]["observations"].items()})
        if contract:
            request, schema = quality.comparison(request, schema, contract, observations)
        answer = await self._ask(state["provider"], request, schema)
        state = self._running(shot_id)
        if not state:
            return
        match = prompting.clean_match(answer["data"])
        current = state["rounds"][-1]
        current.update(match={k: match[k] for k in ("beats", "defects", "summary")}, changed=match["changed"],
                       checked=now(), model=answer.get("model"))
        if contract:
            report = quality.assess(contract, shot_id, current["prompt"], observations, answer["data"].get("facts"))
            current["match"]["quality"] = report
            current["result"] = result_of(current["match"])
            step = quality.review_next_step(report, current.get("fact_recheck"))
            if step == "request_evidence" and not report["prompt"]["unverified"] and not report["prompt"]["conflict"]:
                current["fact_recheck"] = dict(report=report, observations=observations)
                state["checks"] = evidence.clean_checks([dict(frames="all", region="whole",
                    question="Describe the visible sequence of actions, contact, changes of state and any intervening occlusion, in order. State what cannot be seen.")])
                self._save(shot_id, state)
                await self._describe(shot_id, current["take"])
                return
            if step != "finish" or current["result"] != "passed":
                state.update(status="inspect", step=None,
                             reason="Inspect the shot requirements and the prompt. No new take was requested.")
                self._save(shot_id, state)
                return
        checks = evidence.clean_checks(match["checks"])
        if checks:
            state["checks"] = checks
        self._decide(state, match)
        self._save(shot_id, state)
        await self._next(shot_id)

    def _file_description(self, current: dict, models: dict):
        """Keep the description beside the take's own review files, so that it belongs to the take, not to the loop."""
        try:
            self.inbox.scan()
            record = self._record(current["take"])
            if record is None:
                return
            folder = self.inbox.review_dir(record)
            folder.mkdir(parents=True, exist_ok=True)
            _atomic_write(folder / "description.json", {
                "take": current["take"], "happens": current["happens"], "said": current["said"], "camera": current["camera"],
                "measured": current["measured"], "questions": current.get("asked") or [],
                "answers": {k: v for k, v in current["answers"].items() if k not in ("general", "speech")},
                "models": models, "described_at": now(),
                "role": "A description by local models for the director; it can be wrong and it approves nothing"})
        except (OSError, KeyError, AttributeError):
            pass    # the loop goes on with the description it holds

    def _decide(self, state: dict, match: dict):
        """After a comparison: name the take that passed, or open the round for the next take, or end with the reason."""
        rounds = state["rounds"]
        current = rounds[-1]
        current["result"] = result_of(current["match"])
        if current["result"] == "passed":
            state.update(status="matched", passed={"take": current["take"], "round": current["round"]},
                         reason=WHY["matched"], step=None)
            return
        wrong = [b for b in match["beats"] if b["status"] == "MISMATCH"]
        if any(b["cause"] == "prompt" for b in wrong) and match["revised_prompt"] \
                and match["revised_prompt"] != current["prompt"]:
            state.update(next_prompt=match["revised_prompt"], next_because=match["changed"])

        def spoiled(entry):     # an input image caused a mismatch in a take this run made, and the wording did not
            causes = {b["cause"] for b in (entry.get("match") or {}).get("beats", []) if b["status"] == "MISMATCH"}
            # a take the shot already had may come from other pictures and another prompt: it says nothing about a new one
            return not entry.get("reused") and "image" in causes and "prompt" not in causes
        if len(rounds) >= IMAGE_RUN and all(spoiled(entry) for entry in rounds[-IMAGE_RUN:]):
            state.update(status="not_prompt", reason=WHY["not_prompt"], step=None)
            return
        number = len(rounds) + 1
        if state["waiting"]:
            item = state["waiting"].pop(0)
            rounds.append(self._round(number, item["prompt"], item["rel"]))
            state["step"] = "checking the next existing take"
        elif state["new_takes"] >= state["max_new"]:
            state.update(status="limit", reason=WHY["limit"], step=None)
        else:
            revised = state.get("next_prompt")
            rounds.append(self._round(number, revised or state["base_prompt"] or current["prompt"], None,
                                      state.get("next_because") if revised else None))
            if revised:
                state.update(base_prompt=revised, next_prompt=None, next_because=None)
            state["step"] = "queueing a new take"
