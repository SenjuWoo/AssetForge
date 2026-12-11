"""Clay renders of a model from several views (a form-review sheet).

blender -b [FILE.blend] --python clay_sheet.py -- [--input=MESH] --out-dir=DIR
    [--views=front,q34,side,back,closeup] [--samples=48] [--width=600] [--height=800]
    [--closeup=0.82] [--objects=A,B] [--keep-materials] [--front=-y]

Cycles on the GPU with denoising, a matte clay override and three area lights.
`closeup` frames the top part of the model (the head of a figure) at the given
height fraction. The last stdout line is `CLAYSHEET {json}`; the montage with
the reference picture is assembled by AssetForge.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bpy  # noqa: E402

import afblender  # noqa: E402

import claykit  # noqa: E402

PREFIX = "CLAYSHEET "


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--input", default="")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--views", default="front,q34,side,back,closeup")
    p.add_argument("--samples", type=int, default=48)
    p.add_argument("--width", type=int, default=600)
    p.add_argument("--height", type=int, default=800)
    p.add_argument("--closeup", type=float, default=0.82)
    p.add_argument("--objects", default="")
    p.add_argument("--keep-materials", action="store_true")
    p.add_argument("--front", default="-y")
    return p.parse_args(argv)


def _import(path: str) -> None:
    suffix = os.path.splitext(path)[1].lower()
    afblender.empty_scene()
    if suffix in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif suffix == ".stl":
        bpy.ops.wm.stl_import(filepath=path)
    elif suffix == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    elif suffix == ".ply":
        bpy.ops.wm.ply_import(filepath=path)
    elif suffix == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    else:
        raise ValueError(f"{suffix or 'this file'} cannot be rendered; use .blend, .glb, .stl, .obj, .ply or .fbx")


def _top_part(objects, start_z):
    """Centre and framing span of the geometry above `start_z` (the head of a figure), or (None, None)."""
    import numpy as np

    depsgraph = bpy.context.evaluated_depsgraph_get()
    points = []
    for ob in objects:
        if ob.type != "MESH":
            continue
        me = ob.evaluated_get(depsgraph).to_mesh()
        try:
            co = np.empty(len(me.vertices) * 3, np.float64)
            me.vertices.foreach_get("co", co)
        finally:
            ob.evaluated_get(depsgraph).to_mesh_clear()
        co = co.reshape(-1, 3)
        if not len(co):
            continue
        world = co @ np.array(ob.matrix_world.to_3x3()).T + np.array(ob.matrix_world.translation)
        points.append(world[world[:, 2] >= start_z])
    if not points or not sum(len(p) for p in points):
        return None, None
    top = np.concatenate(points)
    lo, hi = top.min(axis=0), top.max(axis=0)
    return tuple((lo + hi) / 2), float(max(hi - lo)) * 1.35


def main() -> dict:
    a = _args()
    t0 = time.time()
    if a.input:
        _import(a.input)
    scene = bpy.context.scene
    wanted = [name.strip() for name in a.objects.split(",") if name.strip()]
    if wanted:
        missing = [name for name in wanted if name not in bpy.data.objects]
        if missing:
            raise ValueError(f"no object named {', '.join(missing)}")
        subject = [bpy.data.objects[name] for name in wanted]
        for ob in scene.objects:
            if ob.type in ("MESH", "CURVE", "SURFACE", "META", "FONT", "CURVES", "GREASEPENCIL") and ob not in subject:
                ob.hide_render = True
    else:
        subject = [ob for ob in scene.objects if ob.type == "MESH" and ob.visible_get() and not ob.hide_render]
    if not subject:
        raise ValueError("no visible mesh object to render")
    # A file's own lights and world would fight the clay rig; switch its lights off for the sheet.
    for ob in scene.objects:
        if ob.type == "LIGHT" and not ob.name.startswith("AF_"):
            ob.hide_render = True
    backend = claykit.enable_gpu(scene, a.samples)
    frame = claykit.setup_stage(scene, subject, clay=not a.keep_materials)
    os.makedirs(a.out_dir, exist_ok=True)
    written = []
    for view in [v.strip() for v in a.views.split(",") if v.strip()]:
        if view == "closeup":
            lo, hi = frame["lo"], frame["hi"]
            height = hi.z - lo.z
            start = lo.z + height * min(max(a.closeup, 0.05), 0.98)
            focus, span = _top_part(subject, start)
            if focus is None:
                span = max(hi.z - start, frame["size"] * 0.12) * 1.5
                focus = ((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, (start + hi.z) / 2)
            claykit.camera_for(scene, frame, "front", a.front, lens=85.0, focus=focus, span=span)
        elif view in claykit.VIEWS:
            claykit.camera_for(scene, frame, view, a.front)
        else:
            raise ValueError(f"unknown view {view!r}; choose from {', '.join([*claykit.VIEWS, 'closeup'])}")
        name = f"clay-{view}.png"
        claykit.render_still(scene, os.path.join(a.out_dir, name), a.width, a.height)
        written.append(name)
    return {"ok": True, "views": written, "objects": [ob.name for ob in subject], "render_backend": backend,
            "samples": a.samples, "size": [a.width, a.height], "seconds": round(time.time() - t0, 2)}


if __name__ == "__main__":
    try:
        result = main()
    except Exception as exc:
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()[-3000:]}
    print(PREFIX + json.dumps(result, default=str), flush=True)
    if not result.get("ok"):
        os._exit(1)
