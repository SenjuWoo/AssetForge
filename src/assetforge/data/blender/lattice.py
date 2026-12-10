"""Reshape a character with a real Blender lattice cage.

Runs inside Blender against a .blend (the file is opened by the adapter's
command line) or a GLB (imported here). Bands, presets and the displacement
math live in assetforge.lattice so the headless recipe and the tests share
one definition; this script only drives bpy.

    blender -b in.blend -P lattice.py -- --out-blend out.blend --region hourglass
            --preview-dir previews [--out-glb out.glb]

Blender 5.x API notes (proved live, not from tutorials): lattice resolution
is `points_u/v/w`, deformed point positions are written to `co_deform`
(`co` is read-only), interpolation enums are `KEY_*`, and there is no
`bpy.ops.object.lattice_add` — the cage is built from data.
"""

import argparse
import json
import math
import os
import sys

import bpy
from mathutils import Vector

_src = os.environ.get("ASSETFORGE_SRC")
if not _src:
    raise SystemExit("ASSETFORGE_SRC is not set")
if _src not in sys.path:
    sys.path.insert(0, _src)

from assetforge.lattice import BONE_ANCHORS, bands_3d, canonical, displace_point  # noqa: E402

WIDGET_PREFIXES = ("WGT-", "cs_", "Bone.Shape")
LATTICE_NAME = "AF_Lattice"


def _still(scene, path):
    """Render one frame to an absolute path and confirm the file exists. A relative
    path resolves against the saved .blend, not the working folder, and Blender
    reports success either way."""
    path = os.path.abspath(path)
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    if not os.path.isfile(path):
        raise RuntimeError(f"the render reported success but wrote no file: {path}")
    return path


def _use_eevee(scene):
    """EEVEE under its id for this Blender: BLENDER_EEVEE (4.2 renamed the
    legacy engine away; 5.x uses BLENDER_EEVEE again), BLENDER_EEVEE_NEXT
    (4.2-4.5)."""
    for name in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"):
        try:
            scene.render.engine = name
            return name
        except TypeError:
            continue
    raise RuntimeError("this Blender has no EEVEE engine")


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="")
    parser.add_argument("--out-blend", required=True)
    parser.add_argument("--out-glb", default="")
    parser.add_argument("--region", default="hourglass")
    parser.add_argument("--amount", type=float, default=0.0)
    parser.add_argument("--depth", type=float, default=0.0)
    parser.add_argument("--falloff", type=float, default=1.0)
    parser.add_argument("--center", default="")
    parser.add_argument("--front", default="-y")
    parser.add_argument("--anchor", default="fractions")
    parser.add_argument("--objects", default="")
    parser.add_argument("--preview-dir", default="")
    parser.add_argument("--preview-size", type=int, default=640)
    return parser.parse_args(argv)


def _is_widget(obj) -> bool:
    return any(obj.name.startswith(prefix) for prefix in WIDGET_PREFIXES)


def _has_armature(obj) -> bool:
    return any(mod.type == "ARMATURE" for mod in getattr(obj, "modifiers", []))


def _targets(objects_arg: str):
    """Meshes/Grease Pencil the cage applies to, and why the rest were left."""
    named = [item.strip() for item in objects_arg.split(",") if item.strip()]
    picked, skipped = [], []
    for obj in bpy.data.objects:
        if obj.type not in ("MESH", "GREASEPENCIL"):
            continue
        if named:
            if obj.name not in named:
                continue
            if obj.type == "MESH" and not obj.data.vertices:
                skipped.append({"name": obj.name, "reason": "empty mesh"})
                continue
            picked.append(obj)
            continue
        if _is_widget(obj):
            skipped.append({"name": obj.name, "reason": "rig widget"})
        elif obj.hide_viewport:
            skipped.append({"name": obj.name, "reason": "hidden in the viewport"})
        elif obj.type == "MESH" and not _has_armature(obj):
            skipped.append({"name": obj.name, "reason": "no armature deformation"})
        else:
            picked.append(obj)
    missing = [name for name in named if not any(obj.name == name for obj in picked)
               and name not in {item["name"] for item in skipped}]
    return picked, skipped, missing


