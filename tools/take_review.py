"""Technical review of generated video takes.

Measures every frame of a generated take, builds contact sheets and points at frames worth a
closer look. The numbers are pointers, not quality scores. Nothing here approves a take, writes
Director state or starts generation; only the user accepts a take.

    python tools/take_review.py review <video or folder>... [--first-ref IMG] [--last-ref IMG]
    python tools/take_review.py index
    python tools/take_review.py frames <video> <frame>...
    python tools/take_review.py doctor

Needs numpy, OpenCV, PyAV and Pillow (installed by Director's installer). Without them it re-runs itself
under DIRECTOR_REVIEW_PYTHON when that is set.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REVIEWS = ROOT / "take_reviews"
CHARACTERS = Path(os.environ.get("DIRECTOR_CHARACTERS") or ROOT / "data" / "characters")
COMFY_INPUT = Path(os.environ.get("DIRECTOR_COMFY_INPUT") or ROOT / "data" / "comfy-not-set" / "input")
FACE_MODELS = Path(os.environ.get("DIRECTOR_FACE_MODELS") or Path(__file__).resolve().parent / "models" / "face")
FACE_FILES = {
    "detector": ("face_detection_yunet_2023mar.onnx",
                 "https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/"
                 "face_detection_yunet_2023mar.onnx", "about 0.23 MB"),
    "recognizer": ("face_recognition_sface_2021dec.onnx",
                   "https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/"
                   "face_recognition_sface_2021dec.onnx", "about 37 MB"),
}
RUNTIME = ("numpy", "cv2", "av", "PIL")
VIDEO_SUFFIXES = {".mp4", ".mov", ".webm", ".mkv"}
VERSION = "2"


def _ensure_runtime():
    missing = [name for name in RUNTIME if importlib.util.find_spec(name) is None]
    if not missing:
        return
    target = Path(os.environ.get("DIRECTOR_REVIEW_PYTHON") or "")
    if os.environ.get("DIRECTOR_REVIEW_REEXEC") or not target.is_file():
        sys.exit(f"take_review needs {', '.join(missing)}. Run Director's installer again, or run "
                 "'python -m pip install -r requirements.txt' with Director's Python.")
    env = {**os.environ, "DIRECTOR_REVIEW_REEXEC": "1", "PYTHONIOENCODING": "utf-8"}
    sys.exit(subprocess.call([str(target), str(Path(__file__).resolve()), *sys.argv[1:]], env=env))


if __name__ == "__main__":
    _ensure_runtime()

import av  # noqa: E402
import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

THRESHOLDS = {
    "analysis_width": 320,          # grey frame width used for difference and brightness
    "sharpness_width": 640,         # grey frame width used for the Laplacian variance
    "jump_min_diff": 6.0,           # mean absolute grey difference to the previous frame (0-255)
    "jump_local_ratio": 3.0,        # ...and at least this many times the nearby median difference
    "jump_window": 6,               # frames on each side used for the nearby median
    "content_change_hist": 0.30,    # Bhattacharyya distance of hue/saturation histograms
    "static_max_diff": 0.25,        # difference below this counts as no visible change
    "static_min_seconds": 0.25,
    "soft_ratio": 0.60,             # sharpness below this fraction of the shot's median
    "soft_min_frames": 3,
    "flicker_min_luma": 2.0,        # brightness deviation from the 5-frame median (0-255)
    "flicker_mad_factor": 5.0,
    "face_step": 4,                 # detect faces on every Nth frame
    "face_score": 0.7,
    "face_min_size": 32,
    "same_identity_cosine": 0.363,  # SFace threshold documented by OpenCV
}
KINDS = {
    "abrupt_change": ("cut or glitch", (230, 70, 70)),
    "static": ("static or frozen", (240, 150, 40)),
    "soft": ("soft span", (225, 205, 60)),
    "flicker": ("brightness flicker", (200, 90, 220)),
}
INK = (238, 240, 244)
DIM = (150, 160, 175)
PANEL = (25, 35, 50)
BACK = (14, 19, 28)


# ---------------------------------------------------------------- small helpers

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def mtime_iso(path):
    return datetime.fromtimestamp(Path(path).stat().st_mtime, timezone.utc).isoformat(timespec="seconds")


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def rnd(value, digits=3):
    return None if value is None else round(float(value), digits)


def resize_width(image, width):
    h, w = image.shape[:2]
    if w == width:
        return image
    height = max(1, int(round(h * width / w)))
    return cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA if width < w else cv2.INTER_LINEAR)


def runs(mask, gap=0):
    """Inclusive (start, end) spans of True values, joining spans separated by at most `gap` False values."""
    spans = []
    for index, flag in enumerate(mask):
        if not flag:
            continue
        if spans and index - spans[-1][1] - 1 <= gap:
            spans[-1][1] = index
        else:
            spans.append([index, index])
    return [tuple(span) for span in spans]


def timecode(frame, fps):
    return f"{frame / fps:.2f}s"


def review_dir(out_root, video, digest):
    return Path(out_root) / f"{Path(video).stem}__{digest[:8]}"


# ---------------------------------------------------------------- decoding and measurement

def analyse(path, face_engine=None, face_step=4, thumb_width=480):
    """Decode every frame once: per-frame measurements, thumbnails, first/last frames, sampled faces."""
    T = THRESHOLDS
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        fps = float(stream.average_rate or stream.guessed_rate or 24)
        video = {
            "codec": stream.codec_context.name, "width": stream.codec_context.width,
            "height": stream.codec_context.height, "fps": rnd(fps, 4),
            "pix_fmt": stream.codec_context.pix_fmt, "bit_rate": stream.bit_rate or container.bit_rate,
            "declared_frames": stream.frames or None,
        }
        metadata = dict(container.metadata)
        thumbs, diff, hist, sharp, luma, faces = [], [], [], [], [], []
        first = last = prev_gray = prev_hist = None
        for index, frame in enumerate(container.decode(stream)):
            rgb = frame.to_ndarray(format="rgb24")
            if first is None:
                first = rgb
            last = rgb
            thumbs.append(resize_width(rgb, thumb_width))
            r640 = resize_width(rgb, T["sharpness_width"])
            r320 = resize_width(r640, T["analysis_width"])
            gray = cv2.cvtColor(r320, cv2.COLOR_RGB2GRAY).astype(np.float32)
            luma.append(float(gray.mean()))
            sharp.append(float(cv2.Laplacian(cv2.cvtColor(r640, cv2.COLOR_RGB2GRAY), cv2.CV_64F).var()))
            hsv = cv2.cvtColor(resize_width(r320, 160), cv2.COLOR_RGB2HSV)
            histogram = cv2.calcHist([hsv], [0, 1], None, [30, 32], [0, 180, 0, 256])
            cv2.normalize(histogram, histogram)
            if prev_gray is None:
                diff.append(0.0)
                hist.append(0.0)
            else:
                diff.append(float(np.abs(gray - prev_gray).mean()))
                hist.append(float(cv2.compareHist(prev_hist, histogram, cv2.HISTCMP_BHATTACHARYYA)))
            prev_gray, prev_hist = gray, histogram
            if face_engine is not None and index % face_step == 0:
                faces.extend(face_engine.faces(rgb, index))
        if first is None:
            raise ValueError(f"No decodable video frames in {path}")
        count = len(thumbs)
        if face_engine is not None and (count - 1) % face_step:
            faces.extend(face_engine.faces(last, count - 1))
    video.update(frame_count=count, duration_s=rnd(count / fps, 3))
    measurements = {"diff": diff, "histogram_distance": hist, "sharpness": sharp, "luma": luma}
    sampled = sorted(set(range(0, count, face_step)) | {count - 1})
    return {"video": video, "metadata": metadata, "fps": fps, "thumbs": thumbs, "first": first,
            "last": last, "measurements": measurements, "faces": faces, "face_frames": sampled}


def audio_stats(path):
    """Level statistics of the first audio stream, or None when the take has no audio."""
    with av.open(str(path)) as container:
        if not container.streams.audio:
            return None
        stream = container.streams.audio[0]
        channels = getattr(stream, "channels", None) or stream.codec_context.layout.nb_channels
        info = {"codec": stream.codec_context.name, "sample_rate": stream.codec_context.sample_rate,
                "channels": channels}
        chunks = []
        for frame in container.decode(stream):
            samples = frame.to_ndarray()
            if samples.dtype.kind in "iu":
                samples = samples.astype(np.float32) / float(np.iinfo(samples.dtype).max)
            if frame.format.is_planar or samples.shape[0] == info["channels"]:
                samples = samples.reshape(info["channels"], -1).T if samples.ndim == 2 else samples.reshape(-1, 1)
            else:
                samples = samples.reshape(-1, info["channels"])
            chunks.append(samples.astype(np.float32))
    if not chunks:
        return {**info, "duration_s": 0.0}
    data = np.concatenate(chunks)
    mono = np.abs(data).max(axis=1)
    rate = info["sample_rate"] or 48000
    window = max(1, rate // 10)
    rms = [float(np.sqrt(np.mean(np.square(data[i:i + window])))) for i in range(0, len(data), window)]
    quiet = runs([level < 10 ** (-50 / 20) for level in rms])
    longest = max((end - start + 1 for start, end in quiet), default=0) * window / rate
    db = lambda value: rnd(20 * np.log10(max(value, 1e-9)), 1)  # noqa: E731
    return {**info, "duration_s": rnd(len(data) / rate, 3), "peak_dbfs": db(float(mono.max())),
            "rms_dbfs": db(float(np.sqrt(np.mean(np.square(data))))),
            "clipped_sample_fraction": rnd(float(np.mean(mono >= 0.999)), 5),
            "longest_quiet_s": rnd(longest, 2), "quiet_definition": "100 ms windows below -50 dBFS"}


def grey(thumb):
    return cv2.cvtColor(resize_width(thumb, THRESHOLDS["analysis_width"]), cv2.COLOR_RGB2GRAY).astype(np.float32)


def find_events(measurements, fps, thumbs):
    """Point at frames worth a look. Every event is a measurement with a plain-language hint, not a verdict."""
    T = THRESHOLDS
    d = np.asarray(measurements["diff"], float)
    hs = np.asarray(measurements["histogram_distance"], float)
    s = np.asarray(measurements["sharpness"], float)
    lum = np.asarray(measurements["luma"], float)
    n = len(d)
    events = []

    # Abrupt changes: much larger than the change between nearby frames.
    jump = np.zeros(n, bool)
    baseline = np.zeros(n)
    for i in range(1, n):
        lo, hi = max(1, i - T["jump_window"]), min(n, i + T["jump_window"] + 1)
        nearby = np.concatenate([d[lo:i], d[i + 1:hi]])
        baseline[i] = float(np.median(nearby)) if nearby.size else 0.0
        jump[i] = d[i] >= T["jump_min_diff"] and d[i] >= T["jump_local_ratio"] * baseline[i]
    cuts = []
    for start, end in runs(jump, gap=2):
        peak = start + int(np.argmax(d[start:end + 1]))
        content = float(hs[start:end + 1].max())
        returns = None
        if start >= 1 and end + 1 < n:
            returns = float(np.abs(grey(thumbs[start - 1]) - grey(thumbs[end + 1])).mean())
        if returns is not None and end - start <= 3 and returns < 0.35 * d[peak]:
            hint = "the picture changes and then returns to what it was: a brief flash or glitch frame"
        elif content >= T["content_change_hist"]:
            hint = "colour content changes: likely a cut or transition (intended hard cuts also appear here)"
            cuts.append(peak)
        else:
            hint = "same colour content changes abruptly: fast action, a snap or a glitch"
        events.append({
            "kind": "abrupt_change", "start_frame": start, "end_frame": end, "peak_frame": peak,
            "values": {"diff": rnd(d[peak], 2), "nearby_median_diff": rnd(baseline[peak], 2),
                       "times_nearby": rnd(d[peak] / max(baseline[peak], 0.01), 1),
                       "histogram_distance": rnd(content), "return_diff": rnd(returns, 2)},
            "hint": hint})

    # Static or frozen spans: consecutive frames with no visible change.
    still = d < T["static_max_diff"]
    still[0] = False
    for i in range(1, n - 1):
        if not still[i] and still[i - 1] and still[i + 1] and d[i] < 2 * T["static_max_diff"]:
            still[i] = True
    minimum = max(3, int(round(fps * T["static_min_seconds"])))
    for start, end in runs(still):
        first = start - 1
        if end - first + 1 < minimum:
            continue
        values = d[start:end + 1]
        at_start, at_end = first == 0, end == n - 1
        if at_end:
            hint = "motion stops before the end of the take; check whether the end pose was reached early"
        elif at_start:
            hint = "the take opens on a hold"
        else:
            hint = "intended holds, title cards and locked shots with a still subject also appear here"
        events.append({
            "kind": "static", "start_frame": first, "end_frame": end, "peak_frame": (first + end) // 2,
            "values": {"frames": end - first + 1, "seconds": rnd((end - first + 1) / fps, 2),
                       "mean_diff": rnd(values.mean()), "max_diff": rnd(values.max()),
                       "exact_repeats": int((values < 0.05).sum()), "at_start": at_start, "at_end": at_end},
            "hint": hint})

    # Shots inside the take, split at likely cuts, give each soft-span check its own baseline.
    bounds = [0, *sorted(set(cuts)), n]
    segments = [(bounds[i], bounds[i + 1] - 1) for i in range(len(bounds) - 1) if bounds[i + 1] > bounds[i]]
    segment_rows = []
    for a, b in segments:
        median = float(np.median(s[a:b + 1]))
        segment_rows.append({"start_frame": a, "end_frame": b, "median_sharpness": rnd(median, 1),
                             "median_diff": rnd(np.median(d[max(a, 1):b + 1]) if b > a else 0.0),
                             "median_luma": rnd(np.median(lum[a:b + 1]), 1)})
        if b - a + 1 < 8 or median <= 0:
            continue
        soft = s[a:b + 1] < T["soft_ratio"] * median
        for start, end in runs(soft, gap=1):
            if end - start + 1 < T["soft_min_frames"]:
                continue
            start, end = start + a, end + a
            low = start + int(np.argmin(s[start:end + 1]))
            events.append({
                "kind": "soft", "start_frame": start, "end_frame": end, "peak_frame": low,
                "values": {"min_sharpness": rnd(s[low], 1), "shot_median_sharpness": rnd(median, 1),
                           "fraction_of_median": rnd(s[low] / median, 2)},
                "hint": "softer than the rest of this shot; motion blur, focus changes, fades and simply less "
                        "detail in frame also lower this number"})

    # Flicker: brief brightness deviations from the 5-frame median (steps from cuts cancel out).
    padded = np.pad(lum, 2, mode="edge")
    deviation = lum - np.array([np.median(padded[i:i + 5]) for i in range(n)])
    spread = float(np.median(np.abs(deviation - np.median(deviation)))) * 1.4826
    limit = max(T["flicker_min_luma"], T["flicker_mad_factor"] * spread)
    flick = np.abs(deviation) >= limit
    for event in events:
        if event["kind"] == "abrupt_change":
            flick[max(0, event["start_frame"] - 1):event["end_frame"] + 2] = False
    for start, end in runs(flick, gap=2):
        peak = start + int(np.argmax(np.abs(deviation[start:end + 1])))
        events.append({
            "kind": "flicker", "start_frame": start, "end_frame": end, "peak_frame": peak,
            "values": {"brightness_deviation": rnd(deviation[peak], 2), "threshold": rnd(limit, 2)},
            "hint": "brief brightness change against neighbouring frames; flashes and flickering practical lights also appear here"})

    events.sort(key=lambda e: (e["start_frame"], e["kind"]))
    for number, event in enumerate(events, 1):
        event["id"] = f"E{number}"
        event["label"] = KINDS[event["kind"]][0]
        event["start_time_s"] = rnd(event["start_frame"] / fps, 3)
        event["end_time_s"] = rnd(event["end_frame"] / fps, 3)
    motion = d[1:] if n > 1 else np.zeros(1)
    bins = np.array_split(motion, min(10, len(motion))) if len(motion) else []
    summary = {
        "median_diff": rnd(np.median(motion)), "p95_diff": rnd(np.percentile(motion, 95)),
        "motion_profile_by_tenth": [rnd(chunk.mean(), 2) for chunk in bins if len(chunk)],
        "median_sharpness": rnd(np.median(s), 1),
        "luma": {"min": rnd(lum.min(), 1), "median": rnd(np.median(lum), 1), "max": rnd(lum.max(), 1)},
        "segments": segment_rows,
        "event_counts": {kind: sum(e["kind"] == kind for e in events) for kind in KINDS},
    }
    return events, summary


# ---------------------------------------------------------------- generation metadata

def _is_link(value):
    return isinstance(value, list) and len(value) == 2 and isinstance(value[0], (str, int)) \
        and isinstance(value[1], int)


def _natural(key):
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", key)]


def parse_generation(metadata, take_path=None, input_dir=COMFY_INPUT):
    """Seed, models, prompts and image inputs from the ComfyUI prompt that SaveVideo embeds in the file."""
    raw = (metadata or {}).get("prompt")
    if not raw:
        return {"found": False, "reason": "no ComfyUI prompt metadata in the file"}
    try:
        prompt = json.loads(raw)
    except ValueError:
        return {"found": False, "reason": "the ComfyUI prompt metadata is not valid JSON"}
    if not isinstance(prompt, dict):
        return {"found": False, "reason": "unexpected ComfyUI prompt metadata"}

    def node(nid):
        return prompt.get(str(nid)) or {}

    def title(nid):
        return (node(nid).get("_meta") or {}).get("title") or node(nid).get("class_type")

    def value(item, depth=0):
        if _is_link(item):
            target = node(item[0])
            inputs = target.get("inputs", {})
            if depth < 8 and str(target.get("class_type", "")).startswith("Primitive") and "value" in inputs:
                return value(inputs["value"], depth + 1)
            return None
        return item

    def loaders(item, seen=None):
        seen = set() if seen is None else seen
        if not _is_link(item) or str(item[0]) in seen or len(seen) > 40:
            return []
        nid = str(item[0])
        seen.add(nid)
        target = node(nid)
        inputs = target.get("inputs", {})
        if str(target.get("class_type", "")).startswith("Load") and any(
                key in inputs for key in ("image", "file", "video", "audio")):
            return [nid]
        found = []
        for key, upstream in inputs.items():
            if key in ("positive", "negative", "conditioning", "latent", "model", "clip", "vae", "audio_vae"):
                continue
            found += loaders(upstream, seen)
        return found

    roles = {}
    seeds, models, texts, parameters, prefixes = [], [], [], [], []

    # Which text encoders feed the positive and which the negative conditioning.
    text_roles = {}

    def mark(link, role, depth=0):
        if not _is_link(link) or depth > 14:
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

    for item in prompt.values():
        inputs = item.get("inputs", {}) or {}
        for role in ("positive", "negative"):
            if role in inputs:
                mark(inputs[role], role)

    def add_text(nid, text, role=None):
        for entry in texts:
            if entry["text"] == text:
                entry["role"] = entry.get("role") or role
                return
        texts.append({"node": nid, "title": title(nid), "text": text, "role": role})

    for nid, item in prompt.items():
        kind = str(item.get("class_type", ""))
        inputs = item.get("inputs", {}) or {}
        if "Guide" in kind and "Guider" not in kind and "Crop" not in kind:
            for key in ("image", "images", "video", "audio"):
                for source in loaders(inputs.get(key)):
                    # the same guide node can also take a song: that is sound, never the first or last picture
                    roles.setdefault(source, []).append({
                        "role": "soundtrack guide" if key == "audio" else "frame guide", "node": nid, "node_type": kind,
                        "frame_idx": value(inputs.get("frame_idx")), "strength": value(inputs.get("strength"))})
        # a first or last frame given straight to the model (image-to-video nodes)
        for key, index in (("first_frame", 0), ("start_image", 0), ("last_frame", -1), ("end_image", -1)):
            for source in loaders(inputs.get(key)):
                roles.setdefault(source, []).append({"role": "frame guide", "node": nid, "node_type": kind,
                                                     "frame_idx": index, "strength": None})
        if ("ImgToVideo" in kind or "ImageToVideo" in kind) and "first_frame" not in inputs:
            for source in loaders(inputs.get("image")):
                roles.setdefault(source, []).append({"role": "frame guide", "node": nid, "node_type": kind,
                                                     "frame_idx": 0, "strength": value(inputs.get("strength"))})
        references = [key for key in sorted(inputs, key=_natural)
                      if key.startswith(("ref_images", "model.reference_images.image_")) and _is_link(inputs[key])]
        for position, key in enumerate(references, 1):
            for source in loaders(inputs[key]):
                roles.setdefault(source, []).append({
                    "role": f"semantic reference Picture {position}", "node": nid, "node_type": kind})
        for key, raw_value in inputs.items():
            resolved = value(raw_value)
            if key in ("noise_seed", "seed") and isinstance(resolved, int):
                seeds.append(resolved)
            if key.endswith("_name") and isinstance(resolved, str) and \
                    re.search(r"\.(safetensors|gguf|ckpt|pt|pth|onnx)$", resolved, re.I):
                entry = {"node_type": kind, "input": key, "file": resolved}
                for strength in ("strength_model", "strength"):
                    if isinstance(inputs.get(strength), (int, float)):
                        entry["strength"] = inputs[strength]
                models.append(entry)
            if key in ("text", "prompt", "model.prompt") and isinstance(resolved, str) and resolved.strip():
                source = str(raw_value[0]) if _is_link(raw_value) else nid
                add_text(source, resolved, text_roles.get(nid) or ("positive" if "TextEncode" not in kind else None))
        if kind.startswith("Primitive") and not _is_link(inputs.get("value")):
            current = inputs.get("value")
            if isinstance(current, str) and len(current) > 60:
                add_text(nid, current)
            elif current is not None:
                parameters.append({"title": title(nid), "value": current})
        if kind.startswith("Save") and isinstance(inputs.get("filename_prefix"), str):
            prefixes.append(inputs["filename_prefix"])

    take_time = Path(take_path).stat().st_mtime if take_path and Path(take_path).exists() else None
    files = []
    for nid, item in prompt.items():
        kind = str(item.get("class_type", ""))
        inputs = item.get("inputs", {}) or {}
        if not kind.startswith("Load"):
            continue
        name = next((inputs[k] for k in ("image", "file", "video", "audio") if isinstance(inputs.get(k), str)), None)
        if not name:
            continue
        clean = re.sub(r"\s*\[(input|output|temp)\]$", "", name)
        path = Path(input_dir) / clean
        entry = {"node": nid, "node_type": kind, "title": title(nid), "file": clean,
                 "roles": roles.get(nid) or [{"role": "input (consumer not traced)"}],
                 "path": str(path), "exists": path.is_file()}
        if path.is_file():
            entry["sha256"] = sha256_file(path)
            entry["modified_after_take"] = bool(take_time and path.stat().st_mtime > take_time)
        files.append(entry)

    family = "unknown"
    names = " ".join(model["file"].lower() for model in models)
    if any(n.get("class_type") in ("ByteDance2ReferenceNodeV2", "ByteDance2FirstLastFrameNode")
           and n.get("inputs", {}).get("model") == "Seedance 2.6" for n in prompt.values()):
        family = "Seedance 2.6"
    elif "minimax" in names:
        family = "MiniMax H3"
    elif "ltx" in names:
        family = "LTX"
    unet = next((m["file"] for m in models if m["input"] in ("unet_name", "ckpt_name")), None)
    return {"found": True, "model_family": family, "transformer": unet, "seeds": sorted(set(seeds)),
            "models": models, "prompts": texts, "parameters": parameters, "inputs": files,
            "save_prefix": prefixes[0] if prefixes else None, "node_count": len(prompt), "raw_prompt": prompt}


def guide_for(generation, position):
    """The input image guiding frame 0 (position 'first') or the final frame (position 'last')."""
    for entry in (generation or {}).get("inputs", []):
        if Path(entry["file"]).suffix.lower() in VIDEO_SUFFIXES:
            continue  # a clip used as a guide is not a still picture to compare with
        for role in entry["roles"]:
            if role["role"] != "frame guide" or not entry.get("exists"):
                continue
            index = role.get("frame_idx")
            if (position == "first" and index == 0) or (position == "last" and index == -1):
                return entry
    return None


# ---------------------------------------------------------------- endpoint comparison

def load_rgb(path):
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"))


def crop_to_aspect(image, aspect):
    h, w = image.shape[:2]
    if w / h > aspect:
        width = int(round(h * aspect))
        x = (w - width) // 2
        return image[:, x:x + width]
    height = int(round(w / aspect))
    y = (h - height) // 2
    return image[y:y + height]


def ssim(a, b):
    a, b = a.astype(np.float64), b.astype(np.float64)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    blur = lambda x: cv2.GaussianBlur(x, (11, 11), 1.5)  # noqa: E731
    mu_a, mu_b = blur(a), blur(b)
    var_a, var_b = blur(a * a) - mu_a ** 2, blur(b * b) - mu_b ** 2
    cov = blur(a * b) - mu_a * mu_b
    return float((((2 * mu_a * mu_b + c1) * (2 * cov + c2)) /
                  ((mu_a ** 2 + mu_b ** 2 + c1) * (var_a + var_b + c2))).mean())


def compare_to_guide(frame, guide):
    h, w = frame.shape[:2]
    guide = crop_to_aspect(guide, w / h)
    width = THRESHOLDS["analysis_width"]
    a = cv2.cvtColor(resize_width(frame, width), cv2.COLOR_RGB2GRAY)
    b = cv2.cvtColor(cv2.resize(guide, (a.shape[1], a.shape[0]), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    return {"ssim": rnd(ssim(a, b)), "mean_abs_diff": rnd(np.abs(a.astype(float) - b.astype(float)).mean(), 2),
            "method": "grey, centre-cropped to the take's aspect, 320 px wide"}


# ---------------------------------------------------------------- faces

def face_model_paths(model_dir=FACE_MODELS):
    return {role: Path(model_dir) / name for role, (name, _, _) in FACE_FILES.items()}


class FaceEngine:
    """YuNet detection and SFace embeddings through OpenCV."""

    def __init__(self, model_dir=FACE_MODELS):
        paths = face_model_paths(model_dir)
        self.detector = cv2.FaceDetectorYN.create(str(paths["detector"]), "", (320, 320),
                                                  THRESHOLDS["face_score"], 0.3, 5000)
        self.recognizer = cv2.FaceRecognizerSF.create(str(paths["recognizer"]), "")
        self.fingerprint = hashlib.sha256(b"".join(sha256_file(p).encode() for p in paths.values())).hexdigest()

    def faces(self, rgb, frame=None, max_width=1280):
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        scale = min(1.0, max_width / bgr.shape[1])
        work = cv2.resize(bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else bgr
        self.detector.setInputSize((work.shape[1], work.shape[0]))
        _, found = self.detector.detect(work)
        result = []
        for row in [] if found is None else found:
            if min(row[2], row[3]) / scale < THRESHOLDS["face_min_size"]:
                continue
            aligned = self.recognizer.alignCrop(work, row)
            embedding = self.recognizer.feature(aligned).flatten().astype(np.float32)
            embedding /= max(float(np.linalg.norm(embedding)), 1e-9)
            result.append({"frame": frame, "box": [rnd(v / scale, 1) for v in row[:4]],
                           "detector_score": rnd(row[14]), "embedding": embedding,
                           "crop": cv2.cvtColor(aligned, cv2.COLOR_BGR2RGB)})
        return result


def character_sheets(folder=CHARACTERS, names=None):
    sheets = {}
    for path in sorted(Path(folder).glob("*.png")):
        if ".placeholder" in path.name:
            continue
        if names and path.stem not in names:
            continue
        sheets[path.stem] = path
    return sheets


def reference_faces(engine, sheets, cache_dir):
    """Every face found on each character sheet, cached by sheet and model fingerprint."""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    references = {}
    for name, path in sheets.items():
        key = hashlib.sha256((sha256_file(path) + engine.fingerprint).encode()).hexdigest()[:16]
        cache = cache_dir / f"{name}__{key}.npz"
        if cache.is_file():
            data = np.load(cache)
            references[name] = [{"embedding": e, "crop": c, "box": b.tolist()}
                                for e, c, b in zip(data["embeddings"], data["crops"], data["boxes"])]
            continue
        image = load_rgb(path)
        found = engine.faces(image, None, max_width=2048) or engine.faces(image, None, max_width=1024)
        references[name] = [{"embedding": f["embedding"], "crop": f["crop"], "box": f["box"]} for f in found]
        if found:
            np.savez(cache, embeddings=np.stack([f["embedding"] for f in found]),
                     crops=np.stack([f["crop"] for f in found]), boxes=np.array([f["box"] for f in found]))
    return references


def summarise_faces(take_faces, references, sampled_frames, threshold=None):
    """Per-character similarity of the take's faces to the faces found on each character sheet."""
    threshold = THRESHOLDS["same_identity_cosine"] if threshold is None else threshold
    names = [name for name, faces in references.items() if faces]
    for face in take_faces:
        face["scores"] = {name: float(max(float(np.dot(face["embedding"], ref["embedding"]))
                                          for ref in references[name])) for name in names}
        best = max(face["scores"], key=face["scores"].get) if face["scores"] else None
        face["best"] = best
        face["best_score"] = face["scores"][best] if best else None
        face["assigned"] = best if best and face["best_score"] >= threshold else None
    characters = {}
    for name in references:
        if not references[name]:
            characters[name] = {"reference_faces": 0, "note": "no face found on the character sheet"}
            continue
        per_frame = {}
        for face in take_faces:
            if face["assigned"] == name and face["scores"][name] > per_frame.get(face["frame"], (-2, None))[0]:
                per_frame[face["frame"]] = (face["scores"][name], face)
        row = {"reference_faces": len(references[name]), "frames_present": len(per_frame),
               "sampled_frames": len(sampled_frames),
               "coverage": rnd(len(per_frame) / max(len(sampled_frames), 1)),
               "best_score_any_face": rnd(max((f["scores"][name] for f in take_faces), default=None))}
        if per_frame:
            frames = sorted(per_frame)
            scores = np.array([per_frame[f][0] for f in frames])
            worst = frames[int(np.argmin(scores))]
            row.update(median=rnd(np.median(scores)), p10=rnd(np.percentile(scores, 10)),
                       min=rnd(scores.min()), min_frame=worst, max=rnd(scores.max()))
            anchor = per_frame[frames[0]][1]["embedding"]
            drift = np.array([float(np.dot(per_frame[f][1]["embedding"], anchor)) for f in frames[1:]])
            row["drift_vs_first_appearance"] = None if not drift.size else {
                "anchor_frame": frames[0], "median": rnd(np.median(drift)), "min": rnd(drift.min()),
                "min_frame": frames[1:][int(np.argmin(drift))]}
        characters[name] = row
    unmatched = [face for face in take_faces if face["assigned"] is None]
    return {"threshold": threshold, "detected_faces": len(take_faces), "characters": characters,
            "unmatched_faces": len(unmatched),
            "unmatched_frames": sorted({face["frame"] for face in unmatched})[:40]}


