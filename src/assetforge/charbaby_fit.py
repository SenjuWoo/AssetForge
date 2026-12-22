"""Estimate MPFB2 shape targets from local reference silhouettes.

Executed by the CharBaby interpreter. Nothing here infers absolute stature,
demographics or a hidden side view. Confidence is a fit weight, not a probability.
"""

from __future__ import annotations

from contextlib import ExitStack
from math import dist
from pathlib import Path
from statistics import median


def _detector(model_path):
    from mediapipe.tasks import python
    from mediapipe.tasks.python import vision

    options = vision.PoseLandmarkerOptions(
        base_options=python.BaseOptions(model_asset_buffer=Path(model_path).read_bytes()),
        num_poses=2, output_segmentation_masks=True,
    )
    return vision.PoseLandmarker.create_from_options(options)


def _read(path, detector):
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source)
        image.thumbnail((2048, 2048))
        alpha = None
        if "A" in image.getbands() or "transparency" in image.info:
            channel = np.asarray(image.convert("RGBA"))[:, :, 3]
            if channel.min() < 32 and channel.max() > 224:
                alpha = channel >= 128
        if alpha is None and image.mode in ("1", "L"):
            gray = np.asarray(image.convert("L"))
            if np.all((gray == 0) | (gray == 255)):
                alpha = gray > 0
        if detector is not None:
            import mediapipe as mp

            frame = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.asarray(image.convert("RGB")))
            result = detector.detect(frame)
            if len(result.pose_landmarks) > 1:
                raise ValueError("multiple people detected")
            if result.pose_landmarks:
                points = [(p.x * image.width, p.y * image.height, min(p.visibility, p.presence))
                          for p in result.pose_landmarks[0]]
                if alpha is not None:
                    return alpha, points, "pose+mask"
                if result.segmentation_masks:
                    mask = result.segmentation_masks[0].numpy_view()
                    if mask.ndim == 3:
                        mask = mask[..., 0]
                    return mask >= 0.55, points, "pose+segmentation"
        if alpha is not None:
            return alpha, None, "mask"
        raise ValueError("no usable pose or explicit silhouette")


def _anchors(mask, pose, side, body_view):
    """Return the shoulder and pelvis midpoints, scale in pixels and reliability."""
    import numpy as np

    h, w = mask.shape
    if pose is None:
        # A plain silhouette needs an explicitly identified whole-body view.
        rows, cols = np.nonzero(mask)
        if not body_view or len(rows) == 0:
            raise ValueError("a mask without landmarks needs a full body view")
        span = float(np.ptp(rows) + 1)
        if (rows.min() == 0 or rows.max() == h - 1 or span < 120 or
                not 0.09 < np.ptp(cols) / span < 0.95):
            raise ValueError("silhouette cropped, too small or incompatible with standing pose")
        x = float(np.median(cols))
        return (x, rows.min() + .18 * span), (x, rows.min() + .47 * span), span, .55

    def midpoint(a, b):
        return tuple((pose[a][i] + pose[b][i]) / 2 for i in (0, 1))

    for pair in ((11, 12), (23, 24)):
        scores = [p for i in pair for x, y, p in [pose[i]] if 0 < x < w and 0 < y < h]
        if len(scores) != 2 or (max(scores) if side else min(scores)) < .5:
            raise ValueError("shoulders or hips cropped or unreliable")
    top, bottom = midpoint(11, 12), midpoint(23, 24)
    length = dist(top, bottom)
    if length < 50 or bottom[1] - top[1] < .86 * length:
        raise ValueError("torso too small or too far from upright")
    shoulder = dist(pose[11][:2], pose[12][:2])
    hip = dist(pose[23][:2], pose[24][:2])
    if side:
        if shoulder > .45 * length or hip > .32 * length:
            raise ValueError("profile is too oblique for depth estimation")
    elif not (.48 < shoulder / length < 1.06 and .32 < hip / shoulder < 1.18):
        raise ValueError("front view foreshortened or turned")
    # Use the observed vertical span only when the head and feet are in frame.
    rows = np.flatnonzero(mask.any(axis=1))
    if (len(rows) and rows[0] > 0 and rows[-1] < h - 1 and
            all(pose[i][2] > .55 for i in (0, 27, 28)) and .24 < length / len(rows) < .34):
        return top, bottom, float(rows[-1] - rows[0] + 1), .85
    # A torso crop gives relative widths only. Blend two scale estimates to
    # limit perspective and landmark-placement errors in the front view.
    scale = length / .29 if side else median((length / .29, shoulder / .21))
    return top, bottom, scale, .45


