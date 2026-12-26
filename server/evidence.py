"""What a finished take shows, found on this computer without spending assistant tokens.

Three sources, each used for what it is reliable at:
- measurements made here from the frames (length, and how far the view moved or zoomed);
- answers from a local vision model in ComfyUI, asked open questions about chosen frames;
- a transcript of the take's sound from a local model in ComfyUI.

The local models never see the prompt or an expected answer: a question that names the answer gets it back.
The result is text. The assistant compares that text with the prompt; nothing here judges or approves a take.
"""
from __future__ import annotations

from pathlib import Path

FRAMES = 8                      # frames shown to the vision model for the general description
STILL = 1.5                     # per cent of change below which the view counts as fixed
AGREE = 0.3                     # share of matched points that must line up between the first and the last frame
VISION = ("qwen3vl_8b", "qwen3vl_4b", "gemma4_e4b", "gemma4_e2b")     # preferred first; matched on the file name
SPEECH = ("gemma4_e4b", "gemma4_e2b")                                # the Gemma 4 "e" models take sound
LOADER = "stable_diffusion"     # CLIPLoader type under which these models load whole, with text generation

GENERAL = """These are frames of one short video clip, in time order. Describe the clip for a film continuity check. \
Answer every numbered point in one or two plain sentences, only from what the frames show. If something cannot be \
seen, write "not visible".
1. Setting: the place, the time of day, where the light comes from.
2. People: how many, what each one looks like and wears, where each one is in the frame. If only a hand or part of \
a body is visible, say so.
3. Action: what happens, frame by frame, from the first frame to the last.
4. Ending: what the last frame shows.
5. Text: copy every readable word, number or date exactly as written and say where it is. Copy unreadable writing \
letter by letter as it looks and say that it is unreadable.
6. Objects: name the notable objects and count each kind one by one. Say if anything appears, vanishes or changes \
shape between frames.
7. Defects: deformed hands or faces, smeared or doubled shapes, anything physically impossible."""

TRANSCRIBE = ("Transcribe every spoken word in this audio exactly as spoken, in the order it is spoken. Then say in "
              "one sentence what other sounds are heard. If nobody speaks, write: no speech.")
NO_SOUND, NOT_HEARD = "The take has no sound.", "The sound was not transcribed: no local speech model is installed."

WHICH = {"all": "all frames, in time order", "first": "the first frame", "last": "the last frame",
         "first_last": "the first and the last frame, in that order"}
# A question about something small is put to an enlarged part of the frame: the model sees whole frames too coarsely
# to tell a gap in a row of folders, an open collar or where a slip of paper lies. Left, top, right, bottom, as
# shares of the frame; neighbouring parts overlap, so that a thing on a border is whole in one of them.
REGIONS = {"whole": None, "left": (0, 0, .58, 1), "right": (.42, 0, 1, 1), "top": (0, 0, 1, .58), "bottom": (0, .42, 1, 1),
           "centre": (.2, .2, .8, .8), "top_left": (0, 0, .56, .56), "top_right": (.44, 0, 1, .56),
           "bottom_left": (0, .44, .56, 1), "bottom_right": (.44, .44, 1, 1)}
PART = {"left": "the left part", "right": "the right part", "top": "the upper part", "bottom": "the lower part",
        "centre": "the middle", "top_left": "the upper left part", "top_right": "the upper right part",
        "bottom_left": "the lower left part", "bottom_right": "the lower right part"}
ENLARGE = 2.0                   # how much the chosen part is enlarged at most before the model looks at it

# Something that shows up in the middle of a take and is gone at its end: eight frames and a comparison of the first
# frame with the last both miss it.
BRIEF_WIDTH = 640               # the frames are compared at this width
BRIEF_REACH = 12                # a thing that only shifted by this many points is not a change
BRIEF_LIGHT = 25                # how much brighter or darker than anything near it, out of 255
BRIEF_SIZE = 5                  # smaller specks are noise
BRIEF_LOOK = 2                  # places the vision model is shown up close
LOOK = ("These three pictures show the same small part of one video clip, enlarged: first at its start, then at a moment "
        "in between, then at its end. For each picture say in one sentence what is there. Then name everything that is "
        "in the second picture and not in the other two.")


class EvidenceError(Exception):
    pass


def pick_frames(count: int, wanted: int = FRAMES) -> list[int]:
    """Evenly spaced frame numbers that always include the first and the last frame."""
    if count <= 0:
        return []
    wanted = max(2, min(wanted, count))
    return sorted({round(i * (count - 1) / (wanted - 1)) for i in range(wanted)}) if count > 1 else [0]


