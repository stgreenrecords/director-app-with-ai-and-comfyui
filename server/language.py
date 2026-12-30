"""Working language of the app.

Director's own wording is written in English in its source. When the director switches language, the assistant
(Codex or Claude Code, nothing else) translates, in one run: every interface text, and every piece of content in
every project. Nothing is kept from an earlier language: the translated interface replaces the previous one and the
content is rewritten in place. English needs no interface translation, because English is the source itself.

Interface texts are found by reading the page scripts, the page markup and the server modules for their string
literals; a text with changing parts ("Create 3 shot(s)") becomes a pattern ("Create {0} shot(s)"). The page then
replaces what it displays by looking each text up, so no screen had to be rewritten for this.
"""
from __future__ import annotations

import ast
from base64 import b64decode, b64encode
from contextlib import ExitStack
from copy import deepcopy
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from store import _atomic_write

APP = Path(__file__).resolve().parent.parent

# The twenty languages offered: the most widely spoken, by total speakers. English is the language of the source.
LANGUAGES = [
    ("en", "English", "English"), ("zh", "Chinese (Simplified)", "中文"), ("hi", "Hindi", "हिन्दी"),
    ("es", "Spanish", "Español"), ("fr", "French", "Français"), ("ar", "Arabic", "العربية"),
    ("bn", "Bengali", "বাংলা"), ("pt", "Portuguese", "Português"), ("ru", "Russian", "Русский"),
    ("ur", "Urdu", "اردو"), ("id", "Indonesian", "Bahasa Indonesia"), ("de", "German", "Deutsch"),
    ("ja", "Japanese", "日本語"), ("tr", "Turkish", "Türkçe"), ("ko", "Korean", "한국어"),
    ("vi", "Vietnamese", "Tiếng Việt"), ("it", "Italian", "Italiano"), ("ta", "Tamil", "தமிழ்"),
    ("te", "Telugu", "తెలుగు"), ("mr", "Marathi", "मराठी"),
]
NAMES = {code: name for code, name, _ in LANGUAGES}
RIGHT_TO_LEFT = {"ar", "ur"}

WEB_FILES = ("takes.html", "takes.js", "generate.js", "assist.js", "plan.js", "studio.js", "setup.js", "story.js", "i18n.js", "inspection.js",
             "onboarding.html", "onboarding.js", "drafts.js")
SERVER_FILES = ("main.py", "story.py", "pipeline.py", "plans.py", "assets.py", "takes.py", "director.py", "projects.py",
                "assistant.py", "native_bridge.py", "images.py", "compose.py", "language.py", "onboarding.py", "drafts.py",
                "first_read.py", "deep_read.py", "quality.py", "loop.py", "image_evidence.py", "frame_pair.py")
# Functions whose texts are requests to the assistant or files on disk, never shown in the page.
NOT_SHOWN = {"challenge_request", "review_request", "reader_request", "compare_request", "proposal_request",
             "stitch_context", "_rules", "material", "render", "select_stops", "focused", "_questions",
             "boundaries", "segment", "extend", "suggestion_request", "comparison",
             "write_request", "prompt_request", "fit_request", "review_request", "verify_request", "_skill_block",
             "stitching_skill", "translation_request", "model_request", "build_prompt", "recipe", "_recipes", "needs"}
SCHEMA_WORDS = {"object", "string", "array", "integer", "number", "boolean", "properties", "required", "items", "type",
                "additionalProperties", "enum", "minimum", "maximum"}
# One-word lower-case texts that are shown as they are (states and the like). Other lower-case single words in the
# source are keys, tag names or event names, not wording.
SHOWN_WORDS = {"queued", "running", "done", "failed", "cancelled", "cancelling", "submitting", "story", "join", "sheet",
               "choose", "optional", "missing", "ready", "candidate", "waiting", "blocked", "provided", "approved",
               "pending", "rejected", "maybe", "recommended", "none", "updated", "resolved", "hidden", "sec"}
PLACEHOLDER = re.compile(r"\{(\d+)\}")


