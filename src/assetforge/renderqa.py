"""Checks on rendered pictures that a vision pass is unreliable at.

exposure_check(): the median luminance of lit pixels should sit in 60..200 and under 0.5%
of pixels should clip (>= 250). A preview that is too dark or blown out hides form and
misleads every later review. Lit pixels = brighter than the darkest 10% (the background
of a clay render is not counted). Returns None without Pillow/numpy.
"""
from __future__ import annotations

from pathlib import Path

LIT_MEDIAN = (60.0, 200.0)
CLAY_LIT_MEDIAN = (60.0, 242.0)
CLIP_LEVEL = 250
CLIP_SHARE = 0.005


def exposure(path: Path) -> dict | None:
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return None
    with Image.open(path) as img:
        rgba = np.asarray(img.convert("RGBA"), dtype=np.float32)
    lum = 0.2126 * rgba[..., 0] + 0.7152 * rgba[..., 1] + 0.0722 * rgba[..., 2]
    opaque = rgba[..., 3] > 8
    values = lum[opaque] if opaque.any() else lum.ravel()
    if not values.size:
        return {"median": 0.0, "clipped": 0.0}
    floor = float(np.percentile(values, 10))
    lit = values[values > floor + 4] if np.any(values > floor + 4) else values
    return {"median": round(float(np.median(lit)), 1), "clipped": round(float(np.mean(values >= CLIP_LEVEL)), 4)}


def exposure_check(paths: list[Path], lit_median: tuple[float, float] = LIT_MEDIAN) -> dict | None:
    """RENDER-EXPOSURE over several renders, or None when Pillow is missing. Clay renders pass a wider
    range: bright clay on a dark backdrop sits near 230 and is fine as long as it does not clip."""
    found = []
    for path in paths:
        result = exposure(Path(path))
        if result is None:
            return None
        found.append((Path(path).name, result))
    if not found:
        return None
    bad = [f"{name} (median {r['median']:g}, clipped {r['clipped'] * 100:.2f}%)" for name, r in found
           if not lit_median[0] <= r["median"] <= lit_median[1] or r["clipped"] >= CLIP_SHARE]
    medians = ", ".join(f"{r['median']:g}" for _, r in found)
    if bad:
        return {"id": "RENDER-EXPOSURE", "status": "WARNING",
                "detail": f"lit median outside {lit_median[0]:g}..{lit_median[1]:g} or over "
                          f"{CLIP_SHARE * 100:g}% clipped: {'; '.join(bad[:6])}: fix the lights before judging form"}
    return {"id": "RENDER-EXPOSURE", "status": "PASS",
            "detail": f"{len(found)} render(s): lit medians {medians}, clipping under {CLIP_SHARE * 100:g}%"}
