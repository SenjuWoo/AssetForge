"""Retarget a BVH motion onto a rigged character and export it as a GLB.

Runs inside Blender. The target is a .blend (opened by the adapter's command
line) or a GLB/glTF/FBX (imported here). The BVH is imported as its own
armature, then blender-skills' `blender-animation/scripts/retarget.py`
(`run()`) writes a new action on the target: each mapped bone gets the
source bone's world-space rotation change from rest, the hips also get the
source's travel scaled by the hip-height ratio. The source armature and its
action are removed before export, so the GLB carries only the character and
the retargeted clip.

    blender -b target.blend -P retarget.py -- --bvh walk.bvh --skills-dir DIR
            --out-glb out.glb --out-blend out.blend [--name Walk] [--in-place]
            [--map auto|map.json] [--frames 1,120] [--armature NAME]
            [--preview-dir previews --preview-size 360]

Rest poses must match in spirit: a T-pose BVH on an A-pose character tilts
the arms by the difference. The report says how many bones mapped, which
key body parts did not, and the worst rotation error the solver measured.
"""

import argparse
import json
import math
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import afblender  # noqa: E402
from mathutils import Matrix, Vector

_src = os.environ.get("ASSETFORGE_SRC")
if not _src:
    raise SystemExit("ASSETFORGE_SRC is not set")
if _src not in sys.path:
    sys.path.insert(0, _src)

from assetforge.lattice import bone_side  # noqa: E402

PREFIX = "AF_Retarget_"


def _still(scene, path):
    """Render one frame to an absolute path and confirm the file exists. A relative
    path resolves against the saved .blend, not the working folder, and Blender
    reports success either way."""
    path = os.path.abspath(path)
    scene.render.filepath = path
    bpy.context.scene.render.use_stamp_filename = False  # Blender writes the open .blend's full path into the PNG
    bpy.ops.render.render(write_still=True)
    if not os.path.isfile(path):
        raise RuntimeError(f"the render reported success but wrote no file: {path}")
    return path


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="")
    parser.add_argument("--bvh", required=True)
    parser.add_argument("--skills-dir", required=True)
    parser.add_argument("--out-glb", required=True)
    parser.add_argument("--out-blend", default="")
    parser.add_argument("--name", default="")
    parser.add_argument("--in-place", action="store_true")
    parser.add_argument("--map", default="auto")
    parser.add_argument("--frames", default="")
    parser.add_argument("--armature", default="")
    parser.add_argument("--bvh-scale", type=float, default=1.0)
    parser.add_argument("--preview-dir", default="")
    parser.add_argument("--preview-size", type=int, default=360)
    parser.add_argument("--no-align-rest", action="store_true")
    return parser.parse_args(argv)


def _import_target(path):
    lower = path.lower()
    if lower.endswith((".glb", ".gltf", ".vrm")):
        bpy.ops.import_scene.gltf(filepath=path)
    elif lower.endswith(".fbx"):
        bpy.ops.import_scene.fbx(filepath=path)
    else:
        raise ValueError(f"cannot import {path}: use .blend, .glb, .gltf or .fbx")


def _pick_target(name, exclude):
    armatures = [obj for obj in bpy.data.objects if obj.type == "ARMATURE" and obj not in exclude]
    if name:
        chosen = bpy.data.objects.get(name)
        if chosen is None or chosen.type != "ARMATURE":
            raise ValueError(f"no armature named {name!r}; armatures: {', '.join(o.name for o in armatures) or 'none'}")
        return chosen
    if not armatures:
        raise ValueError("the target has no armature to retarget onto")
    # The character rig: most deform bones (a Rigify file also holds a
    # metarig and widget rigs with few or no deform bones).
    return max(armatures, key=lambda obj: sum(1 for bone in obj.data.bones if bone.use_deform))


def _link_into_view_layer(obj):
    """retarget.run switches modes and frames; an armature outside the view
    layer (a hidden collection) would make that silently fail."""
    if obj.name not in bpy.context.view_layer.objects:
        bpy.context.scene.collection.objects.link(obj)
    obj.hide_set(False)
    obj.hide_viewport = False


def _frame_basis(up, lateral):
    """Orthonormal 3x3 with z along `up` and x along `lateral` (made
    perpendicular), or None when the two are degenerate."""
    if up.length < 1e-6 or lateral.length < 1e-6:
        return None
    z = up.normalized()
    x = lateral - z * lateral.dot(z)
    if x.length < 1e-6:
        return None
    x.normalize()
    y = z.cross(x)
    return Matrix((x, y, z)).transposed()