def _step(a, b):
    """How the view changed from frame a to frame b: zoom and shift of the frame centre, in per cent."""
    import cv2
    import numpy as np

    scale = 720 / a.shape[1]
    a, b = (cv2.resize(image, None, fx=scale, fy=scale) for image in (a, b))
    orb = cv2.ORB_create(2000)
    points_a, words_a = orb.detectAndCompute(a, None)
    points_b, words_b = orb.detectAndCompute(b, None)
    if words_a is None or words_b is None or len(points_a) < 30 or len(points_b) < 30:
        return None
    matches = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(words_a, words_b)
    if len(matches) < 30:
        return None
    here = np.float32([points_a[m.queryIdx].pt for m in matches])
    there = np.float32([points_b[m.trainIdx].pt for m in matches])
    move, inliers = cv2.estimateAffinePartial2D(here, there, method=cv2.RANSAC, ransacReprojThreshold=2.0)
    if move is None or inliers is None or int(inliers.sum()) < 20:
        return None
    height, width = a.shape
    x, y = width / 2, height / 2
    return {"scale": float(np.hypot(move[0, 0], move[1, 0])), "agree": float(inliers.sum()) / len(matches),
            "dx": float((move[0, 0] * x + move[0, 1] * y + move[0, 2] - x) / width * 100),
            "dy": float((move[1, 0] * x + move[1, 1] * y + move[1, 2] - y) / height * 100)}


def brief_changes(frames: list, fps: float) -> list[dict]:
    """Places that look, for a moment, unlike both the first and the last frame, the strongest first.
    -> [{"change": "brighter"|"darker", "x", "y", "box": shares of the frame, "frame", "from", "to": seconds}]"""
    import cv2
    import numpy as np

    if len(frames) < 3:
        return []
    height = max(1, round(BRIEF_WIDTH * frames[0].shape[0] / frames[0].shape[1]))
    small = [cv2.resize(frame, (BRIEF_WIDTH, height), interpolation=cv2.INTER_AREA).astype(np.int16) for frame in frames]
    near = np.ones((2 * BRIEF_REACH + 1,) * 2, np.uint8)
    high = np.maximum(cv2.dilate(small[0], near), cv2.dilate(small[-1], near))
    low = np.minimum(cv2.erode(small[0], near), cv2.erode(small[-1], near))
    found = []
    for change, sign, edge in (("brighter", 1, high), ("darker", -1, low)):
        most = np.zeros_like(edge)
        for frame in small:
            most = np.maximum(most, (frame - edge) * sign)
        count, labels, stats, _ = cv2.connectedComponentsWithStats((most > BRIEF_LIGHT).astype(np.uint8), connectivity=8)
        for label in range(1, count):
            left, top, wide, tall, area = (int(value) for value in stats[label])
            if area < BRIEF_SIZE:
                continue
            place = (slice(top, top + tall), slice(left, left + wide))
            inside = labels[place] == label
            course = np.array([np.clip((frame[place] - edge[place]) * sign, 0, None)[inside].mean() for frame in small])
            shown = np.where(course > course.max() / 2)[0]
            found.append({"change": change, "x": round((left + wide / 2) / BRIEF_WIDTH, 2), "y": round((top + tall / 2) / height, 2),
                          "box": [round(left / BRIEF_WIDTH, 3), round(top / height, 3), round((left + wide) / BRIEF_WIDTH, 3),
                                  round((top + tall) / height, 3)],
                          "frame": int(course.argmax()), "from": round(int(shown[0]) / fps, 2), "to": round(int(shown[-1]) / fps, 2),
                          "strength": round(float(most[place][inside].max()) * area ** .5)})
    return sorted(found, key=lambda item: -item["strength"])


def where(x: float, y: float) -> str:
    """A place in the picture in plain words."""
    across = "left" if x < .34 else "right" if x > .66 else "centre"
    down = "upper" if y < .34 else "lower" if y > .66 else "middle"
    return "middle of the picture" if (across, down) == ("centre", "middle") else f"{down} {across} of the picture"


def brief_text(places: list[dict]) -> str:
    if not places:
        return ("Brief changes: none found; nothing shows up in the middle of the take that is missing from both its "
                "first and its last frame.")
    told = "; ".join(f"{number}) {where(p['x'], p['y'])} ({round(p['x'] * 100)} % from the left, {round(p['y'] * 100)} % from the top), "
                     f"{p['change']} than anything near it at the start and at the end, from {p['from']:g} s to {p['to']:g} s"
                     for number, p in enumerate(places[:BRIEF_LOOK], 1))
    more = f"; and {len(places) - BRIEF_LOOK} weaker one(s)" if len(places) > BRIEF_LOOK else ""
    return (f"Brief changes, present neither in the first nor in the last frame: {told}{more}. A person or a thing that "
            "moves explains this; a light, a hand or an object that nothing in the scene brings there is a defect.")


