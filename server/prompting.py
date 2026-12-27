"""What Director asks the assistant: prompt writing with the project's skills, and take-versus-prompt checks.

The assistant's answers are suggestions and observations. A suggested prompt is only used when the
user accepts it; a prompt check never approves or rejects a take.
"""
from __future__ import annotations

import glob
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

import helpers
import language

STATUSES = ("OBSERVED", "MISMATCH", "UNKNOWN")
GUIDANCE_LIMIT = 60_000

PROMPT_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["prompt", "notes", "questions"],
    "properties": {"prompt": {"type": "string"}, "notes": {"type": "array", "items": {"type": "string"}},
                   "questions": {"type": "array", "items": {"type": "string"}}},
}
FIT_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["beats", "defects"],
    "properties": {
        "beats": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["beat", "status", "observed", "frames"],
            "properties": {"beat": {"type": "string"}, "status": {"type": "string", "enum": list(STATUSES)},
                           "observed": {"type": "string"}, "frames": {"type": "string"}}}},
        "defects": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["defect", "frames"],
            "properties": {"defect": {"type": "string"}, "frames": {"type": "string"}}}},
    },
}
# Guidance for each video model. A project may override any file with its own copy at the same path; the rest is
# read from the skills shipped with Director.
SOUND = ".claude/skills/video-prompting/references/sound-design.md"
DEFAULT_GUIDANCE = {
    "Seedance 2.6": [".claude/skills/video-prompting/SKILL.md",
                     ".claude/skills/video-prompting/references/seedance.md", SOUND],
    "LTX": [".claude/skills/video-prompting/SKILL.md", ".claude/skills/video-prompting/references/ltx.md", SOUND],
    "MiniMax H3": [".claude/skills/video-prompting/SKILL.md", ".claude/skills/video-prompting/references/minimax.md",
                   SOUND],
}
MODEL_TEXT = {"Seedance 2.6": "Seedance 2.6 (ComfyUI partner node)",
              "LTX": "LTX 2.5 (local ComfyUI)", "MiniMax H3": "MiniMax H3 Ref2VA (local ComfyUI)"}
# Guidance for the prompt of one still image (a first or last frame, a location view, a character or prop
# reference): first what the picture holds (still-prompt-composition), then how to write it for the image model
# and as a photograph (image-prompting). It is kept apart from DEFAULT_GUIDANCE, which lists the video models
# offered on the Generate page; a project may override it under the same key in its assistant_guidance setting.
# Each image model has its own page and its own key.
IMAGE = "Image"
IMAGE_IDEOGRAM = "Image · Ideogram 4.6"


def _image_pages(model_page: str) -> list[str]:
    return [".claude/skills/still-prompt-composition/SKILL.md",
            ".claude/skills/still-prompt-composition/references/decisions.md",
            ".claude/skills/image-prompting/SKILL.md",
            f".claude/skills/image-prompting/references/{model_page}",
            ".claude/skills/image-prompting/references/photorealism.md"]


IMAGE_SEEDREAM = "Image · Seedream 5.5"
IMAGE_GUIDANCE = {IMAGE: _image_pages("nano-banana.md"), IMAGE_IDEOGRAM: _image_pages("ideogram.md"),
                  IMAGE_SEEDREAM: _image_pages("seedream.md")}


def load_image_guidance(project_root, configured=None, shared_root=None, engine=None) -> list[dict]:
    """The still-image skills' text sent with every request for an image prompt: [{"file", "text"}]."""
    key = {"ideogram": IMAGE_IDEOGRAM, "seedream": IMAGE_SEEDREAM}.get(engine, IMAGE)
    return load_guidance(project_root, key, {**IMAGE_GUIDANCE, **(configured or {})}, shared_root)


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _section(text: str, number: str) -> str:
    """One numbered '## N.' section of a Markdown file."""
    match = re.search(rf"^## {re.escape(number)}\..*?(?=^## \d+\.|\Z)", text, re.S | re.M)
    return match.group(0).strip() if match else ""


