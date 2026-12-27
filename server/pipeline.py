"""The workflows Director generates with, and whether each one is fit to run.

A project names one ComfyUI workflow file per job: images, LTX video, MiniMax video. Director converts the
file exactly as the ComfyUI frontend would, sets only the prompt, seed, images, duration and save folder,
and sends it through the user's ComfyUI window. The user may change a workflow at any time; before every
run, and on the Setup page, Director checks that it still loads and that the wires it relies on are in place.
It never edits a workflow file: problems are reported for the user to fix in ComfyUI.
"""
from __future__ import annotations

import copy
import json
import math
import re
from datetime import datetime
from pathlib import Path

import compose
from converter import Converter, ConverterError, dangling_links, missing_required

IMAGE_WORKFLOW = "Director - Images - Nano Banana 3.json"
LEGACY_IMAGE_WORKFLOW = "Director - Images - Nano Banana Pro.json"
NANO_BANANA_3 = "GeminiNanoBanana3"
MAX_IMAGE_REFERENCES = 10
IMAGE_RESOLUTION = "4K"   # every Nano Banana 3 image is asked for at this size, so one image serves 720p and 4K video
IDEOGRAM_WORKFLOW = "Director - Images - Ideogram 4.6 - Text to Image.json"
IDEOGRAM_EDIT_WORKFLOW = "Director - Images - Ideogram 4.6 - Image Edit.json"
IDEOGRAM_PROMPT = "Ideogram46MagicPrompt"      # the node that takes the prompt (and the reference images) of Ideogram 4.6
IDEOGRAM_REFERENCES = "ReferenceMultiLatent"   # the node that gives the model the reference images themselves
IDEOGRAM_PIXELS = 2 * 1024 * 1024              # the size of a new picture, and the most image 1 of an edit may have
IDEOGRAM_REFERENCE_PIXELS = 1024 * 1024        # the most every further reference image may have
IDEOGRAM_ASPECTS = {"1:1": "1:1 (Square)", "2:3": "2:3 (Portrait Photo)", "3:2": "3:2 (Photo)",
                    "3:4": "3:4 (Portrait Standard)", "4:3": "4:3 (Standard)", "9:16": "9:16 (Portrait Widescreen)",
                    "16:9": "16:9 (Widescreen)", "21:9": "21:9 (Ultrawide)"}
SEEDREAM = "ByteDanceSeedreamNodeV3"
SEEDREAM_MODEL = "seedream 5.5"
SEEDREAM_SIZES = {"1:1": "(2K) 2048x2048 (1:1)", "16:9": "(2K) 2736x1536 (16:9)"}
MUSIC_WORKFLOW = "Director - LTX - Music Video.json"
DEFAULT_WORKFLOWS = {"image": IMAGE_WORKFLOW, "image_ideogram": IDEOGRAM_WORKFLOW,
                     "image_ideogram_edit": IDEOGRAM_EDIT_WORKFLOW, "video_ltx_audio": MUSIC_WORKFLOW,
                     "image_seedream": "Director - Images - Seedream 5.5.json",
                     "video_seedance": "Director - Seedance 2.6 - Reference Pictures.json",
                     "video_seedance_first_last": "Director - Seedance 2.6 - First and Last Frame.json"}
BUNDLED_DIR = Path(__file__).resolve().parents[1] / "workflows"

ROLES = {
    "image": {"label": "Images", "what": "characters, locations, objects and frames", "kind": "image", "family": None},
    "image_ideogram": {"label": "Ideogram 4.6 · text to image", "what": "images made from the prompt alone, on your "
                       "computer", "kind": "image_text", "family": None},
    "image_ideogram_edit": {"label": "Ideogram 4.6 · image edit", "what": "images made from your reference images, on "
                            "your computer", "kind": "image_edit", "family": None},
    "image_seedream": {"label": "Seedream 5.5 · optional", "what": "hosted images from text or reference pictures",
                       "kind": "image_seedream", "family": None, "optional": True},
    "video_ltx": {"label": "LTX · first + last frame", "what": "takes that run from a first frame to a last frame",
                  "kind": "first_last", "family": "LTX"},
    "video_ltx_first": {"label": "LTX · first frame", "what": "takes that start from one image and go where the prompt says",
                        "kind": "first", "family": "LTX"},
    "video_ltx_audio": {"label": "LTX 2.5 · music video", "what": "takes driven by a soundtrack excerpt and an opening frame",
                        "kind": "first_audio", "family": "LTX"},
    "video_minimax": {"label": "MiniMax · reference pictures", "what": "takes built from reference pictures of people, "
                      "places and objects", "kind": "pictures", "family": "MiniMax H3"},
    "video_minimax_first_last": {"label": "MiniMax · first + last frame", "what": "takes that run from a first frame to a "
                                 "last frame", "kind": "first_last", "family": "MiniMax H3"},
    "video_minimax_first": {"label": "MiniMax · first frame", "what": "takes that start from one image",
                            "kind": "first", "family": "MiniMax H3"},
    "video_seedance": {"label": "Seedance 2.6 · references · paid", "what": "hosted video from pictures or a clip, with optional voice",
                       "kind": "pictures", "family": compose.SEEDANCE, "optional": True},
    "video_seedance_first_last": {"label": "Seedance 2.6 · first + last frame · paid",
                                  "what": "hosted video between two frames", "kind": "first_last",
                                  "family": compose.SEEDANCE, "optional": True},
}
IMAGE_KINDS = ("image", "image_text", "image_edit", "image_seedream")
VIDEO_ROLES = [role for role in ROLES if ROLES[role]["kind"] not in IMAGE_KINDS]
# The image models the person can pick for one generation: the job used without and with reference images.
IMAGE_ENGINES = {
    "nano_banana": {"label": "Nano Banana 3", "text": "image", "edit": "image"},
    "seedream": {"label": "Seedream 5.5", "text": "image_seedream", "edit": "image_seedream"},
    "ideogram": {"label": "Ideogram 4.6", "text": "image_ideogram", "edit": "image_ideogram_edit"},
}


