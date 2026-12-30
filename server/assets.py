"""Assets for a shot: what the plan needs, generating what is missing with the chosen image model through the user's
ComfyUI window, candidates, and filing an approved image in the shared library (reference_images).

Director owns the library index (REFERENCE_LIBRARY.json): approving a candidate copies the file into the right
folder and writes the entry. Files the director supplied are never overwritten. Only an explicit approve or
adopt call, which the user's click makes, turns a candidate into a library asset.
"""
from __future__ import annotations

import helpers
import language
from compose import PARTNER_MAX_SEED, save_nodes
import json
import random
import re
import secrets
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from pipeline import (IDEOGRAM_PROMPT, IMAGE_ENGINES, IMAGE_WORKFLOW, MAX_IMAGE_REFERENCES, NANO_BANANA_3, image_role,
                      set_image_request)
from store import _atomic_write
from workflows import BlockedError

ASPECT = {"character": "1:1", "prop": "1:1", "location": "16:9", "frame": "16:9"}
REFERENCE_ROLES = {
    "identity": "Use only the person's identity and build. Ignore the outfit.",
    "costume": "Use only the requested garment, its construction, fit and layering.",
    "fabric": "Use only the material, weave or pattern on the requested area at the wearer's scale.",
    "accessory": "Use only the requested accessory, its shape, finish and attachment.",
}
# What a plan's one-word camera answers mean in the picture. An image model follows a described position far better
# than the word alone: "High" by itself is ignored.
ANGLE_WORDS = {"high": "the camera looks steeply down from high above; whatever is tallest is nearest to it and the floor "
                       "fills the background",
               "low": "the camera is close to the ground and tilted up",
               "behind": "the camera is behind the main person and looks the way they are going; their back and the back of "
                         "the head are seen",
               "eye": "the camera is at eye level"}
SIZE_WORDS = {"close": "The camera is close: the main action fills the frame from edge to edge, and of the place only the "
                       "surfaces right beside it are visible.",
              "wide": "Every figure is whole, from head to feet, with open space of the place around it.",
              "shoulder": "The near shoulder and the back of the head are large and soft at one edge; the far face is sharp.",
              "medium": "The people are framed from the waist up."}
