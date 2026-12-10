"""Lattice-style body reshaping for 3D models and flat pictures.

A Blender lattice is a cage of control points inside a Lattice modifier:
geometry inside the cage follows the cage's deformation through B-spline
interpolation, smoothly and non-destructively. The same idea reshapes a
character in every medium AssetForge handles:

- 3D meshes (and Grease Pencil stroke objects, which carry their own
  `GREASE_PENCIL_LATTICE` modifier): the real Blender cage, built by
  `data/blender/lattice.py` from the band presets here.
- Flat pictures: a 2D B-spline cage with the same semantics (control points
  displaced by smooth regional bands, picture inverse-mapped through the
  cage), implemented with Pillow alone so the core stays dependency-free.

Bands are defined in fractions of the subject, never pixels or metres, so one
preset reads the same on a 1.8 m character and a 2000 px illustration:
`hips`, `thighs`, `chest`, `waist`, `belly`, `glutes`, `hourglass` (hips +
thighs with a slight waist cinch) and `custom` (the caller's centre and amount).
Older names are accepted as aliases (REGION_ALIASES).

`amount=0` keeps each band's default percent; any other amount replaces the
horizontal scale and each band keeps its share of it (thighs 0.8x hips, the
waist cinch -0.3x). `depth` is the front-to-back percent for 3D (and the
vertical percent for pictures); 0 keeps each band's default ratio to its
horizontal scale. `falloff` scales every band's width (30-300%).
"""

from __future__ import annotations

import math
import re
from pathlib import Path

from . import images

REGIONS = ("hips", "thighs", "chest", "waist", "belly", "glutes", "hourglass", "custom")
# Names from 0.14-0.18, still accepted everywhere a region is read.
REGION_ALIASES = {"thicc": "hourglass", "butt": "glutes"}
DEFAULT_REGION = "hourglass"


def canonical(region) -> str:
    """A region name lower-cased with its alias resolved; empty stays empty."""
    word = str(region or "").strip().lower()
    return REGION_ALIASES.get(word, word)

# 3D bands: (centre height fraction from the bbox floor, sigma fraction,
# share of an explicit amount, depth as a fraction of the effective x
# percent, default x percent). Signs move points away from the body axis.
_BANDS_3D: dict[str, tuple] = {
    "hips": ((0.53, 0.10, 1.0, 0.50, 30.0),),
    "thighs": ((0.34, 0.12, 1.0, 0.40, 24.0),),
    "chest": ((0.72, 0.105, 1.0, 1.25, 17.0),),
    "waist": ((0.60, 0.07, 1.0, 0.50, -12.0),),
    "belly": ((0.56, 0.09, 1.0, 1.30, 14.0),),
    "glutes": ((0.52, 0.09, 1.0, 4.00, 8.0),),
    "hourglass": (
        (0.53, 0.10, 1.0, 0.50, 30.0),
        (0.34, 0.12, 0.80, 0.40, 24.0),
        (0.60, 0.07, -0.30, 0.50, -8.0),
    ),
    "custom": ((0.50, 0.12, 1.0, 0.50, 20.0),),
}

# 2D bands: (centre height fraction from the top, sigma fraction, share of an
# explicit amount, default x percent). y in a picture is measured down.
_BANDS_2D: dict[str, tuple] = {
    "hips": ((0.60, 0.10, 1.0, 14.0),),
    "thighs": ((0.80, 0.13, 1.0, 16.0),),
    "chest": ((0.38, 0.10, 1.0, 12.0),),
    "waist": ((0.51, 0.07, 1.0, -8.0),),
    "belly": ((0.55, 0.09, 1.0, 10.0),),
    "glutes": ((0.62, 0.11, 1.0, 12.0),),
    "hourglass": (
        (0.60, 0.10, 1.0, 14.0),
        (0.80, 0.13, 0.85, 16.0),
        (0.51, 0.07, -0.35, -6.0),
    ),
    "custom": ((0.55, 0.12, 1.0, 14.0),),
}


class LatticeError(ValueError):
    pass