def image_role(engine: str | None, references: int) -> str:
    """The job that makes an image with this model: Ideogram has one workflow for a prompt alone and one for edits."""
    spec = IMAGE_ENGINES.get(engine or "nano_banana")
    if spec is None:
        raise compose.ComposeError("Choose an image model from the list.")
    return spec["edit" if references else "text"]
MODEL_FAMILY = {"LTX": "LTX", "MiniMax": "MiniMax H3"}   # the model named in a shot plan -> the family of a workflow


def recommend(first: bool, last: bool, references: int, model: str | None, healthy: dict, music_video: bool = False) -> dict:
    """Which video job suits a shot, from what it has: frames, reference pictures, and the model its plan names.
    `healthy` says for each job whether its workflow can run. -> {"role", "why", "fallback"}"""
    family = MODEL_FAMILY.get(model or "")
    if music_video and family != "MiniMax H3":
        why = "Start with a first frame and choose the soundtrack excerpt this shot should follow."
        if not healthy.get("video_ltx_audio"):
            why += " Check the LTX 2.5 music-video workflow in Setup."
        return {"role": "video_ltx_audio", "why": why, "fallback": False}
    used = f" The {references} reference picture(s) were already used to make it." if references else ""
    if first and last:
        kind = "first_last"
        why = "A first and a last frame are ready: the take runs from one to the other."
        if references:
            why += f" The {references} reference picture(s) were already used to make those frames."
    elif first and (family == "LTX" or not references):
        # a plan that names LTX is followed once its first frame exists: LTX starts from a frame, not from pictures
        kind, why = "first", ("Only a first frame is ready: the take starts from it and the prompt decides where it "
                              "goes." + used)
    elif references:
        kind, why = "pictures", (f"{references} reference picture(s) and no first-and-last frame pair: the model has to "
                                 "take the people and the place from the pictures.")
    else:
        return {"role": None, "why": "No frames and no reference pictures are ready yet; finish the shot's assets first.",
                "fallback": False}
    wanted = [role for role in VIDEO_ROLES if ROLES[role]["kind"] == kind and not ROLES[role].get("optional")]
    if kind == "pictures":
        order = wanted                                     # only recommend local video workflows
    else:
        order = sorted(wanted, key=lambda role: ROLES[role]["family"] != (family or "LTX"))
    if family and kind == "pictures" and family != "MiniMax H3":
        why += " The plan names LTX, but LTX takes no reference pictures; make a first and a last frame to use it."
    elif family and kind != "pictures":
        why += f" The plan names {model}."
    for role in order:
        if healthy.get(role):
            fallback = role != order[0]
            if fallback:
                why += f" The {ROLES[order[0]]['label']} workflow is not ready (see Setup), so this one is offered instead."
            return {"role": role, "why": why, "fallback": fallback}
    return {"role": order[0], "why": why + " Its workflow is not ready yet; see Setup.", "fallback": False}
MODEL_FILE = re.compile(r"\.(safetensors|gguf|ckpt|pt|pth|onnx|bin|sft)$", re.I)


def is_link(value) -> bool:
    return compose.is_link(value)


def natural(key: str):
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", key)]


