"""Bounded signed-distance field built from a JSON tree, and its block mesher.

Convention: negative inside, units in metres. Every node knows a conservative
axis-aligned bound, so the mesher evaluates only the primitives that reach
each 48^3 block: 1.5-2 mm voxels over a whole figure stay affordable. The tree
is data, never code: recipes cannot run scripts.

Node forms (one key names the node; extra keys are its options):
  {"sphere":    {"c": [x,y,z], "r": r}}
  {"ellipsoid": {"c": [...], "r": [rx,ry,rz], "rot": [deg x, y, z]}}
  {"capsule":   {"a": [...], "b": [...], "r": r}}
  {"cone":      {"a": [...], "b": [...], "ra": r1, "rb": r2}}        round cone
  {"box":       {"c": [...], "half": [hx,hy,hz], "rot": [...], "round": r}}
  {"torus":     {"c": [...], "R": major, "r": minor, "rot": [...]}}
  {"wedge":     {"a": [...], "b": [...], "open": [...], "angle": deg, "depth": d}}  V-crease cutter
  {"chain":     {"points": [[...], ...], "radii": [...], "k": blend}}
  {"plane":     {"point": [...], "normal": [...]}}   unbounded: only inside intersect/subtract
  {"union":     [nodes], "k": blend}
  {"subtract":  [base, cutter, ...], "k": blend}
  {"intersect": [nodes], "k": blend, "bounds": [[lo], [hi]]}
  {"offset":    node, "t": grow}
  {"shell":     node, "out": t_out, "in": t_in}
  {"mirror":    node, "axis": "x", "at": 0.0}
  {"grooves":   shell_node, "base": node, "out": t_out, "cuts": [{"point": [...], "normal": [...]}],
                "width": w, "depth": d}
  {"profile":   {"rows": [[h, half_width_left, half_width_right], ...], "plane": "xz", "c": [...],
                 "depth": d, "round": r, "smooth": 8}}
                a measured outline (left/right half widths per height, e.g. from `assetforge
                measure-profile`), Catmull-Rom smoothed, extruded `depth` along the plane normal
  {"rings":     {"profile": {...profile options...}, "offsets": [o, ...], "width": w, "height": h,
                 "at": normal offset}}
                tubes that follow the outline at each offset (+ outside, - inside); ridges that touch
                fuse, so check the genus (validate --expect-genus)
  {"noise":     node, "amp": metres, "freq": per metre, "octaves": 4, "seed": 0}
                fbm displacement of the child surface (bounds grow by amp)
Any node may carry "name" for messages, and "mask": "name" or {"name": n, "falloff": metres}: after
meshing, every vertex gets a 0..1 float attribute `name` (1 inside that node, fading to 0 at
`falloff` outside) so materials can be layered by region.
"""
from __future__ import annotations

import math
import time

import numpy as np

F = np.float32
BIG = F(1.0e3)
UNBOUNDED = (np.full(3, -1e9, dtype=F), np.full(3, 1e9, dtype=F))


class SpecError(ValueError):
    """A tree that cannot be built; the message names the node's path."""


# ------------------------------------------------------------------ bounds
def _b(lo, hi):
    return (np.asarray(lo, dtype=F), np.asarray(hi, dtype=F))


def b_expand(b, m):
    return (b[0] - F(m), b[1] + F(m))


def b_union(bs):
    return (np.min([b[0] for b in bs], axis=0), np.max([b[1] for b in bs], axis=0))


def b_inter(a, b):
    return (np.maximum(a[0], b[0]), np.minimum(a[1], b[1]))


def b_hit(a, b):
    return bool(np.all(a[0] <= b[1]) and np.all(b[0] <= a[1]))


def bounded(b) -> bool:
    return bool(np.all(np.abs(b[0]) < 1e8) and np.all(np.abs(b[1]) < 1e8))


# ------------------------------------------------------------------ math
def _norm(v):
    v = np.asarray(v, dtype=F)
    n = float(np.linalg.norm(v))
    if n == 0:
        raise SpecError("a direction vector is zero")
    return v / F(n)


def rotation(deg) -> np.ndarray | None:
    """Local-to-world matrix from XYZ Euler degrees (Blender's order); None for no rotation."""
    if deg is None:
        return None
    rx, ry, rz = (math.radians(float(v)) for v in deg)
    if rx == ry == rz == 0:
        return None
    cx, sx, cy, sy, cz, sz = math.cos(rx), math.sin(rx), math.cos(ry), math.sin(ry), math.cos(rz), math.sin(rz)
    mx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    my = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    mz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return (mz @ my @ mx).astype(F)


def to_local(P, c, M):
    q = P - np.asarray(c, dtype=F)
    return q if M is None else q @ M


def smin(a, b, k):
    if k <= 0:
        return np.minimum(a, b)
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return (b * (1 - h) + a * h - k * h * (1 - h)).astype(F)


def smax(a, b, k):
    return -smin(-a, -b, k)


def sd_sphere(P, c, r):
    return np.linalg.norm(P - np.asarray(c, dtype=F), axis=1) - F(r)


def sd_ellipsoid(P, c, r, M=None):
    q = to_local(P, c, M)
    r = np.asarray(r, dtype=F)
    k0 = np.linalg.norm(q / r, axis=1)
    k1 = np.linalg.norm(q / (r * r), axis=1)
    return (k0 * (k0 - 1.0) / np.maximum(k1, 1e-9)).astype(F)