def measure(path: Path, samples: int = 9) -> dict:
    """Length, size, sound and camera movement of a video file, read from the file itself."""
    import av

    try:
        with av.open(str(path)) as container:
            stream = container.streams.video[0]
            fps = float(stream.average_rate or 24)
            frames = [frame.to_ndarray(format="gray") for frame in container.decode(stream)]
            sound = bool(container.streams.audio)
            width, height = stream.width, stream.height
    except (OSError, IndexError, ValueError, av.FFmpegError) as error:
        raise EvidenceError(f"The take could not be read: {error}") from error
    if not frames:
        raise EvidenceError("The take has no frames")
    result = {"frames": len(frames), "fps": round(fps, 3), "seconds": round(len(frames) / fps, 2), "width": width,
              "height": height, "sound": sound, "camera": None, "brief": brief_changes(frames, fps)}
    chosen = [frames[i] for i in pick_frames(len(frames), samples)]
    steps = [_step(a, b) for a, b in zip(chosen, chosen[1:])]
    if chosen[1:] and all(steps):
        zoom = 1.0
        for step in steps:
            zoom *= step["scale"]
        camera = {"zoom": round((zoom - 1) * 100, 1), "right": round(sum(s["dx"] for s in steps), 1),
                  "down": round(sum(s["dy"] for s in steps), 1), "changed": False}
        if all(abs(camera[key]) < STILL for key in ("zoom", "right", "down")):
            # Step by step the view looks fixed. A repeating pattern (a row of cupboards) can fool that, and so can
            # things that slide or appear with the camera still: the first frame must also line up with the last.
            whole = _step(chosen[0], chosen[-1])
            camera["changed"] = whole is None or whole["agree"] < AGREE or abs(whole["scale"] - 1) * 100 >= 2 * STILL \
                or abs(whole["dx"]) >= 2 * STILL or abs(whole["dy"]) >= 2 * STILL
        result["camera"] = camera
    return result


def camera_text(camera: dict | None) -> str:
    if camera is None:
        return "Camera movement could not be measured from the frames (too little detail to track)."
    zoom, right, down = camera["zoom"], camera["right"], camera["down"]
    parts = []
    if abs(zoom) >= STILL:
        parts.append(f"the view {'moves closer' if zoom > 0 else 'pulls back'}: the picture is {abs(zoom):g} % "
                     f"{'larger' if zoom > 0 else 'smaller'} at the end than at the start")
    # the picture sliding left means the camera travelled right, and the same for up and down
    if abs(right) >= STILL:
        parts.append(f"the picture slides {'right' if right > 0 else 'left'} by {abs(right):g} % of the frame width")
    if abs(down) >= STILL:
        parts.append(f"the picture slides {'down' if down > 0 else 'up'} by {abs(down):g} % of the frame height")
    if not parts and camera.get("changed"):
        return ("No steady camera move was measured, but the first frame and the last frame do not line up: a large "
                "part of the picture moved, appeared, vanished or changed shape in between. A person who acts close to "
                "the camera explains this; in a scene where nothing should move it is a change of the scene itself.")
    if not parts:
        return f"The framing stays fixed from the first frame to the last (under {STILL:g} % change)."
    return "The framing does not stay fixed: " + "; ".join(parts) + "."


def choose_models(names, vision: str | None = None, speech: str | None = None) -> dict:
    """Which installed files to use. -> {"vision", "speech", "problem"}; a setting wins over the preference list."""
    names = [name for name in names or [] if isinstance(name, str)]

    def first(preferred, setting):
        if setting:
            return setting if setting in names else None
        for stem in preferred:
            found = sorted(name for name in names if Path(name).name.lower().startswith(stem))
            if found:
                # the smaller file of the same model loads faster and leaves more memory to the video model
                return next((name for name in found if "int8" in name or "fp8" in name), found[0])
        return None

    chosen = {"vision": first(VISION, vision), "speech": first(SPEECH, speech), "problem": None}
    if chosen["vision"] is None:
        chosen["problem"] = ("No local vision model is installed in ComfyUI's text_encoders folder. Install one of: "
                             + ", ".join(VISION) + ".")
    return chosen


