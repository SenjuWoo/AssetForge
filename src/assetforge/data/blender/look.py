"""Pictures of a model as it is: its own materials, its triangles, its animations.

blender -b [FILE.blend] --python look.py -- [--input=MESH] --out-dir=DIR
    [--views=q34,front,side,back,top,bottom,closeup,wire,AZ:EL] [--size=768] [--engine=eevee|cycles]
    [--samples=N] [--animations=all|none|NAME,NAME] [--frames=8] [--front=-y]

Every picture is a separate PNG; AssetForge joins them into sheets. `wire` is the
q34 view with every triangle edge drawn, AZ:EL any other angle in degrees (azimuth
from the front, elevation), e.g. 60:-15. Each view is framed on its own extent, so a
sword lying flat fills its picture as well as a figure does. An animation gives
`--frames` moments of its length from one fixed camera that fits the whole motion, so
travel and foot sliding stay visible. The last stdout line is `AFLOOK {json}`.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

import afblender  # noqa: E402
import clay_sheet  # noqa: E402
import claykit  # noqa: E402
import sprites  # noqa: E402

PREFIX = "AFLOOK "
LIGHT = 0.22
DRAWN = ("CURVE", "SURFACE", "META", "FONT", "CURVES", "GREASEPENCIL")


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--input", default="")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--views", default="q34,front,side,back,top,wire")
    p.add_argument("--size", type=int, default=768)
    p.add_argument("--engine", choices=("eevee", "cycles"), default="eevee")
    p.add_argument("--samples", type=int, default=0)
    p.add_argument("--animations", default="all")
    p.add_argument("--frames", type=int, default=8)
    p.add_argument("--closeup", type=float, default=0.82)
    p.add_argument("--front", default="-y")
    return p.parse_args(argv)


def _wire_material():
    """Shaded grey with every triangle edge drawn one pixel wide (works in EEVEE and Cycles)."""
    mat = bpy.data.materials.new("AF_Wire")
    mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    mix = tree.nodes.new("ShaderNodeMixShader")
    # Shaded by the angle to the camera, not by the lights: a face is never blown out or black.
    body = tree.nodes.new("ShaderNodeEmission")
    facing = tree.nodes.new("ShaderNodeLayerWeight")
    shade = tree.nodes.new("ShaderNodeMapRange")
    normal = tree.nodes.new("ShaderNodeNewGeometry")
    shade.inputs["To Min"].default_value, shade.inputs["To Max"].default_value = 0.72, 0.22
    tree.links.new(normal.outputs["True Normal"], facing.inputs["Normal"])
    tree.links.new(facing.outputs["Facing"], shade.inputs["Value"])
    tree.links.new(shade.outputs["Result"], body.inputs["Color"])
    line = tree.nodes.new("ShaderNodeEmission")
    line.inputs["Color"].default_value = (0.0, 0.02, 0.12, 1.0)
    wire = tree.nodes.new("ShaderNodeWireframe")
    wire.use_pixel_size = True
    wire.inputs["Size"].default_value = 1.0
    tree.links.new(wire.outputs["Fac"], mix.inputs["Fac"])
    tree.links.new(body.outputs["Emission"], mix.inputs[1])
    tree.links.new(line.outputs["Emission"], mix.inputs[2])
    tree.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return mat


def _clay_material():
    """Mid grey for a mesh without a material (STL, PLY): the default white shows no form."""
    mat = bpy.data.materials.new("AF_Clay")
    mat.use_nodes = True
    shader = next(node for node in mat.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = (0.30, 0.29, 0.28, 1.0)
    shader.inputs["Roughness"].default_value = 0.6
    return mat


def _with_material(objects, mat):
    """Put one material on every slot; returns what was there, for `_restore`."""
    saved = []
    for ob in objects:
        if ob.type != "MESH":
            continue
        if not ob.material_slots:
            ob.data.materials.append(None)
        for slot in ob.material_slots:
            saved.append((slot, slot.material))
            slot.material = mat
    return saved


def _restore(saved) -> None:
    for slot, mat in saved:
        slot.material = mat


def _frame_of(low, high) -> dict:
    lo, hi = Vector(low), Vector(high)
    return {"centre": (lo + hi) / 2, "size": max((hi - lo).length, 1e-3), "lo": lo, "hi": hi}


ANGLES = {**claykit.VIEWS, "q34": (35.0, 22.0), "q34back": (145.0, 22.0), "top": (0.0, 89.0), "bottom": (0.0, -89.0)}


def _angle(view: str) -> tuple[float, float]:
    if view in ANGLES:
        return ANGLES[view]
    try:
        azimuth, elevation = (float(part) for part in view.split(":"))
    except ValueError:
        raise ValueError(f"unknown view {view!r}; choose from {', '.join([*ANGLES, 'closeup', 'wire'])}, "
                         "or AZIMUTH:ELEVATION in degrees") from None
    return azimuth, max(-89.0, min(89.0, elevation))


def _camera(scene, low, high, angle, front: str, lens: float = 70.0) -> None:
    """A camera at this angle, as near as the box allows with every corner in the picture."""
    lo, hi = Vector(low), Vector(high)
    centre = (lo + hi) / 2
    size = max((hi - lo).length, 1e-3)
    azimuth, elevation = (math.radians(value) for value in angle)
    sign = -1.0 if front == "-y" else 1.0
    toward = Vector((math.sin(azimuth) * math.cos(elevation), sign * math.cos(azimuth) * math.cos(elevation),
                     math.sin(elevation)))
    turn = (-toward).to_track_quat("-Z", "Y")
    right, up = turn @ Vector((1, 0, 0)), turn @ Vector((0, 1, 0))
    data = bpy.data.cameras.get("AF_Cam") or bpy.data.cameras.new("AF_Cam")
    data.lens, data.sensor_width = lens, 36.0
    slope = data.sensor_width / 2 / lens
    corners = [Vector((x, y, z)) - centre for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)]
    distance = max(c.dot(toward) + max(abs(c.dot(right)), abs(c.dot(up))) * 1.06 / slope for c in corners)
    distance = max(distance, size * 0.05)
    data.clip_start, data.clip_end = max(size * 0.001, 1e-5), distance + size * 20
    camera = bpy.data.objects.get("AF_Cam") or bpy.data.objects.new("AF_Cam", data)
    if camera.name not in scene.collection.objects:
        scene.collection.objects.link(camera)
    camera.location = centre + toward * distance
    camera.rotation_euler = turn.to_euler()
    scene.camera = camera


def _views(scene, drawn, frame, wanted, a) -> list:
    done = []
    for view in wanted:
        saved = []
        if view == "closeup":
            start = frame["lo"].z + (frame["hi"].z - frame["lo"].z) * min(max(a.closeup, 0.0), 0.99)
            focus, span = clay_sheet._top_part(drawn, start)
            if focus is None:
                focus, span = tuple(frame["centre"]), frame["size"]
            half = Vector((span, span, span)) * 0.37
            _camera(scene, Vector(focus) - half, Vector(focus) + half, ANGLES["q34"], a.front, lens=85.0)
        else:
            if view == "wire":
                saved = _with_material(drawn, _wire_material())
            _camera(scene, frame["lo"], frame["hi"], _angle("q34" if view == "wire" else view), a.front)
        name = f"view-{view.replace(':', '_')}.png"
        claykit.render_still(scene, os.path.join(a.out_dir, name), a.size, a.size)
        _restore(saved)
        done.append({"name": view, "file": name})
    return done


def _strips(scene, drawn, owners, clips, wanted, a) -> list:
    strips = []
    small = max(160, a.size // 2)
    rate = max(scene.render.fps / scene.render.fps_base, 1e-6)
    for index, name in enumerate(wanted):
        first, last = clips[name]
        sprites._select(owners, name)
        moments = sprites._samples(first, last, max(1, a.frames))
        low, high = [1e9] * 3, [-1e9] * 3
        for moment in moments:
            sprites._set_frame(scene, moment)
            sprites._bounds(scene, drawn, low, high)
        _camera(scene, low, high, ANGLES["q34"], a.front)
        files = []
        for step, moment in enumerate(moments):
            sprites._set_frame(scene, moment)
            file = f"anim-{index:02d}-{step:03d}.png"
            claykit.render_still(scene, os.path.join(a.out_dir, file), small, small)
            files.append(file)
        strips.append({"name": name, "first": first, "last": last, "seconds": round((last - first) / rate, 3),
                       "files": files})
    return strips


def main() -> dict:
    a = _args()
    t0 = time.time()
    if a.input:
        clay_sheet._import(a.input)
    scene = bpy.context.scene
    drawn = [ob for ob in sprites._drawn(scene) if ob.visible_get()]
    drawn += [ob for ob in scene.objects if ob.type in DRAWN and ob.visible_get() and not ob.hide_render]
    if not drawn:
        raise ValueError("nothing to look at: no visible mesh, curve or text object")
    for ob in scene.objects:
        if ob.type == "LIGHT":
            ob.hide_render = True
    asked = [view.strip() for view in a.views.split(",") if view.strip()]
    for view in asked:
        if view not in ("closeup", "wire"):
            _angle(view)  # a misspelt view is reported before anything renders
    os.makedirs(a.out_dir, exist_ok=True)
    if a.engine == "eevee":
        engine = afblender.eevee_engine(scene)
        scene.eevee.taa_render_samples = a.samples or 32
    else:
        engine = "CYCLES " + claykit.enable_gpu(scene, a.samples or 32)
    scene.view_settings.view_transform = "Standard"  # colours as the file stores them, not a film look

    owners = sprites._animated(scene)
    clips = sprites._animations(owners)
    wanted = [] if a.animations == "none" else list(clips) if a.animations == "all" else \
        [name.strip() for name in a.animations.split(",") if name.strip()]
    missing = [name for name in wanted if name not in clips]
    if missing:
        raise ValueError(f"no animation named {', '.join(missing)}; the file has: {', '.join(clips) or 'none'}")
    if a.input and clips:
        sprites._select(owners, None)  # the still views show the rest pose
        bpy.context.view_layer.update()
    low, high = [1e9] * 3, [-1e9] * 3
    sprites._bounds(scene, drawn, low, high)
    frame = _frame_of(low, high)
    meshes = [ob for ob in drawn if ob.type == "MESH"]
    materials = len({slot.material.name for ob in meshes for slot in ob.material_slots if slot.material})
    bare = [ob for ob in meshes if not any(slot.material for slot in ob.material_slots)]
    if bare:
        _with_material(bare, _clay_material())
    claykit.setup_stage(scene, drawn, clay=False, background=(0.32, 0.32, 0.34))
    for light in bpy.data.lights:
        if light.name.startswith("AF_"):
            light.energy *= LIGHT  # the clay rig is balanced for AgX; Standard would clip pale materials
    views = _views(scene, drawn, frame, asked, a)
    strips = _strips(scene, drawn, owners, clips, wanted, a)
    return {"ok": True, "engine": engine, "views": views, "animations": strips, "objects": len(drawn),
            "materials": materials, "dimensions": [round(high[i] - low[i], 4) for i in range(3)],
            "size": a.size, "seconds": round(time.time() - t0, 2)}


if __name__ == "__main__":
    try:
        result = main()
    except Exception as exc:
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()[-3000:]}
    print(PREFIX + json.dumps(result, default=str), flush=True)
    if not result.get("ok"):
        os._exit(1)