def load_guidance(project_root, family: str, configured=None, shared_root=None) -> list[dict]:
    """The skill and rule files used for this model, in order: [{"file", "text"}].

    A project's own files come first. Model skills (not a project's own rules) that the project does not have
    are read from shared_root, the folder Director's skills are installed in."""
    own = Path(project_root)
    entries, seen, used = [], set(), 0
    pages = configured or DEFAULT_GUIDANCE
    if family == "Seedance 2.6" and family not in pages:
        pages = DEFAULT_GUIDANCE
    for item in pages.get(family, []):
        spec, _, section = item.partition("#")
        root = own
        if shared_root and spec.startswith(".claude/skills/"):
            there = glob.glob(str(own / spec)) or glob.glob(str(own / spec.replace(".claude", ".agents", 1)))
            if not there:   # Director's own copy: <app>/skills/...
                root = Path(shared_root)
                spec = spec.replace(".claude/", "", 1)
        if "*" in spec:
            paths = sorted(glob.glob(str(root / spec))) or sorted(glob.glob(str(root / spec.replace(".claude", ".agents", 1))))
        else:
            paths = [str(root / spec)]
        for raw in paths:
            path = Path(raw)
            if not path.is_file():  # skills installed for Codex live beside the Claude ones
                path = Path(str(path).replace(".claude", ".agents", 1))
            if not path.is_file() or path in seen:
                continue
            seen.add(path)
            text = path.read_text(encoding="utf-8-sig")
            text = _section(text, section) if section else re.sub(r"\A---.*?---\s*", "", text, flags=re.S)
            text = text.strip()[: max(0, GUIDANCE_LIMIT - used)]
            if text:
                used += len(text)
                name = path.relative_to(root).as_posix() + (f" (section {section})" if section else "")
                entries.append({"file": name, "text": text})
    return entries


def prompt_request(family: str, shot: str, images: list[dict], duration, instruction: str, draft: str, other: dict,
                   guidance: list[dict], plan: str = "", blurb: str = "this project", stitch: str = "",
                   cards: list[dict] | None = None, *, workflow_kind=None) -> str:
    """cards: craft helper cards (see helpers.py); they follow the model's own guidance."""
    cards = cards or []
    lines = [
        f"You are helping the director of {blurb} write the video generation prompt for "
        f"one shot, for {MODEL_TEXT.get(family, family)}.",
        "", "Rules:",
        "- The director is the only creative authority. Keep the action, the order of events, the exact dialogue, the "
        "cut structure and the camera intent they give. Add no story, dialogue, music or events of your own.",
        "- Follow the guidance at the end exactly; it is this project's own skill and rule text for this model.",
        ("- Use attached pictures only for their assigned roles. Keep the intended changes. Describe the path "
         "between endpoints without repeating a full character brief." if family == "Seedance 2.6" else
         "- Look at the attached images. When you first name a character, describe the appearance and wardrobe that is "
         "actually visible in them. Do not describe things the images contradict."),
        "- Write the sound design as part of the prompt, following the sound design guidance: the exact dialogue with "
        "its speaker and delivery, the sounds the visible action makes, the ambience of the place, and any silence or "
        "designed sound the plan asks for. Put it where this model expects sound. Add no music or designed sound the "
        "plan does not ask for; propose such ideas under questions.",
        "- Keep seeds, duration, resolution and other settings out of the prompt text.",
        "- If something you need is missing, or the request conflicts with an image, say so in notes or questions "
        "rather than inventing it.",
        *helpers.rule(cards, "prompt"),
        *language.answer_rule(), *language.prompt_rule(),
        "", "Return `prompt` (ready to paste into the workflow), `notes` (short points: what you changed, assumed or "
        "could not resolve) and `questions` (things only the director can decide; may be empty).",
        "", "== Shot ==", f"Shot: {shot or 'unnamed'}", f"Target model: {MODEL_TEXT.get(family, family)}"]
    if family == "Seedance 2.6":
        reference_mode = workflow_kind == "pictures"
        lines.append("Use reference mode. Address each attached picture by its @imageN tag in the order below."
                     if reference_mode else
                     "Use first and last frame mode. Describe the path between the endpoints without reference tags.")
    if duration:
        lines.append(f"Duration set in the workflow: {duration} s")
    if images:
        lines.append("Images attached, in this order:")
        lines += [f"- image-{i + 1}: {image['use']} (file {image['name']})" for i, image in enumerate(images)]
    else:
        lines.append("No images are attached.")
    if instruction.strip():
        lines += ["", "== What the director wants ==", instruction.strip()]
    if draft.strip():
        lines += ["", f"== Current prompt for {family} (revise this) ==", draft.strip()]
    if other and other.get("text", "").strip():
        lines += ["", f"== The same shot, written for {other['family']} (carry its content over to {family}'s format) ==",
                  other["text"].strip()]
    if plan.strip():
        lines += ["", "== Shot plan (the director's answers; the prompt must agree with it) ==", plan.strip()]
    if stitch.strip():
        lines += ["", stitch.strip()]
    lines += ["", "== Guidance =="]
    for entry in guidance:
        lines += [f"### {entry['file']}", entry["text"], ""]
    if not guidance:
        lines.append("(No project guidance files were found for this model.)")
    lines += helpers.block(cards)
    return "\n".join(lines)