# ---------------------------------------------------------------------------------------------- reading the source
def _unescape(text: str) -> str:
    def swap(match):
        code = match.group(1)
        if code[0] == "u":
            return chr(int(code[1:], 16))
        return {"n": "\n", "t": "\t", "r": "", "0": ""}.get(code, code)
    return re.sub(r"\\(u[0-9a-fA-F]{4}|.)", swap, text, flags=re.S)


def js_texts(source: str) -> list[str]:
    """Every string and template literal of a script. A template's `${...}` parts become {0}, {1}, ..."""
    found: list[str] = []
    length = len(source)

    def string(i: int, quote: str) -> int:
        start = i + 1
        i = start
        while i < length and source[i] != quote:
            i += 2 if source[i] == "\\" else 1
        found.append(_unescape(source[start:i]))
        return i + 1

    def template(i: int) -> int:
        parts, piece, slot = [], [], 0
        i += 1
        while i < length and source[i] != "`":
            if source[i] == "\\":
                piece.append(source[i:i + 2])
                i += 2
            elif source.startswith("${", i):
                parts.append(_unescape("".join(piece)) + "{" + str(slot) + "}")
                piece, slot = [], slot + 1
                i = code(i + 2, True)
            else:
                piece.append(source[i])
                i += 1
        parts.append(_unescape("".join(piece)))
        found.append("".join(parts))
        return i + 1

    def code(i: int, inside: bool) -> int:
        depth, last = 0, ""
        while i < length:
            c = source[i]
            if c in "\"'":
                i = string(i, c)
                last = "x"
            elif c == "`":
                i = template(i)
                last = "x"
            elif source.startswith("//", i):
                i = source.find("\n", i)
                i = length if i < 0 else i
            elif source.startswith("/*", i):
                i = source.find("*/", i)
                i = length if i < 0 else i + 2
            elif c == "/" and last in "(,=:[!&|?{};\n" + "":   # a regular expression, not a division
                i += 1
                in_class = False
                while i < length and (source[i] != "/" or in_class):
                    if source[i] == "\\":
                        i += 1
                    elif source[i] == "[":
                        in_class = True
                    elif source[i] == "]":
                        in_class = False
                    elif source[i] == "\n":
                        break
                    i += 1
                i += 1
                last = "x"
            else:
                if c == "{":
                    depth += 1
                elif c == "}":
                    if inside and depth == 0:
                        return i + 1
                    depth -= 1
                if not c.isspace():
                    last = c
                elif c == "\n" and last not in ")]}x" and not last.isalnum():
                    last = "\n"
                i += 1
        return i

    code(0, False)
    return found


def html_texts(source: str) -> list[str]:
    source = re.sub(r"<(script|style)\b.*?</\1>", " ", source, flags=re.S | re.I)
    texts = [re.sub(r"\s+", " ", t).strip() for t in re.findall(r">([^<>]+)<", source)]
    texts += re.findall(r'\b(?:title|placeholder|aria-label)="([^"]+)"', source)
    return [t for t in texts if t]


def py_texts(source: str) -> list[str]:
    """Strings of a server module that can reach the page: messages, labels, hints. Requests to the assistant,
    docstrings, keys and schema words are left out."""
    tree = ast.parse(source)
    skip: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                skip.add(id(body[0].value))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in NOT_SHOWN:
            skip.update(id(child) for child in ast.walk(node))
        if isinstance(node, ast.Dict):   # keys are names, unless a key is itself a label ("Project folder")
            skip.update(id(key) for key in node.keys if key is not None and not (
                isinstance(key, ast.Constant) and isinstance(key.value, str)
                and re.fullmatch(r"[A-Z][A-Za-z]+( [A-Za-z]+)+", key.value)))
        if isinstance(node, ast.Subscript):
            skip.update(id(child) for child in ast.walk(node.slice))
        if isinstance(node, ast.Compare):
            skip.update(id(child) for child in ast.walk(node) if isinstance(child, ast.Constant))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in (
                "get", "pop", "setdefault", "startswith", "endswith", "split", "join", "replace", "strip", "encode",
                "decode", "glob", "sub", "match", "search", "findall", "compile", "getLogger", "rstrip", "lstrip", "format"):
            skip.update(id(child) for child in ast.walk(node) if isinstance(child, ast.Constant))
        if isinstance(node, ast.JoinedStr):   # the pieces of an f-string are read as one text below
            skip.update(id(child) for child in node.values if isinstance(child, ast.Constant))
    found = []
    for node in ast.walk(tree):
        if id(node) in skip:
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.append(node.value)
        elif isinstance(node, ast.JoinedStr):
            slot, parts = 0, []
            for value in node.values:
                if isinstance(value, ast.Constant):
                    parts.append(str(value.value))
                else:
                    parts.append("{" + str(slot) + "}")
                    slot += 1
            found.append("".join(parts))
    return found