def clean_checks(items) -> list[dict]:
    """Questions for the local model, as the assistant wrote them: at most eight, each about named frames."""
    checks = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        question = " ".join(str(item.get("question") or "").split())
        if not question:
            continue
        frames, region = str(item.get("frames") or "all"), str(item.get("region") or "whole")
        checks.append({"id": f"c{len(checks) + 1}", "about": " ".join(str(item.get("about") or "").split())[:300],
                       "question": question[:600], "frames": frames if frames in WHICH else "all",
                       "region": region if region in REGIONS else "whole"})
        if len(checks) == 8:
            break
    return checks


def look_at(check: dict) -> str:
    """What the model is told it is looking at, and what the assistant is told the answer came from."""
    part = PART.get(check.get("region") or "whole")
    return (f"{part} of the picture, enlarged, in " if part else "") + WHICH[check["frames"]]


def graph(video: str, frame_count: int, models: dict, checks: list[dict], sound: bool,
          size: tuple[int, int] | None = None, brief: list[dict] | None = None) -> tuple[dict, dict]:
    """The ComfyUI job that answers the questions. -> (prompt in API format, {output node id: what it holds})
    size: the take's width and height; without it every question is put to whole frames.
    brief: the brief changes that were measured; the strongest are shown to the model up close (needs `size`)."""
    if not models.get("vision"):
        raise EvidenceError(models.get("problem") or "No local vision model is chosen")
    indices = pick_frames(frame_count)
    if not indices:
        raise EvidenceError("The take has no frames")
    api = {"vision": {"class_type": "CLIPLoader", "inputs": {"clip_name": models["vision"], "type": LOADER, "device": "default"}},
           "load": {"class_type": "LoadVideo", "inputs": {"file": f"{video} [output]"}},
           "parts": {"class_type": "GetVideoComponents", "inputs": {"video": ["load", 0]}}}
    for number, index in enumerate(indices):
        api[f"frame{number}"] = {"class_type": "ImageFromBatch", "inputs": {"image": ["parts", 0], "batch_index": index, "length": 1}}
    sets = {"all": list(range(len(indices))), "first": [0], "last": [len(indices) - 1],
            "first_last": [0, len(indices) - 1] if len(indices) > 1 else [0]}
    holds = {}

    def part(number, region, shown):
        """The node that holds one chosen frame, or the enlarged part of it. shown: how many pictures the question gets."""
        box = REGIONS.get(region)
        if not box or not size:
            return f"frame{number}"
        # Pictures cost the model memory by their size. A question about every frame gets parts no larger than a
        # whole frame, which the general description is known to carry; one or two pictures can be enlarged in full.
        share = (box[2] - box[0]) * (box[3] - box[1])
        scale = ENLARGE if shown <= 2 else round(min(ENLARGE, share ** -0.5), 2)
        name = f"frame{number}_{region}_{shown > 2:d}"
        if name not in api:
            left, top = int(box[0] * size[0]), int(box[1] * size[1])
            area = {"x": left, "y": top, "width": max(8, int(box[2] * size[0]) - left), "height": max(8, int(box[3] * size[1]) - top)}
            api[f"{name}_cut"] = {"class_type": "ImageCropV2", "inputs": {"image": [f"frame{number}", 0], "crop_region": area}}
            api[name] = {"class_type": "ImageScaleBy", "inputs": {"image": [f"{name}_cut", 0], "upscale_method": "lanczos", "scale_by": scale}}
        return name

    def ask(key, question, which, length, region="whole"):
        put(key, question, length, [part(number, region, len(sets[which])) for number in sets[which]])

    def put(key, question, length, pictures):
        inputs = {"clip": ["vision", 0], "prompt": question, "max_length": length, "sampling_mode": "off",
                  "thinking": False, "use_default_template": True, "mtp": "auto"}
        for slot, name in enumerate(pictures, 1):
            inputs[f"images.image{slot}"] = [name, 0]
        api[f"ask_{key}"] = {"class_type": "TextGenerateV2", "inputs": inputs}
        api[f"out_{key}"] = {"class_type": "PreviewAny", "inputs": {"source": [f"ask_{key}", 0]}}
        holds[f"out_{key}"] = key

    ask("general", GENERAL, "all", 700)
    for check in checks:
        lead = f"You are looking at {look_at(check)} of one video clip. Answer only from what is visible. "
        ask(check["id"], lead + check["question"], check["frames"], 300, check.get("region") or "whole")
    for number, place in enumerate((brief or [])[:BRIEF_LOOK] if size else [], 1):
        # the place itself with enough around it to tell what it belongs to
        half = [max(.11, (place["box"][i + 2] - place["box"][i]) / 2 + .03) for i in (0, 1)]
        edges = [(max(0, centre - share), min(1, centre + share)) for centre, share in zip((place["x"], place["y"]), half)]
        area = {"x": int(edges[0][0] * size[0]), "y": int(edges[1][0] * size[1]),
                "width": max(8, int((edges[0][1] - edges[0][0]) * size[0])), "height": max(8, int((edges[1][1] - edges[1][0]) * size[1]))}
        pictures = []
        for moment, index in (("start", 0), ("then", place["frame"]), ("end", frame_count - 1)):
            name = f"brief{number}_{moment}"
            api[f"{name}_frame"] = {"class_type": "ImageFromBatch", "inputs": {"image": ["parts", 0], "batch_index": index, "length": 1}}
            api[f"{name}_cut"] = {"class_type": "ImageCropV2", "inputs": {"image": [f"{name}_frame", 0], "crop_region": area}}
            scale = round(min(3.0, max(1.0, 640 / area["width"])), 2)
            api[name] = {"class_type": "ImageScaleBy", "inputs": {"image": [f"{name}_cut", 0], "upscale_method": "lanczos", "scale_by": scale}}
            pictures.append(name)
        put(f"brief{number}", LOOK, 300, pictures)
    if sound and models.get("speech"):
        api["speech"] = {"class_type": "CLIPLoader", "inputs": {"clip_name": models["speech"], "type": LOADER, "device": "default"}}
        api["ask_speech"] = {"class_type": "TextGenerateV2", "inputs": {
            "clip": ["speech", 0], "prompt": TRANSCRIBE, "audios.audio1": ["parts", 1], "max_length": 300,
            "sampling_mode": "off", "thinking": False, "use_default_template": True, "mtp": "auto"}}
        api["out_speech"] = {"class_type": "PreviewAny", "inputs": {"source": ["ask_speech", 0]}}
        holds["out_speech"] = "speech"
    return api, holds


