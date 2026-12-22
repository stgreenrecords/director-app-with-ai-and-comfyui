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
    "LTX": [".claude/skills/video-prompting/SKILL.md", ".claude/skills/video-prompting/references/ltx.md", SOUND],
    "MiniMax H3": [".claude/skills/video-prompting/SKILL.md", ".claude/skills/video-prompting/references/minimax.md",
                   SOUND],
}
MODEL_TEXT = {"LTX": "LTX 2.5 (local ComfyUI)", "MiniMax H3": "MiniMax H3 Ref2VA (local ComfyUI)"}
# Guidance for the prompt of one still image (a first or last frame, a location view, a character or prop
# reference): first what the picture holds (still-prompt-composition), then how to write it for the image model
# and as a photograph (image-prompting). It is kept apart from DEFAULT_GUIDANCE, which lists the video models
# offered on the Generate page; a project may override it under the same key in its assistant_guidance setting.
IMAGE = "Image"
IMAGE_GUIDANCE = {IMAGE: [".claude/skills/still-prompt-composition/SKILL.md",
                          ".claude/skills/still-prompt-composition/references/decisions.md",
                          ".claude/skills/image-prompting/SKILL.md",
                          ".claude/skills/image-prompting/references/nano-banana.md",
                          ".claude/skills/image-prompting/references/photorealism.md"]}


def load_image_guidance(project_root, configured=None, shared_root=None) -> list[dict]:
    """The still-image skills' text sent with every request for an image prompt: [{"file", "text"}]."""
    return load_guidance(project_root, IMAGE, {**IMAGE_GUIDANCE, **(configured or {})}, shared_root)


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
    for item in (configured or DEFAULT_GUIDANCE).get(family, []):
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
                   cards: list[dict] | None = None) -> str:
    """cards: craft helper cards (see helpers.py); they follow the model's own guidance."""
    cards = cards or []
    lines = [
        f"You are helping the director of {blurb} write the video generation prompt for "
        f"one shot, for {MODEL_TEXT.get(family, family)}.",
        "", "Rules:",
        "- The director is the only creative authority. Keep the action, the order of events, the exact dialogue, the "
        "cut structure and the camera intent they give. Add no story, dialogue, music or events of your own.",
        "- Follow the guidance at the end exactly; it is this project's own skill and rule text for this model.",
        "- Look at the attached images. When you first name a character, describe the appearance and wardrobe that is "
        "actually visible in them. Do not describe things the images contradict.",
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