def bank_texts(path: Path) -> list[str]:
    """The planning questions shown on the Plan step: topics, questions, hints, options."""
    try:
        bank = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    found = []
    for topic in bank.get("topics") or []:
        found.append(topic.get("title") or "")
        for question in topic.get("questions") or []:
            found += [question.get("text") or "", question.get("hint") or ""]
            for option in question.get("options") or []:
                found += [option.get("label") or "", option.get("hint") or ""]
    return found


def looks_like_wording(text: str, classes: set[str]) -> bool:
    """Is this literal something a person reads, and not a class list, a path, a key or a selector?"""
    bare = PLACEHOLDER.sub(" ", text).strip()
    if len(bare) < 2 or len(text) > 600 or not re.search(r"[A-Za-z]{2}", bare):
        return False
    if re.search(r"://|=>|^\s*[/#.<\[]|^\w+\((?!s\))|[{};]\s*$|^--", bare) or (" " not in bare and re.search(r"\\[dws]", bare)):
        return False
    if " " not in bare and re.search(r"\.(js|json|css|png|jpe?g|webp|mp4|md|py|html)\b", bare):
        return False   # a file name on its own; a sentence that mentions a file is still wording
    words = bare.split()
    if len(words) == 1:
        word = words[0].strip(".,:;!?…()\"'")
        if not re.fullmatch(r"[A-Za-z][A-Za-z'’()-]*", word) or word in SCHEMA_WORDS:
            return False
        if PLACEHOLDER.search(text):
            return len(re.sub(r"[^A-Za-z]", "", word)) >= 3
        if word.isupper() and len(word) > 2:
            return False       # INPUT, POST and the like
        if not word[0].isupper():
            return word in SHOWN_WORDS
        return not re.search(r"[a-z][A-Z]", word) and "-" not in word
    if all(re.fullmatch(r"[a-z0-9_-]+", w) and (w in classes or "-" in w or "_" in w) for w in words):
        return False   # a list of style classes
    return not all(re.fullmatch(r"[a-z0-9_.:#>+~*=\[\]()-]+", w) and re.search(r"[_.#>=\[\]]", w) for w in words)


def interface_texts(app_dir: Path = APP, extra_banks: list[Path] | None = None) -> list[str]:
    """Every interface text of the app, each once, patterns included (they carry {0}, {1}, ...)."""
    web, server = app_dir / "web", app_dir / "server"
    classes: set[str] = set()
    for name in ("style.css", "takes.css"):
        try:
            classes.update(re.findall(r"\.([A-Za-z][\w-]*)", (web / name).read_text(encoding="utf-8")))
        except OSError:
            pass
    raw: list[str] = []
    for name in WEB_FILES:
        path = web / name
        if path.is_file():
            source = path.read_text(encoding="utf-8")
            raw += html_texts(source) if name.endswith(".html") else js_texts(source)
    for name in SERVER_FILES:
        path = server / name
        if path.is_file():
            raw += py_texts(path.read_text(encoding="utf-8"))
    for bank in [app_dir / "defaults" / "questions.json", *(extra_banks or [])]:
        raw += bank_texts(bank)
    raw += [name for _, name, _ in LANGUAGES]
    seen, texts = set(), []
    for text in raw:
        text = re.sub(r"[ \t]+", " ", text).strip()
        if text in seen or not looks_like_wording(text, {c.lower() for c in classes}):
            continue
        if PLACEHOLDER.search(text) and not re.search(r"[A-Za-z]{3}", PLACEHOLDER.sub("", text)):
            continue   # only changing parts and punctuation: nothing to translate
        seen.add(text)
        texts.append(text)
    return texts