def _bbox(objects):
    points = []
    for obj in objects:
        # Grease Pencil strokes have bounds too: a stroke-only file used to
        # stop here with "no mesh targets".
        if obj.type not in ("MESH", "GREASEPENCIL"):
            continue
        for corner in obj.bound_box:
            points.append(obj.matrix_world @ Vector(corner))
    if not points:
        raise RuntimeError("no mesh or Grease Pencil targets to measure")
    low = tuple(min(point[i] for point in points) for i in range(3))
    high = tuple(max(point[i] for point in points) for i in range(3))
    return low, high


def _band_spread(objects, z_low: float, z_high: float, centre_x: float) -> dict | None:
    """Evaluated spread of the targets inside one height band.

    Extent alone lies on an A-pose (hands set the edge while the hips are
    what moved), so the headline number is the RMS distance from the body
    axis: the many torso vertices outweigh the few at the fingertips.
    """
    dg = bpy.context.evaluated_depsgraph_get()
    xs, ys = [], []
    for obj in objects:
        if obj.type != "MESH":
            continue
        evaluated = obj.evaluated_get(dg)
        try:
            mesh = evaluated.to_mesh()
        except RuntimeError:
            continue
        try:
            for vert in mesh.vertices:
                world = evaluated.matrix_world @ vert.co
                if z_low <= world.z <= z_high:
                    xs.append(world.x)
                    ys.append(world.y)
        finally:
            evaluated.to_mesh_clear()
    if not xs:
        return None

    def rms(values, centre):
        return round(math.sqrt(sum((value - centre) ** 2 for value in values) / len(values)), 4)

    return {
        "x": round(max(xs) - min(xs), 4),
        "y": round(max(ys) - min(ys), 4),
        "x_rms": rms(xs, centre_x),
        "count": len(xs),
    }


def _add_lattice(low, high, bands, centre, front):
    dims = Vector((high[0] - low[0], high[1] - low[1], high[2] - low[2]))
    margin = 1.18
    scale = Vector((max(dims.x * margin, 1e-6), max(dims.y * 1.35, 1e-6), max(dims.z * 1.12, 1e-6)))
    location = Vector(((low[0] + high[0]) / 2, (low[1] + high[1]) / 2, (low[2] + high[2]) / 2))
    data = bpy.data.lattices.new(LATTICE_NAME)
    obj = bpy.data.objects.new(LATTICE_NAME, data)
    bpy.context.collection.objects.link(obj)
    obj.location = location
    obj.scale = scale
    data.points_u = 7
    data.points_v = 5
    data.points_w = max(9, min(33, int(round(dims.z / max(scale.z, 1e-9) * 14)) + 9))
    data.interpolation_type_u = "KEY_BSPLINE"
    data.interpolation_type_v = "KEY_BSPLINE"
    data.interpolation_type_w = "KEY_BSPLINE"
    for point in data.points:
        world = (
            location.x + point.co.x * scale.x,
            location.y + point.co.y * scale.y,
            location.z + point.co.z * scale.z,
        )
        moved = displace_point(world, low, high, bands, centre, front)
        point.co_deform = (
            (moved[0] - location.x) / scale.x,
            (moved[1] - location.y) / scale.y,
            point.co.z,
        )
    return obj


def _insert_before_armature(obj, lattice_obj):
    """Add the cage first (or just before the Armature) so the rig still poses it."""
    mod_type = "LATTICE" if obj.type == "MESH" else "GREASE_PENCIL_LATTICE"
    arm_index = next((position for position, existing in enumerate(obj.modifiers)
                      if existing.type == "ARMATURE"), 0)
    mod = obj.modifiers.new(LATTICE_NAME, mod_type)
    mod.object = lattice_obj
    last = len(obj.modifiers) - 1
    if arm_index != last:
        with bpy.context.temp_override(active_object=obj, object=obj):
            bpy.ops.object.modifier_move_to_index(modifier=mod.name, index=arm_index)
    return mod


