"""Mesh helpers shared by AssetForge's Blender scripts (print QA, SDF sculpt).

Everything works on numpy arrays read with foreach_get, so a 1M-triangle
print shell is checked in seconds and no triangle cap skips a check: a count
over a cap is reported, never a reason to pass silently.
"""
from __future__ import annotations

import bpy
import numpy as np


# ------------------------------------------------------------------ arrays
def arrays(me) -> dict:
    """Vertex positions, edges, loop triangles and per-polygon first vertex of a mesh datablock."""
    me.calc_loop_triangles()
    nv, ne, nt, nf = len(me.vertices), len(me.edges), len(me.loop_triangles), len(me.polygons)
    co = np.empty(nv * 3, np.float64)
    me.vertices.foreach_get("co", co)
    edges = np.empty(ne * 2, np.int64)
    me.edges.foreach_get("vertices", edges)
    tris = np.empty(nt * 3, np.int64)
    me.loop_triangles.foreach_get("vertices", tris)
    loop_start = np.empty(nf, np.int64)
    me.polygons.foreach_get("loop_start", loop_start)
    loop_vert = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("vertex_index", loop_vert)
    loop_edge = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("edge_index", loop_edge)
    return {
        "co": co.reshape(-1, 3), "edges": edges.reshape(-1, 2), "tris": tris.reshape(-1, 3),
        "poly_first": loop_vert[loop_start] if nf else np.empty(0, np.int64),
        "loop_edge": loop_edge, "nv": nv, "ne": ne, "nf": nf,
    }


def islands(nv: int, edges: np.ndarray) -> tuple[np.ndarray, int]:
    """Connected component id per vertex (0..n-1) and the count: hook-and-jump union-find in numpy."""
    if nv == 0:
        return np.empty(0, np.int64), 0
    lab = np.arange(nv, dtype=np.int64)
    if len(edges):
        e0, e1 = edges[:, 0], edges[:, 1]
        while True:
            a, b = lab[e0], lab[e1]
            low = np.minimum(a, b)
            new = lab.copy()
            np.minimum.at(new, a, low)
            np.minimum.at(new, b, low)
            while True:
                jumped = new[new]
                if np.array_equal(jumped, new):
                    break
                new = jumped
            if np.array_equal(new, lab):
                break
            lab = new
    roots, ids = np.unique(lab, return_inverse=True)
    return ids.astype(np.int64), int(len(roots))


def tri_volumes(co: np.ndarray, tris: np.ndarray) -> np.ndarray:
    t = co[tris]
    return np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])) / 6.0


def taubin(co: np.ndarray, edges: np.ndarray, iterations: int = 4, lam: float = 0.5, mu: float = -0.53,
           pin: np.ndarray | None = None) -> np.ndarray:
    """Taubin smoothing: a shrink and an inflate step per iteration, so the volume stays put
    while voxel stair-steps flatten out."""
    co = co.copy()
    nv = len(co)
    if iterations <= 0 or not len(edges):
        return co
    deg = np.bincount(edges.ravel(), minlength=nv).astype(np.float64)
    deg[deg == 0] = 1.0
    free = np.ones(nv, bool) if pin is None else ~pin
    for _ in range(int(iterations)):
        for factor in (lam, mu):
            acc = np.zeros_like(co)
            np.add.at(acc, edges[:, 0], co[edges[:, 1]])
            np.add.at(acc, edges[:, 1], co[edges[:, 0]])
            delta = acc / deg[:, None] - co
            co[free] += factor * delta[free]
    return co


def new_mesh_object(name: str, co: np.ndarray, faces: np.ndarray, sides: int, collection=None):
    """A mesh object from vertex positions and fixed-size faces (3 or 4 corners)."""
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(co))
    me.vertices.foreach_set("co", np.ascontiguousarray(co, dtype=np.float32).ravel())
    me.loops.add(faces.size)
    me.loops.foreach_set("vertex_index", np.ascontiguousarray(faces, dtype=np.int32).ravel())
    me.polygons.add(len(faces))
    me.polygons.foreach_set("loop_start", (np.arange(len(faces)) * sides).astype(np.int32))
    me.update(calc_edges=True)
    me.validate()
    ob = bpy.data.objects.new(name, me)
    (collection or bpy.context.scene.collection).objects.link(ob)
    return ob


def set_positions(me, co: np.ndarray) -> None:
    me.vertices.foreach_set("co", np.ascontiguousarray(co, dtype=np.float32).ravel())
    me.update()


def delete_vertices(me, mask: np.ndarray) -> None:
    """Delete the vertices where mask is True (and every face using them)."""
    import bmesh

    if not mask.any():
        return
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.verts[int(i)] for i in np.nonzero(mask)[0]], context="VERTS")
    bm.to_mesh(me)
    bm.free()
    me.update()