# ---------------------------------------------------------------------------------------------- the working language
CURRENT = {"code": "en", "name": "English"}   # set by LanguageDesk; read by the request builders


def answer_rule() -> list[str]:
    """Lines for a request to the assistant, so that what it writes for the director is in the working language."""
    if CURRENT["code"] == "en":
        return []
    return [f"- LANGUAGE: the director works in {CURRENT['name']}. Write every text you return for the director (verdicts, "
            f"points, principles, suggestions, questions, notes, loglines, script and shot text) in {CURRENT['name']}. "
            "Keep unchanged: the names of the answer's fields, fixed values (such as high, medium, low, ok, risk, conflict, "
            "opens, delays, overturns, confirms), tags in angle brackets, file names and the names of people and products."]


def prompt_rule() -> list[str]:
    if CURRENT["code"] == "en":
        return []
    return [f"- LANGUAGE OF THE PROMPT: write the prompt itself in {CURRENT['name']} as well, so the director can read and "
            "edit it. Keep section labels and tags that the model expects (for example subject_definitions:, <Subject 1>, "
            "<Picture 1>) exactly as they are. Director turns the prompt into English when it is sent to the model."]


TRANSLATION_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["items"],
    "properties": {"items": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["id", "text"],
        "properties": {"id": {"type": "string"}, "text": {"type": "string"}}}}},
}
MODEL_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["text"],
                "properties": {"text": {"type": "string"}}}
TERMS = ["shot", "take", "sequence", "story", "script", "shot split", "cut", "join", "frame", "first frame",
         "last frame", "library", "asset", "queue", "setup", "workflow", "prompt", "plan", "review", "challenge", "idea",
         "logline", "candidate", "point", "pull", "project", "assistant", "director", "unsorted", "reference image"]
KEEP = ("Do not translate or transliterate: names of people and characters; names of products and models (Director, "
        "ComfyUI, Codex, Claude Code, LTX, MiniMax, Nano Banana, Gemini, Ideogram); file names, paths and code; numbers; tags in "
        "angle brackets such as <Subject 1>.")


def translation_request(kind: str, target: str, items: list[tuple[str, str]], terms: dict | None = None) -> str:
    context = {
        "interface": ["These are texts of the app's interface: button labels, headings, hints, questions put to the "
                      "director, and messages. Translate them the way a well-made film application in that language "
                      "would word them. Keep each about as short as the original; a button is a short command.",
                      "Some items contain placeholders such as {0} and {1} that the app fills in with a number or a name. "
                      "Keep every placeholder exactly as written and exactly as many times; you may move it within the "
                      "sentence. Keep line breaks and the punctuation at the start and end of an item.",
                      "Film terms (shot, take, cut, frame, sequence, close-up) get the terms the profession uses in that "
                      "language. A few items are not wording at all (a technical word, a key); return those unchanged."],
        "content": ["These are texts of one film project: the director's idea, script, shot descriptions, answers and "
                    "notes, and an assistant's review points about them. Translate each completely and faithfully, in the "
                    "voice of the original. Keep paragraph breaks and line breaks exactly. This is fiction for the screen: "
                    "dark, violent or disturbing material is translated as it stands, never softened or shortened.",
                    "An item that is already in the target language is returned unchanged."],
    }[kind]
    fixed = []
    if terms:
        fixed = ["Recurring terms have been settled for this translation. Use exactly these, inflected as the sentence "
                 "needs: " + "; ".join(f"{source} = {translated}" for source, translated in terms.items()) + ".", ""]
    lines = [f"You are the translator of Director, a tool for planning and producing films. Translate every item below "
             f"into {target}.", "", *context, KEEP, "", *fixed,
             "Return `items`: for every id below, that id with its translation as `text`. No id may be missing, added or "
             "changed.", "", "Items (JSON):",
             json.dumps([{"id": i, "text": text} for i, text in items], ensure_ascii=False, indent=0)]
    return "\n".join(lines)