def sd_capsule(P, a, b, r):
    a, b = np.asarray(a, dtype=F), np.asarray(b, dtype=F)
    pa, ba = P - a, b - a
    h = np.clip((pa @ ba) / max(float(ba @ ba), 1e-12), 0.0, 1.0)
    return np.linalg.norm(pa - h[:, None] * ba, axis=1) - F(r)


def sd_round_cone(P, a, b, ra, rb):
    """Capsule whose radius runs linearly from ra at a to rb at b (exact)."""
    a, b = np.asarray(a, dtype=F), np.asarray(b, dtype=F)
    ba = b - a
    l2 = float(ba @ ba)
    if l2 < 1e-12:
        return sd_sphere(P, a, max(ra, rb))
    rr = ra - rb
    a2 = l2 - rr * rr
    il2 = 1.0 / l2
    pa = P - a
    y = pa @ ba
    z = y - l2
    xv = pa * l2 - y[:, None] * ba
    x2 = np.sum(xv * xv, axis=1)
    y2 = y * y * l2
    z2 = z * z * l2
    k = np.sign(rr) * rr * rr * x2
    d = np.empty(P.shape[0], dtype=F)
    c1 = np.sign(z) * a2 * z2 > k
    c2 = np.sign(y) * a2 * y2 < k
    c3 = ~(c1 | c2)
    d[c1] = np.sqrt(x2[c1] + z2[c1]) * il2 - rb
    d[c2] = np.sqrt(x2[c2] + y2[c2]) * il2 - ra
    d[c3] = (np.sqrt(np.maximum(x2[c3] * a2 * il2, 0.0)) + y[c3] * rr) * il2 - ra
    return d


def sd_box(P, c, half, M=None, rnd=0.0):
    q = np.abs(to_local(P, c, M)) - (np.asarray(half, dtype=F) - F(rnd))
    out = np.linalg.norm(np.maximum(q, 0.0), axis=1)
    inn = np.minimum(np.max(q, axis=1), 0.0)
    return (out + inn - F(rnd)).astype(F)


def sd_torus(P, c, major, minor, M=None):
    q = to_local(P, c, M)
    qx = np.sqrt(q[:, 0] ** 2 + q[:, 1] ** 2) - F(major)
    return np.sqrt(qx * qx + q[:, 2] ** 2) - F(minor)


def sd_plane(P, point, normal):
    """Half-space, negative on the side away from the normal."""
    return (P - np.asarray(point, dtype=F)) @ _norm(normal)


# ------------------------------------------------------------------ nodes
class Node:
    bounds = UNBOUNDED
    name = ""

    def ev(self, P, blk):
        raise NotImplementedError


class Prim(Node):
    def __init__(self, fn, bounds):
        self.fn, self.bounds = fn, bounds

    def ev(self, P, blk):
        return self.fn(P)


class Union(Node):
    def __init__(self, kids, k=0.0):
        self.kids, self.k = kids, float(k)
        self.bounds = b_expand(b_union([c.bounds for c in kids]), self.k * 0.25)

    def ev(self, P, blk):
        out = None
        for c in self.kids:
            if not b_hit(b_expand(c.bounds, self.k), blk):
                continue
            d = c.ev(P, blk)
            out = d if out is None else smin(out, d, self.k)
        return np.full(P.shape[0], BIG, dtype=F) if out is None else out


class Sub(Node):
    def __init__(self, base, cutters, k=0.0):
        self.base, self.cutters, self.k = base, cutters, float(k)
        self.bounds = base.bounds

    def ev(self, P, blk):
        d = self.base.ev(P, blk)
        for c in self.cutters:
            if b_hit(b_expand(c.bounds, self.k), blk):
                d = smax(d, -c.ev(P, blk), self.k)
        return d


class Inter(Node):
    def __init__(self, kids, k=0.0, bounds=None):
        self.kids, self.k = kids, float(k)
        if bounds is None:
            bb = kids[0].bounds
            for c in kids[1:]:
                bb = b_inter(bb, c.bounds)
            bounds = bb
        self.bounds = bounds

    def ev(self, P, blk):
        out = None
        for c in self.kids:
            d = c.ev(P, blk)
            out = d if out is None else smax(out, d, self.k)
        return out


class Shell(Node):
    """Solid between base == t_in and base == t_out (t_in < t_out)."""

    def __init__(self, base, t_out, t_in):
        self.base, self.t_out, self.t_in = base, float(t_out), float(t_in)
        self.bounds = b_expand(base.bounds, max(self.t_out, 0.0))

    def ev(self, P, blk):
        d = self.base.ev(P, blk)
        return np.maximum(d - F(self.t_out), F(self.t_in) - d)


class Offset(Node):
    def __init__(self, base, t):
        self.base, self.t = base, float(t)
        self.bounds = b_expand(base.bounds, max(self.t, 0.0))

    def ev(self, P, blk):
        return self.base.ev(P, blk) - F(self.t)


