"""Soundtrack files and time ranges for locally conditioned video."""
from __future__ import annotations

import math
import re
from pathlib import Path, PurePosixPath

AUDIO_FORMATS = {".wav": "wav", ".mp3": "mp3", ".flac": "flac", ".m4a": "mov", ".ogg": "ogg",
                 ".opus": "ogg", ".aac": "aac"}
AUDIO_EXT = AUDIO_FORMATS.keys()
MAX_UPLOAD = 100 * 1024 * 1024


def folder(cfg, shot_id: str) -> str:
    if not isinstance(shot_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]+", shot_id):
        raise ValueError("Choose the shot this soundtrack belongs to")
    return f"{cfg['comfy_input_subfolder']}/{cfg['project_id']}/soundtracks/{shot_id}"


def input_path(cfg, name: str) -> Path:
    root = Path(cfg["comfy_input_dir"]).resolve()
    path = (root / name.replace("\\", "/")).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() not in AUDIO_EXT or not path.is_file():
        raise ValueError("The soundtrack is missing from ComfyUI's input folder")
    return path


def selected_name(cfg, shot_id: str, token: str) -> str:
    if not isinstance(token, str):
        raise ValueError("Choose a soundtrack")
    source, _, filename = token.partition(":")
    if source != "soundtrack" or not filename or not re.fullmatch(r"[a-zA-Z0-9._-]+", filename):
        raise ValueError("Choose a soundtrack uploaded for this shot")
    directory = folder(cfg, shot_id)
    name = f"{directory}/{filename}"
    path = input_path(cfg, name)
    if path.parent != (Path(cfg["comfy_input_dir"]) / directory).resolve():
        raise ValueError("Choose a soundtrack uploaded for this shot")
    return name


def duration(path: Path) -> float:
    import av

    try:
        with av.open(str(path), format=AUDIO_FORMATS[path.suffix.lower()],
                     options={"protocol_whitelist": "file"}) as container:
            track = next(iter(container.streams.audio), None)
            if track is None:
                raise ValueError("The file contains no audio track")
            seconds = 0.0
            for frame in container.decode(track):
                seconds += frame.samples / frame.sample_rate
                if seconds > 30.000001:
                    raise ValueError("Provide a pre-cut soundtrack of 30 seconds or less for this shot")
    except (av.error.FFmpegError, OSError) as error:
        raise ValueError("The soundtrack could not be read") from error
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("The soundtrack has no readable duration")
    return min(seconds, 30)


def preview(cfg, shot_id: str, name: str) -> dict | None:
    relative = PurePosixPath(name.replace("\\", "/"))
    if relative.parent.as_posix() != folder(cfg, shot_id):
        return None
    token = f"soundtrack:{relative.name}"
    try:
        length = duration(input_path(cfg, selected_name(cfg, shot_id, token)))
    except ValueError:
        return None
    label = relative.name.partition("_")[2] or relative.name
    return {"token": token, "name": label, "duration": length}