def model_request(text: str, what: str) -> str:
    quoted = ("Preserve @image1, @video1, @audio1 and all numbered tags exactly. Keep quoted dialogue and lettering "
              "in their original language, including punctuation." if what in ("Seedance 2.6", "Seedream 5.5")
              else "Translate dialogue inside quotation marks into natural spoken English and keep the quotation marks.")
    return "\n".join([
        f"Translate the following prompt for {what} into English. It will be sent to a generation model exactly as you "
        "return it.", "",
        "Rules: translate literally and completely, in plain present-tense English, in the same order; add nothing and "
        "leave nothing out; keep paragraph and line breaks; keep every section label and tag (for example "
        "subject_definitions:, <Subject 1>, <Picture 1>) exactly as written; keep the names of people as written; "
        f"{quoted} This is "
        "fiction for the screen: dark material is translated as it stands.", KEEP, "",
        "Return `text`: the English prompt only.", "", "Prompt:", text])


def placeholders(text: str) -> list[str]:
    return sorted(PLACEHOLDER.findall(text))


def batches(items: list[tuple[str, str]], max_chars: int, max_items: int) -> list[list[tuple[str, str]]]:
    out, current, size = [], [], 0
    for item in items:
        length = len(item[1]) + 24
        if current and (size + length > max_chars or len(current) >= max_items):
            out.append(current)
            current, size = [], 0
        current.append(item)
        size += length
    if current:
        out.append(current)
    return out


# ---------------------------------------------------------------------------------------------- a project's content
STORY_ROW = ("title", "action", "purpose", "framing", "join", "camera_section", "camera_note", "viewer_text")
STORY_FINDING = ("area", "issue", "principle", "source", "suggestion", "note")