class Mirror(Node):
    """The child reflected across a plane (axis = at); the child is modelled on the + side."""

    def __init__(self, base, axis, at):
        self.base, self.axis, self.at = base, axis, F(at)
        lo, hi = base.bounds[0].copy(), base.bounds[1].copy()
        mlo, mhi = lo.copy(), hi.copy()
        mlo[axis], mhi[axis] = 2 * self.at - hi[axis], 2 * self.at - lo[axis]
        self.bounds = b_union([(lo, hi), (mlo, mhi)])
        self._half = (lo, hi)

    def ev(self, P, blk):
        Q = P.copy()
        Q[:, self.axis] = self.at + np.abs(P[:, self.axis] - self.at)
        lo, hi = blk[0].copy(), blk[1].copy()
        a, b = abs(float(lo[self.axis] - self.at)), abs(float(hi[self.axis] - self.at))
        straddle = float(lo[self.axis]) <= float(self.at) <= float(hi[self.axis])
        lo[self.axis] = self.at + (0.0 if straddle else min(a, b))
        hi[self.axis] = self.at + max(a, b)
        return self.base.ev(Q, (lo, hi))


class Grooves(Node):
    """Panel-line grooves cut into the outer face of a shell built on `base` (outer face at base == t_out)."""

    def __init__(self, shell, base, t_out, cuts, width, depth):
        self.s, self.base, self.t_out = shell, base, float(t_out)
        self.cuts, self.width, self.depth = cuts, float(width), float(depth)
        self.bounds = shell.bounds

    def ev(self, P, blk):
        d = self.s.ev(P, blk)
        if not self.cuts:
            return d
        db = self.base.ev(P, blk)
        region = F(self.t_out - self.depth) - db
        for point, normal in self.cuts:
            slab = np.abs(sd_plane(P, point, normal)) - F(self.width * 0.5)
            d = np.maximum(d, -np.maximum(slab, region))
        return d


# ------------------------------------------------------------------ outlines and noise
PLANES = {"xz": (0, 2, 1), "xy": (0, 1, 2), "yz": (1, 2, 0)}


def catmull_rom(points: np.ndarray, per_segment: int) -> np.ndarray:
    """An open Catmull-Rom curve through `points` (n, 2), `per_segment` samples between neighbours."""
    if len(points) < 3 or per_segment <= 1:
        return points
    p = np.vstack([points[0], points, points[-1]]).astype(np.float64)
    t = np.linspace(0.0, 1.0, per_segment, endpoint=False)[:, None]
    out = []
    for i in range(1, len(p) - 2):
        p0, p1, p2, p3 = p[i - 1], p[i], p[i + 1], p[i + 2]
        out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t ** 2
                          + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    out.append(points[-1][None, :])
    return np.vstack(out)


def outline_polygon(rows, smooth: int) -> np.ndarray:
    """Closed polygon (n, 2) in (u = width axis, v = height axis) from [h, left, right] rows: the right
    side bottom to top, then the left side top to bottom."""
    rows = np.asarray(sorted(rows, key=lambda r: r[0]), dtype=np.float64)
    right = catmull_rom(np.stack([rows[:, 2], rows[:, 0]], axis=1), smooth)
    left = catmull_rom(np.stack([-rows[:, 1], rows[:, 0]], axis=1), smooth)[::-1]
    return np.vstack([right, left])


def polygon_sdf(Q: np.ndarray, poly: np.ndarray, chunk: int = 20_000) -> np.ndarray:
    """Signed distance (negative inside) from 2D points Q (n, 2) to a closed polygon."""
    a = poly
    b = np.roll(poly, -1, axis=0)
    e = b - a
    ee = np.maximum((e * e).sum(axis=1), 1e-18)
    out = np.empty(len(Q), np.float64)
    for s in range(0, len(Q), chunk):
        q = Q[s:s + chunk, None, :]
        w = q - a[None]
        t = np.clip((w * e[None]).sum(axis=2) / ee[None], 0.0, 1.0)
        d2 = ((w - e[None] * t[..., None]) ** 2).sum(axis=2).min(axis=1)
        # Even-odd crossing count for the sign.
        y = q[:, 0, 1][:, None]
        cond = (a[None, :, 1] > y) != (b[None, :, 1] > y)
        x_at = a[None, :, 0] + (y - a[None, :, 1]) * e[None, :, 0] / np.where(e[None, :, 1] == 0, 1e-18, e[None, :, 1])
        inside = (np.count_nonzero(cond & (q[:, 0, 0][:, None] < x_at), axis=1) % 2) == 1
        out[s:s + chunk] = np.where(inside, -1.0, 1.0) * np.sqrt(d2)
    return out


class Grid2D:
    """A polygon's signed distance precomputed on a regular grid, read back bilinearly: every
    outline-following feature costs one lookup instead of a distance to every edge."""

    def __init__(self, poly: np.ndarray, margin: float, cell: float):
        self.lo = poly.min(axis=0) - margin
        hi = poly.max(axis=0) + margin
        self.cell = float(cell)
        self.n = np.maximum(np.ceil((hi - self.lo) / self.cell).astype(int) + 1, 2)
        us = self.lo[0] + np.arange(self.n[0]) * self.cell
        vs = self.lo[1] + np.arange(self.n[1]) * self.cell
        U, V = np.meshgrid(us, vs, indexing="ij")
        self.d = polygon_sdf(np.stack([U.ravel(), V.ravel()], axis=1), poly).reshape(U.shape).astype(F)
        self.hi = self.lo + (self.n - 1) * self.cell

    def __call__(self, u, v):
        fu = np.clip((u - self.lo[0]) / self.cell, 0, self.n[0] - 1.0001)
        fv = np.clip((v - self.lo[1]) / self.cell, 0, self.n[1] - 1.0001)
        i, j = fu.astype(int), fv.astype(int)
        tu, tv = (fu - i).astype(F), (fv - j).astype(F)
        d = self.d
        val = ((d[i, j] * (1 - tu) + d[i + 1, j] * tu) * (1 - tv) + (d[i, j + 1] * (1 - tu) + d[i + 1, j + 1] * tu) * tv)
        # Outside the grid the lookup is clamped: add the distance to the grid box so it keeps growing.
        du = np.maximum(np.maximum(self.lo[0] - u, u - self.hi[0]), 0.0)
        dv = np.maximum(np.maximum(self.lo[1] - v, v - self.hi[1]), 0.0)
        return (val + np.sqrt(du * du + dv * dv)).astype(F)


