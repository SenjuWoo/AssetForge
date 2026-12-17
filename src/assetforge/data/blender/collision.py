"""Add convex collision hulls to a GLB, named for Godot's import hints.

Runs inside Blender. For every mesh object a convex hull of its evaluated
world-space vertices becomes a new object `<name>-convcolonly` at the scene
root (Godot's importer turns that into a StaticBody3D with a
ConvexPolygonShape3D and drops the hull's own mesh). `--mode single` makes one
hull for the whole asset instead. A hull above `--max-verts` points is reduced
(collapse decimate, then hulled again) so physics engines keep it cheap; Jolt
and Godot accept up to 255 hull points. The visual meshes, materials and
animations are exported unchanged.

    blender -b --factory-startup -P collision.py -- --input in.glb --out out.glb
            [--mode per-mesh|single] [--max-verts 64]

The last report line is `COLLISION {json}`.
"""

import argparse
import json
import os
import sys
import traceback

import bmesh
import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import afblender  # noqa: E402

PREFIX = "COLLISION "
SUFFIX = "-convcolonly"
HINTS = ("-col", "-convcol", "-colonly", "-convcolonly", "-rigid", "-navmesh")


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--input", default="")
    p.add_argument("--out", required=True)
    p.add_argument("--mode", default="per-mesh", choices=("per-mesh", "single"))
    p.add_argument("--max-verts", type=int, default=64)
    return p.parse_args(argv)


def _world_points(ob, depsgraph):
    evaluated = ob.evaluated_get(depsgraph)
    me = evaluated.to_mesh()
    try:
        return [ob.matrix_world @ v.co for v in me.vertices]
    finally:
        evaluated.to_mesh_clear()


def _hull_mesh(points, name, max_verts):
    bm = bmesh.new()
    for co in points:
        bm.verts.new(co)
    bm.verts.ensure_lookup_table()
    result = bmesh.ops.convex_hull(bm, input=bm.verts, use_existing_faces=False)
    # convex_hull leaves interior points unused: drop them.
    unused = [v for v in result.get("geom_interior", []) if isinstance(v, bmesh.types.BMVert)]
    unused += [v for v in result.get("geom_unused", []) if isinstance(v, bmesh.types.BMVert)]
    if unused:
        bmesh.ops.delete(bm, geom=list(set(unused)), context="VERTS")
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    reduced = False
    if len(me.vertices) > max_verts:
        mod = ob.modifiers.new("reduce", "DECIMATE")
        mod.ratio = max(0.01, max_verts / len(me.vertices) * 0.9)
        bpy.context.view_layer.update()
        depsgraph = bpy.context.evaluated_depsgraph_get()
        points = [v.co.copy() for v in ob.evaluated_get(depsgraph).to_mesh().vertices]
        ob.evaluated_get(depsgraph).to_mesh_clear()
        ob.modifiers.remove(mod)
        bm = bmesh.new()
        for co in points:
            bm.verts.new(co)
        bmesh.ops.convex_hull(bm, input=bm.verts, use_existing_faces=False)
        loose = [v for v in bm.verts if not v.link_faces]
        if loose:
            bmesh.ops.delete(bm, geom=loose, context="VERTS")
        bm.to_mesh(me)
        bm.free()
        reduced = True
    bm = bmesh.new()
    bm.from_mesh(me)
    volume = abs(bm.calc_volume())
    bm.free()
    return ob, {"name": name, "points": len(me.vertices), "faces": len(me.polygons), "volume": round(volume, 6),
                "reduced": reduced}


def main() -> dict:
    a = _args()
    if a.input:
        afblender.empty_scene()
        bpy.ops.import_scene.gltf(filepath=a.input)
    meshes = [ob for ob in bpy.context.scene.objects
              if ob.type == "MESH" and not any(ob.name.lower().endswith(hint) for hint in HINTS)]
    existing = [ob.name for ob in bpy.context.scene.objects if any(ob.name.lower().endswith(hint) for hint in HINTS)]
    if not meshes:
        raise ValueError("the file has no mesh to build collision for")
    depsgraph = bpy.context.evaluated_depsgraph_get()
    hulls = []
    skipped = []
    source_points = 0
    if a.mode == "single":
        points = []
        for ob in meshes:
            points += _world_points(ob, depsgraph)
        source_points = len(points)
        base = meshes[0].name if len(meshes) == 1 else "Collision"
        _, info = _hull_mesh(points, base + SUFFIX, a.max_verts)
        hulls.append(info)
    else:
        for ob in meshes:
            points = _world_points(ob, depsgraph)
            source_points += len(points)
            if len(points) < 4:
                skipped.append(ob.name)
                continue
            _, info = _hull_mesh(points, ob.name + SUFFIX, a.max_verts)
            info["source"] = ob.name
            hulls.append(info)
    if not hulls:
        raise ValueError("no mesh had enough points for a hull")
    flat = [h["name"] for h in hulls if h["faces"] < 4 or h["volume"] <= 0]
    over = [h["name"] for h in hulls if h["points"] > a.max_verts]
    exported = afblender.gltf_export(os.path.abspath(a.out), export_format="GLB", use_selection=False,
                                     **afblender.ANIMATED_EXPORT)
    return {"ok": True, "mode": a.mode, "meshes": len(meshes), "source_points": source_points, "hulls": hulls,
            "flat_hulls": flat, "over_cap": over, "skipped": skipped, "existing_hints": existing, "out": a.out, **exported}


if __name__ == "__main__":
    try:
        result = main()
    except Exception as exc:
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()[-3000:]}
    print(PREFIX + json.dumps(result, default=str), flush=True)
    if not result.get("ok"):
        os._exit(1)
