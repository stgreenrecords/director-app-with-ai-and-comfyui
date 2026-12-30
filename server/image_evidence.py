"""Read-only, source-resolution observations. No choice or classification of a picture."""
from __future__ import annotations

import base64
import io
import math
from PIL import Image, ImageOps

# Bound peak memory of full-resolution operations. Analysis strips are processed independently.
MAX_PIXELS = 32_000_000


def decode(path):
    try:
        with Image.open(path) as raw:
            if raw.width * raw.height > MAX_PIXELS:
                raise ValueError("This image exceeds the local inspection size limit.")
            raw = ImageOps.exif_transpose(raw)
            if "A" in raw.getbands() or "transparency" in raw.info:
                if raw.convert("RGBA").getchannel("A").getextrema()[0] < 255:
                    raise ValueError("Inspect an opaque export. Transparent pixels depend on the background.")
            return raw.convert("RGB")
    except (OSError, Image.DecompressionBombError) as error:
        raise ValueError("The image could not be decoded for inspection.") from error


def box_for(size, rect):
    if (not isinstance(rect, list) or len(rect) != 4 or
            not all(type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 1 for v in rect)
            or rect[0] >= rect[2] or rect[1] >= rect[3]):
        raise ValueError("Choose a region inside the image.")
    box = tuple(round(v * size[i % 2]) for i, v in enumerate(rect))
    if min(box[2] - box[0], box[3] - box[1]) < 8:
        raise ValueError("Choose a larger inspection area.")
    return box


def preview(image, limit):
    image = image.copy()
    image.thumbnail((limit, limit), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def detail(gray):
    """Band-pass energy at two pixel scales and RMS local contrast, in 8-bit units."""
    import cv2
    import numpy as np
    y = gray.astype(np.float32)
    lo = cv2.GaussianBlur(y, (0, 0), 1.0)
    mid = cv2.GaussianBlur(y, (0, 0), 2.5)
    mean = cv2.blur(y, (11, 11))
    variance = cv2.blur(y*y, (11, 11)) - mean*mean
    return dict(fine=round(float(np.abs(y-lo).mean()), 4), coarse=round(float(np.abs(lo-mid).mean()), 4),
                contrast=round(float(np.sqrt(np.maximum(0, variance).mean())), 4))


def inspect(image, rect):
    import numpy as np
    import cv2
    box = box_for(image.size, rect)
    focus = image.crop(box)
    # Full-frame counts use every pixel. Avoid allocating several full-size float planes at once.
    dark = bright = 0
    count = image.width * image.height
    grey = np.zeros((3, 4), dtype=np.float64)
    for y in range(0, image.height, 256):
        a = np.asarray(image.crop((0, y, image.width, min(y + 256, image.height))))
        low, high = a.min(axis=2), a.max(axis=2)
        dark += int((high == 0).sum())
        bright += int((low == 255).sum())
        neutral = (high - low <= 12) & (low > 0) & (high < 255)
        for i in range(3):
            values = a[neutral & (high // 86 == i)]
            grey[i, :3] += values.sum(axis=0)
            grey[i, 3] += len(values)
    tones = [[round(float(v / band[3]), 1) for v in band[:3]] if band[3] else None for band in grey]
    # The supported patch is measured at native resolution. Cap the displayed excerpt without upscaling.
    gray = np.asarray(focus.convert("L"))
    if gray.size > 5_000_000:
        raise ValueError("Select a smaller detail region for this image.")
    cx, cy = focus.width // 2, focus.height // 2
    native = focus.crop((max(0, cx-320), max(0, cy-320), min(focus.width, cx+320), min(focus.height, cy+320)))
    region_mean = float(gray.mean())
    margin = max(1, round(min(focus.size)*.25))
    outer = image.crop((max(0, box[0]-margin), max(0, box[1]-margin),
                        min(image.width, box[2]+margin), min(image.height, box[3]+margin)))
    surround = np.asarray(outer.convert("L"))
    extra = surround.size - gray.size
    surrounding = (float(surround.sum()) - float(gray.sum())) / extra if extra else None
    mask = (np.min(np.asarray(focus), axis=2) == 255).astype(np.uint8)
    largest = 0
    if mask.any():
        _, labels = cv2.connectedComponents(mask, connectivity=8)
        largest = int(np.bincount(labels.ravel())[1:].max())
    return dict(size=list(image.size), aspect=round(image.width/image.height, 4), rect=rect, box=list(box),
                black_pct=round(100*dark/count, 4), white_pct=round(100*bright/count, 4), neutral=tones,
                white_patch=largest, region_mean=round(region_mean, 2),
                surrounding=round(surrounding, 2) if surrounding is not None else None,
                metrics=detail(gray), preview=preview(image, 580), crop=preview(native, 640))