def keep_largest(me, max_share: float = 0.02) -> dict:
    """Remove islands smaller than `max_share` of the largest island's volume: sealed micro-voids,
    specks and slivers. A bigger island stays and is reported by print_report: a large sealed void
    is a modelling error to fix (deleting it would turn an intended hollow solid), and a big second
    part may be intended. Returns what was removed."""
    data = arrays(me)
    labels, count = islands(data["nv"], data["edges"])
    if count <= 1:
        return {"removed": 0, "removed_volumes_cm3": []}
    vol = np.bincount(labels[data["tris"][:, 0]], weights=tri_volumes(data["co"], data["tris"]), minlength=count)
    main = float(np.max(np.abs(vol)))
    small = np.abs(vol) < main * max_share
    removed = sorted((round(float(v) * 1e6, 3) for v in vol[small]), key=abs, reverse=True)
    delete_vertices(me, small[labels])
    return {"removed": int(np.count_nonzero(small)), "removed_volumes_cm3": removed[:12],
            "kept_islands": int(count - np.count_nonzero(small))}


def set_smooth(me) -> None:
    me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), bool))
    me.update()


def world_mesh(ob):
    """An evaluated, world-space copy of an object's mesh (modifiers applied). The caller removes it."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(depsgraph), preserve_all_data_layers=True,
                                         depsgraph=depsgraph)
    me.transform(ob.matrix_world)
    return me


# ------------------------------------------------------------------ print QA
def _cells(points: np.ndarray, size: float = 0.03, top: int = 6) -> list[dict]:
    """Group points into `size` cubes; the busiest cells with their centre in millimetres."""
    if not len(points):
        return []
    keys = np.floor(points / size).astype(np.int64)
    uniq, counts = np.unique(keys, axis=0, return_counts=True)
    order = np.argsort(-counts)[:top]
    return [{"at_mm": [int(round((float(c) + 0.5) * size * 1000)) for c in uniq[i]], "count": int(counts[i])}
            for i in order]


def print_report(me, name: str = "", rim_below: float | None = None, voxel: float | None = None,
                 rim_margin: float | None = None, expect_genus: int | None = None) -> dict:
    """3D-print checks on one world-space mesh. Each check is PASS/WARNING/FAIL/NOT_TESTED with a detail.

    - watertight: no boundary and no non-manifold edges
    - sealed voids: an island with negative volume that sits inside another island is a closed
      cavity (a primitive subtracted entirely inside the body), not "flip the normals"
    - inverted: a negative island that is not inside anything has inward normals
    - islands: separate solids and specks under 1% of the main volume
    - genus: handles per closed island (an intended loop, or a pin-hole through a wall); with
      `expect_genus` an island of another genus FAILs (an unintended tunnel renders as a see-through hole)
    - wall holes: with an `inner_wall` point attribute (1 = cavity side), an edge joining an inner-wall
      vertex to an outer-skin vertex is a hole through the wall, except at the open rim: below
      `rim_below` + `rim_margin` (default three voxels; smoothing rounds the rim over a few voxels)
    """
    data = arrays(me)
    co, tris, edges = data["co"], data["tris"], data["edges"]
    checks: list[dict] = []
    facts = {"vertices": data["nv"], "edges": data["ne"], "faces": data["nf"], "triangles": int(len(tris))}
    if not len(tris):
        checks.append({"id": "PRINT-MESH", "status": "FAIL", "detail": f"{name or 'mesh'} has no faces"})
        return {"name": name, "facts": facts, "checks": checks, "status": "FAIL"}

    # Edge use: 1 face = boundary (an open hole), more than 2 = non-manifold, 0 = loose wire.
    use = np.bincount(data["loop_edge"], minlength=data["ne"])
    boundary = int(np.count_nonzero(use == 1))
    nonmanifold = int(np.count_nonzero(use > 2))
    wire = int(np.count_nonzero(use == 0))
    where = _cells(co[edges[(use == 1) | (use > 2)].ravel()]) if boundary or nonmanifold else []
    checks.append({"id": "PRINT-WATERTIGHT", "status": "PASS" if not (boundary or nonmanifold or wire) else "FAIL",
                   "detail": f"boundary edges {boundary}, non-manifold edges {nonmanifold}, loose edges {wire}"
                             + (f"; worst cells {where}" if where else "")})

    labels, count = islands(data["nv"], edges)
    volumes = np.bincount(labels[tris[:, 0]], weights=tri_volumes(co, tris), minlength=count)
    lo = np.full((count, 3), np.inf)
    hi = np.full((count, 3), -np.inf)
    np.minimum.at(lo, labels, co)
    np.maximum.at(hi, labels, co)
    positive = [i for i in range(count) if volumes[i] > 0]
    voids, inverted = [], []
    for i in range(count):
        if volumes[i] >= 0:
            continue
        inside = any(np.all(lo[j] <= lo[i]) and np.all(hi[i] <= hi[j]) for j in positive)
        (voids if inside else inverted).append(i)
    facts["islands"] = count
    facts["volume_cm3"] = round(float(volumes.sum()) * 1e6, 3)
    checks.append({"id": "PRINT-VOIDS", "status": "FAIL" if voids else "PASS",
                   "detail": (f"{len(voids)} sealed void(s): closed cavities inside the solid (a cutter placed fully "
                              "inside the body); a printer fills or traps them. Volumes cm3: "
                              + ", ".join(f"{volumes[i] * 1e6:.3f}" for i in voids[:8])
                              + "; centres mm: " + ", ".join(str([int(round(v * 1000)) for v in (lo[i] + hi[i]) / 2])
                                                            for i in voids[:4]))
                   if voids else "no sealed internal cavities"})
    checks.append({"id": "PRINT-NORMALS", "status": "FAIL" if inverted else "PASS",
                   "detail": f"{len(inverted)} island(s) with inward normals (negative volume, not inside another part)"
                   if inverted else "every island encloses positive volume (outward normals)"})
    main = float(max((volumes[i] for i in positive), default=0.0))
    specks = [i for i in positive if main > 0 and volumes[i] < main * 0.01]
    parts = len(positive)
    status = "PASS" if parts <= 1 and not specks else "WARNING"
    detail = f"{parts} solid part(s)"
    if specks:
        detail += (f"; {len(specks)} speck(s) under 1% of the main volume (slivers or loose bits; keep_largest "
                   "or a cleanup removes them)")
    if parts > 1:
        detail += "; volumes cm3: " + ", ".join(f"{volumes[i] * 1e6:.2f}" for i in sorted(positive, key=lambda k: -volumes[k])[:8])
    checks.append({"id": "PRINT-ISLANDS", "status": status, "detail": detail})

    if boundary == 0 and nonmanifold == 0:
        v_i = np.bincount(labels, minlength=count)
        e_i = np.bincount(labels[edges[:, 0]], minlength=count)
        f_i = np.bincount(labels[data["poly_first"]], minlength=count)
        euler = [int(v_i[i] - e_i[i] + f_i[i]) for i in range(count)]
        genus = [(2 - e) // 2 for e in euler]
        handles = int(sum(g for g in genus if g > 0))
        facts["genus"] = genus[:16]
        facts["euler"] = euler[:16]
        if expect_genus is not None:
            wrong = [g for g in genus if g != expect_genus]
            checks.append({"id": "PRINT-GENUS", "status": "FAIL" if wrong else "PASS",
                           "detail": (f"expected genus {expect_genus} per closed island, found {wrong[:8]}: an extra handle "
                                      "is a tunnel through the surface (a ridge arching over a hollow shows as a "
                                      "see-through hole), a missing one a closed opening") if wrong else
                                     f"every closed island has genus {expect_genus} (euler {euler[:8]})"})
        else:
            checks.append({"id": "PRINT-GENUS", "status": "WARNING" if handles else "PASS",
                           "detail": f"{handles} handle(s) through the solid (genus {genus[:8]}): intended loops (a "
                                     "hand on a hip, a ring) or pin-holes through a thin wall; check each, or state "
                                     "the intended genus with expect_genus" if handles else
                                     "no handles (sphere topology per island)"})
    else:
        checks.append({"id": "PRINT-GENUS", "status": "NOT_TESTED", "detail": "the mesh is not closed, so its genus is undefined"})

    attr = me.attributes.get("inner_wall")
    if attr is None or attr.domain != "POINT":
        checks.append({"id": "PRINT-WALL-HOLES", "status": "NOT_TESTED",
                       "detail": "no inner_wall point attribute (sdf-sculpt hollow shells carry one)"})
    else:
        tag = np.empty(data["nv"], np.float32)
        attr.data.foreach_get("value", tag)
        side = tag > 0.5
        mixed = edges[side[edges[:, 0]] != side[edges[:, 1]]]
        if rim_below is not None and len(mixed):
            margin = rim_margin if rim_margin is not None else 3.0 * (voxel or 0.002)
            mixed = mixed[np.minimum(co[mixed[:, 0], 2], co[mixed[:, 1], 2]) > rim_below + margin]
        cells = _cells(co[mixed.ravel()]) if len(mixed) else []
        checks.append({"id": "PRINT-WALL-HOLES", "status": "FAIL" if len(mixed) else "PASS",
                       "detail": (f"{len(mixed)} edge(s) join the cavity wall to the outer skin"
                                  + (" away from the open rim" if rim_below is not None else "")
                                  + f": holes through the wall at {cells}"
                                  + ("" if rim_below is not None else
                                     "; an intended opening (an open seat) is told apart with rim_below=<height>"))
                       if len(mixed) else
                                 ("no holes through the wall" + (" above the open rim" if rim_below is not None else ""))})

    if len(tris):
        t = co[tris]
        area = np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1) * 0.5
        degenerate = int(np.count_nonzero(area < 1e-12))
        checks.append({"id": "PRINT-DEGENERATE", "status": "WARNING" if degenerate else "PASS",
                       "detail": f"{degenerate} zero-area triangle(s)" if degenerate else "no zero-area triangles"})
    size = (co.max(axis=0) - co.min(axis=0)) if len(co) else np.zeros(3)
    facts["size_mm"] = [round(float(v) * 1000, 1) for v in size]
    worst = "FAIL" if any(c["status"] == "FAIL" for c in checks) else (
        "WARNING" if any(c["status"] == "WARNING" for c in checks) else "PASS")
    return {"name": name, "facts": facts, "checks": checks, "status": worst}