def _percent(name: str, value, low: float, high: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise LatticeError(f"{name} must be a number, got {value!r}") from exc
    if not low <= number <= high:
        raise LatticeError(f"{name} must be between {low:g} and {high:g}, got {number:g}")
    return number


def _centre(raw, parts: int, name: str = "center") -> tuple[float, ...] | None:
    text = str(raw or "").strip()
    if not text:
        return None
    pieces = [piece.strip() for piece in text.split(",")]
    if len(pieces) != parts:
        raise LatticeError(f"{name} must be {parts} comma-separated fractions (0 to 1), got {raw!r}")
    values = tuple(_percent(name, piece, 0.0, 1.0) for piece in pieces)
    return values


def validate_params(params: dict, *, three_dimensional: bool) -> dict:
    """Clean and range-check lattice parameters before any job is created."""
    region = canonical(params.get("region") or DEFAULT_REGION)
    if region not in REGIONS:
        raise LatticeError(f"region must be one of {', '.join(REGIONS)}, got {region!r}")
    amount = _percent("amount", params.get("amount") or 0, -60, 150)
    depth = _percent("depth", params.get("depth") or 0, -60, 150)
    falloff = _percent("falloff", params.get("falloff") or 100, 30, 300) / 100.0
    centre = _centre(params.get("center"), 3 if three_dimensional else 2)
    if region == "custom" and centre is None:
        raise LatticeError("region=custom needs center=<fractions>, such as center=0.5,0.5,0.53 for a model "
                           "or center=0.5,0.6 for a picture")
    objects = [item.strip() for item in str(params.get("objects") or "").split(",") if item.strip()]
    front = str(params.get("front") or "auto").strip().lower()
    if front not in ("auto", "-y", "+y"):
        raise LatticeError(f"front must be auto, -y or +y, got {front!r}")
    anchor = str(params.get("anchor") or "fractions").strip().lower()
    if anchor not in ("fractions", "bones"):
        raise LatticeError(f"anchor must be fractions or bones, got {anchor!r}")
    return {
        "region": region,
        "amount": amount,
        "depth": depth,
        "falloff": falloff,
        "center": centre,
        "objects": objects,
        "front": "+y" if front == "+y" else "-y",
        "anchor": anchor,
    }


# Bone-anchor candidates per region (lowercase substrings, precedence order):
# VRM humanoid names first (hips/spine/chest/upperLeg), then Rigify DEF-
# spine names, then Daz Genesis names. Used when anchor=bones so band
# centres follow the skeleton instead of assumed height fractions — VRoid
# proportions (huge head, short legs) break fraction presets otherwise.
BONE_ANCHORS: dict[str, tuple[str, ...]] = {
    "hips": ("hips", "pelvis", "hip", "spine.001"),
    "thighs": ("upperleg", "thigh", "def-thigh"),
    "chest": ("chest", "pectoral", "breast", "spine2", "spine.004", "spine.003"),
    "waist": ("spine", "waist", "abdomen", "spine.002"),
    "belly": ("spine", "abdomen"),
    "glutes": ("hips", "pelvis", "hip", "spine.001"),
    "hourglass": ("hips", "pelvis", "hip", "spine.001"),
    "custom": (),
}


def bands_3d(region: str, amount: float, depth: float, falloff: float) -> list[dict]:
    """Resolved 3D bands: height fraction, sigma fraction, x/y percents."""
    bands = []
    for centre, sigma, share, ratio, default in _BANDS_3D[canonical(region)]:
        x = default if amount == 0 else amount * share
        y = x * ratio if depth == 0 else depth * share
        bands.append({"z": centre, "sigma_z": sigma * falloff, "x": x, "y": y})
    return bands


def bands_2d(region: str, amount: float, depth: float, falloff: float) -> list[dict]:
    """Resolved 2D bands: centre/sigma as height fractions, x/y percents."""
    bands = []
    for centre, sigma, share, default in _BANDS_2D[canonical(region)]:
        x = default if amount == 0 else amount * share
        y = 0.0 if depth == 0 else depth * share
        bands.append({"cy": centre, "sigma_y": sigma * falloff, "x": x, "y": y})
    return bands


def displace_point(point, bbox_min, bbox_max, bands: list[dict], centre, front: str = "-y") -> tuple[float, float, float]:
    """Move one cage point the way a lattice band at its height would.

    `point`, `bbox_min/max` and `centre` are world (x, y, z) triples.
    Weight is a gaussian in height and across the body, so a band widens the
    hips without dragging the shoulders or the feet with them. Depth moves
    are asymmetric: the front of the body carries most of a chest or belly
    band and the back only a little, because a symmetric push would grow a
    back hump instead of a chest. `front` names the facing axis (`-y` is
    Blender's usual front view); flip it for a character facing the other way.
    """
    x, y, z = point
    depth_z = max(bbox_max[2] - bbox_min[2], 1e-9)
    width_x = max(bbox_max[0] - bbox_min[0], 1e-9)
    width_y = max(max(bbox_max[1] - bbox_min[1], 0.0), 1e-9)
    scale_x = 0.0
    scale_y = 0.0
    front_side = -1.0 if front == "+y" else 1.0
    for band in bands:
        band_z = bbox_min[2] + band["z"] * depth_z
        wz = math.exp(-((z - band_z) / max(band["sigma_z"] * depth_z, 1e-9)) ** 2)
        if wz < 1e-4:
            continue
        # Plateau (super-gaussian) across the body: the silhouette itself
        # must take nearly the full scale, or widening a narrow subject
        # does nothing; decay only bites past the body's own edges.
        tx = (x - centre[0]) / max(width_x / 2, 1e-9)
        wx = math.exp(-((tx / 1.35) ** 4))
        if width_y > 1e-6:
            ty = (y - centre[1]) / (width_y / 2)
            wy = math.exp(-((ty / 1.35) ** 4))
        else:
            wy = 1.0
        # 1.55 on the front half of the body, 0.35 on the back half, blended
        # across the centre plane so points near the spine do not kink.
        sided = front_side * (centre[1] - y) / max(width_y / 2, 1e-9)
        front_factor = 0.95 + 0.60 * math.tanh(2.0 * sided)
        scale_x += wz * wx * band["x"] / 100.0
        scale_y += wz * wy * band["y"] / 100.0 * front_factor
    return (
        centre[0] + (x - centre[0]) * (1.0 + scale_x),
        centre[1] + (y - centre[1]) * (1.0 + scale_y),
        z,
    )


# ---------------------------------------------------------------------------
# 2D cage warp (Pillow only)
# ---------------------------------------------------------------------------

def _bspline_weights(t: float) -> tuple[float, float, float, float]:
    t2 = t * t
    t3 = t2 * t
    return (
        (1 - t) ** 3 / 6,
        (3 * t3 - 6 * t2 + 4) / 6,
        (-3 * t3 + 3 * t2 + 3 * t + 1) / 6,
        t3 / 6,
    )


def _bspline_slopes(t: float) -> tuple[float, float, float, float]:
    """d/dt of _bspline_weights (for the cage Jacobian)."""
    return (-(1 - t) ** 2 / 2, (3 * t * t - 4 * t) / 2, (-3 * t * t + 2 * t + 1) / 2, t * t / 2)


# The inverse cage map is solved to this many pixels. A fixed number of
# fixed-point steps (the old solver) diverged once the warp's local stretch
# passed about 2x: residual 1.3 px at amount 50, 49 px at 90, 559 px at 150.
INVERSE_TOLERANCE = 0.05
INVERSE_ITERATIONS = 40
# A converged inverse above this residual means the picture is wrong there.
INVERSE_WARN_PX = 0.5


class _Cage:
    """Uniform cubic B-spline cage over a picture, displaced by 2D bands."""

    def __init__(self, width: int, height: int, bands: list[dict], centre_x: float, falloff: float):
        self.width = width
        self.height = height
        self.sx = max(24.0, width / 16.0)
        self.sy = max(24.0, height / 20.0)
        self.nx = int(math.ceil((width + 2 * self.sx) / self.sx)) + 1
        self.ny = int(math.ceil((height + 2 * self.sy) / self.sy)) + 1
        self.points = [[self._displace(-self.sx + i * self.sx, -self.sy + j * self.sy,
                                        bands, centre_x, falloff)
                         for i in range(self.nx)] for j in range(self.ny)]

    def _displace(self, x, y, bands, centre_x, falloff):
        dx = 0.0
        dy = 0.0
        for band in bands:
            cy = band["cy"] * self.height
            sigma_y = max(band["sigma_y"] * self.height, 1e-9)
            w = math.exp(-((y - cy) / sigma_y) ** 2)
            if w < 1e-4:
                continue
            tx = (x - centre_x) / max(self.width / 2, 1e-9)
            wx = math.exp(-((tx / 1.35) ** 4))
            dx += w * wx * band["x"] / 100.0 * (x - centre_x)
            dy += w * band["y"] / 100.0 * (y - cy)
        return (x + dx, y + dy)

    @staticmethod
    def _local(coord: float, spacing: float, count: int) -> tuple[int, float, bool]:
        """(first control index, local parameter, inside) along one axis.
        The parameter is measured from the clamped index, so past either end
        it leaves [0, 1] and is clamped (the cage holds its edge value there)
        instead of wrapping back as the fraction of an unclamped floor did."""
        u = (coord + spacing) / spacing
        i = min(max(int(math.floor(u)) - 1, 0), count - 4)
        raw = u - (i + 1)
        return i, min(max(raw, 0.0), 1.0), 0.0 <= raw <= 1.0

    def evaluate(self, x: float, y: float):
        """(fx, fy, (dfx/dx, dfx/dy, dfy/dx, dfy/dy)) of the cage map."""
        i, tu, inside_u = self._local(x, self.sx, self.nx)
        j, tv, inside_v = self._local(y, self.sy, self.ny)
        wx = _bspline_weights(tu)
        wy = _bspline_weights(tv)
        du = _bspline_slopes(tu) if inside_u else (0.0, 0.0, 0.0, 0.0)
        dv = _bspline_slopes(tv) if inside_v else (0.0, 0.0, 0.0, 0.0)
        fx = fy = a11 = a12 = a21 = a22 = 0.0
        for b in range(4):
            row = self.points[j + b]
            for a in range(4):
                px, py = row[i + a]
                w = wx[a] * wy[b]
                wu = du[a] * wy[b] / self.sx
                wv = wx[a] * dv[b] / self.sy
                fx += w * px
                fy += w * py
                a11 += wu * px
                a12 += wv * px
                a21 += wu * py
                a22 += wv * py
        return fx, fy, (a11, a12, a21, a22)

    def forward(self, x: float, y: float) -> tuple[float, float]:
        fx, fy, _ = self.evaluate(x, y)
        return fx, fy

    def inverse(self, x: float, y: float) -> tuple[float, float]:
        """The source point the cage maps onto (x, y): damped Newton steps to
        INVERSE_TOLERANCE. The worst residual is kept in `max_residual`."""
        sx, sy = x, y
        fx, fy, jac = self.evaluate(sx, sy)
        error = math.hypot(fx - x, fy - y)
        for _ in range(INVERSE_ITERATIONS):
            if error <= INVERSE_TOLERANCE:
                break
            a11, a12, a21, a22 = jac
            rx, ry = fx - x, fy - y
            det = a11 * a22 - a12 * a21
            if abs(det) > 1e-9:
                step_x, step_y = (a22 * rx - a12 * ry) / det, (-a21 * rx + a11 * ry) / det
            else:
                step_x, step_y = rx, ry
            scale = 1.0
            while True:
                cx, cy = sx - scale * step_x, sy - scale * step_y
                cfx, cfy, cjac = self.evaluate(cx, cy)
                candidate = math.hypot(cfx - x, cfy - y)
                if candidate < error or scale < 1.0 / 64:
                    break
                scale /= 2
            if candidate >= error:
                break
            sx, sy, fx, fy, jac, error = cx, cy, cfx, cfy, cjac, candidate
        if 0.5 <= sx <= self.width - 1.5 and 0.5 <= sy <= self.height - 1.5:
            # A source beyond the edge samples the border either way.
            self.max_residual = max(getattr(self, "max_residual", 0.0), error)
        return sx, sy


def warp_image(image, bands: list[dict], centre, falloff: float, stats: dict | None = None):
    """Warp a Pillow image through the displaced 2D cage. Alpha rides along.
    `stats`, when given, receives `inverse_residual_px` (worst distance, in
    pixels, between where the solved source point maps and the target pixel)
    and `sampler`.

    The primary sampler is a per-pixel Catmull-Rom bicubic remap through the
    cage's inverse (numpy, from the optional `images` extra): a displaced
    pixel lands exactly where the cage puts it, with no seams. Pillow's
    mesh transform was measured unsuitable as the primary path — it is
    affine per quad, so hard ink edges pick up comb-striping at every quad
    boundary — and remains only as the no-numpy fallback (supersampled).
    """
    from PIL import Image

    stats = stats if stats is not None else {}
    if all(band["x"] == 0 and band["y"] == 0 for band in bands):
        stats.update(inverse_residual_px=0.0, sampler="identity")
        return image.copy()
    try:
        import numpy  # noqa: F401
    except ImportError:
        stats["sampler"] = "mesh"
        return _warp_mesh(image, bands, centre, falloff, stats)
    stats["sampler"] = "bicubic"
    return _warp_bicubic(image, bands, centre, falloff, stats)


def _cage_eval_np(pts, spacing_x, spacing_y, xs, ys):
    """Vectorised twin of _Cage.evaluate: (fx, fy, a11, a12, a21, a22)."""
    import numpy as np

    ny, nx = pts.shape[0], pts.shape[1]
    u = (xs + spacing_x) / spacing_x
    v = (ys + spacing_y) / spacing_y
    i0 = np.clip(np.floor(u).astype(np.int64) - 1, 0, nx - 4)
    j0 = np.clip(np.floor(v).astype(np.int64) - 1, 0, ny - 4)
    raw_u = u - (i0 + 1)
    raw_v = v - (j0 + 1)
    tu = np.clip(raw_u, 0.0, 1.0)
    tv = np.clip(raw_v, 0.0, 1.0)
    inside_u = ((raw_u >= 0.0) & (raw_u <= 1.0)).astype(np.float64)
    inside_v = ((raw_v >= 0.0) & (raw_v <= 1.0)).astype(np.float64)

    def weights(t):
        t2 = t * t
        t3 = t2 * t
        return ((1 - t) ** 3 / 6, (3 * t3 - 6 * t2 + 4) / 6,
                (-3 * t3 + 3 * t2 + 3 * t + 1) / 6, t3 / 6)

    def slopes(t):
        return (-(1 - t) ** 2 / 2, (3 * t * t - 4 * t) / 2, (-3 * t * t + 2 * t + 1) / 2, t * t / 2)

    wx, wy = weights(tu), weights(tv)
    du = [s * inside_u / spacing_x for s in slopes(tu)]
    dv = [s * inside_v / spacing_y for s in slopes(tv)]
    fx = np.zeros_like(xs)
    fy = np.zeros_like(ys)
    a11 = np.zeros_like(xs)
    a12 = np.zeros_like(xs)
    a21 = np.zeros_like(xs)
    a22 = np.zeros_like(xs)
    for b in range(4):
        for a in range(4):
            point = pts[j0 + b, i0 + a]
            px, py = point[..., 0], point[..., 1]
            weight = wx[a] * wy[b]
            wu = du[a] * wy[b]
            wv = wx[a] * dv[b]
            fx += weight * px
            fy += weight * py
            a11 += wu * px
            a12 += wv * px
            a21 += wu * py
            a22 += wv * py
    return fx, fy, a11, a12, a21, a22


def _cage_forward_np(pts, spacing_x, spacing_y, xs, ys):
    """Vectorised twin of _Cage.forward over control-point array `pts`."""
    fx, fy, *_ = _cage_eval_np(pts, spacing_x, spacing_y, xs, ys)
    return fx, fy


def _cage_inverse_np(pts, spacing_x, spacing_y, gx, gy):
    """Vectorised twin of _Cage.inverse: (src_x, src_y, residual).

    Each Newton round works only on the points not yet within
    INVERSE_TOLERANCE, so a few stubborn pixels do not cost whole-picture
    evaluations. A point whose step stops improving is dropped: that is a
    target whose source lies beyond the cage (outside the picture), where
    the sampler clamps to the border anyway."""
    import numpy as np

    shape = gx.shape
    tx = np.asarray(gx, dtype=np.float64).ravel()
    ty = np.asarray(gy, dtype=np.float64).ravel()
    src_x, src_y = tx.copy(), ty.copy()
    fx, fy, a11, a12, a21, a22 = _cage_eval_np(pts, spacing_x, spacing_y, src_x, src_y)
    error = np.hypot(fx - tx, fy - ty)
    todo = np.flatnonzero(error > INVERSE_TOLERANCE)
    for _ in range(INVERSE_ITERATIONS):
        if todo.size == 0:
            break
        rx, ry = fx[todo] - tx[todo], fy[todo] - ty[todo]
        j11, j12, j21, j22 = a11[todo], a12[todo], a21[todo], a22[todo]
        det = j11 * j22 - j12 * j21
        solvable = np.abs(det) > 1e-9
        safe = np.where(solvable, det, 1.0)
        step_x = np.where(solvable, (j22 * rx - j12 * ry) / safe, rx)
        step_y = np.where(solvable, (-j21 * rx + j11 * ry) / safe, ry)
        base_x, base_y, base_error = src_x[todo], src_y[todo], error[todo]
        cand_x, cand_y = base_x - step_x, base_y - step_y
        cfx, cfy, c11, c12, c21, c22 = _cage_eval_np(pts, spacing_x, spacing_y, cand_x, cand_y)
        cand_error = np.hypot(cfx - tx[todo], cfy - ty[todo])
        scale = 1.0
        for _ in range(6):
            worse = np.flatnonzero(cand_error >= base_error)
            if worse.size == 0:
                break
            scale /= 2
            wx_, wy_ = base_x[worse] - scale * step_x[worse], base_y[worse] - scale * step_y[worse]
            w = _cage_eval_np(pts, spacing_x, spacing_y, wx_, wy_)
            cand_x[worse], cand_y[worse] = wx_, wy_
            cfx[worse], cfy[worse] = w[0], w[1]
            c11[worse], c12[worse], c21[worse], c22[worse] = w[2], w[3], w[4], w[5]
            cand_error[worse] = np.hypot(w[0] - tx[todo][worse], w[1] - ty[todo][worse])
        better = cand_error < base_error
        moved = todo[better]
        src_x[moved], src_y[moved] = cand_x[better], cand_y[better]
        fx[moved], fy[moved] = cfx[better], cfy[better]
        a11[moved], a12[moved], a21[moved], a22[moved] = c11[better], c12[better], c21[better], c22[better]
        error[moved] = cand_error[better]
        todo = moved[error[moved] > INVERSE_TOLERANCE]
    return src_x.reshape(shape), src_y.reshape(shape), error.reshape(shape)


def _inside_residual(src_x, src_y, residual, width: int, height: int) -> float:
    """Worst residual over targets whose solved source lies in the picture.
    A target whose source is beyond the edge samples the border pixel either
    way, so its leftover distance says nothing about the picture."""
    import numpy as np

    # Half a pixel in from the edge: a solve that stalls on the border is a
    # target whose true source lies outside (the cage is flat past its edge).
    inside = (src_x >= 0.5) & (src_x <= width - 1.5) & (src_y >= 0.5) & (src_y <= height - 1.5)
    return float(residual[inside].max()) if inside.any() else 0.0


def _sample_bicubic_np(arr, xs, ys):
    """Catmull-Rom bicubic sample of an (H, W, C) float array at (xs, ys)."""
    import numpy as np

    height, width = arr.shape[0], arr.shape[1]
    x0 = np.floor(xs).astype(np.int64)
    y0 = np.floor(ys).astype(np.int64)
    tx = xs - x0
    ty = ys - y0

    def kernel(t):
        t2 = t * t
        t3 = t2 * t
        return (-0.5 * t3 + t2 - 0.5 * t,
                1.5 * t3 - 2.5 * t2 + 1.0,
                -1.5 * t3 + 2.0 * t2 + 0.5 * t,
                0.5 * t3 - 0.5 * t2)

    wx = kernel(tx)
    wy = kernel(ty)
    out = np.zeros(xs.shape + (arr.shape[2],), dtype=np.float32)
    for b, offset_y in enumerate((-1, 0, 1, 2)):
        yy = np.clip(y0 + offset_y, 0, height - 1)
        for a, offset_x in enumerate((-1, 0, 1, 2)):
            xx = np.clip(x0 + offset_x, 0, width - 1)
            out += (wx[a] * wy[b])[..., None].astype(np.float32) * arr[yy, xx]
    return out


def _warp_bicubic(image, bands: list[dict], centre, falloff: float, stats: dict | None = None):
    """Per-pixel bicubic remap through the inverse cage (numpy path)."""
    import numpy as np
    from PIL import Image

    if image.mode not in ("RGB", "RGBA", "L", "LA"):
        image = image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
    width, height = image.size
    centre_x = (centre[0] if centre else 0.5) * width
    cage = _Cage(width, height, bands, centre_x, falloff)
    points = np.asarray(cage.points, dtype=np.float64)
    arr = np.asarray(image).astype(np.float32)
    single = arr.ndim == 2
    if single:
        arr = arr[:, :, None]
    colour, alpha_index = (slice(0, 3), 3) if image.mode == "RGBA" else (
        (slice(0, 1), 1) if image.mode == "LA" else (None, None))
    if alpha_index is not None:
        arr[:, :, colour] *= (arr[:, :, alpha_index:alpha_index + 1] / 255.0)
    out = np.empty_like(arr)
    block = 384
    xs_base = np.arange(width, dtype=np.float64)
    worst = 0.0
    for top in range(0, height, block):
        bottom = min(height, top + block)
        grid_x, grid_y = np.meshgrid(xs_base, np.arange(top, bottom, dtype=np.float64))
        src_x, src_y, residual = _cage_inverse_np(points, cage.sx, cage.sy, grid_x, grid_y)
        worst = max(worst, _inside_residual(src_x, src_y, residual, width, height))
        out[top:bottom] = _sample_bicubic_np(arr, src_x, src_y)
    if stats is not None:
        stats["inverse_residual_px"] = round(worst, 4)
    if alpha_index is not None:
        sampled_alpha = out[:, :, alpha_index:alpha_index + 1] / 255.0
        safe = np.maximum(sampled_alpha, 1e-4)
        out[:, :, colour] = np.where(sampled_alpha > 0.001, out[:, :, colour] / safe, 0.0)
    result = np.clip(np.round(out), 0, 255).astype(np.uint8)
    if single:
        result = result[:, :, 0]
    return Image.fromarray(result)


def _warp_mesh(image, bands: list[dict], centre, falloff: float, stats: dict | None = None):
    """Supersampled Pillow mesh warp (no-numpy fallback; see warp_image)."""
    from PIL import Image

    width, height = image.size
    supersample = 2 if max(width, height) <= 2400 else 1
    if supersample > 1:
        working = image.resize((width * supersample, height * supersample), Image.LANCZOS)
        warped = _warp_native(working, bands, centre, falloff, stats, scale=supersample)
        return warped.resize((width, height), Image.LANCZOS)
    return _warp_native(image, bands, centre, falloff, stats)


def _warp_native(image, bands: list[dict], centre, falloff: float, stats: dict | None = None, scale: int = 1):
    """One cage warp at the image's own resolution (see warp_image)."""
    from PIL import Image

    width, height = image.size
    centre_x = (centre[0] if centre else 0.5) * width
    cage = _Cage(width, height, bands, centre_x, falloff)
    cell = max(4, min(width, height) // 220)
    xs = list(range(0, width, cell)) + [width]
    ys = list(range(0, height, cell)) + [height]
    inv = {}
    for yy in ys:
        for xx in xs:
            inv[(xx, yy)] = cage.inverse(float(xx), float(yy))
    mesh = []
    for j in range(len(ys) - 1):
        for i in range(len(xs) - 1):
            quad = (xs[i], ys[j], xs[i + 1], ys[j + 1])
            src = [inv[(xs[i], ys[j])], inv[(xs[i + 1], ys[j])],
                   inv[(xs[i + 1], ys[j + 1])], inv[(xs[i], ys[j + 1])]]
            flat = [src[0][0], src[0][1], src[1][0], src[1][1], src[2][0], src[2][1], src[3][0], src[3][1]]
            mesh.append((quad, tuple(flat)))
    if stats is not None:
        # In the caller's pixels, not the supersampled working copy's.
        stats["inverse_residual_px"] = round(getattr(cage, "max_residual", 0.0) / scale, 4)
    try:
        return image.transform((width, height), Image.MESH, mesh, Image.BICUBIC)
    except TypeError:  # older Pillow without the filter argument spelling
        return image.transform((width, height), Image.MESH, mesh)


def _extent(image, top: int, bottom: int) -> int:
    """Width of the subject over a row band: its alpha where the picture has
    transparency (a cut-out sprite's corners are transparent, and their RGB
    says nothing), else everything that is not the border colour."""
    from PIL import ImageChops

    if "A" in image.getbands():
        alpha = image.getchannel("A")
        if alpha.getextrema()[0] < 250:
            mask = alpha.point(lambda v: 255 if v > 24 else 0).crop(
                (0, max(top, 0), image.width, min(bottom, image.height)))
            bbox = mask.getbbox()
            return (bbox[2] - bbox[0]) if bbox else 0
    rgb = image.convert("RGB")
    corners = [rgb.getpixel((0, 0)), rgb.getpixel((rgb.width - 1, 0)),
               rgb.getpixel((0, rgb.height - 1)), rgb.getpixel((rgb.width - 1, rgb.height - 1))]
    from PIL import Image
    background = tuple(int(round(sum(channel) / 4)) for channel in zip(*corners))
    bg = Image.new("RGB", rgb.size, background)
    diff = ImageChops.difference(rgb, bg).convert("L").point(lambda v: 255 if v > 24 else 0)
    mask = diff.crop((0, max(top, 0), rgb.width, min(bottom, rgb.height)))
    bbox = mask.getbbox()
    return (bbox[2] - bbox[0]) if bbox else 0


def reshaped_picture(source: Path, target: Path, params: dict) -> dict:
    """Run the 2D cage warp over one picture and measure what moved."""
    clean = validate_params(params, three_dimensional=False)
    bands = bands_2d(clean["region"], clean["amount"], clean["depth"], clean["falloff"])
    if clean["region"] == "custom" and clean["center"] is not None:
        bands = [{"cy": clean["center"][1], "sigma_y": 0.12 * clean["falloff"],
                  "x": bands[0]["x"], "y": bands[0]["y"]}]
    image = images.open_image(source)
    stats: dict = {}
    warped = warp_image(image, bands, clean["center"], clean["falloff"], stats)
    images.save_image(warped, target)
    height = image.height
    measured = []
    for band in bands:
        cy = band["cy"] * height
        half = max(band["sigma_y"] * height / 2, 6)
        top, bottom = int(cy - half), int(cy + half)
        measured.append({
            "band_cy_fraction": round(band["cy"], 4),
            "x_percent": band["x"],
            "width_before": _extent(image, top, bottom),
            "width_after": _extent(warped, top, bottom),
        })
    return {
        "width": image.width,
        "height": image.height,
        "region": clean["region"],
        "amount": clean["amount"],
        "bands": measured,
        "sampler": stats.get("sampler"),
        "inverse_residual_px": stats.get("inverse_residual_px"),
    }


def lattice_2d_verdict(info: dict) -> tuple[str, str]:
    """(status, detail) for LATTICE-2D. PASS needs every band that was told
    to widen or narrow to move that way (none the other way, at least one
    measurably) and the cage inverse to have converged; a change in either
    direction no longer passes, nor does a warp the solver could not invert."""
    bands = info.get("bands") or []
    detail = "; ".join(f"band {band['band_cy_fraction']:.2f}: {band['width_before']} -> {band['width_after']} px"
                       for band in bands) or "no bands measured"
    residual = info.get("inverse_residual_px")
    if residual is not None:
        detail += f"; inverse residual {residual:g} px"
    directed = [band for band in bands if band.get("x_percent")]
    if directed:
        right = [b for b in directed if (b["width_after"] - b["width_before"]) * b["x_percent"] > 0]
        wrong = [b for b in directed if (b["width_after"] - b["width_before"]) * b["x_percent"] < 0]
        moved_ok = bool(right) and not wrong
    else:
        moved_ok = any(band["width_after"] != band["width_before"] for band in bands)
    converged = residual is None or residual <= INVERSE_WARN_PX
    status = "PASS" if moved_ok and converged else "WARNING"
    if not converged:
        detail += f" (above {INVERSE_WARN_PX:g} px: the warp is too strong to invert cleanly; lower amount)"
    elif not moved_ok:
        detail += " (the subject did not move the way the region asked)"
    return status, detail


def region_mask(width: int, height: int, region: str, falloff: float = 1.0, center=None,
                feather: float | None = None):
    """Feathered inpaint mask (white = edit here) for a 2D lattice region.

    One soft ellipse per band, blurred: solid well inside the band, feathered
    at its edges so inpainting blends instead of cutting a hard line. Sized
    to the picture; `center` (x, y fractions) overrides the band centre x.
    `falloff` scales the band height (1.0 = the preset), `feather` is the
    blur radius in pixels (None = 1.8% of the short side, at least 6; 0 = a
    hard edge, for when a feature at the edge must not be half-repainted).
    """
    from PIL import Image, ImageDraw, ImageFilter

    bands = bands_2d(region, 0, 0, falloff)
    if center is not None:
        # Move the bands as a group so their mean height lands on the centre;
        # setting every band's cy collapsed a multi-band region (hourglass) onto
        # one row.
        shift = center[1] - sum(band["cy"] for band in bands) / len(bands)
        bands = [dict(band, cy=band["cy"] + shift) for band in bands]
    cx_fraction = center[0] if center is not None else 0.5
    mask = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(mask)
    for band in bands:
        cy = band["cy"] * height
        ry = max(band["sigma_y"] * height * 1.5, 4.0)
        rx = width * 0.34
        cx = cx_fraction * width
        draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=255)
    radius = max(6.0, min(width, height) * 0.018) if feather is None else float(feather)
    return mask.filter(ImageFilter.GaussianBlur(radius=radius)) if radius > 0 else mask


# Mean absolute difference (0-255, all channels) above which pixels the edit
# was told to leave alone count as changed. SwarmUI's own paste-back measured
# 0.0 outside the mask; JPEG-ish resampling noise stays well under 1.
EDIT_TOLERANCE = 2.0


def inward_feather(hard, radius: float):
    """Feather a hard mask inward only: 0 on and outside the shape's edge,
    rising to full strength `radius` pixels inside it. A centred blur (the
    0.17 mask) reaches past the edge at half strength, which is how features
    just outside a region still got repainted."""
    from PIL import ImageFilter

    hard = hard.convert("L")
    if radius <= 0:
        return hard
    blurred = hard.filter(ImageFilter.GaussianBlur(radius=radius))
    # The blur reads ~128 on the edge and 255 well inside; stretch 128..255
    # to 0..255 and cut everything outside the hard shape.
    lifted = blurred.point([0] * 128 + [min(255, (value - 128) * 2) for value in range(128, 256)])
    from PIL import ImageChops

    return ImageChops.multiply(lifted, hard)


def validate_mask_params(params: dict) -> dict:
    """Range-check image-edit's mask parameters before any job exists."""
    region = canonical(params.get("mask_region"))
    centre = _centre(params.get("mask_center"), 2, "mask_center")
    if region:
        if region not in REGIONS:
            raise LatticeError(f"mask_region must be one of {', '.join(REGIONS)}, got {region!r}")
        if region == "custom" and centre is None:
            raise LatticeError("mask_region=custom needs mask_center=x,y (fractions of the picture)")
    falloff = _percent("mask_falloff", params.get("mask_falloff") or 100, 30, 300) / 100.0
    raw_feather = params.get("mask_feather")
    feather = None
    if raw_feather not in (None, "", -1, "-1"):
        feather = _percent("mask_feather", raw_feather, 0, 512)
    edge = str(params.get("mask_edge") or "inside").strip().lower()
    if edge not in ("inside", "center"):
        raise LatticeError(f"mask_edge must be inside or center, got {edge!r}")
    return {"region": region, "falloff": falloff, "center": centre, "feather": feather, "edge": edge}


def effective_mask(mask, protect=None):
    """The mask actually sent: `mask` (L, white = edit) with every pixel the
    `protect` picture marks (white = keep) taken out, protect resized to the
    mask. A grey protect pixel keeps that share of the source."""
    from PIL import Image, ImageChops

    mask = mask.convert("L")
    if protect is None:
        return mask
    keep = protect.convert("L")
    if keep.size != mask.size:
        keep = keep.resize(mask.size, Image.Resampling.BILINEAR)
    return ImageChops.multiply(mask, ImageChops.invert(keep))


def paste_masked(source: Path, edited: Path, mask, target: Path) -> Path:
    """Blend the edit back over the source through `mask`: source where the
    mask is black, the edit where white, mixed in the feather. Pixels the
    edit was not allowed to touch come back byte-exact from the source,
    whatever the backend did to them."""
    from PIL import Image

    base = Image.open(source)
    mode = "RGBA" if "A" in base.getbands() else "RGB"
    base = base.convert(mode)
    over = Image.open(edited).convert(mode)
    if over.size != base.size:
        over = over.resize(base.size, Image.Resampling.LANCZOS)
    alpha = mask.convert("L")
    if alpha.size != base.size:
        alpha = alpha.resize(base.size, Image.Resampling.BILINEAR)
    target.parent.mkdir(parents=True, exist_ok=True)
    Image.composite(over, base, alpha).save(target)
    return target


def masked_differences(source: Path, edited: Path, mask, protect=None, outside=None) -> dict:
    """Mean absolute difference (0-255) between source and edit inside the
    mask (white >= 248), outside it (black <= 7, or `outside`'s black when a
    stricter shape is given, such as the region before feathering), in the
    feather between, and on protected pixels (protect >= 128). None for a
    zone with no pixels. Measured, so a report can say whether an edit stayed
    where it was told to."""
    from PIL import Image, ImageChops, ImageStat

    base = Image.open(source).convert("RGB")
    over = Image.open(edited).convert("RGB")
    if over.size != base.size:
        over = over.resize(base.size, Image.Resampling.LANCZOS)
    diff = ImageChops.difference(base, over)
    alpha = mask.convert("L")
    if alpha.size != base.size:
        alpha = alpha.resize(base.size, Image.Resampling.BILINEAR)

    def zone(selector):
        if selector.getbbox() is None:
            return None
        return round(sum(ImageStat.Stat(diff, mask=selector).mean) / 3.0, 3)

    shape = (outside if outside is not None else mask).convert("L")
    if shape.size != base.size:
        shape = shape.resize(base.size, Image.Resampling.BILINEAR)
    result = {
        "inside": zone(alpha.point(lambda v: 255 if v >= 248 else 0)),
        "feather": zone(alpha.point(lambda v: 255 if 7 < v < 248 else 0)),
        "outside": zone(shape.point(lambda v: 255 if v <= 7 else 0)),
        "protected": None,
    }
    if protect is not None:
        keep = protect.convert("L")
        if keep.size != base.size:
            keep = keep.resize(base.size, Image.Resampling.BILINEAR)
        result["protected"] = zone(keep.point(lambda v: 255 if v >= 128 else 0))
    return result


def compare_pair(before: Path, after: Path, target: Path,
                 before_label: str = "BEFORE", after_label: str = "AFTER") -> Path:
    """Side-by-side before/after picture with a label strip on top."""
    from PIL import Image, ImageDraw

    first = Image.open(before).convert("RGB")
    second = Image.open(after).convert("RGB")
    height = max(first.height, second.height)

    def fitted(picture):
        if picture.height == height:
            return picture
        return picture.resize((max(1, round(picture.width * height / picture.height)), height))

    first, second = fitted(first), fitted(second)
    strip = 36
    canvas = Image.new("RGB", (first.width + second.width + 10, height + strip), (30, 30, 30))
    canvas.paste(first, (0, strip))
    canvas.paste(second, (first.width + 10, strip))
    draw = ImageDraw.Draw(canvas)
    draw.text((10, 11), before_label, fill=(255, 255, 255))
    draw.text((first.width + 20, 11), after_label, fill=(255, 255, 255))
    target.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(target)
    return target


def compare_grid(rows: list[list[Path]], target: Path, labels: list[str] | None = None) -> Path:
    """Grid of pictures (rows of before/after pairs) with a label per row."""
    from PIL import Image, ImageDraw

    opened = [[Image.open(path).convert("RGB") for path in row] for row in rows]
    heights = [max(picture.height for picture in row) for row in opened]
    widths = []
    for row, height in zip(opened, heights):
        fitted = []
        for picture in row:
            if picture.height != height:
                picture = picture.resize((max(1, round(picture.width * height / picture.height)), height))
            fitted.append(picture)
        widths.append(fitted)
    strip = 30
    total_w = max(sum(picture.width for picture in row) + 10 * (len(row) - 1) for row in widths)
    total_h = sum(heights) + strip * len(widths)
    canvas = Image.new("RGB", (total_w, total_h), (30, 30, 30))
    draw = ImageDraw.Draw(canvas)
    y = 0
    for index, (row, height) in enumerate(zip(widths, heights)):
        if labels and index < len(labels):
            draw.text((10, y + 8), labels[index], fill=(255, 255, 255))
        x = 0
        for picture in row:
            canvas.paste(picture, (x, y + strip))
            x += picture.width + 10
        y += height + strip
    target.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(target)
    return target


# ---------------------------------------------------------------------------
# Jiggle-bone pass (mesh-jiggle): driver-bone patterns and parameters
# ---------------------------------------------------------------------------

# Substrings (lowercase) that mark a bone as driving a region, in precedence
# order. VRM humanoid names (chest/spine/hips), Rigify DEF- names and Daz
# Genesis names all appear in real rigs; explicit `bones=` always wins.
JIGGLE_DRIVER_PATTERNS: dict[str, tuple[str, ...]] = {
    # VRoid/VRM rigs name the breast chain J_Sec_L_Bust1/2; without "bust"
    # the torso bone J_Bip_C_Chest was picked instead. "chest" stays last:
    # it is the torso fallback for rigs with no breast bones at all.
    "chest": ("breast", "pectoral", "bust", "chest"),
    # Braids are hair by every measure except name: back-hair meshes are
    # commonly weighted to Braid.* chains (verified on a real character's HairTails).
    "hair": ("hair", "braid"),
    "skirt": ("skirt",),
}
JIGGLE_REGIONS = ("chest", "hair", "skirt", "all")
# Words that mark a bone as part of a breast chain (not the torso).
BREAST_WORDS = ("breast", "pectoral", "bust")

_SIDE_PATTERNS = (
    # (pattern, flags-insensitive?, side). Order matters: explicit words
    # first, then separators, then Daz's lowercase prefix (lPectoral).
    (re.compile(r"left", re.I), "L"),
    (re.compile(r"right", re.I), "R"),
    (re.compile(r"(^|[._\- ])l([._\- ]|\d|$)", re.I), "L"),
    (re.compile(r"(^|[._\- ])r([._\- ]|\d|$)", re.I), "R"),
    (re.compile(r"^l(?=[A-Z])"), "L"),
    (re.compile(r"^r(?=[A-Z])"), "R"),
)


def bone_side(name: str | None) -> str:
    """'L', 'R' or 'C' for a bone name across rig conventions: Rigify
    `DEF-breast.L`, `Breast_L`, `breast_l`, VRM `J_Sec_L_Bust1`, Mixamo
    `LeftBreast`, Daz `lPectoral`/`rPectoral`, Blender `hair.L.001`.
    Used by the jiggle script for driver dedupe and per-side splitting, so
    both places agree (a Breast_L/Breast_R rig once lost one side)."""
    if not name:
        return "C"
    for pattern, side in _SIDE_PATTERNS:
        if pattern.search(name):
            return side
    return "C"


def validate_jiggle_params(params: dict) -> dict:
    """Clean and range-check mesh-jiggle parameters before any job is created."""
    regions_raw = str(params.get("regions") or params.get("region") or "chest").strip().lower()
    regions = [item.strip() for item in regions_raw.split(",") if item.strip()]
    if regions == ["all"]:
        regions = ["chest", "hair", "skirt"]
    unknown = [name for name in regions if name not in JIGGLE_DRIVER_PATTERNS and name != "custom"]
    if unknown or not regions:
        raise LatticeError(f"regions must be a comma list from chest, hair, skirt, custom or all, got {regions_raw!r}")
    stiffness = _percent("stiffness", params.get("stiffness") or 90, 10, 400)
    damping = _percent("damping", params.get("damping") or 25, 2, 150) / 100.0
    amplitude = _percent("amplitude", params.get("amplitude") or 65, 5, 90) / 100.0
    gravity = _percent("gravity", params.get("gravity") or 0, 0, 20)
    bones = [item.strip() for item in str(params.get("bones") or "").split(",") if item.strip()]
    if "custom" in regions and not bones:
        raise LatticeError("regions=custom needs bones=<driver bone names>")
    frames = str(params.get("frames") or "").strip()
    frame_range = None
    if frames:
        pieces = [piece.strip() for piece in frames.split("-")]
        if len(pieces) != 2:
            raise LatticeError(f"frames must look like 1-96, got {frames!r}")
        try:
            start, end = int(pieces[0]), int(pieces[1])
        except ValueError as exc:
            raise LatticeError(f"frames must look like 1-96, got {frames!r}") from exc
        if end < start:
            raise LatticeError(f"frames end must not precede its start, got {frames!r}")
        frame_range = (start, end)
    return {
        "regions": regions,
        "bones": bones,
        "stiffness": stiffness,
        "damping": damping,
        "amplitude": amplitude,
        "gravity": gravity,
        "frames": frame_range,
    }