def _first_mapped(bone, mapped, side):
    """Nearest descendant of `bone` (breadth first) that is mapped and on
    `side` ('L', 'R' or 'C')."""
    queue = list(bone.children)
    while queue:
        child = queue.pop(0)
        if child.name in mapped and bone_side(child.name) == side:
            return child
        queue.extend(child.children)
    return None


def _hip_frame(heads, bone, mapped):
    """(up, lateral) for a hips bone: up toward its first mapped centre
    descendant (the spine), lateral from the right thigh to the left."""
    spine = _first_mapped(bone, mapped, "C")
    left = _first_mapped(bone, mapped, "L")
    right = _first_mapped(bone, mapped, "R")
    if spine is None or left is None or right is None:
        return None
    return _frame_basis(heads(spine) - heads(bone), heads(left) - heads(right))


_LIMBS = (("thigh", "shin", "foot"), ("upperarm", "forearm", "hand"))


def _ancestors(bone, stop):
    """Parents of `bone`, nearest first, up to (not including) a bone in `stop`."""
    chain = []
    parent = bone.parent
    while parent is not None and parent.name not in stop:
        chain.append(parent)
        parent = parent.parent
    return chain


def repair_limb_map(source, target, bone_map, hips_target, parts_of):
    """Fix limbs the name map got wrong, by skeleton structure.

    Name matching cannot tell that SOMA's `LeftLeg` is the thigh (its shin
    is `LeftShin`), while Mixamo's `LeftLeg` is the shin: the target shin
    was driven by the source thigh and the target thigh by nothing. For
    each limb whose end (foot, hand) is mapped, the source bones mapped to
    its upper and middle segments must be ancestors of the source end in
    that order; when they are not, the upper segment becomes the topmost
    source ancestor below the hips/spine/shoulder and the middle one the
    ancestor whose head lies nearest the midpoint (the knee or elbow).
    Returns (map, list of repaired limbs)."""
    fixed = dict(bone_map)
    repaired = []
    target_parts = parts_of(target)
    hips_source = fixed.get(hips_target) if hips_target else None
    for upper, middle, end in _LIMBS:
        for side in ("L", "R"):
            t_upper, t_middle, t_end = (target_parts.get((part, side)) for part in (upper, middle, end))
            s_end_name = fixed.get(t_end) if t_end else None
            if not (t_upper and t_middle and s_end_name) or s_end_name not in source.data.bones:
                continue
            s_end = source.data.bones[s_end_name]
            stop = {hips_source} if hips_source else set()
            if upper == "upperarm":
                t_shoulder = target_parts.get(("shoulder", side))
                if t_shoulder and fixed.get(t_shoulder):
                    stop.add(fixed[t_shoulder])
                # Never climb into the spine: a centre bone ends an arm chain.
                stop |= {bone.name for bone in source.data.bones if bone_side(bone.name) == "C"}
            chain = _ancestors(s_end, stop)
            if len(chain) < 2:
                continue
            names = [bone.name for bone in chain]
            s_upper, s_middle = fixed.get(t_upper), fixed.get(t_middle)
            if (s_middle in names and s_upper in names
                    and names.index(s_upper) > names.index(s_middle)):
                continue
            top = chain[-1]
            mid_point = (top.head_local + s_end.head_local) / 2
            knee = min(chain[:-1], key=lambda bone: (bone.head_local - mid_point).length)
            fixed[t_upper] = top.name
            fixed[t_middle] = knee.name
            repaired.append(f"{upper}/{middle}.{side}: {top.name}, {knee.name}")
    return fixed, repaired


def structural_hips(arm, parts):
    """The hips by name, or else the bone where both legs meet; None when neither is there."""
    if parts.get(("hips", "")):
        return parts[("hips", "")]
    left, right = (arm.data.bones.get(parts.get(("foot", side)) or parts.get(("shin", side)) or "") for side in ("L", "R"))
    if not left or not right:
        return None
    over_right = {bone.name for bone in _ancestors(right, set())}
    return next((bone.name for bone in _ancestors(left, set()) if bone.name in over_right), None)