VIEW_WORDS = {"back": ("behind", "back to", "from the back"), "profile": ("profile", "orbit", "side view", "lateral")}


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def recipe(kind: str, **words) -> str:
    """A default image prompt, written the way skills/image-prompting asks: what the image is, each reference image
    by its number with what it supplies, camera and lens, the state, a photographer's brief, then clean exclusions.

    kind: sheet | view | plate | prop | frame. A word that is empty leaves its sentence out. `images` holds the
    numbers of the reference images that show the subject; `cast` is [(name, [image numbers])] for a frame, and
    `new_camera` says that its picture of the place was taken from another position than the frame's."""
    def w(key: str) -> str:
        return re.sub(r"\s+", " ", str(words.get(key) or "")).strip()

    def full(text: str) -> str:
        text = text.strip()
        return text if not text or text[-1] in ".!?\u2026" else text + "."

    def named(numbers: list[int]) -> str:
        if len(numbers) == 1:
            return f"image {numbers[0]}"
        return f"images {', '.join(str(n) for n in numbers[:-1])} and {numbers[-1]}"

    def join(*parts: str) -> str:
        return " ".join(part for part in parts if part)

    refs = list(words.get("images") or [])
    size, texture = w("size").lower(), w("texture").lower()
    lens = "24mm" if "wide" in size else "85mm" if "close" in size else "50mm" if "shoulder" in size else "35mm"
    medium = ("on 35mm colour negative film" if "grain" in texture else
              "with a digital cinema camera" if "clean" in texture else "with a cinema camera")
    light = full(f"Light and colour: {w('light')}") if w("light") else ""
    wardrobe = full(f"Wardrobe: {w('wardrobe')}") if w("wardrobe") else ""
    exposure = "The shadows stay dark and keep a little detail, and bright areas are not blown out."
    skin = ("Natural skin with visible pores, fine lines and uneven tone, loose strands of hair, real cloth with its "
            "weave and creases")
    studio = ("A studio photograph with an 85mm portrait lens, in sharp focus. One large soft light in front and "
              f"slightly above, even across the whole figure. {skin}, true colours. No retouching.")
    if kind == "sheet":
        head = f"Character identity sheet{' of ' + w('name') if w('name') else ''} for {w('look')}"
        return join(
            full(f"{head}: {w('description')}" if w("description") else head),
            "One real person, photographed several times on a plain white studio background.", wardrobe,
            "The panels: a close-up of the face from the front, a view from the waist up from the front, a "
            "three-quarter view from each side, a full profile and a view from behind, plus three small close-ups "
            "with different expressions. The same face, hair, build and clothes in every panel.",
            studio, "No text, no panel labels, no watermark.")
    if kind == "view":
        shown = named(refs or [1])
        several = len(refs) > 1
        return join(
            full(f"The person shown in {shown}, exactly the same face, hair, build and age"
                 f"{', ' + w('how') if w('how') else ''}{': ' + w('description') if w('description') else ''}"),
            wardrobe, "Exactly one person, shown once, on a plain neutral grey background.",
            f"{shown.capitalize()} {'supply' if several else 'supplies'} the identity only: do not copy "
            f"{'their' if several else 'its'} layout, background or pose.",
            studio, "No text, no watermark.")
    if kind == "plate":
        camera = ", ".join(part for part in (
            w("size") and f"{w('size')} framing", w("angle"), w("size") and f"{lens} lens",
            "deep focus with near and far both sharp") if part)
        return join(
            full(f"Empty environment plate for {w('look')}: {w('where')}"), full(w("place")),
            f"Keep the layout, materials and fittings shown in {named(refs)} exactly; take the camera position and "
            "the light from this description." if refs else "",
            f"The place is empty: no people, no figures in the distance{', no vehicles' if words.get('vehicles') else ''}.",
            f"Camera: {camera}.", full(w("visible")), light,
            f"Photographed {medium}. Every light comes from a source that belongs to the scene. {exposure} Surfaces "
            "show their real material and the wear of use and weather.",
            "No added text, no watermark.")
    if kind == "prop":
        return join(
            f"{w('name')}, one single object, whole inside the frame, on a plain neutral grey background.",
            "A studio photograph with an 85mm lens, the whole object in sharp focus. One large soft light from the "
            "front left and a soft shadow on the ground beneath it. Its real material and finish, with the small "
            "marks of ordinary use. True colours.",
            "No hands, no added text, no watermark.")
    cast = list(words.get("cast") or [])
    place_image = words.get("place_image")
    new_camera = bool(place_image and words.get("new_camera"))
    first = words.get("which") == "first"
    focus = ("deep focus with near and far both sharp" if "wide" in size else
             "focus on the main subject with the background soft but readable" if not cast else
             "focus on the eyes with the background soft" if "close" in size else
             "focus on the far figure with the near shoulder soft" if "shoulder" in size else
             "focus on the people with the place behind them soft but readable")
    camera = f"Camera: {w('size') or 'medium'} shot, {w('angle') or 'eye level'}, {lens} lens, {focus}."
    place = (f"Image {place_image} shows this place from the camera position of this shot: keep that position, the "
             "layout, the materials and the fittings exactly as shown.") if place_image else ""
    people = [f"People in the frame: {', '.join(name for name, _ in cast)}." if cast else "No people are in the frame."]
    for name, numbers in cast:
        if numbers:
            several = len(numbers) > 1
            people.append(f"{named(numbers).capitalize()} {'show' if several else 'shows'} {name}: the same face, "
                          f"hair and build; ignore the plain background, the even light and the "
                          f"pose{'s' if several else ''} there.")
    things = [f"Image {number} shows {name}: the same object, with its shape, colour, markings and any writing on it "
              "exactly as shown; ignore the plain background and the even light there."
              for name, number in words.get("props") or [] if number]
    if new_camera:
        # Short, and in this order: camera, action, who is who, the place last. With the action further down, or with
        # the place described as something to keep, the model repeats the reference picture's own camera.
        def said(table, answer, other):
            return next((text for key, text in table.items() if re.search(rf"\b{key}\b", answer.lower())), other)
        angle = w("angle")
        camera = said(ANGLE_WORDS, angle, angle or ANGLE_WORDS["eye"])
        if len(angle.split()) > 2 and camera != angle:
            camera = f"{angle.rstrip('.')}; {camera}"            # the person described the position: keep their words
        state = w("state") or w("summary")
        return join(
            f"A new photograph, {size or 'medium'} shot: {camera}.",
            full(state), full(f"In the frame: {w('visible')}") if w("visible") else "",
            said(SIZE_WORDS, size, SIZE_WORDS["medium"]) if cast else "",
            *[f"{name} is the person in {named(numbers)}: the same face, hair and build." for name, numbers in cast
              if numbers],
            "No people are in the picture." if not cast else "", wardrobe,
            *[f"{name} is the object in image {number}, with the same shape, colour and markings."
              for name, number in words.get("props") or [] if number],
            full(f"The place: {w('location')}") if w("location") else "",
            f"Image {place_image} shows only the materials and fittings of this place; do not copy its camera position "
            "or its framing.", light, f"Photographed {medium}, natural skin and real surfaces." if cast else
            f"Photographed {medium}, real surfaces.",
            "One continuous scene, no panels, no captions" + (", no writing except on the objects shown."
                                                              if words.get("props") else ", no text."))
    return join(
        f"A still from {w('look')}: the {'first' if first else 'last'} frame of one shot, "
        f"{'the starting state before anything happens' if first else 'the settled state after the action is complete'}.",
        full(f"Place: {w('location')}") if w("location") else "",
        place, *people, wardrobe, *things, camera,
        full(f"The state to show: {w('state')}") if w("state") else "",
        join(full(f"The shot this frame belongs to: {w('summary')}"),
             "Show only this one still state and nothing from the middle of the action.") if w("summary") else "",
        light,
        join(f"Photographed {medium}.",
             "The people are lit by the same sources as the place, and their shadows fall with its shadows."
             if cast else "", exposure, f"{skin}, surfaces with their real wear." if cast else
             "Surfaces show their real material and the wear of use and weather."),
        ("No captions, no watermark, no retouching, and no writing except what the objects shown carry." if cast else
         "No captions, no watermark, and no writing except what the objects shown carry.") if things else
        "No text, no captions, no watermark, no retouching." if cast else "No text, no captions, no watermark.")