def fit_request(prompt: str, family: str, sheets: list[str], blurb: str = "this project") -> str:
    lines = [
        f"You are checking one generated video take against its prompt for {blurb}.",
        *language.answer_rule(),
        "", "Attached images:"]
    lines += [f"- image-{i + 1}: {text}" for i, text in enumerate(sheets)]
    lines += [
        "", "Split the prompt below into its main visible beats (at most 8): the opening composition, each action in "
        "order, the camera behaviour, the ending composition, and each named character's appearance. For every beat "
        "report what the frames actually show and choose one status:",
        "- OBSERVED: the frames show it.",
        "- MISMATCH: the frames show something different, or it is missing.",
        "- UNKNOWN: it cannot be judged from these frames (too small, between sampled frames, or not visual).",
        "", "Rules:",
        "- In `observed`, describe what is visible in your own words; do not repeat the prompt's sentence.",
        "- In `frames`, name the frame labels you relied on (for example f58-f125).",
        "- Sound, voices and spoken lines are always UNKNOWN: you only have still frames.",
        "- In `defects`, list visible generation defects with their frames: deformed hands or faces, objects appearing "
        "or vanishing, a character's face or clothing changing during the take, text that is garbled. Leave it empty "
        "when you see none.",
        "- Give no overall verdict, score, ranking or approval.",
        "", f"== Prompt that produced the take ({MODEL_TEXT.get(family, family or 'unknown model')}) ==", prompt.strip()]
    return "\n".join(lines)


def prompt_digest(prompt: str) -> str:
    return hashlib.sha1(prompt.encode("utf-8")).hexdigest()[:12]


def clean_fit(data: dict) -> dict:
    beats = []
    for beat in data.get("beats") or []:
        status = str(beat.get("status", "")).upper()
        beats.append({"beat": str(beat.get("beat", "")).strip(), "status": status if status in STATUSES else "UNKNOWN",
                      "observed": str(beat.get("observed", "")).strip(), "frames": str(beat.get("frames", "")).strip()})
    defects = [{"defect": str(d.get("defect", "")).strip(), "frames": str(d.get("frames", "")).strip()}
               for d in data.get("defects") or [] if str(d.get("defect", "")).strip()]
    return {"beats": beats[:12], "defects": defects[:12]}


def save_fit(folder: Path, result: dict, prompt: str) -> dict:
    record = {**clean_fit(result["data"]), "provider": result["provider"], "model": result.get("model"),
              "checked_at": now(), "prompt_sha1": prompt_digest(prompt),
              "role": "AI observations for the director; not a verdict or approval"}
    Path(folder, "prompt_fit.json").write_text(json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8")
    return record


def load_fit(folder: Path) -> dict | None:
    try:
        return json.loads(Path(folder, "prompt_fit.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def fit_counts(record: dict | None, prompt: str = "") -> dict | None:
    if not record:
        return None
    counts = {status.lower(): sum(b["status"] == status for b in record.get("beats", [])) for status in STATUSES}
    return {**counts, "defects": len(record.get("defects", [])), "provider": record.get("provider"),
            "checked_at": record.get("checked_at"),
            "stale": bool(prompt) and record.get("prompt_sha1") != prompt_digest(prompt)}


def first_frame(text: str):
    match = re.search(r"f(\d+)", text or "")
    return int(match.group(1)) if match else None


# ---------------------------------------------------------------- matching a take to its prompt from text alone
# The assistant never sees the take. A local model describes it (see evidence.py) and the assistant compares that
# text with the prompt, so the only tokens spent are on text.
CAUSES = ("prompt", "image", "model", "unknown")
MATCH_STATUSES = (*STATUSES, "ACCEPTED")     # ACCEPTED: it differs, in a way the director said does not matter
CHECKS_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["checks"],
    "properties": {"checks": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["about", "question", "frames", "region"],
        "properties": {"about": {"type": "string"}, "question": {"type": "string"},
                       "frames": {"type": "string", "enum": ["all", "first", "last", "first_last"]},
                       "region": {"type": "string", "enum": ["whole", "left", "right", "top", "bottom", "centre", "top_left",
                                                             "top_right", "bottom_left", "bottom_right"]}}}}},
}
MATCH_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["beats", "defects", "summary", "revised_prompt", "changed", "checks"],
    "properties": {
        "beats": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["beat", "status", "observed", "cause"],
            "properties": {"beat": {"type": "string"}, "status": {"type": "string", "enum": list(MATCH_STATUSES)},
                           "observed": {"type": "string"}, "cause": {"type": "string", "enum": [*CAUSES, ""]}}}},
        "defects": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"}, "revised_prompt": {"type": "string"}, "changed": {"type": "string"},
        "checks": CHECKS_SCHEMA["properties"]["checks"],
    },
}
CHECK_RULES = [
    "Rules for the questions (`checks`, at most 8, written in English):",
    "- A small local vision model will answer them while looking at frames of the take. It does not see the prompt.",
    "- Never put the expected answer into a question. Ask it to count, to copy writing letter by letter, to say "
    "where something is or what a person is doing. Wrong: \"Is the last word 'knife'?\" Right: \"Copy the last "
    "word of the fifth line letter by letter.\"",
    "- One fact per question, about something a still frame can show: who is in frame and what they wear, where "
    "each one stands, what a hand holds, a count of objects, readable writing, the state at the start or the end.",
    "- In `frames` choose what it should look at: first, last, first_last (to compare start and end) or all "
    "(an action that unfolds).",
    "- In `region` choose the part of the picture it gets: whole, or one part that is cut out and enlarged for it "
    "(left, right, top, bottom, centre, top_left, top_right, bottom_left, bottom_right). In a whole frame the model "
    "misses small things, so for a fact about something small (a label, a collar, a hand, a gap between objects, a "
    "slip of paper, a face in a wide shot) name the part where the prompt puts that thing. Use whole for a fact about "
    "the whole picture, and when the prompt does not say where the thing is.",
    "- To learn whether a thing moved, ask where it lies in the first and in the last frame (first_last), relative to "
    "something fixed beside it. Do not ask whether it moved.",
    "- Ask nothing about camera movement, length or spoken words: those are measured and transcribed separately.",
    "- In `about` name the part of the prompt the question tests, in a few words.",
]


