"""Conservative comparison of two selected endpoint patches on a common source grid."""
from __future__ import annotations

import math
from PIL import Image
from image_evidence import box_for, decode, detail, inspect, preview


def compare(first, last, rect):
    import cv2
    import numpy as np
    if abs(math.log((first.width / first.height) / (last.width / last.height))) > .015:
        return dict(reason="The aspect ratios differ. Check the actual delivery crop.")
    a, b = [image.crop(box_for(image.size, rect)) for image in (first, last)]
    size = (min(a.width, b.width), min(a.height, b.height))
    if min(size) < 80:
        return dict(reason="This region is too small to check alignment.")
    patches = [np.asarray(p.resize(size, Image.Resampling.LANCZOS).convert("L")) for p in (a, b)]
    # Only small displacements of the same view. Do not extrapolate a fit across a new camera angle.
    orb = cv2.ORB_create(nfeatures=1200, edgeThreshold=12, fastThreshold=9)
    (pa, da), (pb, db) = [orb.detectAndCompute(p, None) for p in patches]
    missing = dict(reason="Too few shared landmarks. Inspect the crops separately.")
    if da is None or db is None or len(db) < 2:
        return missing
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(da, db, k=2)
    good = [i for i, j in pairs if i.distance < .75*j.distance]
    if len(good) < 12:
        return missing
    xy = np.float32([pa[m.queryIdx].pt for m in good])
    uv = np.float32([pb[m.trainIdx].pt for m in good])
    shift = np.median(uv - xy, axis=0).round().astype(int)
    ok = np.linalg.norm(uv - xy - shift, axis=1) < 2
    if (ok.sum() < 12 or ok.mean() < .7 or (np.abs(shift) > np.array(size)*.08).any()
            or (np.ptp(xy[ok], axis=0) < np.array(size)*.4).any()):
        return dict(reason="Shared landmarks do not support the same view. Check focus, occlusion and camera angle.")
    dx, dy = map(int, shift)
    w, h = size[0] - abs(dx), size[1] - abs(dy)
    x, y = max(-dx, 0), max(-dy, 0)
    crops = [patches[0][y:y+h, x:x+w], patches[1][y+dy:y+dy+h, x+dx:x+dx+w]]
    raw = [detail(p) for p in crops]
    metrics = []
    for p in crops:
        lo, hi = np.percentile(p, [2, 98])
        if hi - lo < 12:
            return dict(reason="The luminance range is too narrow for a normalized comparison.")
        metrics.append(detail(np.clip((p.astype(np.float32) - lo) * (230 / (hi - lo)), 0, 230)))
    opening, closing = metrics
    flag = (closing["fine"] < opening["fine"] * (2/3) and closing["contrast"] < opening["contrast"])
    return dict(inliers=int(ok.sum()), matches=len(good), offset=[dx, dy], size=[w, h],
                raw=raw, normalized=metrics, inspect_loss=flag, crops=[preview(Image.fromarray(p), 640) for p in crops])


def review(paths, rect, comparable):
    frames = [decode(p) for p in paths]
    images = [inspect(image, rect) for image in frames]
    pair = None
    if len(images) == 2:
        pair = compare(*frames, rect) if comparable else dict(
            reason="Only compare the same visible area with unchanged focus and angle.")
    return dict(images=images, pair=pair)