# ---------------------------------------------------------------- drawing

_FONTS = {}


def font(size, bold=False):
    key = (size, bold)
    if key not in _FONTS:
        names = ["segoeuib.ttf", "arialbd.ttf"] if bold else ["segoeui.ttf", "arial.ttf"]
        names += ["DejaVuSans.ttf"]
        for name in names:
            for folder in ("C:/Windows/Fonts", "/usr/share/fonts/truetype/dejavu", ""):
                try:
                    _FONTS[key] = ImageFont.truetype(str(Path(folder) / name) if folder else name, size)
                    break
                except OSError:
                    continue
            if key in _FONTS:
                break
        else:
            _FONTS[key] = ImageFont.load_default(size=size)
    return _FONTS[key]


def to_pil(image):
    return image if isinstance(image, Image.Image) else Image.fromarray(np.ascontiguousarray(image))


def fit(image, width, height=None):
    image = to_pil(image)
    if height is None:
        height = max(1, int(round(image.height * width / image.width)))
        return image.resize((width, height), Image.LANCZOS)
    box = Image.new("RGB", (width, height), (40, 46, 56))
    copy = image.copy()
    copy.thumbnail((width, height), Image.LANCZOS)
    box.paste(copy, ((width - copy.width) // 2, (height - copy.height) // 2))
    return box


def clip_text(draw, text, face, width):
    """Shorten text with an ellipsis so it fits in `width` pixels."""
    if width <= 0:
        return ""
    if draw.textlength(text, font=face) <= width:
        return text
    while text and draw.textlength(text + "…", font=face) > width:
        text = text[:-1]
    return text + "…"


def placeholder(width, height, text):
    box = Image.new("RGB", (width, height), (40, 46, 56))
    draw = ImageDraw.Draw(box)
    draw.multiline_text((width // 2, height // 2), text, font=font(18), fill=DIM, anchor="mm", align="center")
    return box


def tile(image, text, width, colour=None, tag=None, height=None, text_size=17):
    """Image with a dark caption bar above it and an optional coloured frame."""
    picture = fit(image, width, height)
    bar = text_size + 12
    border = 4 if colour else 0
    out = Image.new("RGB", (width + 2 * border, picture.height + bar + 2 * border), colour or PANEL)
    draw = ImageDraw.Draw(out)
    draw.rectangle([border, border, border + width - 1, border + bar - 1], fill=PANEL)
    room = width - 14
    if tag:
        tag = clip_text(draw, tag, font(text_size, True), room // 2)
        draw.text((border + width - 7, border + bar // 2), tag, font=font(text_size, True),
                  fill=colour or INK, anchor="rm")
        room -= int(draw.textlength(tag, font=font(text_size, True))) + 12
    draw.text((border + 7, border + bar // 2), clip_text(draw, text, font(text_size), room), font=font(text_size),
              fill=INK, anchor="lm")
    out.paste(picture, (border, border + bar))
    return out


def grid(tiles, columns, gap=8):
    if not tiles:
        return Image.new("RGB", (10, 10), BACK)
    cell_w = max(t.width for t in tiles)
    cell_h = max(t.height for t in tiles)
    rows = (len(tiles) + columns - 1) // columns
    columns = min(columns, len(tiles))
    sheet = Image.new("RGB", (columns * cell_w + (columns + 1) * gap, rows * cell_h + (rows + 1) * gap), BACK)
    for index, item in enumerate(tiles):
        x = gap + (index % columns) * (cell_w + gap) + (cell_w - item.width) // 2
        y = gap + (index // columns) * (cell_h + gap)
        sheet.paste(item, (x, y))
    return sheet


def row(parts, gap=8):
    """Place images side by side at their own widths."""
    parts = [p for p in parts if p is not None]
    height = max(p.height for p in parts)
    sheet = Image.new("RGB", (sum(p.width for p in parts) + gap * (len(parts) + 1), height + 2 * gap), BACK)
    x = gap
    for part in parts:
        sheet.paste(part, (x, gap))
        x += part.width + gap
    return sheet


def stack(parts, gap=8):
    parts = [p for p in parts if p is not None]
    width = max(p.width for p in parts)
    sheet = Image.new("RGB", (width, sum(p.height for p in parts) + gap * (len(parts) - 1)), BACK)
    y = 0
    for part in parts:
        sheet.paste(part, (0, y))
        y += part.height + gap
    return sheet


def banner(width, lines, size=20):
    height = 14 + len(lines) * (size + 10)
    out = Image.new("RGB", (width, height), PANEL)
    draw = ImageDraw.Draw(out)
    for number, line in enumerate(lines):
        face = font(size, number == 0)
        draw.text((14, 10 + number * (size + 10)), clip_text(draw, line, face, width - 28), font=face,
                  fill=INK if number == 0 else DIM)
    return out


def headline(name, video):
    return f"{name}  ·  {video['width']}×{video['height']}  ·  {video['fps']:g} fps  ·  " \
           f"{video['frame_count']} frames  ·  {video['duration_s']:.2f} s"


def events_near(events, frame, radius):
    return [e for e in events if e["start_frame"] - radius <= frame <= e["end_frame"] + radius]


def overview_sheet(take, events, name, count=24, columns=6, width=320):
    n = len(take["thumbs"])
    picks = sorted(set(np.linspace(0, n - 1, min(count, n)).round().astype(int).tolist()))
    radius = max(0, (n - 1) / max(len(picks) - 1, 1) / 2)
    tiles = []
    for index in picks:
        near = events_near(events, index, radius)
        colour = KINDS[near[0]["kind"]][1] if near else None
        tag = " ".join(e["id"] for e in near[:3]) or None
        tiles.append(tile(take["thumbs"][index], f"f{index}  ·  {timecode(index, take['fps'])}", width, colour, tag))
    body = grid(tiles, columns)
    lines = [headline(name, take["video"]),
             f"{len(picks)} evenly spaced frames. Coloured frames are near a flagged event (ID at right): "
             "red cut or glitch, orange static, yellow soft, purple flicker.",
             "Technical contact sheet: measurements point at frames to look at; nothing here approves the take."]
    return stack([banner(body.width, lines), body])


def endpoint_sheet(take, name, first_guide, last_guide, matches, references, width=640):
    rows = []
    for label, frame, index, guide, match in (
            ("First frame", take["first"], 0, first_guide, matches.get("first")),
            ("Last frame", take["last"], len(take["thumbs"]) - 1, last_guide, matches.get("last"))):
        height = int(round(frame.shape[0] * width / frame.shape[1]))
        left = tile(frame, f"{label}  ·  f{index}  ·  {timecode(index, take['fps'])}", width, text_size=19)
        if guide is not None:
            score = f"SSIM {match['ssim']:.2f}  ·  diff {match['mean_abs_diff']:.1f}" if match else ""
            right = tile(guide["image"], f"Guide: {guide['label']}", width, tag=score, height=height, text_size=19)
        else:
            right = tile(placeholder(width, height, "No guide image for this end\n(none found in the take's metadata "
                                                   "and none given with --%s-ref)" % label.split()[0].lower()),
                         "Guide: none", width, height=height, text_size=19)
        rows.append(grid([left, right], 2))
    if references:
        thumbs = [tile(ref["image"], ref["label"], 300, height=300, text_size=15) for ref in references[:6]]
        rows.append(stack([banner(rows[0].width, ["Semantic reference images connected to the model"], 18),
                           grid(thumbs, 6)]))
    body = stack(rows)
    lines = [headline(name, take["video"]),
             "Take endpoints beside the guide images that conditioned them. SSIM 1.0 = identical; "
             "compare pose, framing and identity by eye."]
    return stack([banner(body.width, lines), body])


def event_frames(event, n):
    a, b, p = event["start_frame"], event["end_frame"], event["peak_frame"]
    if event["kind"] == "static":
        picks = [a - 1, a, (a + b) // 2, b, b + 1]
    elif event["kind"] == "soft":
        picks = [a - 1, a, p, b, b + 1]
    else:
        picks = [p - 2, p - 1, p, p + 1, p + 2] if a == b else [a - 1, a, p, b, b + 1]
    seen, ordered = set(), []
    for frame in picks:
        if 0 <= frame < n and frame not in seen:
            seen.add(frame)
            ordered.append(frame)
    return ordered


def describe(event):
    v = event["values"]
    if event["kind"] == "abrupt_change":
        return f"difference {v['diff']} = {v['times_nearby']}× nearby; histogram change {v['histogram_distance']}"
    if event["kind"] == "static":
        return f"{v['frames']} frames ({v['seconds']} s) with mean difference {v['mean_diff']}"
    if event["kind"] == "soft":
        return f"sharpness down to {v['fraction_of_median']} of the shot median"
    return f"brightness {v['brightness_deviation']:+} against neighbours (threshold {v['threshold']})"


def flagged_sheet(take, events, name, limit=12, width=300):
    n = len(take["thumbs"])
    rows = []
    for event in events[:limit]:
        colour = KINDS[event["kind"]][1]
        frames = event_frames(event, n)
        tiles = [tile(take["thumbs"][f], f"f{f}  ·  {timecode(f, take['fps'])}", width,
                      colour if event["start_frame"] <= f <= event["end_frame"] else None, text_size=15)
                 for f in frames]
        body = grid(tiles, 5)
        span = f"f{event['start_frame']}" if event["start_frame"] == event["end_frame"] else \
            f"f{event['start_frame']}–f{event['end_frame']}"
        heading = banner(body.width, [f"{event['id']}  ·  {event['label']}  ·  {span}  ·  {describe(event)}",
                                      event["hint"]], 17)
        bar = Image.new("RGB", (8, heading.height + body.height + 8), colour)
        row = stack([heading, body])
        joined = Image.new("RGB", (row.width + 8, row.height), BACK)
        joined.paste(bar, (0, 0))
        joined.paste(row, (8, 0))
        rows.append(joined)
    more = f"Showing the first {limit} of {len(events)} events; review.md lists them all." if len(events) > limit else \
        "Frames inside the event have a coloured frame."
    body = stack(rows, gap=14)
    return stack([banner(body.width, [headline(name, take["video"]), more]), body])


def timeline_chart(measurements, events, fps, name, video, width=1800):
    d = np.asarray(measurements["diff"], float)
    s = np.asarray(measurements["sharpness"], float)
    lum = np.asarray(measurements["luma"], float)
    n = len(d)
    panels = [("frame difference (log scale)", np.log10(1 + d), (120, 190, 255)),
              ("sharpness (Laplacian variance)", s, (130, 220, 160)),
              ("brightness (mean grey 0–255)", lum, (235, 235, 235))]
    left, right, panel_h, gap, top = 70, 20, 130, 34, 70
    height = top + len(panels) * (panel_h + gap) + 30
    chart = Image.new("RGB", (width, height), BACK)
    draw = ImageDraw.Draw(chart)
    draw.text((14, 12), headline(name, video), font=font(20, True), fill=INK)
    draw.text((14, 40), "Shaded spans are flagged events (red cut or glitch, orange static, yellow soft, purple flicker).",
              font=font(16), fill=DIM)
    span_w = width - left - right
    x_of = lambda i: left + (i / max(n - 1, 1)) * span_w  # noqa: E731
    for number, (label, values, colour) in enumerate(panels):
        y0 = top + number * (panel_h + gap) + 20
        draw.text((left, y0 - 20), label, font=font(15), fill=DIM)
        draw.rectangle([left, y0, left + span_w, y0 + panel_h], fill=(22, 29, 41))
        for event in events:
            ec = KINDS[event["kind"]][1]
            x1, x2 = x_of(event["start_frame"]) - 1, x_of(event["end_frame"]) + 1
            draw.rectangle([x1, y0, max(x2, x1 + 2), y0 + panel_h], fill=tuple(int(c * 0.45) for c in ec))
        lo, hi = float(values.min()), float(values.max())
        hi = hi if hi > lo else lo + 1
        points = [(x_of(i), y0 + panel_h - 4 - (v - lo) / (hi - lo) * (panel_h - 8)) for i, v in enumerate(values)]
        if len(points) > 1:
            draw.line(points, fill=colour, width=2)
        draw.text((left - 6, y0), f"{hi:.3g}" if number else f"{10 ** hi - 1:.3g}", font=font(13), fill=DIM, anchor="ra")
        draw.text((left - 6, y0 + panel_h), f"{lo:.3g}" if number else f"{10 ** lo - 1:.3g}", font=font(13),
                  fill=DIM, anchor="rd")
    axis = top + len(panels) * (panel_h + gap) + 2
    for second in range(0, int(n / fps) + 1):
        x = x_of(second * fps)
        draw.line([(x, axis - 6), (x, axis)], fill=DIM)
        draw.text((x, axis + 2), f"{second}s", font=font(13), fill=DIM, anchor="ma")
    for event in events:
        draw.text((x_of(event["peak_frame"]), top + 2), event["id"], font=font(13, True),
                  fill=KINDS[event["kind"]][1], anchor="ma")
    return chart


def faces_sheet(take_faces, references, summary, name, video, per_row=10, size=128):
    rows = []
    for character, refs in references.items():
        stats = summary["characters"].get(character, {})
        ref_tiles = [tile(r["crop"], "sheet", size, height=size, text_size=13) for r in refs[:3]] or \
            [tile(placeholder(size, size, "no face\non sheet"), "sheet", size, height=size, text_size=13)]
        found = sorted((f for f in take_faces if f["assigned"] == character), key=lambda f: f["frame"])
        if len(found) > per_row:
            found = [found[i] for i in np.linspace(0, len(found) - 1, per_row).round().astype(int)]
        take_tiles = [tile(f["crop"], f"f{f['frame']}  {f['scores'][character]:.2f}", size, height=size, text_size=13)
                      for f in found] or [tile(placeholder(size * 2, size, "not matched\nin this take"), "take",
                                               size * 2, height=size, text_size=13)]
        text = f"{character}: present in {stats.get('frames_present', 0)} of {stats.get('sampled_frames', 0)} sampled " \
               f"frames"
        if stats.get("median") is not None:
            text += f"  ·  median {stats['median']}  ·  min {stats['min']} at f{stats['min_frame']}"
        divider = Image.new("RGB", (4, ref_tiles[0].height), (70, 80, 95))
        body = row(ref_tiles + [divider] + take_tiles)
        rows.append(stack([banner(max(body.width, 700), [text], 16), body]))
    unmatched = [f for f in take_faces if f["assigned"] is None]
    if unmatched:
        if len(unmatched) > per_row:
            unmatched = [unmatched[i] for i in np.linspace(0, len(unmatched) - 1, per_row).round().astype(int)]
        tiles = [tile(f["crop"], f"f{f['frame']} {f['best'] or '-'} {f['best_score'] or 0:.2f}", size, height=size,
                      text_size=12) for f in unmatched]
        body = row(tiles)
        rows.append(stack([banner(max(body.width, 700), [f"Faces below the {summary['threshold']} threshold for "
                                                         f"every sheet ({summary['unmatched_faces']})"], 16), body]))
    body = stack(rows, gap=12)
    lines = [headline(name, video),
             f"Cosine similarity of SFace embeddings to the faces on each character sheet. OpenCV documents "
             f"{summary['threshold']} as its same-identity threshold; values are pointers, not identity proof."]
    return stack([banner(body.width, lines, 18), body])


# ---------------------------------------------------------------- report

def markdown(report):
    take, video, audio = report["take"], report["video"], report["audio"]
    gen, summary, faces = report["generation"], report["summary"], report["faces"]
    lines = [f"# Take review: {take['name']}", "",
             "Technical measurements only. The numbers point at frames to look at; they are not quality scores, "
             "and nothing here approves the take. Only the user accepts a take.", "",
             "## Take", "",
             f"- File: `{take['path']}`",
             f"- SHA-256: `{take['sha256']}` · {take['size_bytes']:,} bytes · modified {take['modified_at']}",
             f"- Video: {video['codec']} {video['width']}×{video['height']}, {video['fps']:g} fps, "
             f"{video['frame_count']} frames, {video['duration_s']:.3f} s, {video['pix_fmt']}"]
    if audio:
        lines.append(f"- Audio: {audio['codec']} {audio['sample_rate']} Hz, {audio['channels']} ch, "
                     f"{audio.get('duration_s', 0):.3f} s, peak {audio.get('peak_dbfs')} dBFS, RMS {audio.get('rms_dbfs')} "
                     f"dBFS, clipped samples {audio.get('clipped_sample_fraction')}, longest quiet "
                     f"{audio.get('longest_quiet_s')} s")
    else:
        lines.append("- Audio: none")
    lines += ["", "## Generation (from the ComfyUI metadata in the file)", ""]
    if gen["found"]:
        lines += [f"- Model family: {gen['model_family']} · transformer `{gen['transformer']}`",
                  f"- Seed: {', '.join(map(str, gen['seeds'])) or 'not found'} · save prefix `{gen['save_prefix']}`"]
        if gen["models"]:
            lines.append("- Model files: " + ", ".join(
                f"`{m['file']}`" + (f" ({m['strength']})" if "strength" in m else "") for m in gen["models"]))
        settings = [f"{p['title']} = {p['value']}" for p in gen["parameters"]]
        if settings:
            lines.append("- Settings: " + "; ".join(settings))
        lines += ["", "| Input | Role | File | Present now |", "|---|---|---|---|"]
        for entry in gen["inputs"]:
            roles = "; ".join(r["role"] + (f" frame {r['frame_idx']}" if r.get("frame_idx") is not None else "")
                              + (f" strength {r['strength']}" if r.get("strength") is not None else "")
                              for r in entry["roles"])
            present = "no" if not entry["exists"] else ("yes, but modified after this take"
                                                        if entry.get("modified_after_take") else "yes")
            lines.append(f"| {entry['title']} | {roles} | `{entry['file']}` | {present} |")
        for text in gen["prompts"]:
            body = text["text"].replace("\n", " ").strip()
            role = f" ({text['role']})" if text.get("role") else ""
            lines += ["", f"**{text['title']}{role}**", "", f"> {body}"]
    else:
        lines.append(f"Not available: {gen['reason']}.")
    files = report["files"]
    lines += ["", "## Sheets", "",
              f"![Contact sheet]({files['overview']})", "",
              f"![Endpoints]({files['endpoints']})", "",
              f"![Timeline]({files['timeline']})", ""]
    if files.get("flagged"):
        lines += [f"![Flagged events]({files['flagged']})", ""]
    if files.get("faces"):
        lines += [f"![Faces]({files['faces']})", ""]
    lines += [f"Full-resolution endpoints: [first]({files['first']}) · [last]({files['last']})", "",
              "## Measurements", "",
              f"- Frame difference (mean absolute grey change to the previous frame, 0–255): median "
              f"{summary['median_diff']}, 95th percentile {summary['p95_diff']}",
              f"- Motion by tenth of the take: {', '.join(map(str, summary['motion_profile_by_tenth']))}",
              f"- Brightness: {summary['luma']['min']}–{summary['luma']['max']} (median {summary['luma']['median']})",
              f"- Sharpness (Laplacian variance at 640 px, content dependent; compare within a shot): median "
              f"{summary['median_sharpness']}", "",
              "| Shot inside the take | Frames | Median sharpness | Median difference | Median brightness |",
              "|---|---|---|---|---|"]
    for number, segment in enumerate(summary["segments"], 1):
        lines.append(f"| {number} | f{segment['start_frame']}–f{segment['end_frame']} | {segment['median_sharpness']} "
                     f"| {segment['median_diff']} | {segment['median_luma']} |")
    lines += ["", "## Flagged events", ""]
    if report["events"]:
        lines += ["Each event is a place to look, with what the measurement cannot tell apart.", "",
                  "| ID | Kind | Frames | Time | Measurement | What it can also be |", "|---|---|---|---|---|---|"]
        for event in report["events"]:
            span = f"f{event['start_frame']}" if event["start_frame"] == event["end_frame"] else \
                f"f{event['start_frame']}–f{event['end_frame']}"
            lines.append(f"| {event['id']} | {event['label']} | {span} | {event['start_time_s']:.2f}–"
                         f"{event['end_time_s']:.2f} s | {describe(event)} | {event['hint']} |")
    else:
        lines.append("No frames crossed the thresholds below. That does not mean the take is free of defects.")
    lines += ["", "## Endpoints", ""]
    for position in ("first", "last"):
        item = report["endpoints"][position]
        if item.get("guide"):
            match = item.get("match") or {}
            lines.append(f"- {position.title()} frame vs guide `{item['guide']['file']}` ({item['guide']['source']}): "
                         f"SSIM {match.get('ssim')}, mean difference {match.get('mean_abs_diff')}")
        else:
            lines.append(f"- {position.title()} frame: no guide image to compare")
    lines += ["", "## Faces", ""]
    if faces["status"] == "ran":
        lines += [f"Compared with the faces on each character sheet (OpenCV SFace cosine; documented same-identity "
                  f"threshold {faces['summary']['threshold']}). {faces['summary']['detected_faces']} faces detected on "
                  f"{faces['sampled_frames']} sampled frames; {faces['summary']['unmatched_faces']} matched no sheet.", "",
                  "| Character | Sheet faces | Present | Median | 10th pct | Min (frame) | Drift vs first appearance |",
                  "|---|---|---|---|---|---|---|"]
        for name, row in faces["summary"]["characters"].items():
            if not row.get("reference_faces"):
                lines.append(f"| {name} | 0 | – | – | – | – | {row.get('note')} |")
                continue
            drift = row.get("drift_vs_first_appearance")
            drift_text = f"median {drift['median']}, min {drift['min']} at f{drift['min_frame']}" if drift else "–"
            low = f"{row['min']} (f{row['min_frame']})" if row.get("min") is not None else "–"
            lines.append(f"| {name} | {row['reference_faces']} | {row['frames_present']}/{row['sampled_frames']} | "
                         f"{row.get('median', '–')} | {row.get('p10', '–')} | {low} | {drift_text} |")
    else:
        lines.append(f"Face comparison was not run: {faces['reason']}")
    lines += ["", "## Thresholds", "", "`" + json.dumps(report["thresholds"]) + "`", "",
              "## Observations", "",
              "Fill in when inspecting. Status is OBSERVED, MISMATCH, UNKNOWN or NOT_APPLICABLE. Name the frame or "
              "region and what is actually visible; do not copy the expected sentence as the observation.", "",
              "| ID | Frame or region | Expected (source) | Observed | Status |", "|---|---|---|---|---|", "",
              "User decision: pending", ""]
    return "\n".join(lines)


def review_take(video, out_root=REVIEWS, first_ref=None, last_ref=None, tiles=24, characters=None,
                face_step=None, faces=True, model_dir=FACE_MODELS, character_dir=CHARACTERS,
                input_dir=COMFY_INPUT, force=False):
    video = Path(video).resolve()
    digest = sha256_file(video)
    folder = review_dir(out_root, video, digest)
    report_path = folder / "review.json"
    face_step = face_step or THRESHOLDS["face_step"]
    paths = face_model_paths(model_dir)
    missing = [p.name for p in paths.values() if not p.is_file()]
    sheets = character_sheets(character_dir, characters)
    if report_path.is_file() and not force:
        existing = read_json(report_path)
        faces_now_possible = faces and not missing and sheets and existing["faces"]["status"] != "ran"
        if existing.get("tool_version") == VERSION and existing["take"]["sha256"] == digest \
                and not faces_now_possible:
            return folder, False
    engine, face_status = None, None
    if not faces:
        face_status = "face comparison was switched off for this run (--no-faces)."
    elif missing:
        face_status = (f"the OpenCV face models are not installed ({', '.join(missing)} in {model_dir}). "
                       "Downloading them needs the user's go-ahead; `take_review.py doctor` lists source and size.")
    elif not sheets:
        face_status = f"no character sheets found in {character_dir}."
    else:
        engine = FaceEngine(model_dir)

    take = analyse(video, engine, face_step)
    events, summary = find_events(take["measurements"], take["fps"], take["thumbs"])
    generation = parse_generation(take["metadata"], video, input_dir)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "frames").mkdir(exist_ok=True)
    name = video.name

    guides = {}
    for position, override in (("first", first_ref), ("last", last_ref)):
        if override:
            path = Path(override)
            guides[position] = {"file": path.name, "path": str(path.resolve()), "source": f"--{position}-ref",
                                "image": load_rgb(path), "label": f"{path.name} (--{position}-ref)"}
        else:
            entry = guide_for(generation, position)
            if entry:
                role = next(r for r in entry["roles"] if r["role"] == "frame guide")
                note = " · modified after take" if entry.get("modified_after_take") else ""
                guides[position] = {"file": entry["file"], "path": entry["path"],
                                    "source": f"metadata guide frame {role['frame_idx']} strength {role['strength']}",
                                    "image": load_rgb(entry["path"]), "label": f"{entry['file']}{note}"}
    matches = {position: compare_to_guide(take[position], guide["image"]) for position, guide in guides.items()}
    references = []
    for entry in generation.get("inputs", []) if generation["found"] else []:
        for role in entry["roles"]:
            if role["role"].startswith("semantic reference") and entry["exists"]:
                number = int(role["role"].split()[-1])
                references.append({"order": number, "image": load_rgb(entry["path"]),
                                   "label": f"Picture {number}: {entry['file']}"})
    references.sort(key=lambda ref: ref["order"])

    files = {"overview": "overview.jpg", "endpoints": "endpoints.jpg", "timeline": "timeline.png",
             "first": "frames/first.jpg", "last": "frames/last.jpg", "thumb": "thumb.jpg"}
    Image.fromarray(take["thumbs"][len(take["thumbs"]) // 2]).save(folder / files["thumb"], quality=85)
    # Full-resolution endpoints as high-quality JPEG; `frames` extracts lossless PNG when needed.
    Image.fromarray(take["first"]).save(folder / files["first"], quality=95)
    Image.fromarray(take["last"]).save(folder / files["last"], quality=95)
    for stale in ("first.png", "last.png"):
        (folder / "frames" / stale).unlink(missing_ok=True)
    overview_sheet(take, events, name, tiles).save(folder / files["overview"], quality=90)
    endpoint_sheet(take, name, guides.get("first"), guides.get("last"), matches, references).save(
        folder / files["endpoints"], quality=90)
    timeline_chart(take["measurements"], events, take["fps"], name, take["video"]).save(folder / files["timeline"])
    if events:
        files["flagged"] = "flagged.jpg"
        flagged_sheet(take, events, name).save(folder / files["flagged"], quality=90)
    else:
        (folder / "flagged.jpg").unlink(missing_ok=True)

    if engine is not None:
        refs = reference_faces(engine, sheets, Path(out_root) / "_cache" / "faces")
        face_summary = summarise_faces(take["faces"], refs, take["face_frames"])
        files["faces"] = "faces.jpg"
        faces_sheet(take["faces"], refs, face_summary, name, take["video"]).save(folder / files["faces"], quality=90)
        face_report = {"status": "ran", "sampled_frames": len(take["face_frames"]), "every_nth_frame": face_step,
                       "sheets": {k: str(v) for k, v in sheets.items()}, "summary": face_summary,
                       "faces": [{k: v for k, v in f.items() if k not in ("embedding", "crop")} for f in take["faces"]]}
    else:
        (folder / "faces.jpg").unlink(missing_ok=True)
        face_report = {"status": "not_run", "reason": face_status}

    raw_prompt = generation.pop("raw_prompt", None)
    if raw_prompt is not None:
        write_json(folder / "generation_prompt.json", raw_prompt)
        files["generation_prompt"] = "generation_prompt.json"
    report = {
        "schema_version": 1, "tool": "take_review", "tool_version": VERSION, "reviewed_at": now(),
        "role": "technical measurements and pointers for human review; not approval state",
        "take": {"name": name, "path": str(video), "sha256": digest, "size_bytes": video.stat().st_size,
                 "modified_at": mtime_iso(video)},
        "video": take["video"], "audio": audio_stats(video), "generation": generation,
        "summary": summary, "events": events,
        "endpoints": {position: ({"guide": {k: v for k, v in guides[position].items() if k not in ("image",)},
                                  "match": matches[position]} if position in guides else {"guide": None})
                      for position in ("first", "last")},
        "faces": face_report, "thresholds": THRESHOLDS, "files": files,
        "measurements": {key: [rnd(v, 3) for v in values] for key, values in take["measurements"].items()},
        "measurement_notes": "diff[i] and histogram_distance[i] compare frame i with frame i-1 (0 for frame 0).",
        "observations": [], "acceptance": {"status": "pending_user"},
    }
    write_json(report_path, report)
    (folder / "review.md").write_text(markdown(report), encoding="utf-8")
    return folder, True


# ---------------------------------------------------------------- index, frames, doctor

def group_of(report):
    gen = report.get("generation") or {}
    prefix = gen.get("save_prefix")
    if prefix:
        prompt_titles = {}
        for parameter in gen.get("parameters", []):
            prompt_titles[parameter["title"]] = parameter["value"]
        prefix = re.sub(r"%([^.%]+)\.value%", lambda m: str(prompt_titles.get(m.group(1), m.group(0))), prefix)
        prefix = re.sub(r"[_-]*%[^%]*%", "", prefix).rstrip("_-/")
        return prefix
    path = Path(report["take"]["path"])
    stem = re.sub(r"_\d{3,6}_?$", "", path.stem)
    return f"{path.parent.name}/{stem}"


def build_index(out_root=REVIEWS):
    out_root = Path(out_root)
    rows = []
    for report_path in sorted(out_root.glob("*/review.json")):
        report = read_json(report_path)
        video, gen, faces = report["video"], report.get("generation") or {}, report.get("faces") or {}
        counts = report["summary"]["event_counts"]
        characters = {}
        if faces.get("status") == "ran":
            for name, row in faces["summary"]["characters"].items():
                if row.get("median") is not None:
                    characters[name] = {"median": row["median"], "min": row["min"], "coverage": row["coverage"]}
        rows.append({
            "take": report["take"]["name"], "review": f"{report_path.parent.name}/review.md",
            "group": group_of(report), "modified_at": report["take"]["modified_at"],
            "model_family": gen.get("model_family") if gen.get("found") else None,
            "seed": (gen.get("seeds") or [None])[0] if gen.get("found") else None,
            "resolution": f"{video['width']}x{video['height']}", "fps": video["fps"],
            "duration_s": video["duration_s"], "events": counts,
            "median_diff": report["summary"]["median_diff"],
            "faces": characters if faces.get("status") == "ran" else None,
            "decision": report.get("acceptance", {}).get("status", "pending_user"),
        })
    rows.sort(key=lambda r: (r["group"], r["modified_at"]))
    write_json(out_root / "index.json", {"generated_at": now(), "role": "derived index of technical reviews; "
                                         "not approval state", "takes": rows})
    lines = ["# Take reviews", "",
             "One row per reviewed take, grouped by workflow output. Event counts point at frames to look at; "
             "they are not quality scores. Face columns are median / minimum SFace cosine to the character sheet "
             "where the character was found. Only the user accepts a take.", ""]
    for group in sorted({r["group"] for r in rows}):
        lines += [f"## {group}", "",
                  "| Take | Model | Seed | Size | Seconds | Cut/glitch | Static | Soft | Flicker | Motion | Faces | "
                  "Decision |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in (r for r in rows if r["group"] == group):
            faces = "not run" if r["faces"] is None else (", ".join(
                f"{k} {v['median']}/{v['min']}" for k, v in r["faces"].items()) or "none matched")
            e = r["events"]
            lines.append(f"| [{r['take']}]({r['review']}) | {r['model_family'] or '?'} | {r['seed'] or '?'} | "
                         f"{r['resolution']} | {r['duration_s']:.2f} | {e['abrupt_change']} | {e['static']} | "
                         f"{e['soft']} | {e['flicker']} | {r['median_diff']} | {faces} | {r['decision']} |")
        lines.append("")
    (out_root / "index.md").write_text("\n".join(lines), encoding="utf-8")
    return out_root / "index.md", len(rows)


def extract_frames(video, frames, out_dir=None, out_root=REVIEWS):
    video = Path(video).resolve()
    wanted = sorted({int(f) for f in frames})
    out_dir = Path(out_dir) if out_dir else review_dir(out_root, video, sha256_file(video)) / "frames"
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    with av.open(str(video)) as container:
        stream = container.streams.video[0]
        for index, frame in enumerate(container.decode(stream)):
            if index in wanted:
                path = out_dir / f"f{index:04d}.png"
                frame.to_image().save(path)
                written.append(path)
            if index >= wanted[-1]:
                break
    return written


def read_metadata(video):
    """The ComfyUI prompt (API format) and workflow graph embedded in a take, or None for each when absent."""
    with av.open(str(video)) as container:
        metadata = dict(container.metadata)
    result = {}
    for key in ("prompt", "workflow"):
        try:
            result[key] = json.loads(metadata[key]) if key in metadata else None
        except ValueError:
            result[key] = None
    return result


def doctor(model_dir=FACE_MODELS):
    print(f"Python      {sys.executable} ({sys.version.split()[0]})")
    import PIL
    print(f"numpy {np.__version__} · OpenCV {cv2.__version__} · PyAV {av.__version__} · Pillow {PIL.__version__}")
    print(f"YuNet/SFace in OpenCV: {hasattr(cv2, 'FaceDetectorYN') and hasattr(cv2, 'FaceRecognizerSF')}")
    print(f"Reviews     {REVIEWS}")
    print(f"ComfyUI input {COMFY_INPUT} ({'found' if COMFY_INPUT.is_dir() else 'missing'})")
    sheets = character_sheets()
    print(f"Character sheets ({len(sheets)}): {', '.join(sheets) or 'none'} in {CHARACTERS}")
    print(f"Face models in {model_dir}:")
    for role, (name, url, size) in FACE_FILES.items():
        path = Path(model_dir) / name
        state = f"present, {path.stat().st_size:,} bytes" if path.is_file() else "missing"
        print(f"  {role:10} {name} ({size}) — {state}")
        if not path.is_file():
            print(f"             source: {url}")
    if any(not (Path(model_dir) / name).is_file() for name, _, _ in FACE_FILES.values()):
        print("Face comparison stays off until both files exist. Downloading them needs the user's go-ahead; "
              "then run: take_review.py fetch-face-models")


def fetch_face_models(model_dir=FACE_MODELS):
    """Download the two OpenCV model-zoo files. Run only after the user has agreed to the download."""
    model_dir = Path(model_dir)
    model_dir.mkdir(parents=True, exist_ok=True)
    for role, (name, url, size) in FACE_FILES.items():
        target = model_dir / name
        if target.is_file():
            print(f"{name}: already present")
            continue
        partial = target.with_suffix(".part")
        request = urllib.request.Request(url, headers={"User-Agent": "take-review"})
        with urllib.request.urlopen(request, timeout=120) as response, open(partial, "wb") as handle:
            while block := response.read(1 << 20):
                handle.write(block)
        head = partial.read_bytes()[:64]
        if head.startswith(b"version https://git-lfs") or partial.stat().st_size < 50_000:
            partial.unlink()
            raise RuntimeError(f"{url} did not return the model file")
        partial.replace(target)
        (model_dir / f"{name}.sha256").write_text(f"{sha256_file(target)}  {name}  {url}\n", encoding="utf-8")
        print(f"{name}: {target.stat().st_size:,} bytes, sha256 {sha256_file(target)}")
    FaceEngine(model_dir)
    print("Both models load in OpenCV.")


def expand(inputs):
    found = []
    for item in inputs:
        path = Path(item)
        if path.is_dir():
            found += sorted(p for p in path.iterdir() if p.suffix.lower() in VIDEO_SUFFIXES)
        elif path.is_file():
            found.append(path)
        else:
            raise SystemExit(f"Not found: {item}")
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    review = commands.add_parser("review", help="measure takes and write contact sheets and a report")
    review.add_argument("videos", nargs="+", help="video files or folders of videos")
    review.add_argument("--out", default=str(REVIEWS))
    review.add_argument("--first-ref", help="guide image for the first frame (overrides the take's metadata)")
    review.add_argument("--last-ref", help="guide image for the last frame (overrides the take's metadata)")
    review.add_argument("--tiles", type=int, default=24)
    review.add_argument("--characters", help="comma-separated sheet names, e.g. Mara,Lena (default: all sheets)")
    review.add_argument("--face-step", type=int, default=THRESHOLDS["face_step"])
    review.add_argument("--character-dir", default=str(CHARACTERS), help="folder of character sheets to compare faces with")
    review.add_argument("--no-faces", action="store_true")
    review.add_argument("--comfy-input", default="", help="ComfyUI's input folder, to find the images a take used")
    review.add_argument("--force", action="store_true", help="re-review takes that already have a current review")
    index = commands.add_parser("index", help="rebuild take_reviews/index.md and index.json")
    index.add_argument("--out", default=str(REVIEWS))
    frames = commands.add_parser("frames", help="save chosen frames of a take as full-resolution PNG")
    frames.add_argument("video")
    frames.add_argument("frames", nargs="+", type=int)
    frames.add_argument("--out")
    metadata = commands.add_parser("metadata", help="print the ComfyUI prompt and workflow embedded in a take as JSON")
    metadata.add_argument("video")
    commands.add_parser("doctor", help="show interpreter, libraries, face models and paths")
    commands.add_parser("fetch-face-models", help="download the OpenCV face models (only with the user's go-ahead)")
    args = parser.parse_args(argv)

    if args.command == "review":
        videos = expand(args.videos)
        if (args.first_ref or args.last_ref) and len(videos) > 1:
            raise SystemExit("--first-ref/--last-ref apply to a single take")
        characters = [c.strip() for c in args.characters.split(",")] if args.characters else None
        for video in videos:
            folder, fresh = review_take(video, args.out, args.first_ref, args.last_ref, args.tiles, characters,
                                        args.face_step, not args.no_faces, force=args.force,
                                        character_dir=Path(args.character_dir),
                                        input_dir=Path(args.comfy_input) if args.comfy_input else COMFY_INPUT)
            report = read_json(folder / "review.json")
            counts = ", ".join(f"{v} {KINDS[k][0]}" for k, v in report["summary"]["event_counts"].items() if v)
            state = "reviewed" if fresh else "already reviewed"
            print(f"{state}: {video.name} -> {folder / 'review.md'} ({counts or 'no flagged events'}; "
                  f"faces {report['faces']['status']})")
        index_path, count = build_index(args.out)
        print(f"index: {index_path} ({count} takes)")
    elif args.command == "index":
        index_path, count = build_index(args.out)
        print(f"index: {index_path} ({count} takes)")
    elif args.command == "frames":
        for path in extract_frames(args.video, args.frames, args.out):
            print(path)
    elif args.command == "metadata":
        sys.stdout.reconfigure(encoding="utf-8")
        json.dump(read_metadata(args.video), sys.stdout, ensure_ascii=False)
    elif args.command == "doctor":
        doctor()
    elif args.command == "fetch-face-models":
        fetch_face_models()


if __name__ == "__main__":
    main()