def parse_api(api: dict, input_dir=None) -> dict:
    """Prompt texts, seeds, models and image inputs of an API prompt, in the shape compose.describe expects."""
    def node(nid):
        return api.get(str(nid)) or {}

    def title(nid):
        return (node(nid).get("_meta") or {}).get("title") or node(nid).get("class_type")

    def value(item, depth=0):
        if is_link(item):
            target = node(item[0])
            inputs = target.get("inputs", {})
            if depth < 8 and str(target.get("class_type", "")).startswith("Primitive") and "value" in inputs:
                return value(inputs["value"], depth + 1)
            return None
        return item

    def loaders(item, seen=None):
        seen = set() if seen is None else seen
        if not is_link(item) or str(item[0]) in seen or len(seen) > 40:
            return []
        nid = str(item[0])
        seen.add(nid)
        target = node(nid)
        inputs = target.get("inputs", {})
        if str(target.get("class_type", "")).startswith("Load") and any(k in inputs for k in ("image", "file", "video", "audio")):
            return [nid]
        found = []
        for key, upstream in inputs.items():
            if key in ("positive", "negative", "conditioning", "latent", "model", "clip", "vae", "audio_vae"):
                continue
            found += loaders(upstream, seen)
        return found

    text_roles: dict[str, str] = {}

    def mark(link, role, depth=0):
        if not is_link(link) or depth > 14:
            return
        target = node(link[0])
        kind = str(target.get("class_type", ""))
        inputs = target.get("inputs", {}) or {}
        if "TextEncode" in kind:
            text_roles.setdefault(str(link[0]), role)
        elif "positive" in inputs and "negative" in inputs:
            mark(inputs["negative" if link[1] == 1 else "positive"], role, depth + 1)
        elif "conditioning" in inputs:
            mark(inputs["conditioning"], role, depth + 1)

    for item in api.values():
        for role in ("positive", "negative"):
            if role in (item.get("inputs") or {}):
                mark(item["inputs"][role], role)

    roles: dict[str, list] = {}
    seeds, models, texts, parameters, prefixes = [], [], [], [], []

    def add_text(nid, text, role=None):
        for entry in texts:
            if entry["text"] == text:
                entry["role"] = entry.get("role") or role
                return
        texts.append({"node": nid, "title": title(nid), "text": text, "role": role})

    for nid, item in api.items():
        kind = str(item.get("class_type", ""))
        inputs = item.get("inputs", {}) or {}
        if "Guide" in kind and "Guider" not in kind and "Crop" not in kind:
            for key in ("image", "images", "video", "audio"):
                for source in loaders(inputs.get(key)):
                    # the same guide node can also take a song: that is sound, never the first or last picture
                    roles.setdefault(source, []).append({"role": "soundtrack guide" if key == "audio" else "frame guide",
                                                         "node": nid, "node_type": kind,
                                                         "frame_idx": value(inputs.get("frame_idx")),
                                                         "strength": value(inputs.get("strength"))})
        # a first or last frame given straight to the model (image-to-video nodes)
        for key, index in (("first_frame", 0), ("start_image", 0), ("last_frame", -1), ("end_image", -1)):
            for source in loaders(inputs.get(key)):
                roles.setdefault(source, []).append({"role": "frame guide", "node": nid, "node_type": kind,
                                                     "frame_idx": index, "strength": None})
        if ("ImgToVideo" in kind or "ImageToVideo" in kind) and "first_frame" not in inputs:
            for source in loaders(inputs.get("image")):
                roles.setdefault(source, []).append({"role": "frame guide", "node": nid, "node_type": kind,
                                                     "frame_idx": 0, "strength": value(inputs.get("strength"))})
        references = [key for key in sorted(inputs, key=natural) if key.startswith(("ref_images", compose.SEEDANCE_PREFIX)) and is_link(inputs[key])]
        for position, key in enumerate(references, 1):
            for source in loaders(inputs[key]):
                roles.setdefault(source, []).append({"role": f"semantic reference Picture {position}", "node": nid,
                                                     "node_type": kind})
        for key, raw in inputs.items():
            resolved = value(raw)
            if key in ("noise_seed", "seed", "model.seed") and isinstance(resolved, int):
                seeds.append(resolved)
            if key.endswith("_name") and isinstance(resolved, str) and MODEL_FILE.search(resolved):
                models.append({"node_type": kind, "input": key, "file": resolved})
            if key in ("text", "prompt", "model.prompt") and isinstance(resolved, str) and (
                    resolved.strip() or kind in (*compose.SEEDANCE_ROLES.values(), SEEDREAM)):
                source = str(raw[0]) if is_link(raw) else nid
                add_text(source, resolved, text_roles.get(nid) or ("positive" if "TextEncode" not in kind else None))
        if kind.startswith("Primitive") and not is_link(inputs.get("value")):
            current = inputs.get("value")
            if isinstance(current, str) and len(current) > 60:
                add_text(nid, current)
            elif current is not None:
                parameters.append({"title": title(nid), "value": current})
        if kind.startswith("Save") and isinstance(inputs.get("filename_prefix"), str):
            prefixes.append(inputs["filename_prefix"])

    files = []
    for nid, item in api.items():
        kind = str(item.get("class_type", ""))
        inputs = item.get("inputs", {}) or {}
        if not kind.startswith("Load"):
            continue
        name = next((inputs[k] for k in ("image", "file", "video", "audio") if isinstance(inputs.get(k), str)), None)
        if not name:
            continue
        clean = re.sub(r"\s*\[(input|output|temp)\]$", "", name)
        path = Path(input_dir) / clean if input_dir else None
        files.append({"node": nid, "node_type": kind, "title": title(nid), "file": clean,
                      "roles": roles.get(nid) or [{"role": "input (consumer not traced)"}],
                      "path": str(path) if path else None, "exists": bool(path and path.is_file())})
    names = " ".join(model["file"].lower() for model in models)
    family = "MiniMax H3" if "minimax" in names else "LTX" if "ltx" in names else "unknown"
    if any(n["class_type"] in compose.SEEDANCE_ROLES.values() and n["inputs"].get("model") == compose.SEEDANCE
           for n in api.values()):
        family = compose.SEEDANCE
    return {"found": True, "model_family": family, "seeds": sorted(set(seeds)), "models": models, "prompts": texts,
            "transformer": next((m["file"] for m in models if m["input"] in ("unet_name", "ckpt_name")), None),
            "parameters": parameters, "inputs": files, "save_prefix": prefixes[0] if prefixes else None}


