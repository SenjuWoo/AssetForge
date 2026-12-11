"""3D-print checks on a .blend, STL, OBJ, PLY or GLB (meshkit.print_report per mesh object).

blender -b [FILE.blend] --factory-startup? --python print_qa.py -- [--input=MESH] [--objects=A,B]
    [--rim-below=Z] [--rim-margin=M] [--voxel=V]

Unlike a triangle-capped QA pass, every check runs at any size. The last stdout
line is `PRINTQA {json}`.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bpy  # noqa: E402

import afblender  # noqa: E402

import meshkit  # noqa: E402

PREFIX = "PRINTQA "


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--input", default="")
    p.add_argument("--objects", default="")
    p.add_argument("--rim-below", default="")
    p.add_argument("--rim-margin", default="")
    p.add_argument("--voxel", type=float, default=0.0)
    p.add_argument("--expect-genus", default="")
    return p.parse_args(argv)


def _import(path: str) -> None:
    suffix = os.path.splitext(path)[1].lower()
    if suffix in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif suffix == ".stl":
        bpy.ops.wm.stl_import(filepath=path)
    elif suffix == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    elif suffix == ".ply":
        bpy.ops.wm.ply_import(filepath=path)
    else:
        raise ValueError(f"{suffix or 'this file'} cannot be print-checked; use .blend, .stl, .obj, .ply or .glb")


def main() -> dict:
    a = _args()
    if a.input:
        afblender.empty_scene()
        _import(a.input)
    wanted = [name.strip() for name in a.objects.split(",") if name.strip()]
    if wanted:
        missing = [name for name in wanted if name not in bpy.data.objects]
        if missing:
            raise ValueError(f"no object named {', '.join(missing)}")
        objects = [bpy.data.objects[name] for name in wanted]
    else:
        objects = [ob for ob in bpy.context.scene.objects if ob.type == "MESH" and ob.visible_get()]
    objects = [ob for ob in objects if ob.type == "MESH"]
    if not objects:
        raise ValueError("no visible mesh object to check")
    rim = float(a.rim_below) if a.rim_below not in ("", None) else None
    margin = float(a.rim_margin) if a.rim_margin not in ("", None) else None
    genus = int(a.expect_genus) if str(a.expect_genus).strip() else None
    reports = []
    for ob in objects:
        me = meshkit.world_mesh(ob)
        # sdf-sculpt stores the open rim and voxel size on the object; the command line wins.
        own_rim = rim if rim is not None else ob.get("af_rim_below")
        own_margin = margin if margin is not None else ob.get("af_rim_margin")
        own_voxel = a.voxel or ob.get("af_voxel") or None
        try:
            reports.append(meshkit.print_report(me, ob.name, rim_below=None if own_rim is None else float(own_rim),
                                                voxel=None if own_voxel is None else float(own_voxel),
                                                rim_margin=None if own_margin is None else float(own_margin),
                                                expect_genus=genus))
        finally:
            bpy.data.meshes.remove(me)
    worst = "FAIL" if any(r["status"] == "FAIL" for r in reports) else (
        "WARNING" if any(r["status"] == "WARNING" for r in reports) else "PASS")
    return {"ok": True, "status": worst, "objects": reports}


if __name__ == "__main__":
    try:
        result = main()
    except Exception as exc:
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()[-3000:]}
    print(PREFIX + json.dumps(result, default=str), flush=True)
    if not result.get("ok"):
        os._exit(1)