class Content:
    """Everything a person wrote, or the assistant wrote for them, in one project. Collected as slots (where the text
    sits), translated as a set of distinct texts, and written back in place."""

    def __init__(self, workspace):
        self.ws = workspace
        self.docs: dict[Path, object] = {}
        self.originals: dict[Path, bytes] = {}
        self.inbox_before = deepcopy(workspace.inbox.db.data)
        self.slots: list[tuple[object, object]] = []
        root = Path(workspace.cfg["project_root"])
        self._story(root / "story" / "story.json")
        for path in sorted((root / "shot_plans").glob("*/plan.json")):
            self._plan(path)
        for path in sorted((root / "shot_plans").glob("*/assets.json")):
            self._prompts(path)
        self._prompts(Path(workspace.cfg["data_dir"]) / "library_work.json")
        self._takes()

    def _load(self, path: Path):
        try:
            raw = path.read_bytes()
            data = json.loads(raw)
        except (OSError, ValueError):
            return None
        self.originals[path] = raw
        self.docs[path] = data
        return data

    def _slot(self, holder, key):
        try:
            value = holder[key]
        except (KeyError, IndexError, TypeError):
            return
        if isinstance(value, str) and re.search(r"[^\W\d_]{2}", value):
            self.slots.append((holder, key))

    def _each(self, holder, keys):
        for key in keys:
            self._slot(holder, key)

    def _story(self, path: Path):
        story = self._load(path)
        if not isinstance(story, dict):
            return
        self._each(story, ("idea", "logline", "length", "genre", "script", "trailer_outline",
                           "script_instruction", "split_instruction"))
        for row in story.get("shots") or []:
            self._each(row, STORY_ROW)
        for finding in story.get("findings") or []:
            self._each(finding, STORY_FINDING)
        for answer in story.get("answers") or []:
            self._each(answer, ("q", "a"))
        for reading in story.get("reading_history") or []:
            for note in reading.get("notes", []):
                self._each(note, ("issue", "replacement"))
            for check in reading["checks"]:
                for other in check.get("readers", []):
                    self._each(other, ("observed", "inference", "expects", "unresolved", "contamination",
                                       "intended", "difference", "suggestion"))
                self._each(check, ("reason", "observed", "inference", "expects", "unresolved", "contamination",
                                   "intended", "difference", "suggestion"))
        for done in story.get("rounds") or []:
            self._slot(done, "verdict")
            for check in done.get("readings") or []:
                # Preserve exact evidence quotations from the reviewed snapshot.
                self._each(check, ("observed", "inference", "expects", "unresolved", "contamination",
                                   "intended", "difference", "suggestion"))
            for key in ("strengths", "questions"):
                for index in range(len(done.get(key) or [])):
                    self._slot(done[key], index)
            for upgrade in done.get("upgrades") or []:
                self._each(upgrade, ("idea", "why", "source"))
        for join in (story.get("joins") or {}).values():
            self._each(join, ("kind", "note"))
        for pull in (story.get("curve") or {}).values():
            self._each(pull, ("expects", "note"))

    def _plan(self, path: Path):
        plan = self._load(path)
        if not isinstance(plan, dict):
            return
        for answer in (plan.get("answers") or {}).values():
            if isinstance(answer, dict):
                self._slot(answer, "text")
        for finding in plan.get("findings") or []:
            self._each(finding, ("issue", "fix", "section"))

    def _prompts(self, path: Path):
        """Prompts and descriptions the director wrote or accepted, wherever they sit in the file."""
        def walk(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    if key in ("prompt", "description") and isinstance(value, str):
                        self._slot(node, key)
                    elif key == "prompts" and isinstance(value, dict):
                        for inner in value:
                            self._slot(value, inner)
                    else:
                        walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)
        walk(self._load(path))

    def _takes(self):
        self.takes = deepcopy(self.inbox_before.get("takes", {}))
        for record in self.takes.values():
            self._slot(record, "note")

    def texts(self) -> list[str]:
        seen, out = set(), []
        for holder, key in self.slots:
            text = holder[key]
            if text not in seen:
                seen.add(text)
                out.append(text)
        return out

    def apply(self, translated: dict[str, str]) -> int:
        self.check_current()
        changed = 0
        for holder, key in self.slots:
            new = translated.get(holder[key])
            if new and new != holder[key]:
                holder[key] = new
                changed += 1
        for path, data in self.docs.items():
            _atomic_write(path, data)
        self.ws.inbox.db.data["takes"] = self.takes
        self.ws.inbox.db.save()
        self.ws.story.resync()                       # shot names in the sequence, and the readable story.md
        for shot in self.ws.inbox.sequence():        # the readable plan.md of every planned shot
            if (self.ws.plans.folder(shot["id"]) / "plan.json").is_file():
                self.ws.plans._write(shot["id"], self.ws.plans.load(shot["id"]))
        return changed

    def check_current(self):
        current = Content(self.ws)
        if self.originals != current.originals or self.inbox_before != current.inbox_before:
            raise ValueError("A project changed during translation. Run the language switch again to include the new edits.")

    def written_paths(self):
        story = self.ws.story.file
        return {self.ws.inbox.db.path, story, story.with_suffix(".md"), *self.docs,
                *(path.with_suffix(".md") for path in self.docs if path.name == "plan.json")}


def _read_optional(path: Path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def recover_translation(data_dir: Path):
    """Restore the pre-commit files after a failed or interrupted language switch."""
    journal = data_dir / "language-transaction.json"
    if not journal.is_file():
        return
    files = json.loads(journal.read_text(encoding="utf-8"))
    for name, encoded in files.items():
        path = Path(name)
        if encoded is None:
            path.unlink(missing_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete=False) as file:
            staged = Path(file.name)
            file.write(b64decode(encoded))
        try:
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)
    journal.unlink()