def image_generator(api: dict, object_info: dict, output: str | None = None) -> str | None:
    """The node that makes the picture in an image workflow: the one feeding the save node's images."""
    for node_id, item in api.items():
        if output is not None and node_id != output:
            continue
        inputs = item.get("inputs") or {}
        if str(item.get("class_type", "")).startswith("Save") and is_link(inputs.get("images")):
            source = str(inputs["images"][0])
            if isinstance((api.get(source, {}).get("inputs") or {}).get("prompt"), (str, list)):
                return source
            # a local Ideogram graph: the prompt goes in several nodes before the picture comes out
            local = [key for key, node in compose.upstream(api, node_id).items() if node["class_type"] == IDEOGRAM_PROMPT]
            if len(local) == 1:
                return local[0]
    return None


def image_kind(api: dict, generator: str, output: str | None = None) -> str:
    """image (a hosted node that takes everything itself), image_text or image_edit (Ideogram 4.6)."""
    if api[generator]["class_type"] == SEEDREAM:
        return "image_seedream"
    if api[generator]["class_type"] != IDEOGRAM_PROMPT:
        return "image"
    graph = compose.upstream(api, output) if output else api
    return "image_edit" if any(n["class_type"] == IDEOGRAM_REFERENCES for n in graph.values()) else "image_text"


def fit_size(width: int, height: int, limit: int, step: int = 32) -> tuple[int, int]:
    """The size an image is scaled to for Ideogram: at most `limit` pixels, never larger than it is, on the 32 px grid."""
    scale = min(1.0, math.sqrt(limit / (width * height)))
    return tuple(max(step * 8, round(side * scale / step) * step) for side in (width, height))


def canvas_size(aspect: str, pixels: int = IDEOGRAM_PIXELS, step: int = 32) -> tuple[int, int]:
    wide, high = (int(part) for part in aspect.split(":"))
    unit = math.sqrt(pixels / (wide * high))
    return round(wide * unit / step) * step, round(high * unit / step) * step


def _set_ideogram_edit(new: dict, generator: str, images: list[str], sizes: list[tuple[int, int]], aspect: str | None):
    """Give an Ideogram edit graph its reference images: image 1 is the picture being changed.

    The magic prompt reads the images and the reference node encodes them, so both get the same list in the same
    order. Every image is first scaled to a size a home graphics card can hold: library images can be 4K."""
    if not images:
        raise compose.ComposeError("The Ideogram edit workflow needs at least one reference image.")
    if len(sizes) != len(images):
        raise compose.ComposeError("The size of a reference image could not be read. Choose it again.")
    encoders = [key for key, node in new.items() if node["class_type"] == IDEOGRAM_REFERENCES]
    prompt = new[generator]["inputs"]
    source = _loader_of(new, prompt.get("images.image1"))
    if len(encoders) != 1 or source is None:
        raise compose.ComposeError("The Ideogram edit workflow needs one image loader that reaches the magic prompt and "
                                   "the reference node.")
    encoder = new[encoders[0]]["inputs"]
    if _loader_of(new, encoder.get("images.image0")) != source:
        raise compose.ComposeError("The first image of the Ideogram edit workflow must reach both the magic prompt and the "
                                   "reference node.")
    for inputs in (prompt, encoder):
        first = "images.image1" if inputs is prompt else "images.image0"
        for key in [k for k in inputs if k.startswith("images.") and k != first]:
            del inputs[key]
    fitted = [fit_size(*size, IDEOGRAM_REFERENCE_PIXELS if index else IDEOGRAM_PIXELS) for index, size in enumerate(sizes)]
    for index, (name, (width, height)) in enumerate(zip(images, fitted), 1):
        loader, scaled = source if index == 1 else f"director_image_{index}", f"director_fit_{index}"
        if index == 1:      # everything that read the workflow's own picture reads the scaled one
            for node in new.values():
                for key, value in node["inputs"].items():
                    if value == [source, 0]:
                        node["inputs"][key] = [scaled, 0]
            new[source]["inputs"]["image"] = name
        else:
            new[loader] = {"class_type": "LoadImage", "_meta": {"title": f"Director · image {index}"}, "inputs": {"image": name}}
            prompt[f"images.image{index}"] = [scaled, 0]
            encoder[f"images.image{index - 1}"] = [scaled, 0]
        new[scaled] = {"class_type": "ImageScale", "_meta": {"title": f"Director · size of image {index}"},
                       "inputs": {"image": [loader, 0], "upscale_method": "lanczos", "width": width, "height": height,
                                  "crop": "center"}}
    if not aspect:
        return
    width, height = canvas_size(aspect)
    same_shape = abs(math.log((fitted[0][0] / fitted[0][1]) / (width / height))) < 0.05
    if same_shape and 2 * fitted[0][0] * fitted[0][1] >= width * height:
        return              # the picture being changed has the wanted shape and enough pixels: the edit keeps its size
    new["director_canvas"] = {"class_type": "EmptyFlux2LatentImage", "_meta": {"title": "Director · new picture"},
                              "inputs": {"width": width, "height": height, "batch_size": 1}}
    for node in new.values():
        inputs = node["inputs"]
        if is_link(inputs.get("latent_image")):
            inputs["latent_image"] = ["director_canvas", 0]
        if node["class_type"] == "Ideogram4Scheduler":
            inputs.update(width=width, height=height)