def _hash3(ix, iy, iz, seed):
    h = (ix * 73856093) ^ (iy * 19349663) ^ (iz * 83492791) ^ (seed * 2654435761)
    h = (h ^ (h >> 13)) * 1274126177
    h = h ^ (h >> 16)
    return (h & 0xFFFF).astype(F) / F(65535.0) * F(2.0) - F(1.0)


def value_noise(P: np.ndarray, seed: int) -> np.ndarray:
    """Smooth value noise in -1..1 (trilinear, smoothstep weights), deterministic per seed."""
    base = np.floor(P).astype(np.int64)
    f = (P - base).astype(F)
    w = f * f * (F(3) - F(2) * f)
    out = np.zeros(len(P), F)
    for dx in (0, 1):
        for dy in (0, 1):
            for dz in (0, 1):
                corner = _hash3(base[:, 0] + dx, base[:, 1] + dy, base[:, 2] + dz, seed)
                wx = w[:, 0] if dx else 1 - w[:, 0]
                wy = w[:, 1] if dy else 1 - w[:, 1]
                wz = w[:, 2] if dz else 1 - w[:, 2]
                out += corner * wx * wy * wz
    return out


def fbm(P: np.ndarray, freq: float, octaves: int, seed: int) -> np.ndarray:
    out = np.zeros(len(P), F)
    amp, total = F(1.0), F(0.0)
    for o in range(octaves):
        out += amp * value_noise(P * F(freq * (2.0 ** o)), seed + o * 101)
        total += amp
        amp *= F(0.5)
    return out / total


class Profile(Node):
    """A measured outline extruded along the plane normal; rings add tubes following it."""

    def __init__(self, grid, axes, c, depth, rnd, rings=None):
        self.g, (self.iu, self.iv, self.iw) = grid, axes
        self.c, self.depth, self.rnd, self.rings = c, float(depth), float(rnd), rings
        lo3, hi3 = np.empty(3, F), np.empty(3, F)
        grow = max((max(abs(o) for o in rings["offsets"]) + rings["width"]) if rings else 0.0, 0.0)
        lo3[self.iu], hi3[self.iu] = c[self.iu] + grid.lo[0] - grow, c[self.iu] + grid.hi[0] + grow
        lo3[self.iv], hi3[self.iv] = c[self.iv] + grid.lo[1] - grow, c[self.iv] + grid.hi[1] + grow
        half = self.depth / 2 + self.rnd + (rings["height"] + abs(rings["at"]) if rings else 0.0)
        lo3[self.iw], hi3[self.iw] = c[self.iw] - half, c[self.iw] + half
        self.bounds = (lo3, hi3)

    def ev(self, P, blk):
        Q = P - self.c
        d2 = self.g(Q[:, self.iu], Q[:, self.iv])
        w = Q[:, self.iw]
        if self.rings is None:
            h = np.abs(w) - F(self.depth / 2)
            out = np.minimum(np.maximum(d2, h), F(0)) + np.sqrt(np.maximum(d2, 0) ** 2 + np.maximum(h, 0) ** 2)
            return (out - F(self.rnd)).astype(F)
        r = self.rings
        half_w, half_h = F(r["width"] / 2), F(r["height"])
        out = None
        for o in r["offsets"]:
            qu = (d2 - F(o)) / half_w
            qw = (w - F(r["at"])) / half_h
            d = (np.sqrt(qu * qu + qw * qw) - F(1)) * min(half_w, half_h)
            out = d if out is None else np.minimum(out, d)
        return out.astype(F)


class Noise(Node):
    def __init__(self, base, amp, freq, octaves, seed):
        self.base, self.amp, self.freq, self.octaves, self.seed = base, float(amp), float(freq), int(octaves), int(seed)
        self.bounds = b_expand(base.bounds, abs(self.amp))

    def ev(self, P, blk):
        return (self.base.ev(P, blk) - F(self.amp) * fbm(P, self.freq, self.octaves, self.seed)).astype(F)