# ---------------------------------------------------------------------------------------------- switching
class LanguageDesk:
    """Holds the working language and runs a switch: one job that translates the whole interface and the content
    of every project with the chosen assistant, shows its progress, and commits only when all of it succeeded."""

    PARALLEL = 6

    def __init__(self, data_dir: Path, assistant, projects, workspace_for):
        self.file = Path(data_dir) / "language.json"
        self.assistant, self.projects, self.workspace_for = assistant, projects, workspace_for
        try:
            self.saved = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.saved = {}
        self.saved.setdefault("code", "en")
        self.saved.setdefault("texts", {})
        self.job: dict | None = None
        self._set_current()

    def _set_current(self):
        CURRENT.update(code=self.saved["code"], name=NAMES.get(self.saved["code"], "English"))

    # ------------------------------------------------------------------ what the page asks for
    def banks(self) -> list[Path]:
        found = []
        for project in self.projects.list():
            for folder in (".claude", ".agents"):
                path = Path(project["root"]) / folder / "skills" / "shot-planning" / "references" / "questions.json"
                if path.is_file():
                    found.append(path)
                    break
        return found

    def state(self) -> dict:
        code = self.saved["code"]
        missing = 0
        if code != "en":
            texts = self.saved["texts"]
            missing = sum(1 for text in interface_texts(extra_banks=self.banks()) if text not in texts)
        return {"code": code, "name": NAMES.get(code, code), "right_to_left": code in RIGHT_TO_LEFT,
                "languages": [{"code": c, "name": n, "native": native} for c, n, native in LANGUAGES],
                "job": self.job, "untranslated": missing, "translated_at": self.saved.get("translated_at"),
                "provider": self.saved.get("provider")}

    def texts(self) -> dict:
        code = self.saved["code"]
        return {"code": code, "right_to_left": code in RIGHT_TO_LEFT,
                "texts": self.saved["texts"] if code != "en" else {}}

    # ------------------------------------------------------------------ for generation
    def for_model(self, text: str, what: str, provider: str | None = None) -> str:
        """The English a generation model gets when the director works in another language."""
        if self.saved["code"] == "en" or not (text or "").strip():
            return text
        chosen = provider or self.saved.get("provider") or "claude"
        result = self.assistant.run(chosen, model_request(text, what), [], MODEL_SCHEMA, 420)
        english = str(result["data"].get("text") or "").strip()
        if not english:
            raise ValueError("The assistant returned no English prompt")
        return english

    # ------------------------------------------------------------------ the switch
    def _translate(self, provider: str, kind: str, target: str, batch: list[tuple[str, str]],
                   terms: dict | None = None) -> dict[str, str]:
        """One batch, checked: every id back, placeholders intact. Tries twice."""
        wanted = dict(batch)
        problem = "no answer"
        for _ in range(2):
            result = self.assistant.run(provider, translation_request(kind, target, batch, terms), [], TRANSLATION_SCHEMA, 900)
            got = {str(item.get("id")): str(item.get("text") or "") for item in result["data"].get("items") or []}
            if set(got) != set(wanted) or not all(v.strip() for v in got.values()):
                problem = "some items came back missing or empty"
                continue
            if kind == "interface":   # a text whose placeholders were damaged keeps its English wording
                for key, source in wanted.items():
                    if placeholders(got[key]) != placeholders(source):
                        got[key] = source
            return got
        raise ValueError(f"The assistant did not return a complete translation ({problem})")

    async def switch(self, code: str, provider: str):
        import asyncio
        if code not in NAMES:
            raise ValueError("Unknown language")
        if self.job and self.job["state"] == "running":
            raise ValueError("A language switch is already running")
        if (self.file.parent / "language-transaction.json").exists():
            raise ValueError("Restart Director to recover the interrupted language switch")
        registry_before = deepcopy(self.projects.file.data)
        target = NAMES[code]
        interface = [] if code == "en" else [(f"t{n}", text) for n, text in enumerate(interface_texts(extra_banks=self.banks()))]
        ui_batches = batches(interface, 5000, 110)
        contents, plan = [], []
        for project in self.projects.list():
            workspace = self.workspace_for(project["id"])
            if workspace is None:
                continue
            content = Content(workspace)
            texts = [(f"c{n}", text) for n, text in enumerate(content.texts())]
            contents.append((project, content, texts))
            plan.append({"id": project["id"], "label": f"Project: {project['name']}", "done": 0,
                         "total": len(batches(texts, 9000, 60)), "texts": len(texts)})
        terms_step = {"id": "terms", "label": "Terms", "done": 0, "total": 0 if code == "en" else 1,
                      "texts": 0 if code == "en" else len(TERMS)}
        steps = [terms_step,
                 {"id": "interface", "label": "Interface", "done": 0, "total": len(ui_batches), "texts": len(interface)},
                 *plan, {"id": "save", "label": "Saving", "done": 0, "total": 1, "texts": 0}]
        self.job = {"state": "running", "from": self.saved["code"], "to": code, "to_name": target, "provider": provider,
                    "started": _now(), "finished": None, "error": None, "steps": steps}
        gate = asyncio.Semaphore(self.PARALLEL)

        terms: dict[str, str] = {}

        async def run(step: dict, kind: str, batch):
            async with gate:
                if self.job["state"] != "running":
                    return {}
                got = await asyncio.to_thread(self._translate, provider, kind, target, batch, terms)
                step["done"] += 1
                return got

        async def work():
            try:
                if code != "en":   # the terms come first; every later request is told to use them
                    settled = await asyncio.to_thread(self._translate, provider, "interface", target,
                                                      [(term, term) for term in TERMS])
                    terms.update(settled)
                    terms_step["done"] = 1
                tasks = [run(steps[1], "interface", b) for b in ui_batches]
                for index, (_, _, texts) in enumerate(contents, 2):
                    tasks += [run(steps[index], "content", b) for b in batches(texts, 9000, 60)]
                results = await asyncio.gather(*tasks, return_exceptions=True)
                failed = next((r for r in results if isinstance(r, Exception)), None)
                if failed:
                    raise failed
                merged: dict[str, str] = {}
                for part in results:
                    merged.update(part)
                saved = {"code": code, "provider": provider, "translated_at": _now(),
                         "texts": {text: merged[key] for key, text in interface if merged.get(key)}}
                self._commit(contents, merged, saved, registry_before)
                self.saved = saved
                self._set_current()
                steps[-1]["done"] = 1
                self.job.update(state="done", finished=_now())
            except Exception as error:
                self.job.update(state="failed", finished=_now(), error=f"{type(error).__name__}: {error}")

        asyncio.create_task(work())
        return self.job

    def _commit(self, contents, translated, saved, registry_before):
        with ExitStack() as locks:
            for _, content, _ in contents:
                locks.enter_context(content.ws.inbox.db.lock)
            if self.projects.list() != registry_before["projects"]:
                raise ValueError("The project list changed during translation. Run the language switch again.")
            for _, content, _ in contents:
                content.check_current()
            paths = {self.file, self.projects.file.path}
            for _, content, _ in contents:
                paths.update(content.written_paths())
            before = {str(path): b64encode(raw).decode("ascii") if (raw := _read_optional(path)) is not None else None
                      for path in paths}
            journal = self.file.parent / "language-transaction.json"
            _atomic_write(journal, before)
            try:
                for project, content, texts in contents:
                    content.apply({text: translated[key] for key, text in texts if translated.get(key)})
                    project["language"] = saved["code"]
                self.projects.file.save()
                _atomic_write(self.file, saved)
                journal.unlink()
            except Exception:
                for project, content, _ in contents:
                    previous = next(p for p in registry_before["projects"] if p["id"] == project["id"])
                    project.clear()
                    project.update(previous)
                    content.ws.inbox.db.data = content.inbox_before
                recover_translation(self.file.parent)
                raise


def _now() -> str:
    from datetime import datetime
    return datetime.now().isoformat(timespec="seconds")
