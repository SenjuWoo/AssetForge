"""How far a game mesh's shading is from the mesh it was made from (check MESH-DETAIL).

Random points on the game mesh; at each one the angle between the normal an engine shades with
(vertex normals, plus the normal map when there is one) and the normal of the nearest point on the
source. A picture shows this as lost folds, straps and edges; the triangle count does not.
"""
from __future__ import annotations

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def _corners(ob):
    me = ob.data
    me.calc_loop_triangles()
    count = len(me.loop_triangles)
    world = np.array(ob.matrix_world)
    co = np.empty(len(me.vertices) * 3, "f4")
    me.vertices.foreach_get("co", co)
    verts = np.empty(count * 3, "i4")
    me.loop_triangles.foreach_get("vertices", verts)
    loops = np.empty(count * 3, "i4")
    me.loop_triangles.foreach_get("loops", loops)
    normals = np.empty(len(me.loops) * 3, "f4")
    me.corner_normals.foreach_get("vector", normals)
    turn = np.linalg.inv(world[:3, :3])     # row vectors: the inverse transpose, transposed
    return (co.reshape(-1, 3) @ world[:3, :3].T + world[:3, 3], verts.reshape(-1, 3), loops.reshape(-1, 3),
            _unit(normals.reshape(-1, 3) @ turn))


def _unit(rows):
    return rows / np.maximum(np.linalg.norm(rows, axis=1, keepdims=True), 1e-12)


def deviation(source, game, normal_image=None, points: int = 12000) -> dict | None:
    """Degrees between both shadings: median, p90 and the share over 20. None when nothing was measurable."""
    sv, st, sl, sn = _corners(source)
    gv, gt, gl, gn = _corners(game)
    if not len(st) or not len(gt):
        return None
    a, b, c = (gv[gt[:, i]] for i in range(3))
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    if area.sum() <= 0:
        return None
    rng = np.random.default_rng(7)
    pick = rng.choice(len(gt), points, p=area / area.sum())
    r1, r2 = np.sqrt(rng.random(points)), rng.random(points)
    share = np.stack([1 - r1, r1 * (1 - r2), r1 * r2], 1)[:, :, None]
    where = (share * gv[gt[pick]]).sum(1)
    shaded = _unit((share * gn[gl[pick]]).sum(1))
    if normal_image is not None:
        me = game.data
        me.calc_tangents(uvmap=me.uv_layers[0].name)
        tangent = np.empty(len(me.loops) * 3, "f4")
        me.loops.foreach_get("tangent", tangent)
        sign = np.empty(len(me.loops), "f4")
        me.loops.foreach_get("bitangent_sign", sign)
        uv = np.empty(len(me.loops) * 2, "f4")
        me.uv_layers[0].data.foreach_get("uv", uv)
        width, height = normal_image.size
        pixels = np.empty(width * height * 4, "f4")
        normal_image.pixels.foreach_get(pixels)
        across = (share * tangent.reshape(-1, 3)[gl[pick]]).sum(1)
        up = np.cross(shaded, across) * sign[gl[pick][:, 0]][:, None]
        at = (share * uv.reshape(-1, 2)[gl[pick]]).sum(1)
        x = np.clip((at[:, 0] * width).astype(int), 0, width - 1)
        y = np.clip((at[:, 1] * height).astype(int), 0, height - 1)
        texel = pixels.reshape(height, width, 4)[y, x, :3] * 2 - 1
        shaded = _unit(across * texel[:, :1] + up * texel[:, 1:2] + shaded * texel[:, 2:3])
        me.free_tangents()
    tree = BVHTree.FromPolygons(sv.tolist(), st.tolist(), all_triangles=True)
    angles = []
    for point, normal in zip(where, shaded):
        hit, _, face, _ = tree.find_nearest(Vector(point))
        if hit is None:
            continue
        p0, p1, p2 = sv[st[face]]
        e0, e1, e2 = p1 - p0, p2 - p0, np.array(hit) - p0
        d00, d01, d11, d20, d21 = e0 @ e0, e0 @ e1, e1 @ e1, e2 @ e0, e2 @ e1
        den = d00 * d11 - d01 * d01
        if abs(den) < 1e-20:
            continue
        v, w = (d11 * d20 - d01 * d21) / den, (d00 * d21 - d01 * d20) / den
        n0, n1, n2 = sn[sl[face]]
        there = (1 - v - w) * n0 + v * n1 + w * n2
        length = np.linalg.norm(there)
        if length < 1e-9:
            continue
        cosine = float(np.clip(there @ normal / length, -1, 1))
        if cosine > -0.5:       # the far side of a thin wall is another surface
            angles.append(np.degrees(np.arccos(cosine)))
    if len(angles) < points // 10:
        return None
    return {"median_deg": round(float(np.median(angles)), 1), "p90_deg": round(float(np.percentile(angles, 90)), 1),
            "over_20_pct": round(100 * float((np.array(angles) > 20).mean()), 1), "points": len(angles)}
