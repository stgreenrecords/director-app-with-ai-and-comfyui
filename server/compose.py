"""Build new generation requests from the ComfyUI prompt embedded in an existing take.

Every take carries the exact API-format prompt that produced it. Changing the seed, prompt text,
images or duration of that prompt gives a new request for the same workflow without converting
or editing any workflow file.
"""
from __future__ import annotations

import copy
import math
import random
import re

REFERENCE_PREFIX = "ref_images.ref_image_"
MAX_PICTURES = 5
SEEDANCE = "Seedance 2.6"
SEEDANCE_REF = "ByteDance2ReferenceNodeV2"
SEEDANCE_FRAMES = "ByteDance2FirstLastFrameNode"
SEEDANCE_PREFIX = "model.reference_images.image_"
SEEDANCE_ROLES = {"video_seedance": SEEDANCE_REF, "video_seedance_first_last": SEEDANCE_FRAMES}
PARTNER_MAX_SEED = 2 ** 31 - 1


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
        for key in ("noise_seed", "seed", "model.seed"):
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


def save_nodes(api: dict, media: str) -> list[str]:
    result = []
    for node_id, node in api.items():
        inputs = node.get("inputs") or {}
        kind = str(node.get("class_type", "")).lower()
        if not isinstance(inputs.get("filename_prefix"), str) or inputs.get("save_output") is False:
            continue
        is_video = "video" in kind or "video" in inputs or str(inputs.get("format", "")).startswith("video/")
        if is_video == (media == "video"):
            result.append(node_id)
    return result


def upstream(api: dict, terminal: str) -> dict:
    included = set()
    pending = [terminal]
    while pending:
        key = pending.pop()
        if key in included or key not in api:
            continue
        included.add(key)
        pending.extend(str(value[0]) for value in (api[key].get("inputs") or {}).values() if is_link(value))
    return {key: node for key, node in api.items() if key in included}


def _selected(options: list[str], bindings: dict, key: str):
    requested = bindings.get(key)
    if requested is not None:
        if requested not in options:
            raise ComposeError(f"The selected {key} node is no longer available")
        return requested
    return options[0] if len(options) == 1 else None


def _soundtrack(graph: dict) -> dict | None:
    """Find one source shared by the LTX audio encoder and the video's audio output."""
    for trim_id, trim in graph.items():
        if trim.get("class_type") != "TrimAudioDuration":
            continue
        inputs = trim["inputs"]
        source = inputs.get("audio")
        if not is_link(source):
            continue
        audio_node = str(source[0])
        loader = graph.get(audio_node, {})
        if loader.get("class_type") != "LoadAudio":
            continue
        consumers = {node["class_type"] for node in graph.values()
                     if (node.get("inputs") or {}).get("audio") == [trim_id, 0]}
        if not {"LTXVAudioVAEEncode", "CreateVideo"} <= consumers:
            continue
        start = _literal_owner(graph, trim_id, "start_index")
        duration = _literal_owner(graph, trim_id, "duration")
        if not start or not duration or duration[1] != "value":
            continue
        return {"node": audio_node, "file": loader["inputs"].get("audio") or "",
                "start_node": start[0], "start_key": start[1], "duration_node": duration[0],
                "start": graph[start[0]]["inputs"].get(start[1], 0)}
    return None


