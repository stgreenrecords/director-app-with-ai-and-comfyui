"""Local, advisory coverage review. Read shot descriptions, never media or approval state changes."""
from __future__ import annotations

import re
from itertools import groupby

from plans import ShotPlans
from takes import main_prompt


# Prefer an explicit crop to a focal length. A wide lens can still frame a close-up.
SIZE = {
    "detail": r"extreme close(?: up| shot)?|macro(?: shot)?|insert(?: shot)?|ecu|деталь|макро|сверхкрупн\w*",
    "medium": r"medium(?: close(?: up| shot)?)?|mid shot|waist up|mcu|ms|средн\w* план\w*|средний|по пояс",
    "wide": r"wide(?= shot| view| framing|,|$)|long shot|full (?:length|body|shot)|establishing shot|ws|общий|общего плана|дальний|в полный рост",
    "close": r"close(?: up| shot|(?=,|$))|cu|head and shoulders|tight portrait|крупн\w* план\w*|крупный|крупно",
}
ANGLE = {
    "overhead": r"overhead|top down|bird.s eye|straight down|строго сверху|вертикально сверху",
    "low": r"low angle|floor level|from below|low profile|снизу|нижний ракурс|от пола",
    "high": r"high angle|from (?:slightly )?above|сверху|верхний ракурс",
    "shoulder": r"over (?:the |her |his )?shoulder|ots|через плечо|из за плеча",
    "side": r"profile|side view|from the side|сбоку|профиль|в профиль",
    "back": r"from behind|rear view|сзади|со спины",
    "front": r"frontal|front view|head on|from the front|in front of (?:her|him|them)|анфас|фронтальн\w*",
    "level": r"eye level|eye height|на уровне глаз",
}
MOTION = {
    "static": r"locked off|(?:locked|static|fixed)(?: (?:camera|shot|view)|(?=,|$))|camera (?:is |stays )?(?:still|stationary|locked|static|fixed(?! to))|статика|статичн\w*|неподвижн\w* камер\w*|камера неподвижна",
    "mounted": r"camera (?:is )?(?:fixed|attached|strapped) to|камера закреплена на",
    "orbit": r"orbit\w*|circl(?:es|ing) (?:half way )?around|arcs? (?:fast )?around|half circle|circling|обл[её]т\w*|по дуге",
    "out": r"pulls? back|backs? away|backing away|races? backwards|dolly out|отъезд\w*|камера отступает",
    "in": r"push(?:es)? in|dolly in|track in|drifting (?:slowly )?closer|rushes toward|наезд\w*|камера приближается",
    "pan": r"pans?|panning|панорам\w*",
    "track": r"tracking(?: shot)?|camera tracks|follows? (?:behind |her|him|them)|glides?|travelling|проезд\w*|камера следует",
    "crane": r"crane\w*|кран\w*",
    "zoom": r"zoom\w*|зум\w*",
    "handheld": r"handheld|hand held|с рук|ручная камера",
}
FIELDS = {"size": SIZE, "angle": ANGLE, "motion": MOTION}
PATTERNS = {key: re.compile(r"\b(?:" + "|".join(f"(?P<{name}>{expr})" for name, expr in choices.items()) + r")\b")
            for key, choices in FIELDS.items()}
LENS = re.compile(r"\b(\d{1,3}(?:\.\d+)?)\s*(?:mm|мм)\b")
LOOK = re.compile(r"\b(?:toward(?:s)? the lens|(?:looks?|sings?|stares?) (?:straight |directly |up )?into (?:the )?(?:lens|camera)|в объектив|прямо в камеру)\b")
FACE = re.compile(r"\b(?:face (?:is|stays|remains) (?:large|prominent)|face fills (?:most of )?the frame|лицо занимает (?:весь|большую часть) кадр\w*)\b")
ALWAYS_MOVING = re.compile(r"\b(?:everything is in motion|camera (?:always moves|never stops|keeps moving|is constantly moving)|камера постоянно движется)\b")


def normalize(text):
    return " ".join(re.sub(r"[-‐‑–—]", " ", text or "").lower().split())


def describe(text):
    text = normalize(text)
    result = {}
    for key, pattern in PATTERNS.items():
        hits = [m.lastgroup for m in pattern.finditer(text)
                if not text[:m.start()].endswith(("no ", "not ", "без ", "не "))]
        result[key] = list(dict.fromkeys(hits))
    result["lens"] = list(dict.fromkeys(LENS.findall(text)))
    return result