def _profile_grid(o, here):
    rows = o.get("rows")
    if not isinstance(rows, list) or len(rows) < 2:
        raise SpecError(f"{here}.rows: needs two or more [height, half_width_left, half_width_right] rows")
    clean = []
    for i, row in enumerate(rows):
        if not isinstance(row, (list, tuple)) or len(row) not in (2, 3):
            raise SpecError(f"{here}.rows[{i}]: needs [height, left, right] (or [height, half_width])")
        h = _num(row[0], f"{here}.rows[{i}][0]")
        left = _num(row[1], f"{here}.rows[{i}][1]", 0.0)
        right = _num(row[2], f"{here}.rows[{i}][2]", 0.0) if len(row) == 3 else left
        clean.append((h, left, right))
    if len({r[0] for r in clean}) != len(clean):
        raise SpecError(f"{here}.rows: heights must differ")
    plane = str(o.get("plane", "xz")).lower()
    if plane not in PLANES:
        raise SpecError(f"{here}.plane: xz (front), xy (top) or yz (side)")
    smooth = int(_num(o.get("smooth", 8), f"{here}.smooth", 1.0))
    poly = outline_polygon(clean, smooth)
    span = float(np.max(poly.max(axis=0) - poly.min(axis=0)))
    cell = _num(o.get("cell", span / 600.0), f"{here}.cell", 1e-5)
    if span / cell > 4000:
        raise SpecError(f"{here}.cell: {cell:g} m makes a grid over 4000 cells wide; use a larger cell")
    c = _vec(o["c"], f"{here}.c") if "c" in o else np.zeros(3, F)
    return poly, Grid2D(poly, margin=max(span * 0.15, 0.05), cell=cell), PLANES[plane], c


# ------------------------------------------------------------------ building from JSON
PRIMS = ("sphere", "ellipsoid", "capsule", "cone", "box", "torus", "wedge", "chain", "plane", "profile", "rings")
OPS = ("union", "subtract", "intersect", "offset", "shell", "mirror", "grooves", "noise")
MASKS: list = []


def _vec(value, path, size=3):
    if not isinstance(value, (list, tuple)) or len(value) != size:
        raise SpecError(f"{path}: needs {size} numbers, got {value!r}")
    try:
        out = np.array([float(v) for v in value], dtype=F)
    except (TypeError, ValueError):
        raise SpecError(f"{path}: needs numbers, got {value!r}") from None
    if not np.all(np.isfinite(out)):
        raise SpecError(f"{path}: numbers must be finite")
    return out


def _num(value, path, minimum=None):
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise SpecError(f"{path}: needs a number, got {value!r}") from None
    if not math.isfinite(out) or (minimum is not None and out < minimum):
        raise SpecError(f"{path}: must be a finite number" + (f" >= {minimum:g}" if minimum is not None else ""))
    return out


def _opt(spec, key, path, default):
    return _num(spec[key], f"{path}.{key}") if key in spec else default


def _kind(spec, path):
    if not isinstance(spec, dict):
        raise SpecError(f"{path}: a node is an object such as {{\"sphere\": {{...}}}}, got {type(spec).__name__}")
    keys = [key for key in spec if key in PRIMS or key in OPS]
    if len(keys) != 1:
        raise SpecError(f"{path}: name exactly one node type of {', '.join(PRIMS + OPS)} (found {keys or 'none'})")
    return keys[0]


def build(spec, path="root") -> Node:
    """Node tree from its JSON form. Raises SpecError naming the failing node."""
    kind = _kind(spec, path)
    here = f"{path}.{kind}"
    body = spec[kind]
    node = _build(kind, body, spec, here)
    node.name = str(spec.get("name") or "")
    if "mask" in spec:
        mask = spec["mask"]
        if isinstance(mask, str):
            mask = {"name": mask}
        if not isinstance(mask, dict) or not str(mask.get("name") or "").strip():
            raise SpecError(f"{here}.mask: needs a name, or {{\"name\": n, \"falloff\": metres}}")
        name = str(mask["name"]).strip()
        if not name.replace("_", "").isalnum():
            raise SpecError(f"{here}.mask: {name!r} must be letters, digits and _ (it names a vertex attribute)")
        MASKS.append((name, node, _num(mask.get("falloff", 0.01), f"{here}.mask.falloff", 1e-6)))
    return node