def _render_pair(preview_dir, targets, lattice_mods, front_sign, low, high, size):
    """Front ortho + three-quarter renders with the cage off, then on."""
    if not preview_dir:
        return {}
    os.makedirs(preview_dir, exist_ok=True)
    hidden = {}
    for obj in bpy.data.objects:
        hidden[obj.name] = obj.hide_render
        if obj.type in ("MESH", "GREASEPENCIL", "CURVE") and obj not in targets:
            obj.hide_render = True
    centre = Vector(((low[0] + high[0]) / 2, (low[1] + high[1]) / 2, (low[2] + high[2]) / 2))
    span = max(high[2] - low[2], 0.1)
    scene = bpy.context.scene
    front_cam_data = bpy.data.cameras.new("AF_Lattice_Front")
    front_cam = bpy.data.objects.new("AF_Lattice_Front", front_cam_data)
    bpy.context.collection.objects.link(front_cam)
    front_cam.location = (centre.x, centre.y + front_sign * 4.0 * span, centre.z)
    front_cam.rotation_euler = (centre - front_cam.location).to_track_quat("-Z", "Y").to_euler()
    front_cam_data.type = "ORTHO"
    front_cam_data.ortho_scale = span * 1.18
    front_cam_data.clip_end = span * 30
    tq_data = bpy.data.cameras.new("AF_Lattice_TQ")
    tq_cam = bpy.data.objects.new("AF_Lattice_TQ", tq_data)
    bpy.context.collection.objects.link(tq_cam)
    tq_cam.location = (centre.x + span * 1.15, centre.y + front_sign * 1.75 * span, centre.z + span * 0.22)
    tq_cam.rotation_euler = (centre - tq_cam.location).to_track_quat("-Z", "Y").to_euler()
    tq_data.lens = 55
    tq_data.clip_end = span * 30
    sun_data = bpy.data.lights.new("AF_Lattice_Sun", "SUN")
    sun_data.energy = 3.0
    sun = bpy.data.objects.new("AF_Lattice_Sun", sun_data)
    bpy.context.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(55), 0, math.radians(25))
    for extra in (front_cam, tq_cam, sun):
        extra.hide_render = False
    previous_engine = scene.render.engine
    previous_camera = scene.camera
    previous_world = scene.world
    previous_res = (scene.render.resolution_x, scene.render.resolution_y)
    # A temporary World: tinting the scene's own one would ship the preview
    # background in the saved copy.
    world = bpy.data.worlds.new("AF_Lattice_World")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.10, 0.10, 0.12, 1)
    _use_eevee(scene)
    scene.render.resolution_x = max(160, int(size * 0.57))
    scene.render.resolution_y = size
    scene.render.film_transparent = False
    written = {}
    try:
        for on, tag in ((False, "before"), (True, "after")):
            for mod in lattice_mods:
                mod.show_viewport = on
                mod.show_render = on
            bpy.context.view_layer.update()
            for cam, view in ((front_cam, "front"), (tq_cam, "threequarter")):
                scene.camera = cam
                name = f"lattice-{view}-{tag}.png"
                _still(scene, os.path.join(preview_dir, name))
                written[name] = True
    finally:
        for mod in lattice_mods:
            mod.show_viewport = True
            mod.show_render = True
        for obj in bpy.data.objects:
            if obj.name in hidden:
                obj.hide_render = hidden[obj.name]
        scene.render.engine = previous_engine
        scene.camera = previous_camera
        scene.world = previous_world
        bpy.data.worlds.remove(world)
        scene.render.resolution_x, scene.render.resolution_y = previous_res
        for extra in (front_cam, tq_cam, sun):
            bpy.data.objects.remove(extra, do_unlink=True)
        bpy.data.cameras.remove(front_cam_data)
        bpy.data.cameras.remove(tq_data)
        bpy.data.lights.remove(sun_data)
    return {"previews": sorted(written)}


