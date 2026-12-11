"""Shape fidelity against a reference photo, by numbers instead of by eye.

measure_profile(): per image row, the run of "subject" pixels around a centre column
gives a left and a right half width; rows become a profile table in metres
([height, left, right], heights up from the lowest measured row). The table feeds an
sdf-sculpt `profile` node directly.

compare(): the mesh's silhouette seen along the profile plane's normal (every
triangle projected and filled on a grid) against the polygon of the same table:
IoU (>= 0.80 PASS, >= 0.70 WARNING, else FAIL), mean and p90 edge error, and an
optional overlay PNG (mesh grey, reference outline red, disagreement orange/blue).

The photo stays wherever the operator keeps it; only the numbers are written.
Needs numpy and Pillow (Install.ps1 -WithImages).
"""
from __future__ import annotations

import importlib.util
import math
from pathlib import Path

from . import glb

IOU_PASS = 0.80
IOU_WARN = 0.70
MODES = ("red", "dark", "light", "alpha")


class FidelityError(ValueError):
    pass


def _deps():
    try:
        import numpy as np
        from PIL import Image
    except ImportError as exc:
        raise FidelityError("fidelity needs numpy and Pillow (Install.ps1 -WithImages, or pip install numpy pillow)") from exc
    return np, Image


def _sdf_field():
    """The outline maths shared with sdf-sculpt (pure numpy; loaded from the Blender script folder)."""
    path = Path(__file__).parent / "data" / "blender" / "sdf_field.py"
    spec = importlib.util.spec_from_file_location("assetforge_sdf_field", path)
    if spec is None or spec.loader is None:
        raise FidelityError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def subject_mask(rgb, mode: str, threshold: float):
    """Boolean mask of subject pixels: red = redness (r - g) above threshold (skin, flesh, red paint),
    dark/light = luminance below/above it, alpha = alpha above it (cut-outs)."""
    np, _ = _deps()
    a = rgb.astype(np.float32)
    if mode == "alpha":
        if a.shape[2] < 4:
            raise FidelityError("mode alpha needs an image with an alpha channel")
        return a[..., 3] > threshold
    lum = 0.2126 * a[..., 0] + 0.7152 * a[..., 1] + 0.0722 * a[..., 2]
    if mode == "red":
        return (a[..., 0] - a[..., 1]) > threshold
    if mode == "dark":
        return lum < threshold
    if mode == "light":
        return lum > threshold
    raise FidelityError(f"mode must be one of {', '.join(MODES)}")


def measure_profile(image: Path, scale: float, rows: tuple[int, int] | None = None, center: int | None = None,
                    mode: str = "red", threshold: float = 40.0, step: int = 4, plane: str = "xz") -> dict:
    """Profile table from a photo. `scale` = metres per pixel, `rows` = first and last image row of the
    subject (default: every row where the centre column is subject), `center` = the column the widths
    are measured from (default: the mask's mean column)."""
    np, Image = _deps()
    if scale <= 0 or not math.isfinite(scale):
        raise FidelityError("scale must be metres per pixel, > 0")
    with Image.open(image) as img:
        rgb = np.asarray(img.convert("RGBA" if mode == "alpha" else "RGB"))
    mask = subject_mask(rgb, mode, threshold)
    h, w = mask.shape
    if not mask.any():
        raise FidelityError(f"no subject pixels with mode {mode} at threshold {threshold:g}")
    cols = np.nonzero(mask.any(axis=0))[0]
    if center is None:
        center = int(round(float(np.nonzero(mask)[1].mean())))
    if not 0 <= center < w:
        raise FidelityError(f"center column {center} is outside the image (width {w})")
    first, last = rows if rows else (0, h - 1)
    first, last = max(0, int(first)), min(h - 1, int(last))
    if last <= first:
        raise FidelityError("rows: the last row must be below the first")
    out = []
    for y in range(first, last + 1, max(1, int(step))):
        line = mask[y]
        if not line[center]:
            continue
        left = center
        while left > 0 and line[left - 1]:
            left -= 1
        right = center
        while right < w - 1 and line[right + 1]:
            right += 1
        out.append((y, (center - left + 0.5) * scale, (right - center + 0.5) * scale))
    if len(out) < 2:
        raise FidelityError("fewer than two measured rows: check rows, center, mode and threshold")
    bottom = max(y for y, _, _ in out)
    table = [[round((bottom - y) * scale, 5), round(left, 5), round(right, 5)] for y, left, right in reversed(out)]
    return {"schema": 1, "source": Path(image).name, "image_size": [w, h], "mode": mode, "threshold": threshold,
            "metres_per_pixel": scale, "center_column": center, "image_rows": [first, last], "plane": plane,
            "rows": table, "height_m": table[-1][0], "max_width_m": round(max(r[1] + r[2] for r in table), 5),
            "subject_columns": [int(cols.min()), int(cols.max())]}