def read_answers(outputs: dict, holds: dict) -> dict:
    """The texts ComfyUI kept for the job's output nodes. -> {"general", "speech", "c1", ...}"""
    answers = {}
    for node, key in (holds or {}).items():
        text = (outputs.get(node) or {}).get("text")
        if isinstance(text, list):
            text = "".join(part for part in text if isinstance(part, str))
        if isinstance(text, str) and text.strip():
            answers[key] = text.strip()
    return answers


def described(measured: dict, answers: dict) -> dict:
    """The two things every description of a take holds: what happens in it and what is said in it."""
    said = answers.get("speech") or (NOT_HEARD if measured["sound"] else NO_SOUND)
    return {"happens": answers.get("general") or "No description was produced.", "said": said,
            "camera": camera_text(measured.get("camera"))}


def as_text(measured: dict, checks: list[dict], answers: dict, models: dict) -> str:
    """The description of the take as the assistant reads it: what happens, what is said, then the supporting facts."""
    parts = described(measured, answers)
    lines = [f"== What happens in the take (local vision model {Path(models.get('vision') or 'unknown').name}, from "
             f"{FRAMES} frames in time order; it can miscount, miss small things and misread writing) ==",
             parts["happens"],
             "", f"== What is said in the take (local model {Path(models.get('speech') or 'none').name}, from the sound; "
             "the words are reliable, who speaks and how the voice sounds are not) ==",
             parts["said"],
             "", "== Measured from the file (reliable) ==",
             f"- Length: {measured['seconds']} s, {measured['frames']} frames at {measured['fps']:g} fps, "
             f"{measured['width']}x{measured['height']}, {'with' if measured['sound'] else 'without'} sound.",
             f"- Camera: {parts['camera']}"]
    places = measured.get("brief")
    if places is not None:
        lines.append(f"- {brief_text(places)}")
        looks = [(number, answers[f"brief{number}"]) for number in range(1, BRIEF_LOOK + 1) if answers.get(f"brief{number}")]
        if looks and places:
            lines += ["", "== What the vision model sees there, up close (at the start, at that moment, at the end) =="]
            lines += [f"[place {number}] {text}" for number, text in looks]
    if checks:
        lines += ["", "== The vision model's answers to the questions about this shot =="]
        for check in checks:
            lines += [f"[{check['id']}] about: {check['about']}", f"    question ({look_at(check)}): {check['question']}",
                      f"    answer: {answers.get(check['id']) or 'no answer'}"]
    return "\n".join(lines)