def main() -> int:
    args = _args()
    if args.input:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=args.input)
    picked, skipped, missing = _targets(args.objects)
    if missing:
        raise RuntimeError(f"named object(s) not found or not eligible: {', '.join(missing)}")
    if not picked:
        raise RuntimeError("no eligible targets: name meshes with --objects, or use a rigged character")
    low, high = _bbox(picked)
    bands = bands_3d(args.region, args.amount, args.depth, args.falloff)
    anchor_info = {"mode": args.anchor}
    if args.center:
        fractions = tuple(float(piece) for piece in args.center.split(","))
        centre = tuple(low[i] + fractions[i] * (high[i] - low[i]) for i in range(3))
    else:
        # The displacement axis is the main body's axis, not the combined
        # bounds centre: wings, weapons and wide sleeves would otherwise
        # pull the widening off-centre. The cage still covers every target.
        meshes = [obj for obj in picked if obj.type == "MESH" and obj.data.vertices]
        # A stroke-only file has no mesh: its first Grease Pencil object is the body.
        main = max(meshes, key=lambda obj: len(obj.data.vertices)) if meshes else picked[0]
        main_low, main_high = _bbox([main])
        centre = (
            (main_low[0] + main_high[0]) / 2,
            (main_low[1] + main_high[1]) / 2,
            (low[2] + high[2]) / 2,
        )
    if args.anchor == "bones" and not args.center:
        patterns = BONE_ANCHORS.get(canonical(args.region), ())
        preferred = []
        for obj in picked:
            for mod in getattr(obj, "modifiers", []):
                if mod.type == "ARMATURE" and mod.object is not None and mod.object not in preferred:
                    preferred.append(mod.object)
        armatures = preferred or [obj for obj in bpy.data.objects if obj.type == "ARMATURE"]
        found = []
        for pattern in patterns:
            found = [(arm, bone) for arm in armatures for bone in arm.data.bones
                     if pattern in bone.name.lower()]
            if found:
                break
        if not found:
            raise RuntimeError(
                f"no anchor bone for region {args.region} (tried {', '.join(patterns) or 'none'}); "
                "use anchor=fractions or name the centre with center=")
        worlds = [arm.matrix_world @ bone.head_local for arm, bone in found]
        centre_world = sum(worlds, Vector((0.0, 0.0, 0.0))) / len(worlds)
        height = max(high[2] - low[2], 1e-9)
        delta = (centre_world.z - low[2]) / height - bands[0]["z"]
        bands = [dict(band, z=band["z"] + delta) for band in bands]
        centre = (centre_world.x, centre_world.y, centre_world.z)
        anchor_info = {
            "mode": "bones",
            "bones": sorted({bone.name for _, bone in found}),
            "centre": [round(float(v), 4) for v in centre_world],
        }
    front = "+y" if args.front == "+y" else "-y"
    front_sign = 1.0 if front == "+y" else -1.0

    primary = bands[0]
    band_z = low[2] + primary["z"] * (high[2] - low[2])
    half = primary["sigma_z"] * (high[2] - low[2]) / 2
    before_band = _band_spread(picked, band_z - half, band_z + half, centre[0])

    lattice_obj = _add_lattice(low, high, bands, centre, front)
    mods = []
    failed = []
    applied = []
    for obj in picked:
        try:
            mods.append(_insert_before_armature(obj, lattice_obj))
            applied.append(obj)
        except Exception as exc:  # one odd object must not lose the rest
            failed.append({"name": obj.name, "reason": f"{type(exc).__name__}: {exc}"})
    if not applied:
        raise RuntimeError(f"lattice modifier could not be added to any target: {failed}")
    picked = applied
    bpy.context.view_layer.update()
    after_band = _band_spread(picked, band_z - half, band_z + half, centre[0])

    previews = _render_pair(args.preview_dir, picked, mods, front_sign, low, high, args.preview_size)

    os.makedirs(os.path.dirname(os.path.abspath(args.out_blend)) or ".", exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=args.out_blend)
    glb = ""
    if args.out_glb:
        os.makedirs(os.path.dirname(os.path.abspath(args.out_glb)) or ".", exist_ok=True)
        bpy.ops.export_scene.gltf(
            filepath=args.out_glb, export_format="GLB", export_apply=True, export_yup=True,
            export_texcoords=True, export_normals=True, export_materials="EXPORT",
            export_cameras=False, export_lights=False, export_animations=True,
            export_unused_images=False, export_unused_textures=False,
        )
        glb = os.path.basename(args.out_glb)
    payload = {
        "ok": True,
        "region": args.region,
        "bands": bands,
        "anchor": anchor_info,
        "front": front,
        "bbox": {"min": [round(v, 4) for v in low], "max": [round(v, 4) for v in high]},
        "targets": [obj.name for obj in picked],
        "target_kinds": {obj.name: obj.type for obj in picked},
        "skipped": skipped[:40],
        "skipped_count": len(skipped),
        "failed": failed,
        "band_before": before_band,
        "band_after": after_band,
        "lattice": {
            "object": lattice_obj.name,
            "points_u": lattice_obj.data.points_u,
            "points_v": lattice_obj.data.points_v,
            "points_w": lattice_obj.data.points_w,
        },
        **previews,
        "blend": os.path.basename(args.out_blend),
        "glb": glb,
    }
    print("LATTICE " + json.dumps(payload))
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except BaseException as exc:  # Blender exits 0 after a script raises.
        if isinstance(exc, SystemExit) and not exc.code:
            raise
        print("LATTICE " + json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        sys.stdout.flush()
        os._exit(1)
    raise SystemExit(code)