def checks_request(prompt: str, family: str, blurb: str = "this project") -> str:
    return "\n".join([
        f"A video take was generated for {blurb} from the prompt below. Before anyone compares the take with the "
        "prompt, write the questions that will be put to a local vision model about the take.",
        "", *CHECK_RULES,
        "", f"== Prompt that produced the take ({MODEL_TEXT.get(family, family or 'unknown model')}) ==", prompt.strip()])


def match_request(prompt: str, family: str, evidence: str, earlier: list[dict], guidance: list[dict],
                  blurb: str = "this project", accepted: list[str] | None = None) -> str:
    """earlier: the previous rounds of this loop, [{"round", "changed", "mismatches": [...]}], oldest first.
    accepted: differences the director said do not matter in this run, each a plain sentence."""
    lines = [
        f"You are checking one generated video take against its prompt for {blurb}, and correcting the prompt when "
        "the prompt is what went wrong. You cannot see the take. You have text about it, produced on the director's "
        "computer: measurements, a local vision model's description and answers, and a transcript of the sound.",
        *language.answer_rule(),
        "", "How far to trust the text about the take:",
        "- Measurements (length, camera movement) are reliable. Camera behaviour is judged from them alone. When they "
        "say that the first and the last frame do not line up, something large moved or changed. If the prompt has a "
        "person acting or speaking close to the camera, that explains it. If the prompt asks for a still scene or an "
        "unchanged frame, or the vision model reports that the view shifted or that something appeared or vanished, "
        "it is a MISMATCH even though no camera move was measured.",
        "- The measurement follows whatever fills the picture. When the prompt frames a face or a body so close that "
        "it fills most of the frame and leaves only a blurred background, a measured zoom or slide of a few per cent "
        "can be the person leaning or lowering the head, not the camera. From the measurement alone camera behaviour "
        "is then UNKNOWN. It is a MISMATCH only when the vision model also reports that the framing changed: that "
        "something at the edges of the picture came into view or left it. Ask about the edges in `checks`.",
        "- Brief changes are measured reliably, but the measurement does not know what they are. A moving person, hand, "
        "sheet or shadow makes them, and in a shot with action they are expected: do not make a beat of them. When the "
        "prompt has nothing that moves or appears at that place and moment, or the close look names a thing the prompt "
        "does not put there (a light, a hand, an object), give it a beat of its own with the status MISMATCH and the "
        "cause model. When a change is measured where nothing should happen and the close look does not explain it, "
        "that beat is UNKNOWN: say where and when to look.",
        "- A face is small in a full-length or wide shot. There the vision model guesses at fine features (stubble, "
        "wrinkles, eye colour) and mixes up left and right of a head or a gaze. When a single answer about such a "
        "face is the only evidence against the prompt, the status is UNKNOWN; when the general description or a "
        "second answer says the same, it is a MISMATCH.",
        "- The transcript is reliable for the words spoken, not for who speaks or how the voice sounds.",
        "- The vision model reads printed and handwritten text well, but it miscounts, misses small or fast things "
        "and sometimes names an object that is not there. When its answers contradict each other, or do not cover a "
        "beat, the status is UNKNOWN, not MISMATCH.",
        "- About something small, an answer given from an enlarged part of the picture outweighs the general "
        "description, which was made from whole frames. When only whole frames speak about a small thing and say it "
        "is missing, the status is UNKNOWN: ask about it again in `checks`, with the part of the picture named.",
        "", "What to return:",
        "- `beats`: the prompt's main beats (at most 8): the opening composition, each action in order, the camera "
        "behaviour, the ending, each spoken line, each named character's look, any writing that must be readable. For "
        "each: OBSERVED (the text shows it), MISMATCH (the text shows something different, or shows it missing) or "
        "UNKNOWN. In `observed` say what the text says, in your own words.",
        "- For every MISMATCH give `cause`: `prompt` (the wording allowed or asked for it, or a needed sentence is "
        "missing), `image` (an input frame or reference shows it that way, so wording cannot fix it), `model` (the "
        "video model cannot do this reliably, for example writing new readable text) or `unknown`. Leave `cause` "
        "empty for other statuses.",
        "- `defects`: generation defects the text reports (deformed hands, garbled writing, objects changing).",
        "- `summary`: two sentences for the director: what matches and what does not.",
        "- `revised_prompt`: only when at least one MISMATCH has the cause `prompt`. Then return the whole prompt "
        "again with only the responsible sentences changed or one missing sentence added. Keep everything else word "
        "for word: the action, the order, the dialogue, the tags and section labels, the language it is written in. "
        "Add no new story, dialogue, sound or camera move. Otherwise return an empty string.",
        "- `changed`: one sentence saying what you changed and why, or an empty string.",
        "- `checks`: the questions for the local model about the next take of this shot (see the rules below). Keep the "
        "questions that worked, replace the ones whose answers were useless.",
        "- Give no approval, score or ranking. Whether a take is good is the director's decision.",
        "", *CHECK_RULES]
    if accepted:
        lines += ["", "== Differences the director accepts in this run ==",
                  *[f"- {text}" for text in accepted],
                  "A beat whose only difference from the prompt is of these kinds gets the status ACCEPTED, not MISMATCH: "
                  "say in `observed` what differs, give no cause, and do not change the prompt for it. Split a beat in "
                  "two when one part is accepted and another part is a real mismatch. Everything else is judged as "
                  "before."]
    if earlier:
        lines += ["", "== Earlier rounds of this loop (the prompt was already changed as described) =="]
        for item in earlier:
            lines.append(f"- Round {item['round']}: changed: {item.get('changed') or 'nothing'}; still mismatched: "
                         + ("; ".join(item.get("mismatches") or []) or "nothing"))
        lines.append("If the same mismatch survived a change of wording, its cause is probably not the prompt: say so "
                     "in its `cause` and do not rewrite the same sentence again.")
    lines += ["", f"== Prompt that produced the take ({MODEL_TEXT.get(family, family or 'unknown model')}) ==",
              prompt.strip(), "", "== Text about the take ==", evidence.strip()]
    if guidance:
        lines += ["", "== How prompts for this model are written (follow it when you revise) =="]
        lines += [f"--- {entry['file']} ---\n{entry['text']}" for entry in guidance]
    return "\n".join(lines)


def clean_match(data: dict) -> dict:
    beats = []
    for beat in data.get("beats") or []:
        status = str(beat.get("status", "")).upper()
        status = status if status in MATCH_STATUSES else "UNKNOWN"
        cause = str(beat.get("cause") or "").lower()
        beats.append({"beat": str(beat.get("beat", "")).strip(), "status": status,
                      "observed": str(beat.get("observed", "")).strip(),
                      "cause": (cause if cause in CAUSES else "unknown") if status == "MISMATCH" else ""})
    return {"beats": beats[:12], "defects": [str(d).strip() for d in data.get("defects") or [] if str(d).strip()][:12],
            "summary": str(data.get("summary") or "").strip(), "revised_prompt": str(data.get("revised_prompt") or "").strip(),
            "changed": str(data.get("changed") or "").strip(), "checks": data.get("checks") or []}
