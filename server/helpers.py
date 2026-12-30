"""Craft helpers: short film-craft decision cards that travel with the assistant's requests.

A helper is a skill in skills/<name>/ whose references hold decision cards on one craft: lighting, blocking and
camera, performance, voice, continuity, design, effects, creatures, suspense, horror, visual language and
production order. The assistant runs in an empty folder and cannot load a skill itself, so Director puts the
cards that suit a request at its end. A card is used only where the material raises its question. Helpers
propose; they never approve a plan, an image or a take, and never decide a story fact.

A project may change which helpers go with which request in its settings, under `craft_helpers`, for example
{"plan-main": ["blocking-and-camera"], "story": []}. An empty list switches the helpers off for that request.
A project's own copy of a helper (<project>/.claude/skills/<name> or <project>/.agents/skills/<name>) replaces
the one shipped with Director.
"""
from __future__ import annotations

import re
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
CARDS = "references/decisions.md"
LIMIT = 80_000
# Which helpers go with which request. "name" sends the helper's decision cards; "name:extra" also sends
# references/extra.md. The two plan uses are the two reviewers of a shot plan.
USES = {
    "story": ["horror-direction:horror-setup", "suspense-direction", "visual-language"],
    "split": ["blocking-and-camera:camera-coverage", "visual-language", "assistant-director",
              "horror-direction:horror-setup", "suspense-direction"],
    "plan-main": ["blocking-and-camera:camera-coverage", "directing-performance", "voice-direction",
                  "cinematic-lighting"],
    "plan-edge": ["script-supervision", "production-design", "effects-previsualization", "creature-design",
                  "suspense-direction", "visual-language", "costume-design"],
    "video": ["directing-performance", "voice-direction", "blocking-and-camera", "cinematic-lighting", "visual-language"],
    "image": ["cinematic-lighting", "production-design", "creature-design", "costume-design"],
}
PLAN = {"main": "plan-main", "edge": "plan-edge"}   # the two reviewers of a shot plan
NAME = re.compile(r"[a-z0-9][a-z0-9-]*")


def _home(project_root, name: str) -> Path | None:
    """The project's own copy of a helper if it has one, otherwise the one shipped with Director."""
    homes = [Path(project_root) / ".claude" / "skills" / name, Path(project_root) / ".agents" / "skills" / name,
             APP / "skills" / name]
    return next((home for home in homes if (home / "SKILL.md").is_file()), None)


def about(home: Path) -> str:
    """What the helper is for: the description in its SKILL.md front matter, as one line."""
    try:
        text = (home / "SKILL.md").read_text(encoding="utf-8-sig")
    except OSError:
        return ""
    front = re.match(r"\A---\s*\n(.*?)\n---", text, re.S)
    match = re.search(r"^description:\s*(.+)$", front.group(1) if front else "", re.M)
    return match.group(1).strip().strip("\"'") if match else ""


def _fit(text: str, room: int) -> str:
    """The text cut to the room left, at the end of a whole card or line."""
    if len(text) <= room:
        return text
    return text[: max(0, text.rfind("\n", 0, room))].rstrip()


def chosen(use: str, configured=None) -> list[str]:
    """The helpers for one kind of request: the project's own list when it gives one, otherwise Director's."""
    listed = configured.get(use) if isinstance(configured, dict) else None
    return [item for item in (listed if isinstance(listed, list) else USES.get(use, [])) if isinstance(item, str)]


def load(project_root, use: str, configured=None, limit: int = LIMIT, *, asset_kind=None) -> list[dict]:
    """The cards sent with one kind of request, in order: [{"file", "text", "helper", "about"}]."""
    entries, seen, used = [], set(), 0
    for item in chosen(use, configured):
        name, _, extras = item.partition(":")
        # Empty location plates have no wardrobe. An explicit project list still takes precedence.
        if (use == "image" and asset_kind == "location" and name == "costume-design"
                and not (isinstance(configured, dict) and isinstance(configured.get(use), list))):
            continue
        if not NAME.fullmatch(name):
            continue
        home = _home(project_root, name)
        if home is None:
            continue
        files = [CARDS] + [f"references/{extra}.md" for extra in extras.split(",") if NAME.fullmatch(extra)]
        for rel in files:
            path = home / rel
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            text = re.sub(r"\A---.*?---\s*", "", path.read_text(encoding="utf-8-sig"), flags=re.S).strip()
            text = _fit(text, limit - used)
            if text:
                used += len(text)
                entries.append({"file": f"{name}/{rel}", "text": text, "helper": name, "about": about(home)})
    return entries


def files(entries: list[dict]) -> list[str]:
    return [entry["file"] for entry in entries]


def rule(entries: list[dict], kind: str) -> list[str]:
    """The lines a request adds to its rules when helper cards follow. kind: findings | prompt."""
    if not entries:
        return []
    lines = [
        "- Craft helper cards follow at the end of this request. They are film-craft decisions distilled from books, "
        "in our own words. Use a card only when this material raises the question it answers, and pass over the "
        "others without comment. A card never overrides the director's decisions, the project's rules or the plan: "
        "where a card disagrees with one of them, say so instead of following the card."]
    if kind == "prompt":
        lines.append(
            "- The cards help you decide what to describe. Nothing of them goes into the prompt text: no card IDs, "
            "headings, reasoning or checks. If a card shows that the plan leaves something open, put it in "
            "`questions`; do not settle it yourself.")
    else:
        lines.append(
            "- A card is a reason for a point only when the material leaves the card's question unanswered in a way "
            "that will cost takes or weaken the piece, or contradicts what the material itself states. Name the card "
            "ID in such a point (for example CL4); where a source is asked for, give the author named in square "
            "brackets on the card. A different creative choice is not a fault.")
    return lines


def block(entries: list[dict]) -> list[str]:
    """The cards as the closing section of a request."""
    if not entries:
        return []
    lines = ["", "== Craft helpers (use only the cards this material calls for) =="]
    shown = set()
    for entry in entries:
        lines += [f"### {entry['file']}"]
        if entry["helper"] not in shown and entry["about"]:
            shown.add(entry["helper"])
            lines.append(f"Use for: {entry['about']}")
        lines += [entry["text"], ""]
    return lines