def _build(kind, body, spec, here):
    if kind in PRIMS:
        if not isinstance(body, dict):
            raise SpecError(f"{here}: needs an object of options")
        return _prim(kind, body, here)
    k = _opt(spec, "k", here, 0.0)
    if k < 0:
        raise SpecError(f"{here}.k: must be >= 0")
    if kind in ("union", "subtract", "intersect"):
        if not isinstance(body, list) or not body:
            raise SpecError(f"{here}: needs a list of nodes")
        kids = [build(item, f"{here}[{i}]") for i, item in enumerate(body)]
        if kind == "union":
            for i, kid in enumerate(kids):
                if not bounded(kid.bounds):
                    raise SpecError(f"{here}[{i}]: an unbounded node (a plane) cannot be unioned; intersect it with a bounded node")
            return Union(kids, k)
        if kind == "subtract":
            if len(kids) < 2:
                raise SpecError(f"{here}: needs the base and at least one cutter")
            if not bounded(kids[0].bounds):
                raise SpecError(f"{here}[0]: the base must be bounded")
            for i, kid in enumerate(kids[1:], 1):
                if not bounded(kid.bounds):
                    raise SpecError(f"{here}[{i}]: a cutter must be bounded (an unbounded cutter is evaluated "
                                    "everywhere and carves the whole field); give a plane cut as intersect with bounds")
            return Sub(kids[0], kids[1:], k)
        bounds = None
        if "bounds" in spec:
            box = spec["bounds"]
            if not isinstance(box, list) or len(box) != 2:
                raise SpecError(f"{here}.bounds: needs [[lo x,y,z], [hi x,y,z]]")
            bounds = _b(_vec(box[0], f"{here}.bounds[0]"), _vec(box[1], f"{here}.bounds[1]"))
        node = Inter(kids, k, bounds)
        if not bounded(node.bounds):
            raise SpecError(f"{here}: intersecting only unbounded nodes needs explicit \"bounds\"")
        return node
    child = build(body, f"{here}")
    if kind == "noise":
        octaves = int(_num(spec.get("octaves", 4), f"{here}.octaves", 1.0))
        if octaves > 8:
            raise SpecError(f"{here}.octaves: 8 at most")
        return Noise(child, _num(spec.get("amp", 0.005), f"{here}.amp"), _num(spec.get("freq", 10.0), f"{here}.freq", 1e-6),
                     octaves, int(_num(spec.get("seed", 0), f"{here}.seed")))
    if kind == "offset":
        return Offset(child, _num(spec.get("t", 0.0), f"{here}.t"))
    if kind == "shell":
        t_out, t_in = _num(spec.get("out", 0.0), f"{here}.out"), _num(spec.get("in", -0.002), f"{here}.in")
        if t_in >= t_out:
            raise SpecError(f"{here}: \"in\" ({t_in:g}) must be below \"out\" ({t_out:g})")
        return Shell(child, t_out, t_in)
    if kind == "mirror":
        axis = str(spec.get("axis", "x")).lower()
        if axis not in ("x", "y", "z"):
            raise SpecError(f"{here}.axis: x, y or z")
        return Mirror(child, "xyz".index(axis), _num(spec.get("at", 0.0), f"{here}.at"))
    if kind == "grooves":
        if "base" not in spec:
            raise SpecError(f"{here}: needs \"base\", the field the shell was built on")
        base = build(spec["base"], f"{here}.base")
        cuts = []
        for i, cut in enumerate(spec.get("cuts") or []):
            if not isinstance(cut, dict):
                raise SpecError(f"{here}.cuts[{i}]: needs {{\"point\": [...], \"normal\": [...]}}")
            cuts.append((_vec(cut.get("point"), f"{here}.cuts[{i}].point"), _norm(_vec(cut.get("normal"), f"{here}.cuts[{i}].normal"))))
        return Grooves(child, base, _num(spec.get("out", 0.0), f"{here}.out"), cuts,
                       _num(spec.get("width", 0.0022), f"{here}.width", 0.0), _num(spec.get("depth", 0.0016), f"{here}.depth", 0.0))
    raise SpecError(f"{here}: unknown node")


def _prim(kind, o, here):
    if kind == "sphere":
        c, r = _vec(o.get("c"), f"{here}.c"), _num(o.get("r"), f"{here}.r", 0.0)
        return Prim(lambda P: sd_sphere(P, c, r), _b(c - r, c + r))
    if kind == "ellipsoid":
        c, r = _vec(o.get("c"), f"{here}.c"), _vec(o.get("r"), f"{here}.r")
        if np.any(r <= 0):
            raise SpecError(f"{here}.r: radii must be > 0")
        M = rotation(_vec(o["rot"], f"{here}.rot")) if "rot" in o else None
        m = float(np.max(r))
        return Prim(lambda P: sd_ellipsoid(P, c, r, M), _b(c - m, c + m))
    if kind == "capsule":
        a, b, r = _vec(o.get("a"), f"{here}.a"), _vec(o.get("b"), f"{here}.b"), _num(o.get("r"), f"{here}.r", 0.0)
        return Prim(lambda P: sd_capsule(P, a, b, r), _b(np.minimum(a, b) - r, np.maximum(a, b) + r))
    if kind == "cone":
        a, b = _vec(o.get("a"), f"{here}.a"), _vec(o.get("b"), f"{here}.b")
        ra, rb = _num(o.get("ra"), f"{here}.ra", 0.0), _num(o.get("rb"), f"{here}.rb", 0.0)
        m = max(ra, rb)
        return Prim(lambda P: sd_round_cone(P, a, b, ra, rb), _b(np.minimum(a, b) - m, np.maximum(a, b) + m))
    if kind == "box":
        c, half = _vec(o.get("c"), f"{here}.c"), _vec(o.get("half"), f"{here}.half")
        if np.any(half <= 0):
            raise SpecError(f"{here}.half: half sizes must be > 0")
        M = rotation(_vec(o["rot"], f"{here}.rot")) if "rot" in o else None
        rnd = _num(o.get("round", 0.0), f"{here}.round", 0.0)
        m = float(np.linalg.norm(half))
        return Prim(lambda P: sd_box(P, c, half, M, rnd), _b(c - m, c + m))
    if kind == "torus":
        c = _vec(o.get("c"), f"{here}.c")
        major, minor = _num(o.get("R"), f"{here}.R", 0.0), _num(o.get("r"), f"{here}.r", 0.0)
        M = rotation(_vec(o["rot"], f"{here}.rot")) if "rot" in o else None
        m = major + minor
        return Prim(lambda P: sd_torus(P, c, major, minor, M), _b(c - m, c + m))
    if kind == "wedge":
        a, b = _vec(o.get("a"), f"{here}.a"), _vec(o.get("b"), f"{here}.b")
        axis = b - a
        length = float(np.linalg.norm(axis))
        if length == 0:
            raise SpecError(f"{here}: a and b must differ (they are the crease's bottom line)")
        u = axis / F(length)
        opening = _vec(o.get("open"), f"{here}.open")
        n = opening - F(float(opening @ u)) * u
        if float(np.linalg.norm(n)) < 1e-6:
            raise SpecError(f"{here}.open: must point out of the surface, across the crease line")
        n = _norm(n)
        w = np.cross(u, n).astype(F)
        half = math.radians(_num(o.get("angle", 60.0), f"{here}.angle", 1.0) / 2.0)
        depth = _num(o.get("depth", 0.01), f"{here}.depth", 0.0)
        ch, sh = F(math.cos(half)), F(math.sin(half))

        def wedge(P):
            q = P - a
            t, y, x = q @ u, q @ n, q @ w
            return np.maximum.reduce([x * ch - y * sh, -x * ch - y * sh, y - F(depth),
                                      np.abs(t - F(length / 2)) - F(length / 2)]).astype(F)
        m = depth / max(float(ch), 1e-3)
        return Prim(wedge, _b(np.minimum(a, b) - m, np.maximum(a, b) + m))
    if kind == "chain":
        points, radii = o.get("points") or [], o.get("radii") or []
        if len(points) < 2 or len(radii) != len(points):
            raise SpecError(f"{here}: needs two or more points and one radius per point")
        pts = [_vec(p, f"{here}.points[{i}]") for i, p in enumerate(points)]
        rs = [_num(r, f"{here}.radii[{i}]", 0.0) for i, r in enumerate(radii)]
        segs = []
        for i in range(len(pts) - 1):
            a, b, ra, rb = pts[i], pts[i + 1], rs[i], rs[i + 1]
            m = max(ra, rb)
            segs.append(Prim(lambda P, a=a, b=b, ra=ra, rb=rb: sd_round_cone(P, a, b, ra, rb),
                             _b(np.minimum(a, b) - m, np.maximum(a, b) + m)))
        return Union(segs, _num(o.get("k", 0.0), f"{here}.k", 0.0))
    if kind == "profile":
        _, grid, axes, c = _profile_grid(o, here)
        return Profile(grid, axes, c, _num(o.get("depth", 0.1), f"{here}.depth", 0.0),
                       _num(o.get("round", 0.0), f"{here}.round", 0.0))
    if kind == "rings":
        prof = o.get("profile")
        if not isinstance(prof, dict):
            raise SpecError(f"{here}.profile: needs the profile options (rows, plane, c)")
        _, grid, axes, c = _profile_grid(prof, f"{here}.profile")
        offsets = o.get("offsets")
        if not isinstance(offsets, list) or not offsets:
            raise SpecError(f"{here}.offsets: needs a list of distances from the outline (+ outside)")
        rings = {"offsets": [_num(v, f"{here}.offsets[{i}]") for i, v in enumerate(offsets)],
                 "width": _num(o.get("width", 0.02), f"{here}.width", 1e-6),
                 "height": _num(o.get("height", 0.01), f"{here}.height", 1e-6),
                 "at": _num(o.get("at", 0.0), f"{here}.at")}
        return Profile(grid, axes, c, 0.0, 0.0, rings)
    if kind == "plane":
        point, normal = _vec(o.get("point"), f"{here}.point"), _norm(_vec(o.get("normal"), f"{here}.normal"))
        return Prim(lambda P: sd_plane(P, point, normal), UNBOUNDED)
    raise SpecError(f"{here}: unknown primitive")