def describe(api: dict, generation: dict, bindings: dict | None = None) -> dict:
    """What can be changed on this base and its current values."""
    bindings = bindings or {}
    outputs = save_nodes(api, "video")
    output = _selected(outputs, bindings, "output")
    graph = upstream(api, output) if output else api
    # Older metadata and synthetic graphs may omit all links on a save node.
    if len(graph) <= 1:
        graph = api
    prompts = [p for p in generation.get("prompts") or [] if str(p["node"]) in graph]
    positive = [p for p in prompts if p.get("role") == "positive"] or [p for p in prompts if p.get("role") != "negative"]
    prompt_nodes = list(dict.fromkeys(str(p["node"]) for p in positive))
    prompt = _selected(prompt_nodes, bindings, "prompt")
    main = next((p for p in positive if str(p["node"]) == prompt), None)
    soundtrack = _soundtrack(graph)
    duration_nodes = [soundtrack["duration_node"]] if soundtrack else titled(graph, r"\bduration\b")
    duration = _selected(duration_nodes, bindings, "duration")
    picture_nodes = [node_id for node_id, node in graph.items()
                     if any(key.startswith((REFERENCE_PREFIX, SEEDANCE_PREFIX)) for key in node.get("inputs") or {})]
    picture = _selected(picture_nodes, bindings, "pictures")
    slots = []
    for entry in generation.get("inputs") or []:
        if str(entry["node"]) not in graph:
            continue
        for role in entry["roles"]:
            if role["role"] == "frame guide" and role.get("frame_idx") in (0, -1):
                slots.append({"slot": "first" if role["frame_idx"] == 0 else "last", "node": entry["node"],
                              "file": entry["file"], "exists": entry["exists"]})
            elif role["role"].startswith("semantic reference Picture") and (not picture or
                  not role.get("node") or str(role["node"]) == picture):
                slots.append({"slot": f"picture{int(role['role'].split()[-1])}", "node": entry["node"],
                              "file": entry["file"], "exists": entry["exists"]})
    names = {slot["slot"] for slot in slots}
    indices = {"output": outputs, "prompt": prompt_nodes, "duration": duration_nodes, "pictures": picture_nodes}
    selections = {"output": output, "prompt": prompt, "duration": duration, "pictures": picture}
    for name in sorted(names):
        matching = list(dict.fromkeys(str(slot["node"]) for slot in slots if slot["slot"] == name))
        indices[name] = matching
        selections[name] = _selected(matching, bindings, name)
    slots = list({(slot["slot"], str(slot["node"])): slot
                  for slot in slots if str(slot["node"]) == selections[slot["slot"]]}.values())
    if soundtrack and "first" in names:
        kind = "first_audio"
    elif picture_nodes:
        kind = "pictures"
    elif {"first", "last"} <= names:
        kind = "first_last"
    elif "first" in names:
        kind = "first"
    else:
        kind = "fixed"
    options = {key: [{"id": node, "label": (api[node].get("_meta") or {}).get("title") or api[node]["class_type"]}
                     for node in nodes] for key, nodes in indices.items() if nodes}
    return {"kind": kind, "prompt": main["text"] if main else None, "prompt_node": prompt,
            "slots": sorted(slots, key=lambda s: s["slot"]), "duration": graph[duration]["inputs"]["value"] if duration else None,
            "seeds": len(seed_slots(graph)), "family": generation.get("model_family"), "soundtrack": soundtrack,
            "binding_options": options, "bindings": {key: value for key, value in selections.items() if value is not None}}