class AssetStudio:
    def __init__(self, cfg, inbox, plans, shelf, director):
        self.cfg, self.inbox, self.plans, self.shelf, self.director = cfg, inbox, plans, shelf, director
        self.root = Path(cfg["project_root"])
        self.lib_dir = self.root / "reference_images"
        self.index = self.lib_dir / "REFERENCE_LIBRARY.json"
        self.pipeline = None  # set by the app: the project's workflows
        self.look = cfg.get("project_look") or "a photorealistic horror film"

    # ------------------------------------------------------------------ library
    def library(self) -> dict:
        try:
            data = json.loads(self.index.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        for section in ("characters", "locations", "props", "frames"):
            data.setdefault(section, {})
        return data

    def _save_library(self, data: dict):
        tmp = self.index.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.index)

    def _token(self, rel) -> str | None:
        path = self.root / rel if rel else None
        if not path or not path.is_file():
            return None
        return "library:" + path.relative_to(self.lib_dir).as_posix()

    def variants(self, library: dict, kind: str, asset: str) -> dict:
        """variant key -> entry, for one library asset."""
        if kind == "location":
            return dict((library["locations"].get(asset) or {}).get("views") or {})
        section = {"character": "characters", "prop": "props", "frame": "frames"}[kind]
        entry = library[section].get(asset) or {}
        if kind == "frame":
            return dict(entry)
        found = {"sheet" if kind == "character" else "main": entry} if entry.get("path") else {}
        found.update(entry.get("variants") or {})
        return found

    def catalog(self) -> list[dict]:
        library = self.library()
        result = []
        for kind, section in (("character", "characters"), ("location", "locations"), ("prop", "props"), ("frame", "frames")):
            for key, entry in library[section].items():
                items = []
                for variant, item in self.variants(library, kind, key).items():
                    token = self._token(item.get("path"))
                    items.append({"id": f"{kind}:{key}:{variant}", "label": variant, "status": item.get("status") if token
                                  else "missing", "token": token, "path": item.get("path"),
                                  "note": item.get("description") or item.get("role") or "",
                                  "made_for": item.get("made_for")})
                name = entry.get("name", key) if isinstance(entry, dict) else key
                result.append({"id": f"{kind}:{key}", "kind": kind, "key": key, "name": name, "variants": items,
                               "used_in": (entry.get("used_in") if isinstance(entry, dict) else None) or []})
        return result

    def resolve(self, variant_id: str):
        """Library entry and token for a 'kind:asset:variant' id, or (None, None)."""
        try:
            kind, asset, variant = variant_id.split(":", 2)
        except ValueError:
            return None, None
        entry = self.variants(self.library(), kind, asset).get(variant)
        return (entry, self._token(entry.get("path"))) if entry else (None, None)

    # ------------------------------------------------------------------ what a shot needs
    def _state(self, shot_id: str) -> dict:
        folder = self.plans.folder(shot_id)
        try:
            return json.loads((folder / "assets.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save_state(self, shot_id: str, state: dict):
        folder = self.plans.folder(shot_id, create=True)
        folder.mkdir(parents=True, exist_ok=True)
        _atomic_write(folder / "assets.json", state)

    def needs(self, shot_id: str) -> dict:
        shot = self.inbox.sequence_shot(shot_id)
        plan = self.plans.load(shot_id)
        answers, state, library = plan["answers"], self._state(shot_id), self.library()
        a = lambda key: self.plans.answer(answers, key)  # noqa: E731
        slug = self.inbox.slug(shot["name"])
        camera = " ".join(a(k) for k in ("angle", "movement", "facing", "positions")).lower()
        look = ". ".join(filter(None, (a("time_light"), a("grade"), a("light"), a("texture") and f"{a('texture')} texture")))
        needs = []

        def need(kind, asset, variant, title, why, prompt, refs, optional=False, waits=None):
            need_id = f"{kind}:{asset}:{variant}"
            mine = state.get(need_id) or {}
            chosen = mine.get("chosen") or need_id
            entry = mine.get("chosen_revision")
            if entry is None:
                entry, token = self.resolve(chosen)
            else:
                token = self._token(entry.get("path"))
            candidates = [c for c in mine.get("candidates") or [] if self._candidate_token(c)]
            if token and entry.get("status") in ("provided", "approved"):
                status = "ready"
            elif waits and not optional:
                status = "blocked"
            elif candidates or token:
                status = "candidate"
            else:
                status = "optional" if optional else "missing"
            needs.append({
                "id": need_id, "kind": kind, "asset": asset, "variant": variant, "title": title, "why": why,
                "status": status, "waits": waits or [], "chosen": chosen if token else None, "token": token,
                "library_status": entry.get("status") if entry else None,
                "candidates": [{**c, "token": self._candidate_token(c)} for c in candidates],
                "prompt": mine.get("prompt") or prompt, "default_prompt": prompt, "prompt_edited": bool(mine.get("prompt")),
                "refs": list(dict.fromkeys(r for r in refs if r))[:MAX_IMAGE_REFERENCES], "aspect": ASPECT[kind],
                "options": [{"id": f"{kind}:{asset}:{key}", "label": key, "status": item.get("status")}
                            for key, item in self.variants(library, kind, asset).items()
                            if self._token(item.get("path"))] if kind != "frame" else []})
            return needs[-1]

        people = list((answers.get("characters") or {}).get("choice") or [])
        wardrobe = a("wardrobe")
        for name in people:
            sheet = need("character", name, "sheet", f"{name} · identity sheet", "In frame in this shot.",
                         recipe("sheet", name=name, look=self.look, wardrobe=wardrobe), [])
            for view, words in VIEW_WORDS.items():
                if any(word in camera for word in words):
                    seen = "from directly behind" if view == "back" else "in full profile from the side"
                    need("character", name, view, f"{name} · {view} view",
                         f"The camera sees {name} {'from behind' if view == 'back' else 'from the side'} in this shot.",
                         recipe("view", images=[1], wardrobe=wardrobe,
                                how=f"in the same clothes, seen {seen}, from the waist up, standing naturally"),
                         [sheet["token"]])
        place = (answers.get("location") or {})
        location_need = None
        for label in place.get("choice") or []:
            key = next((k for k, e in library["locations"].items() if e.get("name", k) == label or k == label), None) \
                or self.inbox.slug(label).lower()
            views = [self._token(v.get("path")) for v in self.variants(library, "location", key).values()]
            views = [v for v in views if v][:3]
            shown = list(range(1, len(views) + 1))
            based = f"{label}, the place shown in the reference image{'s' if len(views) > 1 else ''}" if views else label
            location_need = need(
                "location", key, slug.lower(), f"{label} · view for this shot",
                "The camera position of this shot. A view made here gives the frame its camera; another view you "
                "choose shows only what the place looks like.",
                recipe("plate", look=self.look, where=based, place=place.get("text"), images=shown, vehicles=True,
                       size=a("size") or "medium", angle=a("angle") or "eye level", visible=a("visible"), light=look,
                       texture=a("texture")), views)
        for line in ((answers.get("objects") or {}).get("text") or "").splitlines():
            if line.strip().startswith("*"):
                name = line.strip().lstrip("* ").strip()
                need("prop", self.inbox.slug(name), "main", f"{name}", "Must look identical in other shots.",
                     recipe("prop", name=name), [])
        waits = [n["title"] for n in needs if n["status"] not in ("ready",)]
        people_refs, shows = [], {}
        for name in people:
            for variant in ("sheet", "back", "profile"):
                item = next((n for n in needs if n["id"] == f"character:{name}:{variant}"), None)
                if item and item["token"]:
                    people_refs.append(item["token"])
                    shows.setdefault(name, []).append(item["token"])
        place_ref = location_need["token"] if location_need and location_need["token"] else None
        # an approved object the plan names goes into the frame's references too: it "must look identical in other
        # shots", and the frame is where it is first seen in this one
        objects = [(n["title"], n["token"]) for n in needs if n["kind"] == "prop" and n["status"] == "ready" and n["token"]]
        # An edit model treats image 1 as the picture to change and keeps its camera. So the place comes first only
        # when its view was made from this shot's camera; any other view goes last and shows only the place.
        own_view = bool(place_ref) and location_need["chosen"] == location_need["id"]

        def scene(variant: str) -> tuple[list[str], dict]:
            mine = state.get(f"frame:{slug}:{variant}") or {}
            # a prompt saved before this rule calls the place image 1, so its references keep that order
            place_first = own_view or bool(mine.get("prompt") and not mine.get("camera_order"))
            subjects = people_refs + [token for _, token in objects]
            if place_first or not place_ref:
                ordered = ([place_ref] if place_ref else []) + subjects
            else:
                ordered = list(dict.fromkeys(subjects))[:MAX_IMAGE_REFERENCES - 1] + [place_ref]
            refs = list(dict.fromkeys(ordered))[:MAX_IMAGE_REFERENCES]
            number = {token: index + 1 for index, token in enumerate(refs)}   # the order the image model sees
            return refs, {
                "look": self.look, "location": a("location"), "place_image": number.get(place_ref),
                "new_camera": not place_first,
                "cast": [(name, sorted({number[t] for t in shows.get(name, []) if t in number})) for name in people],
                "props": [(name, number.get(token)) for name, token in objects],
                "wardrobe": wardrobe, "size": a("size"), "angle": a("angle"), "visible": a("visible"),
                "summary": a("summary"), "light": look,
                "texture": a("texture")}
        optional = plan.get("model") == "MiniMax"
        reason = "Reference-picture models do not need it, but it helps continuity." if optional else \
            "LTX runs from this frame."
        refs, words = scene("first")
        need("frame", slug, "first", "First frame", reason,
             recipe("frame", which="first", state=f"{a('positions')} {a('facing')}", **words), refs, optional, waits)
        refs, words = scene("last")
        need("frame", slug, "last", "Last frame", reason.replace("from", "to"),
             recipe("frame", which="last", state=a("end_state"), **words), refs, optional, waits)
        for item in needs:
            if item["kind"] == "frame":
                item["handoff"] = self._handoff(shot_id, item["variant"])
        ready = sum(n["status"] == "ready" for n in needs)
        must = [n for n in needs if n["status"] in ("missing", "candidate", "blocked")]
        return {"shot_id": shot_id, "name": shot["name"], "number": shot["number"], "model": plan.get("model"),
                "needs": needs, "ready": ready, "total": len(needs), "open": len(must),
                "planned": bool(answers), "jobs": self.jobs(shot_id)}

    def _handoff(self, shot_id: str, variant: str) -> dict | None:
        """The last frame of the previous shot's approved take (for a first frame), or the first frame of the
        next shot's approved take (for a last frame). An offer only; the director decides."""
        sequence = self.inbox.sequence()
        index = next((i for i, s in enumerate(sequence) if s["id"] == shot_id), None)
        other = index - 1 if variant == "first" else index + 1
        if index is None or other < 0 or other >= len(sequence):
            return None
        neighbour = sequence[other]
        approved = [r for r in self.inbox.db.data["takes"].values()
                    if r.get("shot_id") == neighbour["id"] and r.get("decision") == "approved" and not r.get("missing")]
        if not approved:
            return None
        take = max(approved, key=lambda r: r.get("decided_at") or "")
        frame = "last" if variant == "first" else "first"
        path = self.inbox.review_dir(take) / "frames" / f"{frame}.jpg"
        if not path.is_file():
            return None
        return {"token": f"reviews:{path.relative_to(self.inbox.reviews).as_posix()}", "frame": frame,
                "shot": f"{other + 1} · {neighbour['name']}", "take": take["name"]}

    def _candidate_token(self, candidate: dict) -> str | None:
        rel = candidate.get("rel")
        path = Path(self.cfg["comfy_output_dir"]) / rel if rel else None
        return f"output:{rel}" if path and path.is_file() else None

    # ------------------------------------------------------------------ generation
    def _my_jobs(self) -> list[dict]:
        """This project's jobs; the job list is shared by all projects."""
        from projects import owner
        mine = self.cfg.get("project_id")
        return [j for j in self.director.jobs.data if mine is None or owner(j) == mine]

    def jobs(self, shot_id=None) -> list[dict]:
        active = ("awaiting_client", "client_submitting", "queued", "running", "cancelling")
        return [{"id": j["id"], "need": j.get("need"), "status": j["status"], "progress": j.get("progress"),
                 "error": j.get("error"), "shot_id": j.get("shot_id")}
                for j in self._my_jobs()
                if j.get("kind") == "asset" and (shot_id is None or j.get("shot_id") == shot_id)
                and (j["status"] in active or (j["status"] == "error" and j.get("created", "") >= now()[:10]))]

    def set_prompt(self, shot_id: str, need_id: str, prompt):
        state = self._state(shot_id)
        entry = state.setdefault(need_id, {})
        text = (prompt or "").strip() or None
        # an older saved prompt numbers the place as image 1; editing it does not change what its numbers mean
        entry["camera_order"] = bool(text and (entry.get("camera_order") or not entry.get("prompt")))
        entry["prompt"] = text
        self._save_state(shot_id, state)

    def reference_tokens(self, refs, suggested: list[str]) -> list[str]:
        refs = suggested if refs is None else refs
        if not isinstance(refs, list) or not all(isinstance(token, str) for token in refs):
            raise BlockedError("Reference images must be an ordered list of images from the picker.")
        if len(refs) > MAX_IMAGE_REFERENCES:
            raise BlockedError(f"Choose up to {MAX_IMAGE_REFERENCES} reference images.")
        if len(set(refs)) != len(refs):
            raise BlockedError("Each reference image can only appear once.")
        for token in refs:
            try:
                self.shelf.path(token)
            except (KeyError, OSError, ValueError) as error:
                raise BlockedError("A reference image is missing. Remove it or choose it again.") from error
        return refs

    async def _upload_references(self, refs: list[str]) -> list[str]:
        paths = [self.shelf.path(token) for token in refs]
        names = []
        for token, path in zip(refs, paths):
            names.append(self.shelf.comfy_input_name(token) or await self.director.comfy.upload_image(
                path, f"asset_{secrets.token_hex(4)}_{path.name}", self.cfg["comfy_input_subfolder"]))
        return names

    def _sizes(self, refs: list[str]) -> list[tuple[int, int]]:
        """Width and height of each reference image, as ComfyUI will load it (turned the way the camera noted)."""
        from PIL import Image, ImageOps
        sizes = []
        for token in refs:
            try:
                with Image.open(self.shelf.path(token)) as image:
                    sizes.append(ImageOps.exif_transpose(image).size)
            except (KeyError, OSError) as error:
                raise BlockedError("A reference image cannot be opened. Remove it or choose it again.") from error
        return sizes

    async def generate(self, shot_id: str, need_id: str, count: int, prompt: str | None = None, refs=None,
                       engine: str | None = None) -> int:
        self.director.bridge.require(True)
        need = next((n for n in self.needs(shot_id)["needs"] if n["id"] == need_id), None)
        if need is None:
            raise KeyError("This shot no longer needs that asset")
        if not 1 <= int(count) <= 8:
            raise BlockedError("Generate between 1 and 8 variants at a time")
        refs = self.reference_tokens(refs, need["refs"])
        text = (prompt or need["prompt"]).strip()
        if not text:
            raise BlockedError("The prompt is empty")
        build, workflow, model = self._builder(engine, refs)
        names = await self._upload_references(refs)
        shot = self.inbox.sequence_shot(shot_id)
        prefix = f"{self.inbox.prefix}/assets/{self.inbox.slug(shot['name'])}/{self.inbox.slug(need_id)}"
        jobs = []
        for _ in range(int(count)):
            seed = random.randint(0, PARTNER_MAX_SEED if engine == "seedream" else 2 ** 48)
            api = build(text, names, seed, need["aspect"], prefix)
            job = {"id": secrets.token_hex(6), "kind": "asset", "shot_key": "ASSETS", "role": "image", "shot_id": shot_id,
                   "project": self.cfg.get("project_id"),
                   "shot": f"{shot['number']} · {shot['name']}", "need": need_id, "label": f"{need['title']} · image",
                   "status": "awaiting_client", "created": now(), "params": {"seed": seed, "prompt": text, "duration": None},
                   "model": model, "progress": None, "error": None, "assets": [], "prompt_id": None,
                   "refs": refs, "client_id": self.director.bridge.selected}
            job["save_node"] = save_nodes(api, "image")[0]
            self.director.bridge.prepare(job, api, workflow)
            jobs.append(job)
        await self.director.stage_jobs(jobs)
        if prompt is not None:
            self.set_prompt(shot_id, need_id, None if prompt.strip() == need["default_prompt"].strip() else prompt)
        return len(jobs)

    def engines(self) -> list[dict]:
        """The image models the person can pick, each with what stops its workflow without and with references."""
        if self.pipeline is None:
            return []
        reports = {role: self.pipeline.check(role) for role in
                   dict.fromkeys(spec[key] for spec in IMAGE_ENGINES.values() for key in ("text", "edit"))}

        def problem(role):
            found = next((p for p in reports[role]["problems"] if p["level"] in ("error", "unknown")), None)
            return f"{found['text']} {found['fix']}" if found else None

        def label(engine, spec):
            own = reports["image"]["file"]      # a project may have its own workflow in place of the bundled one
            if engine != "nano_banana" or own in (None, IMAGE_WORKFLOW) or NANO_BANANA_3 in reports["image"].get("paid", []):
                return spec["label"]
            return Path(own).stem
        return [{"id": engine, "label": label(engine, spec), "paid": bool(reports[spec["text"]].get("paid")),
                 "text_problem": problem(spec["text"]), "edit_problem": problem(spec["edit"])}
                for engine, spec in IMAGE_ENGINES.items()]

    def _builder(self, engine: str | None, refs: list[str]):
        """Use the project's workflow for this image model to prepare a native ComfyUI request."""
        if self.pipeline is None:
            raise BlockedError("No image workflow is configured.")
        role = image_role(engine, len(refs))
        loaded = self.pipeline.require(role)
        sizes = self._sizes(refs) if role == "image_ideogram_edit" else None
        generator = loaded["api"][loaded["generator"]]
        kind = generator["class_type"]
        model = {NANO_BANANA_3: "Nano Banana 3", IDEOGRAM_PROMPT: "Ideogram 4.6",
                 "ByteDanceSeedreamNodeV3": "Seedream 5.5"}.get(kind) \
            or generator["inputs"].get("model") or kind

        def build(text, names, seed, aspect, prefix):
            return set_image_request(loaded["api"], loaded["generator"], text, names, seed, aspect, prefix,
                                     loaded["save_node"], sizes)
        return build, loaded["workflow"], model

    def finished(self, job: dict, names: list[str]):
        """Called by Director when an image job ends: its files become candidates of the need."""
        library = job.get("scope") == "library"
        state = self._work() if library else self._state(job["shot_id"])
        entry = state.setdefault(job["need"], {})
        received = entry.setdefault("received", [])
        changed = False
        for rel in names:
            job_id = job.get("id")
            key = f"{job_id}:{rel}" if job_id else None
            if key and key in received:
                continue
            if key:
                received.append(key)
            changed = True
            entry.setdefault("candidates", []).append({
                "id": secrets.token_hex(4), "rel": rel, "created": now(), "seed": job["params"]["seed"],
                "prompt": job["params"]["prompt"], "refs": job.get("refs") or []})
        if not changed:
            return
        if library:
            self._save_work(state)
        else:
            self._save_state(job["shot_id"], state)

    # ------------------------------------------------------------------ assistant-written image prompts
    def write_request(self, title: str, kind: str, why: str, current: str, captions: list[str], plan_text: str,
                      instruction: str, guidance: list[dict] | None = None,
                      cards: list[dict] | None = None) -> str:
        """guidance: the still-image skill text ([{"file", "text"}]); it reaches the assistant inside the request,
        because the assistant runs in an empty folder and cannot load a skill itself."""
        guided = [
            "- Before writing, apply the image guidance at the end of this request: decide what must be seen first "
            "and second, where the camera stands, what the frame holds and cuts, where each figure stands against "
            "the background, the plane of focus, the light and the exact instant. Write those decisions as plain "
            "visible description inside the prompt. None of the guidance's headings, reasoning or checks goes into "
            "the prompt.",
            "- Then write the prompt the way the image model's own page in that guidance asks: full sentences in its "
            "order, each reference image named by its number with what it supplies and what to ignore in it, and a "
            "photographer's brief (lens, plane of focus, every light with its source, the real surface of skin, cloth "
            "and walls) in place of quality words. Put a setting you would change in `notes`, not in the prompt.",
        ] if guidance else []
        lines = [
            f"You are writing the prompt for one reference image for {self.cfg.get('project_blurb') or 'this project'}. "
            "The image is generated by an image model that follows literal visual description and the "
            "supplied reference images.", "",
            f"Asset to make: {title} ({kind}). Why it is needed: {why}", "",
            "Rules:",
            "- Describe only what is visible: subject, pose or view, framing, background, light, colour, texture.",
            "- Refer to the attached reference images as image 1, image 2, in the order given, and say what each one "
            "supplies (the person's identity, the place, an object). Keep the assigned features faithful to each image.",
            "- Image 1 also sets the camera when the model edits pictures. Keep the camera position of a place reference "
            "only when the current prompt says it was taken from this shot's camera position; otherwise it shows what the "
            "place looks like, and the camera comes from the shot plan.",
            "- A character or object reference is one subject on a plain neutral background with even light, so it can "
            "be reused in any shot. A location view is empty: no people and no vehicles unless the plan says they belong "
            "to the place. A first or last frame shows the exact starting or ending state of the shot and nothing "
            "from the middle of the action.",
            "- Take wardrobe, state, camera position, light, colour grade and mood from the shot plan below. Invent no "
            "story facts, no extra people and no objects the plan does not mention.",
            "- For partial references, keep only the properties assigned to each image. Explicit reference roles below "
            "override generic image assignments in the draft. Correct stale image numbers. A wardrobe detail must not "
            "supply another face, body, pose, crop, backdrop or light. If the recipient or placement is unclear, ask. "
            "For edits name the change and what stays fixed.",
            "- Photorealistic film still. Include only explicitly requested lettering. Keep its exact spelling.",
            *guided, *helpers.rule(cards or [], "prompt"),
            "- If the plan is missing something the image depends on, or a reference image contradicts the plan, say so "
            "in notes or questions instead of guessing.", *language.answer_rule(), *language.prompt_rule(), "",
            "Return `prompt` (ready to send), `notes` (short points on what you assumed or changed) and `questions` "
            "(things only the director can decide; may be empty).", ""]
        if captions:
            lines += ["Attached reference images:"] + [f"- image {i + 1}: {c}" for i, c in enumerate(captions)] + [""]
        else:
            lines += ["No reference images are attached; the image is built from the prompt alone.", ""]
        if instruction.strip():
            lines += ["== What the director wants ==", instruction.strip(), ""]
        lines += ["== Current prompt (improve it) ==", current.strip(), ""]
        if plan_text:
            lines += ["== Shot plan ==", plan_text]
        if guidance:
            lines += ["", "== Image guidance =="]
            for entry in guidance:
                lines += [f"### {entry['file']}", entry["text"], ""]
        lines += helpers.block(cards or [])
        return "\n".join(lines)

    def write_material(self, refs: list[str], roles=None) -> tuple[list[Path], list[str]]:
        """Bind optional prompt instructions to the picked file even when its image number changes."""
        if roles is None:
            roles = {}
        if not isinstance(roles, dict) or any(
                token not in refs or not isinstance(role, str) or role not in REFERENCE_ROLES
                for token, role in roles.items()):
            raise BlockedError("Choose a valid role for each selected reference image.")
        images, captions = [], []
        for token in refs:
            try:
                images.append(self.shelf.thumb(token, 1024))
                caption = token.split(":", 1)[1]
                if token in roles:
                    caption += " | Explicit reference role. " + REFERENCE_ROLES[roles[token]]
                captions.append(caption)
            except (KeyError, OSError) as error:
                raise BlockedError("A reference image cannot be opened. Remove it or choose it again.") from error
        return images, captions

    # ------------------------------------------------------------------ library work: new variants and assets
    def _work(self) -> dict:
        try:
            return json.loads((Path(self.cfg["data_dir"]) / "library_work.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError):
            return {}

    def _save_work(self, work: dict):
        path = Path(self.cfg["data_dir"]) / "library_work.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(work, indent=1, ensure_ascii=False), encoding="utf-8")

    def library_target(self, kind: str, asset: str, variant: str, description: str = "", refs=None) -> dict:
        """A need-shaped target for an image made from the Library page."""
        if kind not in ("character", "location", "prop"):
            raise KeyError("Choose a character, a location or an object")
        asset = re.sub(r"\s+", " ", asset or "").strip()
        variant = self.inbox.slug(variant or "").lower()
        if not asset or not variant:
            raise KeyError("Give the asset a name and the variant a short label")
        library = self.library()
        if kind == "location":
            key = next((k for k, e in library["locations"].items() if e.get("name", k) == asset or k == asset), None) \
                or self.inbox.slug(asset).lower()
        else:
            section = "characters" if kind == "character" else "props"
            key = next((k for k in library[section] if k.lower() == asset.lower()), None) or \
                (asset if kind == "character" else self.inbox.slug(asset))
        suggested = [self._token(v.get("path")) for v in self.variants(library, kind, key).values()]
        refs = self.reference_tokens(refs, list(dict.fromkeys(r for r in suggested if r))[:3])
        wanted = description.strip() or variant.replace("_", " ")
        shown = list(range(1, len(refs) + 1))
        if kind == "character":
            prompt = recipe("view", images=shown, description=wanted) if refs else \
                recipe("sheet", look=self.look, description=wanted)
        elif kind == "location":
            prompt = recipe("plate", look=self.look, images=shown, vehicles=bool(refs),
                            where=f"the place shown in the reference image{'s' if len(refs) > 1 else ''}: {wanted}"
                            if refs else wanted)
        else:
            prompt = recipe("prop", name=wanted)
        target_id = f"{kind}:{key}:{variant}"
        mine = self._work().get(target_id) or {}
        title = f"{library['locations'].get(key, {}).get('name', key) if kind == 'location' else key} \u00b7 {variant}"
        return {"id": target_id, "kind": kind, "asset": key, "variant": variant, "title": title,
                "why": "Made from the Library page.", "refs": refs, "aspect": ASPECT[kind],
                "prompt": mine.get("prompt") or prompt, "default_prompt": prompt,
                "candidates": [{**c, "token": self._candidate_token(c)} for c in mine.get("candidates") or []
                               if self._candidate_token(c)]}

    def library_work(self) -> dict:
        """Open library candidates and running jobs, by asset id."""
        active = ("awaiting_client", "client_submitting", "queued", "running", "cancelling")
        result: dict[str, dict] = {}
        for target_id, mine in self._work().items():
            kind, asset, variant = target_id.split(":", 2)
            items = [{**c, "token": self._candidate_token(c), "target": target_id, "variant": variant}
                     for c in mine.get("candidates") or [] if self._candidate_token(c)]
            if items:
                result.setdefault(f"{kind}:{asset}", {"candidates": [], "running": 0, "errors": []})["candidates"] += items
        for job in self._my_jobs():
            if job.get("kind") == "asset" and job.get("scope") == "library":
                kind, asset, _ = job["need"].split(":", 2)
                entry = result.setdefault(f"{kind}:{asset}", {"candidates": [], "running": 0, "errors": []})
                if job["status"] in active:
                    entry["running"] += 1
                elif job["status"] == "error" and job.get("created", "") >= now()[:10]:
                    entry["errors"] = [job.get("error")]
        return result

    async def generate_library(self, kind: str, asset: str, variant: str, description: str, count: int,
                               prompt: str | None = None, refs=None, engine: str | None = None) -> dict:
        self.director.bridge.require(True)
        target = self.library_target(kind, asset, variant, description, refs)
        if not 1 <= int(count) <= 8:
            raise BlockedError("Generate between 1 and 8 variants at a time")
        text = (prompt or target["prompt"]).strip()
        if not text:
            raise BlockedError("The prompt is empty")
        build, workflow, model = self._builder(engine, target["refs"])
        names = await self._upload_references(target["refs"])
        prefix = f"{self.inbox.prefix}/assets/library/{self.inbox.slug(target['id'])}"
        jobs = []
        for _ in range(int(count)):
            seed = random.randint(0, PARTNER_MAX_SEED if engine == "seedream" else 2 ** 48)
            job = {"id": secrets.token_hex(6), "kind": "asset", "scope": "library", "shot_key": "ASSETS", "role": "image",
                   "project": self.cfg.get("project_id"),
                   "shot_id": None, "shot": "Library", "need": target["id"], "label": f"{target['title']} \u00b7 image",
                   "status": "awaiting_client", "created": now(), "params": {"seed": seed, "prompt": text, "duration": None},
                   "model": model, "progress": None, "error": None, "assets": [], "prompt_id": None,
                   "refs": target["refs"], "client_id": self.director.bridge.selected}
            api = build(text, names, seed, target["aspect"], prefix)
            job["save_node"] = save_nodes(api, "image")[0]
            self.director.bridge.prepare(job, api, workflow)
            jobs.append(job)
        await self.director.stage_jobs(jobs)
        return {"queued": len(jobs), "target": target["id"]}

    def decide_library(self, target_id: str, candidate_id: str, approve: bool) -> dict:
        work = self._work()
        mine = work.get(target_id) or {}
        candidate = next((c for c in mine.get("candidates") or [] if c.get("id") == candidate_id), None)
        if candidate is None:
            raise KeyError("That candidate image is no longer available")
        if approve:
            kind, asset, variant = target_id.split(":", 2)
            source = Path(self.cfg["comfy_output_dir"]) / candidate["rel"]
            built_from = [self.shelf.path(t).relative_to(self.root).as_posix() for t in candidate.get("refs") or []
                          if t.startswith("library:")]
            need = {"kind": kind, "asset": asset, "variant": variant, "title": f"{asset} \u00b7 {variant}"}
            self._file_into_library("Library", need, source, "approved", {
                "built_from": built_from, "prompt": candidate.get("prompt"), "seed": candidate.get("seed"),
                "approved_by": "user (Director)"})
        mine["candidates"] = [c for c in mine.get("candidates") or [] if c.get("id") != candidate_id]
        self._save_work(work)
        return {"assets": self.catalog(), "work": self.library_work()}

    # ------------------------------------------------------------------ deciding
    def _target(self, need: dict) -> tuple[Path, str]:
        kind, asset, variant = need["kind"], need["asset"], need["variant"]
        if kind == "character":
            name = f"{asset}.png" if variant == "sheet" else f"{asset}_{variant}.png"
            return self.lib_dir / "characters" / name, "characters"
        if kind == "location":
            return self.lib_dir / "locations" / asset / "views" / f"{variant}.png", "locations"
        if kind == "prop":
            name = f"{asset}.png" if variant == "main" else f"{asset}_{variant}.png"
            return self.lib_dir / "props" / name, "props"
        return self.lib_dir / "frames" / asset / f"{variant}.png", "frames"

    def _file_into_library(self, made_for: str, need: dict, source: Path, status: str, meta: dict) -> str:
        from PIL import Image
        target, section = self._target(need)
        library = self.library()
        previous = self.variants(library, need["kind"], need["asset"]).get(need["variant"])
        revision = secrets.token_hex(8)
        if target.exists():
            target = target.with_name(f"{target.stem}_{revision}.png")
        target.parent.mkdir(parents=True, exist_ok=True)
        rel = target.relative_to(self.root).as_posix()
        shot = {"name": made_for}
        entry = {"path": rel, "status": status, "made_for": made_for, "filed_at": now(), **meta}
        asset, variant = need["asset"], need["variant"]
        if need["kind"] == "location":
            pack = library["locations"].setdefault(asset, {"name": need["title"].split(" · ")[0], "views": {}})
            pack.setdefault("views", {})[variant] = {**entry, "description": meta.get("description") or
                                                     f"View made for '{shot['name']}'."}
            holder = pack
        elif need["kind"] == "frame":
            library["frames"].setdefault(asset, {})[variant] = entry
            holder = None
        else:
            holder = library[section].setdefault(asset, {})
            base = "sheet" if need["kind"] == "character" else "main"
            if variant == base and not holder.get("path"):
                holder.update(entry)
            elif variant == base:
                variant = f"{base}_{revision}"
                holder.setdefault("variants", {})[variant] = entry
            else:
                holder.setdefault("variants", {})[variant] = entry
        if holder is not None and made_for != "Library":
            used = holder.setdefault("used_in", [])
            if shot["name"] not in used:
                used.append(shot["name"])
        # Publish a new immutable file before advancing the index. Every old index entry
        # remains readable if image decoding, staging, or replacing the index fails.
        with NamedTemporaryFile(dir=target.parent, suffix=".png.tmp", delete=False) as file:
            staged = Path(file.name)
        published = False
        try:
            with Image.open(source) as image:
                image.convert("RGB").save(staged, "PNG")
            staged.rename(target)
            published = True
            if previous and previous.get("path") and variant == need["variant"]:
                self._pin_existing_choices(f"{need['kind']}:{asset}:{variant}", previous)
            self._save_library(library)
        except Exception:
            if published:
                target.unlink(missing_ok=True)
            raise
        finally:
            staged.unlink(missing_ok=True)
        return f"{need['kind']}:{asset}:{variant}"

    def _pin_existing_choices(self, variant: str, previous: dict):
        for path in self.plans.dir.glob("*/assets.json"):
            state = json.loads(path.read_text(encoding="utf-8"))
            matches = [record for record in state.values() if isinstance(record, dict)
                       and record.get("chosen") == variant and not record.get("chosen_revision")]
            if matches:
                for record in matches:
                    record["chosen_revision"] = {"path": previous["path"], "status": previous.get("status")}
                _atomic_write(path, state)

    def _choose(self, shot_id: str, need_id: str, variant_id: str | None) -> dict:
        entry, token = self.resolve(variant_id) if variant_id else (None, None)
        if variant_id and not token:
            raise KeyError("That library image no longer exists")
        state = self._state(shot_id)
        record = state.setdefault(need_id, {})
        record["chosen"] = variant_id
        record["chosen_revision"] = {"path": entry["path"], "status": entry.get("status")} if entry else None
        self._save_state(shot_id, state)
        return self.needs(shot_id)

    def _need(self, shot_id: str, need_id: str) -> dict:
        need = next((n for n in self.needs(shot_id)["needs"] if n["id"] == need_id), None)
        if need is None:
            raise KeyError("This shot no longer needs that asset")
        return need

    def approve(self, shot_id: str, need_id: str, candidate_id: str) -> dict:
        """The director accepts one generated candidate: file it in the library and use it for this shot."""
        need = self._need(shot_id, need_id)
        candidate = next((c for c in need["candidates"] if c["id"] == candidate_id), None)
        if candidate is None:
            raise KeyError("That candidate image is no longer available")
        source = Path(self.cfg["comfy_output_dir"]) / candidate["rel"]
        built_from = [self.shelf.path(t).relative_to(self.root).as_posix() for t in candidate.get("refs") or []
                      if t.startswith("library:")]
        chosen = self._file_into_library(self.inbox.sequence_shot(shot_id)["name"], need, source, "approved", {
            "built_from": built_from, "prompt": candidate.get("prompt"), "seed": candidate.get("seed"),
            "approved_by": "user (Director)"})
        return self._choose(shot_id, need_id, chosen)

    def adopt(self, shot_id: str, need_id: str, token: str) -> dict:
        """Use an image the director picked or uploaded: an indexed library image is used as is, any other is filed."""
        need = self._need(shot_id, need_id)
        path = self.shelf.path(token)
        match = None
        if token.startswith("library:"):
            rel = path.relative_to(self.root).as_posix()
            for asset in self.catalog():
                for variant in asset["variants"]:
                    if variant["path"] == rel and asset["kind"] == need["kind"]:
                        match = variant["id"]
        chosen = match or self._file_into_library(self.inbox.sequence_shot(shot_id)["name"], need, path, "provided",
                                                  {"source": token})
        return self._choose(shot_id, need_id, chosen)

    def use_variant(self, shot_id: str, need_id: str, variant_id: str | None) -> dict:
        self._need(shot_id, need_id)
        return self._choose(shot_id, need_id, variant_id)

    def discard(self, shot_id: str, need_id: str, candidate_id: str) -> dict:
        """Remove a candidate from the card. The file stays in ComfyUI's output folder."""
        state = self._state(shot_id)
        entry = state.get(need_id) or {}
        entry["candidates"] = [c for c in entry.get("candidates") or [] if c.get("id") != candidate_id]
        self._save_state(shot_id, state)
        return self.needs(shot_id)

    def setup_images(self, shot_id: str) -> dict:
        """The shot's ready assets, in the shape the take setup needs."""
        result = {"first": None, "last": None, "references": []}
        for need in self.needs(shot_id)["needs"]:
            if need["status"] != "ready" or not need["token"]:
                continue
            item = {"token": need["token"], "name": need["title"]}
            if need["kind"] == "frame":
                result[need["variant"]] = item
            else:
                result["references"].append(item)
        return result