class Hollow(Node):
    """Shell made in the field, not with Solidify: solid = max(outer, -(inner + wall)).

    `inner` is the cavity's source shape. Leave thin relief (hair strands, straps) out of it, or the
    cavity follows them and pokes through; do not crop it where the outer is cropped, so the cavity
    opens there (an open seat). Default: with open_below and a root of the form intersect[body, crop...]
    the uncropped body, else the root itself (a closed hollow, reported as a sealed void)."""

    def __init__(self, outer, inner, wall):
        self.outer, self.inner, self.wall = outer, inner, float(wall)
        self.bounds = outer.bounds

    def parts(self, P, blk):
        """(outer field, cavity field); the solid is their maximum."""
        d = self.outer.ev(P, blk)
        inner = d if self.inner is self.outer else self.inner.ev(P, blk)
        return d, -(inner + F(self.wall))

    def ev(self, P, blk):
        d, cavity = self.parts(P, blk)
        return np.maximum(d, cavity)


def build_spec(doc: dict) -> tuple[Node, dict]:
    """(root node, settings) from a whole sdf-sculpt document."""
    if not isinstance(doc, dict) or "root" not in doc:
        raise SpecError("the document needs a \"root\" node")
    MASKS.clear()
    root = build(doc["root"], "root")
    if not bounded(root.bounds):
        raise SpecError("root: the whole field must be bounded")
    names = [name for name, _, _ in MASKS]
    dupes = sorted({name for name in names if names.count(name) > 1})
    if dupes:
        raise SpecError(f"mask names must be unique: {', '.join(dupes)}")
    settings = {"hollow": None, "masks": list(MASKS)}
    hollow = doc.get("hollow")
    if hollow:
        if not isinstance(hollow, dict):
            raise SpecError("hollow: needs {\"wall\": metres, \"inner\": node (optional), \"open_below\": z (optional)}")
        wall = _num(hollow.get("wall"), "hollow.wall", 0.0)
        if wall <= 0:
            raise SpecError("hollow.wall: must be > 0")
        open_below = _num(hollow["open_below"], "hollow.open_below") if "open_below" in hollow else None
        if "inner" in hollow:
            inner, source = build(hollow["inner"], "hollow.inner"), "hollow.inner"
        elif open_below is not None and isinstance(root, Inter):
            # root = intersect[body, crop...]: hollow the uncropped body, so the cavity keeps the
            # body's own taper and breaks through the crop (an open seat with an even wall).
            inner, source = root.kids[0], "root.intersect[0] (uncropped body)"
        else:
            inner, source = root, "root"
        settings["hollow"] = {"wall": wall, "open_below": open_below, "inner": source}
        root = Hollow(root, inner, wall)
    return root, settings


