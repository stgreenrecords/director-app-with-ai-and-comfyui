"""Build new generation requests from the ComfyUI prompt embedded in an existing take.

Every take carries the exact API-format prompt that produced it. Changing the seed, prompt text,
images or duration of that prompt gives a new request for the same workflow without converting
or editing any workflow file.
"""
from __future__ import annotations

import copy
import random
import re

REFERENCE_PREFIX = "ref_images.ref_image_"
MAX_PICTURES = 5


class ComposeError(ValueError):
    pass


def is_link(value) -> bool:
    return isinstance(value, list) and len(value) == 2 and isinstance(value[0], (str, int)) \
        and isinstance(value[1], int)


def _literal_owner(api: dict, node_id: str, key: str, depth=0):
    """(node id, input key) that holds the literal value behind an input, following Primitive nodes."""
    value = api[node_id]["inputs"].get(key)
    if not is_link(value):
        return node_id, key
    target = api.get(str(value[0])) or {}
    if depth < 8 and str(target.get("class_type", "")).startswith("Primitive") and "value" in target.get("inputs", {}):
        return _literal_owner(api, str(value[0]), "value", depth + 1)
    return None


def seed_slots(api: dict) -> list[tuple[str, str]]:
    slots = []
    for node_id, node in api.items():
        for key in ("noise_seed", "seed"):
            if key in (node.get("inputs") or {}):
                owner = _literal_owner(api, node_id, key)
                if owner and isinstance(api[owner[0]]["inputs"][owner[1]], int) and owner not in slots:
                    slots.append(owner)
    return slots


def titled(api: dict, pattern: str, numeric=True) -> list[str]:
    found = []
    for node_id, node in api.items():
        title = (node.get("_meta") or {}).get("title") or ""
        value = (node.get("inputs") or {}).get("value")
        if str(node.get("class_type", "")).startswith("Primitive") and re.search(pattern, title, re.I) \
                and (not numeric or (isinstance(value, (int, float)) and not isinstance(value, bool))):
            found.append(node_id)
    return found


def duration_of(api: dict):
    nodes = titled(api, r"\bduration\b")
    return api[nodes[0]]["inputs"]["value"] if nodes else None


def picture_node(api: dict):
    for node_id, node in api.items():
        if any(key.startswith(REFERENCE_PREFIX) for key in node.get("inputs") or {}):
            return node_id
    return None


def describe(api: dict, generation: dict) -> dict:
    """What can be changed on this base and its current values."""
    prompts = generation.get("prompts") or []
    positive = [p for p in prompts if p.get("role") == "positive"] or [p for p in prompts if p.get("role") != "negative"]
    main = max(positive, key=lambda p: len(p["text"]), default=None)
    slots = []
    for entry in generation.get("inputs") or []:
        for role in entry["roles"]:
            if role["role"] == "frame guide" and role.get("frame_idx") in (0, -1):
                slots.append({"slot": "first" if role["frame_idx"] == 0 else "last", "node": entry["node"],
                              "file": entry["file"], "exists": entry["exists"]})
            elif role["role"].startswith("semantic reference Picture"):
                slots.append({"slot": f"picture{int(role['role'].split()[-1])}", "node": entry["node"],
                              "file": entry["file"], "exists": entry["exists"]})
    names = {slot["slot"] for slot in slots}
    if picture_node(api):
        kind = "pictures"
    elif {"first", "last"} <= names:
        kind = "first_last"
    elif "first" in names:
        kind = "first"
    else:
        kind = "fixed"
    return {"kind": kind, "prompt": main["text"] if main else None, "prompt_node": main["node"] if main else None,
            "slots": sorted(slots, key=lambda s: s["slot"]), "duration": duration_of(api),
            "seeds": len(seed_slots(api)), "family": generation.get("model_family")}


def compose(api: dict, generation: dict, *, seed=None, prompt=None, duration=None, images=None, pictures=None,
            prefix=None) -> tuple[dict, dict]:
    """-> (new API prompt, record of what was set). `images` maps slot ("first"/"last") to a ComfyUI input
    name; `pictures` is the full ordered list of ComfyUI input names for a reference-picture workflow."""
    new = copy.deepcopy(api)
    info = describe(new, generation)
    record = {}
    slots = seed_slots(new)
    if not slots:
        raise ComposeError("This take's workflow has no seed that Director can change")
    seed = random.randint(0, 2 ** 48) if seed is None else int(seed)
    for offset, (node_id, key) in enumerate(slots):
        new[node_id]["inputs"][key] = seed + offset
    record["seed"] = seed

    if prompt is not None and prompt != info["prompt"]:
        node = new.get(str(info["prompt_node"]))
        if node is None:
            raise ComposeError("Director cannot find where this workflow takes its prompt")
        inputs = node["inputs"]
        key = "value" if str(node.get("class_type", "")).startswith("Primitive") else next(
            (k for k in ("text", "prompt") if isinstance(inputs.get(k), str)), None)
        if key is None:
            raise ComposeError("This workflow's prompt is not a plain text input")
        inputs[key] = prompt
        record["prompt"] = prompt

    if duration not in (None, ""):
        nodes = titled(new, r"\bduration\b")
        if not nodes:
            raise ComposeError("This workflow has no Duration setting that Director can change")
        current = new[nodes[0]]["inputs"]["value"]
        value = float(duration)
        if value <= 0 or value > 30:
            raise ComposeError("Duration must be between 0 and 30 seconds")
        new[nodes[0]]["inputs"]["value"] = int(round(value)) if isinstance(current, int) else value
        record["duration"] = new[nodes[0]]["inputs"]["value"]

    by_slot = {slot["slot"]: slot for slot in info["slots"]}
    for slot, name in (images or {}).items():
        if slot not in by_slot:
            raise ComposeError(f"This workflow has no {slot} frame input")
        new[str(by_slot[slot]["node"])]["inputs"]["image"] = name
        record.setdefault("images", {})[slot] = name

    if pictures is not None:
        holder = picture_node(new)
        if holder is None:
            raise ComposeError("This workflow does not take reference pictures")
        if not 1 <= len(pictures) <= MAX_PICTURES:
            raise ComposeError(f"Give between 1 and {MAX_PICTURES} reference pictures")
        inputs = new[holder]["inputs"]
        old = set()
        for key in [k for k in inputs if k.startswith(REFERENCE_PREFIX)]:
            if is_link(inputs[key]):
                old.add(str(inputs[key][0]))
            del inputs[key]
        # Drop the base take's picture loaders unless something else still reads them.
        still_used = {str(value[0]) for node in new.values() for value in (node.get("inputs") or {}).values()
                      if is_link(value)}
        for node_id in old - still_used:
            if str(new.get(node_id, {}).get("class_type", "")).startswith("Load"):
                del new[node_id]
        for index, name in enumerate(pictures):
            node_id = f"director_picture_{index + 1}"
            new[node_id] = {"class_type": "LoadImage", "inputs": {"image": name},
                            "_meta": {"title": f"Director · Picture {index + 1}"}}
            inputs[f"{REFERENCE_PREFIX}{index}"] = [node_id, 0]
        record["pictures"] = list(pictures)

    if prefix:
        saved = False
        for node in new.values():
            if isinstance((node.get("inputs") or {}).get("filename_prefix"), str):
                node["inputs"]["filename_prefix"] = prefix
                saved = True
        if not saved:
            raise ComposeError("This workflow has no save node")
        record["prefix"] = prefix
    return new, record