def _band(mask, pose, top, bottom, scale, fraction, side):
    """Use the central connected run. Ignore detached arms and reject merged edges."""
    import numpy as np

    h, w = mask.shape
    widths = []
    for offset in (-.04, -.02, 0., .02, .04):
        x, y = (round(a + (b - a) * (fraction + offset)) for a, b in zip(top, bottom))
        if not (0 <= x < w and 0 <= y < h and mask[y, x]):
            continue
        left = np.flatnonzero(~mask[y, :x])
        right = np.flatnonzero(~mask[y, x:])
        if not (left.size and right.size):
            continue
        lo, hi = int(left[-1] + 1), int(x + right[0])
        if not side and abs((lo + hi) / 2 - x) > .15 * (hi - lo):
            continue
        if pose:
            blocked = False
            for i, j in ((11, 13), (12, 14), (13, 15), (14, 16)):
                x0, y0, p0 = pose[i]
                x1, y1, p1 = pose[j]
                if min(p0, p1) < .4 or not min(y0, y1) <= y <= max(y0, y1):
                    continue
                arm = x0 + (x1 - x0) * (y - y0) / (y1 - y0 or 1)
                if min(abs(arm - lo), abs(arm - hi)) < .043 * scale:
                    blocked = True
            if blocked:
                continue
        widths.append((hi - lo) / scale)
    if len(widths) < 3 or max(widths) - min(widths) > .035:
        return None
    return round(median(widths), 5)


def _solve(report):
    # MPFB 2.0.18 default CharBaby phenotype, measured in Blender at 52%
    # and 65% of the base mesh height. Each hip target also affects the waist.
    # (baseline, response to +1, response to -1, hip-to-waist coupling)
    targets = report["targets"]
    for axis, hip, waist in (
        ("horiz", (.213, .040, .040, .0), (.138, .020, .029, .020)),
        ("depth", (.124, .041, .035, .0), (.105, .028, .014, .019)),
    ):
        previous = 0.
        for region, (neutral, up, down, coupling) in (("hip", hip), ("torso", waist)):
            key = f"{region}-scale-{axis}"
            if any(f"{key}-{sign}" in targets for sign in ("incr", "decr")):
                report["warnings"].append(f"{key} already set, preserved explicit adjustment")
                previous = targets.get(key + "-incr", 0.) - targets.get(key + "-decr", 0.)
                continue
            if key not in report["measurements"]:
                continue
            diff = report["measurements"][key] - neutral - previous * coupling
            gain = report["confidence"][key]
            previous = round(max(-1., min(1., diff / (up if diff > 0 else down))) * gain, 4)
            if abs(previous) >= .035:
                targets[key + ("-incr" if previous > 0 else "-decr")] = abs(previous)


def fit_body(refs: dict[str, str], base: dict, *, model_path: str | None = None) -> dict:
    """Fit independent width/depth axes. Measurements are fractions of image-scale stature."""
    report = {"phenotype": dict(base["phenotype"]), "targets": dict(base.get("targets", {})),
              "warnings": [], "measurements": {}, "confidence": {}, "evidence": {}, "status": "unchanged"}
    warnings = report["warnings"]
    if base.get("source_blend_path") or base.get("adapter", "mpfb2_hd_v1") != "mpfb2_hd_v1":
        warnings.append("Body fitting needs an MPFB2 generated base")
        return report
    with ExitStack() as stack:
        detector = None
        if model_path:
            try:
                detector = stack.enter_context(_detector(model_path))
            except (ImportError, OSError, RuntimeError, ValueError) as exc:
                warnings.append(f"Pose model unavailable ({type(exc).__name__}), trying explicit masks")
        for view in ("body_front", "front", "back", "body_profile", "profile"):
            if not refs.get(view):
                continue
            side = "profile" in view
            axis = "depth" if side else "horiz"
            if all(f"{region}-scale-{axis}" in report["measurements"] for region in ("hip", "torso")):
                continue
            try:
                mask, pose, method = _read(refs[view], detector)
                top, bottom, scale, gain = _anchors(mask, pose, side, view.startswith("body_"))
            except (ImportError, OSError, RuntimeError, ValueError) as exc:
                warnings.append(f"{view}: {exc}")
                continue
            report["evidence"][view] = {"method": method, "torso_px": round(dist(top, bottom), 2),
                                        "scale_px": round(scale, 2), "bands": []}
            if gain == .45:
                warnings.append(f"{view}: partial pose, using low-confidence torso ratios")
            for region, fraction in (("hip", 1.03), ("torso", .59)):
                key = f"{region}-scale-{axis}"
                if key in report["measurements"]:
                    continue
                ratio = _band(mask, pose, top, bottom, scale, fraction, side)
                if ratio is None or not (.06 if side else .09) < ratio < (.24 if side else .32):
                    warnings.append(f"{view}: {region} outline cropped, unstable or occluded")
                    continue
                report["measurements"][key] = ratio
                report["confidence"][key] = gain
                report["evidence"][view]["bands"].append(key)
    if report["measurements"]:
        _solve(report)
        report["status"] = "fitted"
        if not any(k.endswith("depth") for k in report["measurements"]):
            warnings.append("No reliable profile, kept default depth")
    else:
        warnings.append("No reliable torso measurements, kept the supplied body settings")
    return report