# glTF is Y-up with +Z toward the viewer; Blender's front view (-Y) looks at the XZ plane.
def _plane_coords(points, plane: str):
    np, _ = _deps()
    x, y, z = points[:, 0], points[:, 1], points[:, 2]
    if plane == "xz":      # Blender front: u = x, v = z (glTF y)
        return np.stack([x, y], axis=1)
    if plane == "yz":      # Blender side: u = y (glTF -z), v = z (glTF y)
        return np.stack([-z, y], axis=1)
    if plane == "xy":      # Blender top: u = x, v = y (glTF -z)
        return np.stack([x, -z], axis=1)
    raise FidelityError("plane must be xz, yz or xy")


def _matrix(node: dict):
    np, _ = _deps()
    if isinstance(node.get("matrix"), list) and len(node["matrix"]) == 16:
        return np.array(node["matrix"], dtype=np.float64).reshape(4, 4).T
    t = node.get("translation") or [0, 0, 0]
    qx, qy, qz, qw = node.get("rotation") or [0, 0, 0, 1]
    s = node.get("scale") or [1, 1, 1]
    r = np.array([[1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qz * qw), 2 * (qx * qz + qy * qw)],
                  [2 * (qx * qy + qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qx * qw)],
                  [2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy)]])
    m = np.eye(4)
    m[:3, :3] = r * np.array(s, dtype=np.float64)[None, :]
    m[:3, 3] = t
    return m


def world_triangles(path: Path):
    """Every triangle of the default scene in world space (n, 3, 3), rest pose, no morphs."""
    np, _ = _deps()
    doc, binary, _ = glb._parse(path)
    nodes = doc.get("nodes", [])
    scenes = doc.get("scenes") or [{"nodes": list(range(len(nodes)))}]
    roots = scenes[int(doc.get("scene", 0)) if doc.get("scenes") else 0].get("nodes") or []
    tris = []
    stack = [(int(i), np.eye(4)) for i in roots]
    seen = set()
    while stack:
        index, parent = stack.pop()
        if index in seen or not 0 <= index < len(nodes):
            continue
        seen.add(index)
        node = nodes[index]
        world = parent @ _matrix(node)
        mesh_ref = node.get("mesh")
        if isinstance(mesh_ref, int) and 0 <= mesh_ref < len(doc.get("meshes", [])):
            for primitive in doc["meshes"][mesh_ref].get("primitives", []):
                if primitive.get("mode", 4) != 4:
                    continue
                pos = glb._float_rows(doc, binary, (primitive.get("attributes") or {}).get("POSITION"))
                if pos is None:
                    continue
                if primitive.get("indices") is not None:
                    idx = glb._index_rows(doc, binary, primitive["indices"])
                    if idx is None or len(idx) % 3 or (len(idx) and int(idx.max()) >= len(pos)):
                        continue
                    faces = idx.reshape(-1, 3)
                else:
                    faces = np.arange(len(pos) - len(pos) % 3, dtype=np.int64).reshape(-1, 3)
                co = pos @ world[:3, :3].T + world[:3, 3]
                tris.append(co[faces])
        for child in node.get("children") or []:
            stack.append((int(child), world))
    if not tris:
        raise FidelityError(f"{Path(path).name} has no triangle mesh")
    return np.concatenate(tris)