def compose(api: dict, generation: dict, *, seed=None, prompt=None, duration=None, images=None, pictures=None,
            prefix=None, bindings=None, audio=None, reference_video=None, reference_voice=None) -> tuple[dict, dict]:
    """-> (new API prompt, record of what was set). `images` maps slot ("first"/"last") to a ComfyUI input
    name; `pictures` is the full ordered list of ComfyUI input names for a reference-picture workflow."""
    info = describe(api, generation, bindings)
    chosen = info["bindings"]
    unresolved = [key for key, options in info["binding_options"].items() if len(options) > 1 and key not in chosen]
    if unresolved:
        raise ComposeError(f"Choose the workflow node for {', '.join(unresolved)} before queueing")
    output = chosen.get("output")
    branch = upstream(api, output) if output else api
    new = copy.deepcopy(branch if len(branch) > 1 else api)
    record = {}
    slots = seed_slots(new)
    if not slots:
        raise ComposeError("This take's workflow has no seed that Director can change")
    seedance = info["family"] == SEEDANCE
    if seedance:
        duration_id = chosen.get("duration")
        generator = next((node for node in new.values() if node["class_type"] in SEEDANCE_ROLES.values()), None)
        if (not generator or not duration_id or new[duration_id]["class_type"] != "PrimitiveInt"
                or generator["inputs"].get("model.duration") != [duration_id, 0]):
            raise ComposeError("Use the Seedance workflow with a connected integer Duration control.")
        if duration in (None, ""):
            duration = info["duration"]
        limits = {"image": len(pictures or []) if generator["class_type"] == SEEDANCE_REF else 0,
                  "video": int(bool(reference_video)), "audio": int(bool(reference_voice))}
        for match in re.finditer(r"@(image|video|audio)(\d+)\b", prompt or info["prompt"] or "", re.I):
            kind, number = match.groups()
            if len(number) != 1 or not 1 <= int(number) <= limits[kind.lower()]:
                raise ComposeError(f"No input matches {match[0]}. Check your references and prompt.")
    limit = PARTNER_MAX_SEED if seedance else 2 ** 48
    seed = random.randint(0, limit) if seed is None else int(seed)
    if seedance and not 0 <= seed <= limit:
        raise ComposeError("The Seedance seed must fit in a non-negative 31-bit integer.")
    for offset, (node_id, key) in enumerate(slots):
        new[node_id]["inputs"][key] = seed + offset
    record["seed"] = seed

    if prompt is not None and prompt != info["prompt"]:
        node = new.get(str(info["prompt_node"]))
        if node is None:
            raise ComposeError("Director cannot find where this workflow takes its prompt")
        inputs = node["inputs"]
        key = "value" if str(node.get("class_type", "")).startswith("Primitive") else next(
            (k for k in ("text", "prompt", "model.prompt") if isinstance(inputs.get(k), str)), None)
        if key is None:
            raise ComposeError("This workflow's prompt is not a plain text input")
        inputs[key] = prompt
        record["prompt"] = prompt

    if duration not in (None, ""):
        node_id = chosen.get("duration")
        if not node_id:
            raise ComposeError("This workflow has no Duration setting that Director can change")
        duration_node = new[node_id]
        current = duration_node["inputs"]["value"]
        try:
            value = float(duration)
        except (ValueError, TypeError) as error:
            raise ComposeError("Give a numeric duration in seconds") from error
        if not math.isfinite(value) or value <= 0 or value > 30:
            raise ComposeError("Duration must be between 0 and 30 seconds")
        if seedance and (value < 4 or not value.is_integer()):
            raise ComposeError("Seedance 2.6 needs a whole number of seconds from 4 to 30.")
        whole_seconds = isinstance(current, int) and not duration_node["class_type"].startswith("PrimitiveFloat")
        if whole_seconds and not value.is_integer():
            raise ComposeError("This workflow requires a whole number of seconds")
        duration_node["inputs"]["value"] = int(value) if whole_seconds else value
        record["duration"] = new[node_id]["inputs"]["value"]

    soundtrack = info["soundtrack"]
    if audio is not None:
        if info["kind"] != "first_audio":
            raise ComposeError("This workflow does not accept a soundtrack")
        new[soundtrack["node"]]["inputs"]["audio"] = audio
        new[soundtrack["start_node"]]["inputs"][soundtrack["start_key"]] = 0.0
        record["audio"] = audio

    by_slot = {slot["slot"]: slot for slot in info["slots"]}
    for slot, name in (images or {}).items():
        if slot not in by_slot:
            raise ComposeError(f"This workflow has no {slot} frame input")
        new[str(by_slot[slot]["node"])]["inputs"]["image"] = name
        record.setdefault("images", {})[slot] = name

    if pictures is not None:
        holder = chosen.get("pictures")
        if holder is None:
            raise ComposeError("This workflow does not take reference pictures")
        minimum = 0 if reference_video and new[holder]["class_type"] == SEEDANCE_REF else 1
        if not minimum <= len(pictures) <= MAX_PICTURES:
            raise ComposeError(f"Give between 1 and {MAX_PICTURES} reference pictures")
        inputs = new[holder]["inputs"]
        ref_prefix = SEEDANCE_PREFIX if new[holder]["class_type"] == SEEDANCE_REF else REFERENCE_PREFIX
        old = set()
        for key in [k for k in inputs if k.startswith(ref_prefix)]:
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
            inputs[f"{ref_prefix}{index + 1 if ref_prefix == SEEDANCE_PREFIX else index}"] = [node_id, 0]
        record["pictures"] = list(pictures)

    if reference_video or reference_voice:
        holder = chosen.get("pictures")
        if not holder or new[holder]["class_type"] != SEEDANCE_REF:
            raise ComposeError("Use Seedance reference mode for a video or voice reference.")
        for name, kind, key, slot in (
            (reference_video, "LoadVideo", "file", "model.reference_videos.video_1"),
            (reference_voice, "LoadAudio", "audio", "model.reference_audios.audio_1"),
        ):
            if name:
                loader = f"director_reference_{key}"
                new[loader] = {"class_type": kind, "inputs": {key: name}}
                new[holder]["inputs"][slot] = [loader, 0]
    if prefix:
        if not output:
            raise ComposeError("This workflow has no video save node")
        new[output]["inputs"]["filename_prefix"] = prefix
        record["prefix"] = prefix
    return new, record