def _loader_of(api: dict, link) -> str | None:
    """The image loader behind a link, through nodes that only pass one image on."""
    for _ in range(8):
        if not is_link(link):
            return None
        node = api.get(str(link[0])) or {}
        if node.get("class_type") == "LoadImage":
            return str(link[0])
        inputs = node.get("inputs") or {}
        link = inputs.get("image") or inputs.get("input")
    return None


def set_image_request(api: dict, generator: str, text: str, images: list[str], seed: int, aspect: str | None,
                      prefix: str, output: str | None = None, sizes: list[tuple[int, int]] | None = None) -> dict:
    """Fill an image workflow's API prompt: prompt text, reference images, seed, aspect ratio and save folder.
    `sizes` are the reference images' sizes in pixels; only the Ideogram edit workflow needs them."""
    if len(images) > MAX_IMAGE_REFERENCES:
        raise compose.ComposeError(f"Choose up to {MAX_IMAGE_REFERENCES} reference images.")
    options = compose.save_nodes(api, "image")
    output = output or (options[0] if len(options) == 1 else None)
    if output not in options:
        raise compose.ComposeError("Choose the image save node for this workflow in Setup")
    new = copy.deepcopy(compose.upstream(api, output))
    inputs = new[generator]["inputs"]
    owner = compose._literal_owner(new, generator, "prompt")
    if owner is None:
        raise compose.ComposeError("The image workflow's prompt is not a plain text input")
    new[owner[0]]["inputs"][owner[1]] = text
    for node_id, key in compose.seed_slots(new) or []:
        new[node_id]["inputs"][key] = seed
    new[output]["inputs"]["filename_prefix"] = prefix
    kind = image_kind(new, generator)
    if kind == "image_seedream":
        if not 0 <= seed <= compose.PARTNER_MAX_SEED:
            raise compose.ComposeError("The Seedream seed must fit in a non-negative 31-bit integer.")
        if aspect in SEEDREAM_SIZES:
            inputs["model.size_preset"] = SEEDREAM_SIZES[aspect]
        for key in list(inputs):
            if key.startswith("model.images."):
                del inputs[key]
        for index, name in enumerate(images, 1):
            loader = f"director_image_{index}"
            new[loader] = {"class_type": "LoadImage", "inputs": {"image": name}}
            inputs[f"model.images.image_{index}"] = [loader, 0]
        return compose.upstream(new, output)
    if kind == "image_edit":
        _set_ideogram_edit(new, generator, images, sizes or [], aspect)
        return compose.upstream(new, output)
    if kind == "image_text":
        if images:
            raise compose.ComposeError("The Ideogram text-to-image workflow takes no reference images.")
        for node in new.values():
            if node["class_type"] == "ResolutionSelector" and aspect in IDEOGRAM_ASPECTS \
                    and isinstance(node["inputs"].get("aspect_ratio"), str):
                node["inputs"]["aspect_ratio"] = IDEOGRAM_ASPECTS[aspect]
        return new
    native_refs = new[generator]["class_type"] == NANO_BANANA_3
    aspect_key = "resolution.aspect_ratio" if native_refs else "aspect_ratio"
    if aspect and isinstance(inputs.get(aspect_key), str):
        inputs[aspect_key] = aspect
    if native_refs and isinstance(inputs.get("resolution"), str):
        inputs["resolution"] = IMAGE_RESOLUTION   # also for a copy of the workflow saved at another size
    for key in list(inputs):
        if key == "images" or (native_refs and key.startswith("images.")):
            del inputs[key]
    for index, name in enumerate(images):
        new[f"director_image_{index + 1}"] = {"class_type": "LoadImage", "_meta": {"title": f"Director · image {index + 1}"},
                                         "inputs": {"image": name}}
    if native_refs:
        for index in range(1, len(images) + 1):
            inputs[f"images.image_{index}"] = [f"director_image_{index}", 0]
    elif len(images) == 1:
        inputs["images"] = ["director_image_1", 0]
    elif images:
        new["director_images"] = {"class_type": "BatchImagesNode", "_meta": {"title": "Director · references"},
                             "inputs": {f"images.image{i}": [f"director_image_{i + 1}", 0] for i in range(len(images))}}
        inputs["images"] = ["director_images", 0]
    # loaders the workflow came with are no longer read by anything
    while True:
        used = {str(v[0]) for item in new.values() for v in (item.get("inputs") or {}).values() if is_link(v)}
        unused = [k for k, item in new.items() if str(item.get("class_type", "")).startswith(("Load", "BatchImages"))
                  and k not in used and not k.startswith("director_image")]
        if not unused:
            return new
        for node_id in unused:
            del new[node_id]