def shot(row, answers, prompts):
    def field(name):
        return ShotPlans.answer(answers, name)

    framing = row.get("framing", "")
    split = describe(framing)
    plan_text = " · ".join(dict.fromkeys(t for t in (field("size"), field("angle"), field("movement")) if t))
    plan = describe(plan_text)
    for key, name in (("size", "size"), ("angle", "angle"), ("motion", "movement")):
        plan[key] = describe(field(name))[key] or plan[key]
    sources = {"split": split, "plan": plan}
    flags = []
    for name, prompt in prompts.items():
        if prompt:
            # Identity sheets often mention several angles before the actual camera instruction.
            body = re.split(r"(?i)detailed_description\s*:", prompt)[-1]
            sources[name] = describe(body)
    for key in (*FIELDS, "lens"):
        known = [set(src[key]) for src in sources.values() if src[key]]
        if len(known) > 1 and not set.intersection(*known):
            flags.append(key)
    effective = {key: next((s[key][0] for s in (plan, split, sources.get("setup"), sources.get("take"))
                            if s and s[key]), None) for key in (*FIELDS, "lens")}
    prompt_text = normalize(" ".join(t for t in prompts.values() if t))
    face = bool(FACE.search(prompt_text))
    moving = bool(ALWAYS_MOVING.search(prompt_text))
    if face and (effective["size"] == "wide" or "wide" in describe(row.get("action"))["size"]):
        flags.append("face")
    if moving and effective["motion"] == "static":
        flags.append("moving")
    direct = bool(LOOK.search(normalize(" ".join([field("facing"), framing, row.get("action") or "", prompt_text]))))
    return dict(**effective, id=row["id"], title=row.get("title", ""), seconds=row.get("seconds"),
                section=row.get("camera_section", ""), note=row.get("camera_note", ""),
                sources=sources, framing=framing, plan_text=plan_text, flags=flags,
                direct=direct, face=face, moving=moving)


def runs(rows):
    for key in ("size", "angle", "motion", "direct", "face", "moving"):
        for value, group in groupby(rows, lambda r: r[key]):
            items = list(group)
            if not value or len(items) < 3:
                continue
            yield dict(key=key, value=value, start=items[0]["number"], end=items[-1]["number"],
                       seconds=round(sum(r["seconds"] for r in items), 2) if all(r["seconds"] for r in items) else None,
                       noted=any(r["note"] for r in items))


def review(shots, plans=None, prompts=None):
    rows = []
    for i, row in enumerate(shots, 1):
        sid = row.get("shot_id")
        entry = shot(row, (plans or {}).get(sid, {}), (prompts or {}).get(sid, {}))
        entry["number"] = i
        rows.append(entry)
    missing = []
    if len(rows) >= 5:
        for key, target in (("size", "wide"), ("size", "detail"), ("motion", "static")):
            if sum(bool(r[key]) for r in rows) >= len(rows) * .75 and not any(r[key] == target for r in rows):
                missing.append(target)
    sections = []
    for r in rows:
        if r["section"] or not sections:
            sections.append(dict(name=r["section"], start=r["number"], setups=set()))
        sections[-1]["end"] = r["number"]
        if r["size"] and (r["angle"] or r["motion"]):
            sections[-1]["setups"].add((r["size"], r["angle"], r["motion"], r["lens"]))
    previous = set()
    for block in sections:
        current = block.pop("setups")
        block["same"] = bool(current and previous == current)
        previous = current
    return dict(rows=rows, runs=list(runs(rows)), missing=missing, sections=sections)


def project_review(current, jobs):
    """Use only the current project's linked shots and the exact output selected for each take."""
    shots = current.story.camera_rows()
    selected = {}
    for record in current.inbox.db.data["takes"].values():
        if record.get("decision") == "approved" and not record.get("missing") and record.get("shot_id"):
            sid = record["shot_id"]
            if sid not in selected or (record.get("decided_at") or "") > (selected[sid].get("decided_at") or ""):
                selected[sid] = record
    outputs = {}
    for job in jobs:
        if job.get("project") == current.project["id"] and job.get("kind") == "take" and job.get("status") == "done":
            for rel in job.get("outputs") or []:
                outputs[rel.replace("\\", "/")] = (job.get("params") or {}).get("prompt")
    plans, prompts = {}, {}
    for row in shots:
        if not (sid := row.get("shot_id")):
            continue
        try:
            plans[sid] = current.plans.load(sid)["answers"]
            prompts[sid] = {"setup": (current.setups.load(sid) or {}).get("prompt")}
        except KeyError:
            continue
        if record := selected.get(sid):
            prompt = outputs.get((record.get("rel") or "").replace("\\", "/"))
            if not prompt:
                report = current.inbox.report(record) or {}
                prompt = main_prompt(report.get("generation") or {})
            prompts[sid]["take"] = prompt
    return review(shots, plans, prompts)