# ------------------------------------------------------------------ mesher
def sample_blocks(node: Node, voxel: float, pad: float, block: int = 48, cliff_factor: float = 3.0):
    """Evaluate the field block by block. Yields nothing; returns (dense clipped field writer data).

    Returns dict: origin (bmin), dims, blocks [(ijk, clipped array)], stats with evaluated share,
    inside voxels and cliff clusters (neighbour voxels of opposite sign that differ by more than
    cliff_factor voxels: a discontinuous field, which meshes as cracks and slivers)."""
    t0 = time.time()
    bmin = node.bounds[0] - F(pad)
    bmax = node.bounds[1] + F(pad)
    n = np.ceil((bmax - bmin) / F(voxel)).astype(int) + 1
    band = F(2.5 * voxel)
    root_b = b_expand(node.bounds, float(band) * 2)
    blocks = []
    inside = evaluated = 0
    cliff_points = []
    cliff_total = 0
    threshold = F(cliff_factor * voxel)
    for i0 in range(0, n[0], block):
        for j0 in range(0, n[1], block):
            for k0 in range(0, n[2], block):
                # one voxel of overlap toward +ijk so the cliff scan sees the pairs across block faces
                i1, j1, k1 = min(n[0], i0 + block + 1), min(n[1], j0 + block + 1), min(n[2], k0 + block + 1)
                lo = bmin + np.array([i0, j0, k0], dtype=F) * F(voxel)
                hi = bmin + np.array([i1 - 1, j1 - 1, k1 - 1], dtype=F) * F(voxel)
                blk = (lo - band, hi + band)
                if not b_hit(root_b, blk):
                    continue
                xs = lo[0] + np.arange(i1 - i0, dtype=F) * F(voxel)
                ys = lo[1] + np.arange(j1 - j0, dtype=F) * F(voxel)
                zs = lo[2] + np.arange(k1 - k0, dtype=F) * F(voxel)
                X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
                P = np.stack([X.ravel(), Y.ravel(), Z.ravel()], axis=1).astype(F)
                d = node.ev(P, blk).reshape(X.shape).astype(F)
                core = d[: min(block, i1 - i0), : min(block, j1 - j0), : min(block, k1 - k0)]
                evaluated += core.size
                inside += int(np.count_nonzero(core < 0))
                for axis in range(3):
                    a = np.take(d, range(d.shape[axis] - 1), axis=axis)
                    b = np.take(d, range(1, d.shape[axis]), axis=axis)
                    bad = (np.abs(a - b) > threshold) & ((a < 0) != (b < 0))
                    if bad.any():
                        cliff_total += int(np.count_nonzero(bad))
                        idx = np.argwhere(bad)
                        cliff_points.append(lo + idx.astype(F) * F(voxel))
                clipped = np.clip(core, -band, band)
                if np.any(clipped < band):
                    blocks.append(((i0, j0, k0), np.ascontiguousarray(clipped)))
    total = int(n[0]) * int(n[1]) * int(n[2])
    clusters = []
    if cliff_points:
        pts = np.concatenate(cliff_points)
        keys = np.floor(pts / 0.03).astype(np.int64)
        uniq, counts = np.unique(keys, axis=0, return_counts=True)
        for idx in np.argsort(-counts)[:8]:
            clusters.append({"at_mm": [int(round((float(v) + 0.5) * 30)) for v in uniq[idx]], "count": int(counts[idx])})
    return {
        "origin": bmin, "dims": [int(v) for v in n], "band": float(band), "blocks": blocks,
        "stats": {"voxel_mm": round(voxel * 1000, 3), "grid": [int(v) for v in n],
                  "evaluated_share": round(evaluated / max(total, 1), 3), "inside_voxels": inside,
                  "cliff_pairs": cliff_total, "cliff_clusters": clusters,
                  "sample_seconds": round(time.time() - t0, 2)},
    }


def mesh_arrays(sampled: dict, voxel: float):
    """(vertex positions in metres, quads) of the zero level from sampled blocks, via OpenVDB."""
    import openvdb

    grid = openvdb.FloatGrid(sampled["band"])
    for ijk, arr in sampled["blocks"]:
        grid.copyFromArray(arr, ijk=ijk, tolerance=0.0)
    pts, quads = grid.convertToQuads(isovalue=0.0)
    pts = np.asarray(pts, dtype=np.float64)
    quads = np.asarray(quads, dtype=np.int64)
    world = np.asarray(sampled["origin"], dtype=np.float64)[None, :] + pts * float(voxel)
    return world, quads


def evaluate(node: Node, P: np.ndarray, chunk: int = 200_000) -> np.ndarray:
    """Field values at arbitrary points (no block culling beyond the whole bounds)."""
    P = np.asarray(P, dtype=F)
    out = np.empty(len(P), dtype=F)
    for s in range(0, len(P), chunk):
        part = P[s:s + chunk]
        blk = (part.min(axis=0), part.max(axis=0))
        out[s:s + chunk] = node.ev(part, blk)
    return out