def complete_trunk(source, target, bone_map, parts_of):
    """Find hips, neck and head by structure where their names say nothing; returns (map, target hips or None, added).

    Rigify calls the whole trunk spine, spine.001 ... spine.006: no bone is named hips or head, so the body got no
    travel and the head followed the chest. The hips are where both legs meet. Spine bones above the one that carries
    the arms are the neck and the head; a rig whose spine ends at the arms has none, or names them its own way."""
    fixed, added = dict(bone_map), []
    (t_parts, t_spine), (s_parts, s_spine) = parts_of(target), parts_of(source)
    t_hips, s_hips = structural_hips(target, t_parts), structural_hips(source, s_parts)
    if t_hips and s_hips and fixed.get(t_hips) != s_hips:
        fixed[t_hips] = s_hips
        added.append(f"hips: {t_hips}")
    chain = [name for name in t_spine if name != t_hips]
    s_head, s_neck = s_parts.get(("head", "")), s_parts.get(("neck", ""))
    arm = next((target.data.bones[t_parts[(part, side)]] for part in ("shoulder", "upperarm") for side in ("L", "R")
                if t_parts.get((part, side))), None)
    while arm is not None and arm.name not in chain:
        arm = arm.parent
    above = [name for name in chain if arm is not None and arm in _ancestors(target.data.bones[name], set())]
    if above and s_head and not t_parts.get(("head", "")) and not t_parts.get(("neck", "")):
        fixed[above[-1]] = s_head
        added.append("head")
        if above[:-1] and s_neck:
            fixed.update(dict.fromkeys(above[:-1], s_neck))
            added.append("neck")
        chain = [name for name in chain if name not in above]
        for index, name in enumerate(chain):
            if s_spine:
                fixed[name] = s_spine[round(index * (len(s_spine) - 1) / max(1, len(chain) - 1))]
    return fixed, t_hips if fixed.get(t_hips) else None, added