class Pipeline:
    def __init__(self, cfg, comfy, choices: dict | None = None, image_output: str | None = None):
        self.cfg, self.comfy = cfg, comfy
        self.dir = Path(cfg["workflows_dir"])
        self.choices = dict(choices or {})
        self.image_output = image_output
        self._cache: dict[str, tuple] = {}

    # ------------------------------------------------------------------ files
    def files(self) -> list[str]:
        names = {path.name for path in self.dir.glob("*.json")}
        names.update(name for name in DEFAULT_WORKFLOWS.values() if (BUNDLED_DIR / name).is_file())
        return sorted(names, key=str.lower)

    def path(self, name: str) -> Path:
        installed = self.dir / name
        if name in DEFAULT_WORKFLOWS.values() and not installed.is_file():
            return BUNDLED_DIR / name
        return installed

    def _object_info(self):
        try:
            return self.comfy.object_info()
        except Exception:
            return None

    def load(self, name: str) -> dict:
        """Converted workflow with everything the checks and the composer need, cached by file time."""
        path = self.path(name)
        stat = path.stat()
        info = self._object_info()
        key = (path, stat.st_mtime_ns, stat.st_size, id(info))
        cached = self._cache.get(name)
        if cached and cached[0] == key:
            return cached[1]
        workflow = json.loads(path.read_text(encoding="utf-8-sig"))
        if info is None:
            raise ConverterError("ComfyUI's node list is not available yet")
        converter = Converter(workflow, info)
        api = converter.convert()
        generation = parse_api(api, self.cfg.get("comfy_input_dir"))
        result = {"file": name, "workflow": workflow, "api": api, "unknown": dict(converter.unknown),
                  "generation": generation, "describe": compose.describe(api, generation),
                  "generator": image_generator(api, info),
                  "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds")}
        self._cache[name] = (key, result)
        return result

    def kind_of(self, name: str) -> str | None:
        """image, image_text, image_edit, first_last, first, pictures or fixed; None when the file cannot be read."""
        try:
            loaded = self.load(name)
        except (OSError, ValueError, ConverterError, KeyError):
            return None
        if loaded["generator"] and not any("Video" in str(n.get("class_type")) for n in loaded["api"].values()):
            return image_kind(loaded["api"], loaded["generator"])
        return loaded["describe"]["kind"]

    def chosen(self, role: str) -> str | None:
        """The file the project chose for a role, or the newest file that fits it."""
        name = self.choices.get(role)
        if name and self.path(name).is_file():
            return name
        default = DEFAULT_WORKFLOWS.get(role)
        if default and self.path(default).is_file():
            return default
        fitting = self.fitting(role)
        return max(fitting, key=lambda n: self.path(n).stat().st_mtime, default=None)

    def family_of(self, name: str) -> str | None:
        try:
            return self.load(name)["generation"]["model_family"]
        except (OSError, ValueError, ConverterError, KeyError):
            return None

    def fitting(self, role: str) -> list[str]:
        """Workflow files that suit a job: the right kind and, for video, the right model."""
        spec = ROLES[role]
        return [n for n in self.files() if self.kind_of(n) == spec["kind"]
                and (spec["family"] is None or self.family_of(n) == spec["family"])]

    # ------------------------------------------------------------------ health
    def check(self, role: str) -> dict:
        spec = ROLES[role]
        name = self.choices.get(role)
        chosen_by = "you" if name else "Director (newest file that fits)"
        if not name and role in DEFAULT_WORKFLOWS and self.path(DEFAULT_WORKFLOWS[role]).is_file():
            chosen_by = "Director (bundled workflow)"
        if name and not self.path(name).is_file():
            return self._report(role, name, chosen_by, [("error", f"The workflow file {name} is no longer in ComfyUI's "
                                                         "workflows folder.", "Save it again in ComfyUI, or choose another file here.")])
        name = name or self.chosen(role)
        if not name:
            return self._report(role, None, chosen_by, [("error", f"No workflow for \"{spec['label']}\" was found.",
                                                         "Save a workflow for it in ComfyUI, then choose it here.")])
        info = self._object_info()
        if info is None:
            return self._report(role, name, chosen_by, [("unknown", "ComfyUI is not running, so the workflow cannot be checked.",
                                                         "Start ComfyUI.")])
        try:
            loaded = self.load(name)
        except (OSError, ValueError, ConverterError, KeyError) as error:
            return self._report(role, name, chosen_by, [("error", f"The workflow could not be read: {error}",
                                                         "Open it in ComfyUI and save it again.")])
        api, problems = loaded["api"], []

        def label(node_id):
            item = api.get(node_id, {})
            return f"{(item.get('_meta') or {}).get('title') or item.get('class_type')} (node {node_id})"

        # ComfyUI runs only what leads to an output node. A helper left unconnected beside the graph is not a fault.
        outputs = [k for k, item in api.items() if (info.get(item["class_type"]) or {}).get("output_node")
                   or str(item["class_type"]).startswith("Save")]
        used, stack = set(), list(outputs)
        while stack:
            node_id = stack.pop()
            if node_id in used or node_id not in api:
                continue
            used.add(node_id)
            stack += [str(v[0]) for v in (api[node_id].get("inputs") or {}).values() if is_link(v)]
        if not outputs:
            used = set(api)
        for node_id, kind in sorted(loaded["unknown"].items()):
            if node_id not in used:
                continue
            fix = ("Update ComfyUI to a build that includes Nano Banana 3." if kind == NANO_BANANA_3
                   else "Install the missing node pack in ComfyUI, or replace the node.")
            problems.append(("error", f"The node type {kind} is not installed in ComfyUI ({label(node_id)}).", fix))
        for node_id, item in api.items():
            spec_in = (info.get(item["class_type"]) or {}).get("input") or {}
            if node_id not in used or (str(item["class_type"]).startswith("Load") and "Image" in item["class_type"]):
                continue
            for key, value in (item.get("inputs") or {}).items():
                if not isinstance(value, str) or not MODEL_FILE.search(value):
                    continue
                entry = (spec_in.get("required") or {}).get(key) or (spec_in.get("optional") or {}).get(key)
                options = None
                if isinstance(entry, (list, tuple)) and entry:
                    if isinstance(entry[0], list):
                        options = entry[0]
                    elif len(entry) > 1 and isinstance(entry[1], dict) and isinstance(entry[1].get("options"), list):
                        options = entry[1]["options"]
                if options is not None and value not in options and value.replace("/", "\\") not in options \
                        and value.replace("\\", "/") not in options:
                    problems.append(("error", f"The model file {value} is not in ComfyUI's models folder ({label(node_id)}).",
                                     "Download the model, or choose an installed one in that node."))
        for node_id, kind, name_in in missing_required(api, info):
            if node_id not in used:
                continue
            problems.append(("error", f"The input '{name_in}' of {label(node_id)} is not connected.",
                             "Connect it in ComfyUI. A muted or bypassed node upstream also causes this."))
        for node_id, key, missing in dangling_links(api):
            if node_id not in used:
                continue
            problems.append(("error", f"The input '{key}' of {label(node_id)} points at a node that is muted or removed.",
                             "Reconnect it or unmute the node it came from."))
        describe = loaded["describe"]
        saves = [n for n in api.values() if isinstance((n.get("inputs") or {}).get("filename_prefix"), str)]
        if not saves:
            problems.append(("error", "No save node is active, so nothing would be written.",
                             "Add or unmute the Save node at the end of the workflow."))
        if not describe["prompt_node"] and not describe["binding_options"].get("prompt"):
            problems.append(("error", "Director cannot find a text prompt that reaches the model.",
                             "Connect a text prompt to the positive conditioning or to the generator's prompt input."))
        if spec.get("optional"):
            expected = compose.SEEDANCE_ROLES.get(role, SEEDREAM)
            model = SEEDREAM_MODEL if expected == SEEDREAM else compose.SEEDANCE
            metadata = (info.get(expected) or {}).get("input", {}).get("required", {}).get("model")
            variants = (metadata[1].get("options") or [] if isinstance(metadata, (tuple, list))
                        and len(metadata) > 1 and isinstance(metadata[1], dict) else [])
            nodes = [node for node in api.values() if node["class_type"] == expected]
            if nodes and expected in compose.SEEDANCE_ROLES.values():
                fields = nodes[0]["inputs"]
                if (any(k.startswith(("model.reference_videos.", "model.reference_audios.", "model.reference_assets."))
                        and value for k, value in fields.items()) or fields.get("first_frame_asset_id")
                        or fields.get("last_frame_asset_id") or fields.get("model.task_type", "reference") != "reference"):
                    problems.append(("error", "This workflow has preset media or a different task type.",
                                     "Choose the bundled workflow and add reference clips in Director."))
            if (not any(option.get("key") == model for option in variants if isinstance(option, dict))
                    or len(nodes) != 1 or nodes[0]["inputs"].get("model") != model):
                problems.append(("error", f"This optional workflow requires {model} in {expected}.",
                                 "Use the bundled workflow with a compatible ComfyUI version."))
        if not compose.seed_slots(api):
            problems.append(("warning", "No seed input was found, so every take would use the workflow's own randomness.",
                             "Connect a seed (noise) node if you want Director to vary takes."))
        kind = self.kind_of(name)
        if spec["kind"] in IMAGE_KINDS:
            options = compose.save_nodes(api, "image")
            output = self._save_node(role, options)
            generator = image_generator(api, info, output) if output in options else None
            if output not in options:
                problems.append(("error", "The image workflow needs a selected save node.", "Choose its image output in Setup."
                                 if role == "image" else "Keep one Save Image node in the workflow."))
            elif not generator:
                problems.append(("error", "The save node is not fed by an image generator with a prompt input.",
                                 "Connect the image generator's output to the Save Image node."))
            elif spec["kind"] != image_kind(api, generator, output):
                wanted = {"image_seedream": "the Seedream 5.5 image node",
                          "image": "an image model that takes the prompt and the reference images in one node",
                          "image_text": "Ideogram 4.6's magic prompt and no reference images",
                          "image_edit": "Ideogram 4.6's magic prompt and the Set Reference Multi Latent node"}
                problems.append(("error", f"This workflow does not have what {spec['label']} needs: {wanted[spec['kind']]}.",
                                 "Rewire it in ComfyUI, or choose a different workflow for this job here."))
            elif spec["kind"] == "image_edit" and _loader_of(api, api[generator]["inputs"].get("images.image1")) is None:
                problems.append(("error", "No image loader reaches the magic prompt's first image.",
                                 "Connect a Load Image node to image1 of the Ideogram 4.6 Magic Prompt node."))
        elif kind != spec["kind"]:
            wanted = {"first_last": "a first-frame image at frame 0 and a last-frame image at the final frame, each from an "
                                    "image loader into a guide node or the model's first and last frame inputs",
                      "first": "one first-frame image from an image loader into a guide node at frame 0 or the model's "
                               "first-frame input, and no last frame",
                      "first_audio": "a first frame and a soundtrack trim connected to the LTX audio encoder and video output",
                      "pictures": "at least one reference picture from an image loader into the model's reference inputs"}
            problems.append(("error", f"This workflow does not have what {spec['label']} needs: {wanted[spec['kind']]}.",
                             "Rewire it in ComfyUI, or choose a different workflow for this job here."))
        if spec["family"] and kind == spec["kind"] and loaded["generation"]["model_family"] != spec["family"]:
            problems.append(("error", f"This workflow runs {loaded['generation']['model_family']} models, not {spec['family']}.",
                             "Choose a workflow of the right model for this job here."))
        if role == "video_ltx_audio" and not re.search(r"ltx[-_ ]?2[._-]5", loaded["generation"].get("transformer") or "", re.I):
            problems.append(("error", "This music-video workflow needs an LTX 2.5 transformer.",
                             "Choose the packaged LTX 2.5 music-video workflow or bind an installed LTX 2.5 model."))
        if spec["kind"] not in IMAGE_KINDS and describe["duration"] is None and kind == spec["kind"]:
            problems.append(("warning", "No setting titled 'Duration' was found, so Director cannot change the length of a take.",
                             "Title the duration input node 'Duration' if you want to set it from Director."))
        report = self._report(role, name, chosen_by, problems)
        paid = sorted({n["class_type"] for n in api.values() if (info.get(n["class_type"]) or {}).get("api_node")})
        report.update(family=loaded["generation"]["model_family"], nodes=len(api), modified=loaded["modified"],
                      paid=paid, models=sorted({m["file"] for m in loaded["generation"]["models"]}),
                      duration=describe["duration"], wires=self._wires(loaded, spec["kind"]))
        if spec["kind"] in IMAGE_KINDS:
            report["output_options"] = [{"id": node, "label": label(node)} for node in compose.save_nodes(api, "image")]
            report["output"] = self._save_node(role, [])
        return report

    def _save_node(self, role: str, options: list[str]) -> str | None:
        """The save node an image job uses: the one chosen in Setup (the main image job only), or the only one."""
        chosen = self.image_output if role == "image" else None
        return chosen or (options[0] if len(options) == 1 else None)

    @staticmethod
    def _wires(loaded: dict, kind: str) -> list[dict]:
        describe = loaded["describe"]
        slots = {s["slot"] for s in describe["slots"]}
        api = loaded["api"]
        wires = [{"name": "Prompt", "ok": bool(describe["prompt_node"])},
                 {"name": "Seed", "ok": bool(compose.seed_slots(api))},
                 {"name": "Save", "ok": any(isinstance((n.get("inputs") or {}).get("filename_prefix"), str) for n in api.values())}]
        if kind == "first_last":
            wires += [{"name": "First frame", "ok": "first" in slots}, {"name": "Last frame", "ok": "last" in slots},
                      {"name": "Duration", "ok": describe["duration"] is not None}]
        elif kind in ("first", "first_audio"):
            wires += [{"name": "First frame", "ok": "first" in slots}, {"name": "Duration", "ok": describe["duration"] is not None}]
            if kind == "first_audio":
                wires.append({"name": "Soundtrack to conditioning and output", "ok": bool(describe["soundtrack"])})
        elif kind == "pictures":
            wires += [{"name": "Reference pictures", "ok": any(s.startswith("picture") for s in slots)},
                      {"name": "Duration", "ok": describe["duration"] is not None}]
        else:
            wires += [{"name": "Image generator", "ok": bool(loaded["generator"])}]
        return wires

    def _report(self, role, name, chosen_by, problems) -> dict:
        levels = {level for level, _, _ in problems}
        status = "error" if "error" in levels else "unknown" if "unknown" in levels else "warning" if levels else "ok"
        return {"role": role, "label": ROLES[role]["label"], "what": ROLES[role]["what"], "file": name,
                "kind": ROLES[role]["kind"], "family": ROLES[role]["family"],
                "chosen_by": chosen_by, "status": status, "optional": bool(ROLES[role].get("optional")),
                "problems": [{"level": level, "text": text, "fix": fix} for level, text, fix in problems]}

    def health(self) -> list[dict]:
        return [self.check(role) for role in ROLES]

    def require(self, role: str) -> dict:
        """The loaded workflow for a role, or a BlockedError that says what to fix in ComfyUI."""
        from workflows import BlockedError
        report = self.check(role)
        blocking = [p for p in report["problems"] if p["level"] in ("error", "unknown")]
        if blocking:
            first = blocking[0]
            more = f" (and {len(blocking) - 1} more; see Setup)" if len(blocking) > 1 else ""
            raise BlockedError(f"The {report['label']} workflow {report['file'] or ''} has a problem: {first['text']} "
                               f"{first['fix']}{more}")
        loaded = self.load(report["file"])
        if role not in VIDEO_ROLES:
            output = self._save_node(role, compose.save_nodes(loaded["api"], "image"))
            return {**loaded, "save_node": output, "generator": image_generator(loaded["api"], self._object_info(), output)}
        return loaded