def compare(mesh: Path, profile: dict, cell: float = 0.01, offset=(0.0, 0.0), overlay: Path | None = None) -> dict:
    """IoU and edge error of the mesh silhouette against the profile table. `offset` = (u, v) of the
    profile's origin in the mesh's plane coordinates (the `c` of the sdf profile node)."""
    np, Image = _deps()
    from PIL import ImageDraw

    rows = profile.get("rows")
    if not isinstance(rows, list) or len(rows) < 2:
        raise FidelityError("the profile needs two or more rows")
    plane = str(profile.get("plane") or "xz")
    field = _sdf_field()
    poly = field.outline_polygon([tuple(float(v) for v in (r if len(r) == 3 else (r[0], r[1], r[1]))) for r in rows],
                                 int(profile.get("smooth") or 8))
    poly = poly + np.asarray(offset, dtype=np.float64)[None, :]
    tris2 = _plane_coords(world_triangles(mesh).reshape(-1, 3), plane).reshape(-1, 3, 2)
    lo = np.minimum(tris2.reshape(-1, 2).min(axis=0), poly.min(axis=0)) - 4 * cell
    hi = np.maximum(tris2.reshape(-1, 2).max(axis=0), poly.max(axis=0)) + 4 * cell
    size = np.ceil((hi - lo) / cell).astype(int) + 1
    if size.max() > 8000:
        raise FidelityError(f"a {cell:g} m cell makes a {size[0]}x{size[1]} grid; use a larger cell")

    def pix(points):
        p = (points - lo) / cell
        return [(float(u), float(size[1] - 1 - v)) for u, v in p]

    mesh_img = Image.new("1", (int(size[0]), int(size[1])), 0)
    draw = ImageDraw.Draw(mesh_img)
    for tri in tris2:
        draw.polygon(pix(tri), fill=1)
    ref_img = Image.new("1", (int(size[0]), int(size[1])), 0)
    ImageDraw.Draw(ref_img).polygon(pix(poly), fill=1)
    m = np.asarray(mesh_img, dtype=bool)
    r = np.asarray(ref_img, dtype=bool)
    inter, union = int(np.count_nonzero(m & r)), int(np.count_nonzero(m | r))
    iou = inter / union if union else 0.0
    # Edge error: distance from each mesh-silhouette boundary cell to the reference outline.
    edge = m & ~(np.roll(m, 1, 0) & np.roll(m, -1, 0) & np.roll(m, 1, 1) & np.roll(m, -1, 1))
    ys, xs = np.nonzero(edge)
    pts = np.stack([lo[0] + xs * cell, lo[1] + (size[1] - 1 - ys) * cell], axis=1)
    if len(pts) > 20000:
        pts = pts[np.linspace(0, len(pts) - 1, 20000).astype(int)]
    err = np.abs(field.polygon_sdf(pts, poly)) if len(pts) else np.zeros(1)
    status = "PASS" if iou >= IOU_PASS else "WARNING" if iou >= IOU_WARN else "FAIL"
    result = {"schema": 1, "id": "FIDELITY-IOU", "status": status, "iou": round(iou, 4), "cell_m": cell,
              "plane": plane, "mean_edge_error_m": round(float(err.mean()), 4),
              "p90_edge_error_m": round(float(np.percentile(err, 90)), 4),
              "mesh_area_m2": round(float(m.sum()) * cell * cell, 4), "reference_area_m2": round(float(r.sum()) * cell * cell, 4),
              "thresholds": {"pass": IOU_PASS, "warning": IOU_WARN}}
    if overlay is not None:
        rgb = np.full(m.shape + (3,), 255, np.uint8)
        rgb[m & r] = (150, 150, 150)
        rgb[m & ~r] = (240, 140, 30)   # mesh where the reference is not: too wide
        rgb[~m & r] = (60, 120, 230)   # reference where the mesh is not: too thin
        out = Image.fromarray(rgb)
        ImageDraw.Draw(out).line(pix(np.vstack([poly, poly[:1]])), fill=(220, 30, 30), width=2)
        Path(overlay).parent.mkdir(parents=True, exist_ok=True)
        out.save(overlay)
        result["overlay"] = str(overlay)
    result["detail"] = (f"silhouette IoU {iou:.3f} ({status}; pass >= {IOU_PASS}, warn >= {IOU_WARN}); edge error mean "
                        f"{result['mean_edge_error_m'] * 100:.1f} cm, p90 {result['p90_edge_error_m'] * 100:.1f} cm")
    return result