def _align_source_rest(source, target, bone_map, hips_target):
    """Give the source armature a rest pose that points every mapped bone
    the way the target's rest points it, keeping the motion unchanged.

    The skills retarget transfers each bone's rotation *change from rest*,
    so the two rests have to agree. Kimodo's SOMA BVH has a degenerate rest
    (every chain laid along +X: its joint frames carry the orientation), a
    T-pose clip on an A-pose rig differs by the arm angle, and a mocap clip
    can face another way. Here the source is posed so each mapped bone
    matches the target's rest direction (the hips also match the facing,
    from the spine and thigh positions), that pose becomes the rest, and
    the recorded armature-space pose of every frame is keyed back, so the
    motion itself is untouched (the drift is measured and reported).
    """
    scene = bpy.context.scene
    action = source.animation_data.action if source.animation_data else None
    if action is None:
        return {"aligned": 0, "reason": "the source has no action"}
    f0, f1 = (int(round(value)) for value in action.frame_range)
    order = sorted(source.pose.bones, key=lambda pb: len(pb.parent_recursive))
    recorded = {}
    for frame in range(f0, f1 + 1):
        scene.frame_set(frame)
        recorded[frame] = {pb.name: pb.matrix.copy() for pb in source.pose.bones}

    source.animation_data.action = None
    for pb in source.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()

    to_source = source.matrix_world.to_3x3().inverted() @ target.matrix_world.to_3x3()
    source_of = {}
    for target_name, source_name in bone_map.items():
        if target_name in target.data.bones and source_name in source.data.bones:
            source_of.setdefault(source_name, target_name)
    turns = []

    def place(pb, rotation):
        current = pb.matrix.copy()
        head = current.to_translation()
        current.translation = Vector((0, 0, 0))
        pb.matrix = Matrix.Translation(head) @ rotation.to_4x4() @ current
        bpy.context.view_layer.update()

    hips_source = bone_map.get(hips_target) if hips_target else None
    if hips_source and hips_source in source.pose.bones:
        pb = source.pose.bones[hips_source]
        source_mapped = set(source_of)
        target_mapped = {name for name in bone_map if name in target.data.bones}
        have = _hip_frame(lambda bone: source.pose.bones[bone.name].head, pb.bone, source_mapped)
        want = _hip_frame(lambda bone: to_source @ bone.head_local, target.data.bones[hips_target], target_mapped)
        if have is not None and want is not None:
            rotation = want @ have.inverted()
            turns.append(math.degrees(rotation.to_quaternion().angle))
            place(pb, rotation)

    for pb in order:
        target_name = source_of.get(pb.name)
        if target_name is None or pb.name == hips_source:
            continue
        bone = target.data.bones[target_name]
        wanted = to_source @ (bone.tail_local - bone.head_local)
        current = pb.matrix.to_3x3().col[1]
        if wanted.length < 1e-6 or current.length < 1e-6:
            continue
        rotation = current.normalized().rotation_difference(wanted.normalized())
        turns.append(math.degrees(rotation.angle))
        place(pb, rotation.to_matrix())

    bpy.ops.object.select_all(action="DESELECT")
    source.select_set(True)
    bpy.context.view_layer.objects.active = source
    bpy.ops.object.mode_set(mode="POSE")
    bpy.ops.pose.select_all(action="SELECT")
    bpy.ops.pose.armature_apply(selected=False)
    bpy.ops.object.mode_set(mode="OBJECT")

    # Key the recorded pose back against the new rest: for a bone that
    # inherits rotation and scale, pose = parent_pose @ (parent_rest^-1 @
    # rest) @ basis, so basis follows from the recorded matrices directly.
    rest = {bone.name: bone.matrix_local.copy() for bone in source.data.bones}
    baked = bpy.data.actions.new(action.name)
    source.animation_data.action = baked
    previous = {}
    for pb in source.pose.bones:
        pb.rotation_mode = "QUATERNION"
    for frame in range(f0, f1 + 1):
        mats = recorded[frame]
        for pb in order:
            parent = pb.bone.parent
            if parent is None:
                basis = rest[pb.name].inverted() @ mats[pb.name]
            else:
                basis = ((rest[parent.name].inverted() @ rest[pb.name]).inverted()
                         @ mats[parent.name].inverted() @ mats[pb.name])
            pb.matrix_basis = basis
            quat = pb.rotation_quaternion.copy()
            if pb.name in previous and previous[pb.name].dot(quat) < 0:
                quat.negate()
                pb.rotation_quaternion = quat
            previous[pb.name] = quat
            pb.keyframe_insert("rotation_quaternion", frame=frame)
            pb.keyframe_insert("location", frame=frame)
    if action.users == 0:
        bpy.data.actions.remove(action)

    drift = 0.0
    for frame in sorted({f0, (f0 + f1) // 2, f1}):
        scene.frame_set(frame)
        for pb in source.pose.bones:
            drift = max(drift, (pb.matrix.to_translation() - recorded[frame][pb.name].to_translation()).length)
    scale = max(source.matrix_world.to_scale())
    return {"aligned": len(turns), "max_turn_deg": round(max(turns, default=0.0), 2),
            "pose_drift": round(drift * scale, 6), "frames": [f0, f1]}


def _skinned_meshes(armature):
    return [obj for obj in bpy.data.objects
            if obj.type == "MESH" and any(mod.type == "ARMATURE" and mod.object == armature for mod in obj.modifiers)]


def _pose_bounds(armature):
    """World bounds of the character's skinned meshes as posed now (the
    evaluated mesh), falling back to the bone heads."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    points = []
    for mesh in _skinned_meshes(armature):
        evaluated = mesh.evaluated_get(depsgraph)
        points += [evaluated.matrix_world @ Vector(corner) for corner in evaluated.bound_box]
    if not points:
        points = [armature.matrix_world @ bone.head for bone in armature.pose.bones]
    low = Vector((min(p.x for p in points), min(p.y for p in points), min(p.z for p in points)))
    high = Vector((max(p.x for p in points), max(p.y for p in points), max(p.z for p in points)))
    return low, high


def _render_previews(preview_dir, armature, frame_range, size):
    """Four frames from a three-quarter view with Workbench (no EEVEE
    engine-id differences between Blender versions). The camera follows
    the character, so a walk that travels metres still fills the frame (the
    travel distance is in the report); its size is fixed by the largest
    posed extent, so the frames compare. The scene's own world, engine and
    camera are restored."""
    if not preview_dir:
        return []
    os.makedirs(preview_dir, exist_ok=True)
    start, end = frame_range
    picks = sorted({start, start + (end - start) // 3, start + 2 * (end - start) // 3, end})
    scene = bpy.context.scene
    boxes = {}
    for frame in picks:
        scene.frame_set(frame)
        boxes[frame] = _pose_bounds(armature)
    span = max(max((high - low).length for low, high in boxes.values()), 0.2)
    cam_data = bpy.data.cameras.new(PREFIX + "Cam")
    cam = bpy.data.objects.new(PREFIX + "Cam", cam_data)
    scene.collection.objects.link(cam)
    direction = Vector((0.75, -1.0, 0.35)).normalized()
    cam.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = span * 0.9
    cam_data.clip_end = span * 40
    # Workbench renders a scene with no world as black: a temporary grey one.
    world = bpy.data.worlds.new(PREFIX + "World")
    world.color = (0.32, 0.33, 0.36)
    previous_world = scene.world
    scene.world = world
    hidden = {}
    for obj in bpy.data.objects:
        hidden[obj.name] = obj.hide_render
        if obj.type == "ARMATURE" or obj.name.startswith(("WGT-", "cs_")):
            obj.hide_render = True
    previous = (scene.camera, scene.render.engine, scene.render.resolution_x, scene.render.resolution_y,
                scene.render.resolution_percentage, scene.render.film_transparent, scene.render.filepath)
    scene.camera = cam
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = max(160, int(size * 0.8))
    scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    written = []
    try:
        for frame in picks:
            scene.frame_set(frame)
            low, high = boxes[frame]
            centre = (low + high) / 2
            cam.location = centre + direction * span * 2.0
            name = f"retarget-frame-{frame:04d}.png"
            _still(scene, os.path.join(preview_dir, name))
            written.append(name)
    finally:
        (scene.camera, scene.render.engine, scene.render.resolution_x, scene.render.resolution_y,
         scene.render.resolution_percentage, scene.render.film_transparent, scene.render.filepath) = previous
        for obj in bpy.data.objects:
            if obj.name in hidden:
                obj.hide_render = hidden[obj.name]
        bpy.data.objects.remove(cam, do_unlink=True)
        bpy.data.cameras.remove(cam_data)
        scene.world = previous_world
        bpy.data.worlds.remove(world)
    return written


def _export(path, armature, clip):
    """The character hierarchy only, with the retargeted action as one
    glTF animation named after the clip. ACTIVE_ACTIONS merges whatever is
    active into one animation the exporter names "Animation" (an engine
    then lists the clip under that name); NLA_TRACKS names each track's
    animation after the track, so the clip goes on its own track."""
    data = armature.animation_data
    action = data.action
    track = data.nla_tracks.new()
    track.name = clip
    strip = track.strips.new(clip, int(action.frame_range[0]), action)
    strip.name = clip
    slot = getattr(data, "action_slot", None)
    if slot is not None and hasattr(strip, "action_slot"):
        strip.action_slot = slot
    data.action = None
    bpy.ops.object.select_all(action="DESELECT")
    keep = [armature] + [child for child in armature.children_recursive]
    keep += [mesh for mesh in _skinned_meshes(armature) if mesh not in keep]
    for obj in keep:
        if obj.name in bpy.context.view_layer.objects:
            obj.select_set(True)
    bpy.context.view_layer.objects.active = armature
    options = dict(filepath=path, export_format="GLB", use_selection=True, export_animations=True)
    try:
        try:
            bpy.ops.export_scene.gltf(**options, export_animation_mode="NLA_TRACKS")
        except TypeError:
            # An exporter without the animation-mode option exports every
            # action by name.
            bpy.ops.export_scene.gltf(**options)
    finally:
        # The .blend copy keeps the clip as the active action, as before.
        data.nla_tracks.remove(track)
        data.action = action
        if slot is not None and hasattr(data, "action_slot"):
            data.action_slot = slot


def main() -> int:
    args = _args()
    if args.input:
        afblender.empty_scene()
        _import_target(args.input)
    before = set(bpy.data.objects)
    bpy.ops.import_anim.bvh(filepath=args.bvh, global_scale=args.bvh_scale, frame_start=1,
                            update_scene_fps=True, update_scene_duration=True, rotate_mode="NATIVE")
    imported = [obj for obj in bpy.data.objects if obj not in before and obj.type == "ARMATURE"]
    if not imported:
        raise ValueError(f"the BVH did not import an armature: {args.bvh}")
    source = imported[0]
    source.name = PREFIX + "Source"
    source_action = source.animation_data.action if source.animation_data else None
    target = _pick_target(args.armature, exclude={source})
    _link_into_view_layer(target)
    _link_into_view_layer(source)

    scripts = os.path.join(args.skills_dir, "blender-animation", "scripts")
    if not os.path.isfile(os.path.join(scripts, "retarget.py")):
        raise ValueError(f"blender-skills retarget.py not found under {scripts}")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    import retarget as skills_retarget  # blender-skills, run in place

    frames = None
    if args.frames:
        pieces = [int(piece) for piece in args.frames.split(",")]
        if len(pieces) != 2 or pieces[1] < pieces[0]:
            raise ValueError(f"frames must be START,END, got {args.frames!r}")
        frames = pieces
    preview = skills_retarget.run(source=source.name, target=target.name, map=args.map or "auto",
                                  show_map=True)
    bone_map, hips = preview.get("map") or {}, preview.get("hips")
    repaired = []
    parts_of = getattr(skills_retarget, "_parts", None)
    if (args.map or "auto") == "auto" and parts_of is not None:
        bone_map, hips, added = complete_trunk(source, target, bone_map, parts_of)
        bone_map, repaired = repair_limb_map(source, target, bone_map, hips, lambda arm: parts_of(arm)[0])
        repaired = added + repaired
    elif not hips and parts_of is not None:  # a map of the user's own, or one saved by an earlier run
        hips = structural_hips(target, parts_of(target)[0])
        hips = hips if hips in bone_map else None
    if hips and hips != preview.get("hips"):  # its run() asks its own name map which bone carries the travel
        named = skills_retarget.auto_map
        skills_retarget.auto_map = lambda src, tgt: (named(src, tgt)[0], hips)
    # The map actually used, beside the GLB: edit it and pass it back as map=.
    map_path = os.path.splitext(os.path.abspath(args.out_glb))[0] + "-bonemap.json"
    with open(map_path, "w", encoding="utf-8") as handle:
        json.dump(bone_map, handle, indent=2, sort_keys=True)
    alignment = {"aligned": 0, "reason": "--no-align-rest"}
    if not args.no_align_rest:
        alignment = _align_source_rest(source, target, bone_map, hips)
        source_action = source.animation_data.action if source.animation_data else None
    result = skills_retarget.run(source=source.name, target=target.name, map=map_path,
                                 frames=frames, in_place=args.in_place,
                                 name=args.name or os.path.splitext(os.path.basename(args.bvh))[0])
    if not result.get("ok"):
        raise ValueError(f"retarget failed: {result}")
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = result["frames"]

    # The source rig and its clip are scaffolding: remove them so neither the
    # .blend copy nor the GLB carries a second skeleton or a foreign action.
    bpy.data.objects.remove(source, do_unlink=True)
    if source_action is not None and source_action.users == 0:
        bpy.data.actions.remove(source_action)
    for orphan in [arm for arm in bpy.data.armatures if arm.users == 0]:
        bpy.data.armatures.remove(orphan)

    action = target.animation_data.action
    keyed = sum(len(curve.keyframe_points) for curve in _fcurves(action))
    travel = None
    if result.get("hips") and result["hips"] in target.pose.bones:
        hips_bone = target.pose.bones[result["hips"]]
        scene.frame_set(result["frames"][0])
        first = target.matrix_world @ hips_bone.head
        scene.frame_set(result["frames"][1])
        travel = round((target.matrix_world @ hips_bone.head - first).length, 3)
    previews = _render_previews(args.preview_dir, target, result["frames"], args.preview_size)
    clip = args.name or os.path.splitext(os.path.basename(args.bvh))[0]
    _export(os.path.abspath(args.out_glb), target, clip)
    if args.out_blend:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(args.out_blend), copy=True)
    payload = {
        "ok": True,
        "target": target.name,
        "action": result["action"],
        "frames": result["frames"],
        "fps": scene.render.fps / (scene.render.fps_base or 1.0),
        "mapped": result["mapped"],
        "target_bones": len(target.data.bones),
        "hips": result.get("hips"),
        "hips_scale": result.get("hips_scale"),
        # A hips bone with a side (Rigify's pelvis.L) is a helper beside the hips, not the hips.
        "unmapped_key_parts": [part for part in result.get("unmapped_key_parts") or [] if part not in ("hips.L", "hips.R")],
        "max_error_deg": result.get("max_error_deg"),
        "keys": keyed,
        "in_place": bool(args.in_place),
        "rest_alignment": alignment,
        "limb_repairs": repaired,
        "bone_map": os.path.basename(map_path),
        "travel": travel,
        "previews": previews,
        "blender": bpy.app.version_string,
    }
    print("RETARGET " + json.dumps(payload))
    return 0


def _fcurves(action):
    """F-curves of a (slotted, Blender 4.4+) or legacy action."""
    curves = list(getattr(action, "fcurves", []) or [])
    if curves:
        return curves
    for layer in getattr(action, "layers", []):
        for strip in layer.strips:
            for bag in getattr(strip, "channelbags", []):
                curves += list(bag.fcurves)
    return curves


if __name__ == "__main__":
    try:
        code = main()
    except BaseException as exc:
        if isinstance(exc, SystemExit) and not exc.code:
            raise
        # The cause as data on the last line, which the adapter reads.
        print("RETARGET " + json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        sys.stdout.flush()
        os._exit(1)
    raise SystemExit(code)
