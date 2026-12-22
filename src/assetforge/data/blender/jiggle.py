"""Add baked jiggle physics bones to a rigged character.

Runs inside Blender against a .blend (opened by the adapter's command line)
or a GLB (imported here). For each driver bone (chest / hair roots / skirt
roots, or explicit names) a secondary bone is inserted: chest secondaries
carry painted vertex weights near the driver, hair/skirt secondaries sit
between the root and its children so the whole strand swings. A spring
simulation then bakes rotation keys onto every secondary, driven by the
driver bone's own animation — the result travels with the file and needs
no addon at runtime.

    blender -b in.blend -P jiggle.py -- --out-blend out.blend --regions chest
            --stiffness 90 --damping 0.25 [--preview-dir previews]

Driver patterns live in assetforge.lattice (JIGGLE_DRIVER_PATTERNS) so the
recipe's validation and this script cannot drift apart.
"""

import argparse
import json
import math
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import afblender  # noqa: E402
from mathutils import Quaternion, Vector

_src = os.environ.get("ASSETFORGE_SRC")
if not _src:
    raise SystemExit("ASSETFORGE_SRC is not set")
if _src not in sys.path:
    sys.path.insert(0, _src)

from assetforge.lattice import BREAST_WORDS, JIGGLE_DRIVER_PATTERNS, bone_side  # noqa: E402

SECONDARY_PREFIX = "AF_Jig_"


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


def _use_eevee(scene):
    """EEVEE under its id for this Blender: BLENDER_EEVEE (4.2 renamed the
    legacy engine away; 5.x uses BLENDER_EEVEE again), BLENDER_EEVEE_NEXT
    (4.2-4.5)."""
    return afblender.eevee_engine(scene)


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="")
    parser.add_argument("--out-blend", required=True)
    parser.add_argument("--regions", default="chest")
    parser.add_argument("--bones", default="")
    parser.add_argument("--stiffness", type=float, default=90.0)
    parser.add_argument("--damping", type=float, default=0.25)
    parser.add_argument("--amplitude", type=float, default=0.65)
    parser.add_argument("--gravity", type=float, default=0.0)
    parser.add_argument("--frames", default="")
    parser.add_argument("--preview-dir", default="")
    parser.add_argument("--preview-size", type=int, default=480)
    return parser.parse_args(argv)


def _armatures():
    return [obj for obj in bpy.data.objects if obj.type == "ARMATURE"]


def _meshes_for(armature):
    return [obj for obj in bpy.data.objects
            if obj.type == "MESH" and obj.data.vertices
            and any(mod.type == "ARMATURE" and mod.object == armature for mod in obj.modifiers)]


def _bone_name(bone):
    """Bone name as str, or None when the stored bytes are not valid UTF-8.

    Daz-exported rigs can carry names in legacy encodings; addressing such
    a bone from Python text is impossible anyway, so matching skips it
    instead of dying mid-run.
    """
    try:
        return bone.name
    except UnicodeDecodeError:
        return None


def _chain_group_names(driver, region=None):
    """Driver bone name plus its descendant bone names (decodable ones).

    Breast verts are skinned across the whole DEF-breast chain, not just
    the root link, so the paint share reads the chain's total weight. For a
    chest driver only descendants that are themselves breast bones count:
    a torso fallback (VRM J_Bip_C_Chest) would otherwise pull in the neck,
    head and arms and paint jiggle onto them.
    """
    names = []
    stack = [driver]
    while stack:
        bone = stack.pop()
        name = _bone_name(bone)
        if name is not None and (bone is driver or region != "chest"
                                 or any(word in name.lower() for word in BREAST_WORDS)):
            names.append(name)
            stack.extend(bone.children)
        elif name is None and region != "chest":
            stack.extend(bone.children)
    return names


def _find_drivers(armature, regions, explicit):
    """(region, bone) pairs this pass will jiggle, in armature bone order."""
    bones = [bone for bone in armature.data.bones if _bone_name(bone) is not None]
    if explicit:
        wanted = set(explicit)
        return [("custom", bone) for bone in bones if _bone_name(bone) in wanted]
    found = []
    for region in regions:
        patterns = JIGGLE_DRIVER_PATTERNS.get(region, ())
        chosen = []
        for pattern in patterns:
            hits = [bone for bone in bones
                    if pattern in _bone_name(bone).lower() and bone.use_deform
                    and not _bone_name(bone).startswith(SECONDARY_PREFIX)]
            if region in ("hair", "skirt") or pattern in ("breast", "pectoral"):
                # Chain roots only: a matched bone whose parent is not itself
                # matched. (Rigify parents DEF-breast to MCH-breast, so a
                # name-based test on the parent would exclude every root.)
                # Hair/skirt also keep matched bones whose stem differs from
                # their parent's (HairLongB.* under HairLongRoot): those are
                # distinct visible locks and need their own spring stage; a
                # single root spring leaves them swinging rigidly as one mass.
                matched = {_bone_name(bone) for bone in hits}

                def _stem(name):
                    lowered = name.lower()
                    while True:
                        stripped = lowered.rstrip("0123456789.")
                        if stripped == lowered:
                            break
                        lowered = stripped
                    for suffix in (".l", ".r", "_l", "_r", "left", "right"):
                        if lowered.endswith(suffix):
                            lowered = lowered[: -len(suffix)]
                            break
                    return lowered.rstrip("0123456789.").rstrip(".")

                hits = [bone for bone in hits
                        if bone.parent is None
                        or _bone_name(bone.parent) not in matched
                        or (region in ("hair", "skirt")
                            and _stem(_bone_name(bone)) != _stem(_bone_name(bone.parent)))]
            if region in ("hair", "skirt"):
                # Union across patterns: HairF strands and Braid chains are
                # both hair; first-pattern-wins would miss the braids.
                chosen.extend(bone for bone in hits if bone not in chosen)
            elif hits:
                chosen = hits
                break
        if region == "chest":
            # One driver system per side: Rigify rigs carry both DEF-breast
            # and the original Breast bones over the same verts; painting
            # both splits weights by processing order and the two springs
            # fight. Prefer DEF- (the deform system the skinning targets).
            best = {}
            for bone in chosen:
                key = bone_side(_bone_name(bone))
                rank = (0 if _bone_name(bone).upper().startswith("DEF-") else 1, len(best))
                if key not in best or rank < best[key][0]:
                    best[key] = (rank, bone)
            chosen = [bone for _, bone in best.values()]
        found.extend((region, bone) for bone in chosen if (region, bone) not in found)
    return found


def _verts_in_armature_space(meshes, armature):
    """(mesh, [Vector]) pairs: every vertex expressed in armature space."""
    inverse = armature.matrix_world.inverted()
    result = []
    for mesh in meshes:
        transform = inverse @ mesh.matrix_world
        result.append((mesh, [transform @ vert.co for vert in mesh.data.vertices]))
    return result


def _weighted_centroid(points_weights):
    total = sum(weight for _, weight in points_weights)
    if total <= 0:
        return None
    centre = Vector((0.0, 0.0, 0.0))
    for point, weight in points_weights:
        centre += point * weight
    return centre / total


def _region_weights(driver_head, verts_by_mesh, radius):
    """Gaussian proximity weights around a driver head, per mesh."""
    per_mesh = []
    for mesh, points in verts_by_mesh:
        weights = []
        for point in points:
            dist = (point - driver_head).length
            weights.append(math.exp(-((dist / max(radius, 1e-9)) ** 2)))
        per_mesh.append((mesh, weights))
    return per_mesh


def _add_secondary(armature, name, head, tail, parent_bone):
    bone = armature.data.edit_bones.new(name)
    bone.head = head
    bone.tail = tail
    bone.parent = parent_bone
    bone.use_connect = False
    bone.use_deform = True
    return bone


def _link_to_scene(obj) -> bool:
    """Link obj into the scene collection if the view layer cannot see it.

    Daz-export rigs often live in excluded collections; mode_set then
    silently does nothing even with a temp override. Returns True when this
    call added the link (so the caller can undo exactly that).
    """
    scene_collection = bpy.context.scene.collection
    if obj.name in scene_collection.objects:
        return False
    scene_collection.objects.link(obj)
    return True


def _frame_range(armature, explicit):
    if explicit:
        return explicit
    action = None
    if armature.animation_data and armature.animation_data.action:
        action = armature.animation_data.action
    if action is not None:
        start, end = (int(action.frame_range[0]), int(action.frame_range[1]))
        if end > start:
            return start, end
    scene = bpy.context.scene
    return int(scene.frame_start), int(scene.frame_end)


def _driver_world_series(armature, drivers, frame_range):
    """Per-frame rigid-follow anchor/tip world points for each secondary.

    Returns {secondary_bone_name: [(frame, anchor_world, tip_world), ...]}
    plus the rest-direction data the bake needs. Driver matrices are read
    from the evaluated depsgraph so existing animation drives the spring.
    """
    scene = bpy.context.scene
    series = {name: [] for name in drivers}
    rest = {}
    for name, spec in drivers.items():
        rest[name] = spec
    for frame in range(frame_range[0], frame_range[1] + 1):
        scene.frame_set(frame)
        dg = bpy.context.evaluated_depsgraph_get()
        evaluated = armature.evaluated_get(dg)
        for name, spec in drivers.items():
            pose = evaluated.pose.bones[spec["driver"]]
            follow = pose.matrix @ spec["driver_rest_inv"]
            anchor = armature.matrix_world @ (follow @ spec["head_rest"])
            tip = armature.matrix_world @ (follow @ spec["tail_rest"])
            series[name].append((frame, Vector(anchor), Vector(tip)))
    return series


def _simulate(series, stiffness, damping, gravity, fps):
    """Spring the tip toward its rigid-follow point; return per-frame tips.

    Damping acts on the tip's velocity *relative* to the rigid point's
    velocity. Damping absolute velocity instead fights the anchor's own
    motion: the tip then lags by an amount proportional to how fast the
    driver moves, which reads as the jiggle not following the body.
    """
    if not series:
        return []
    steps = 8
    dt_frame = 1.0 / max(float(fps), 1.0)
    dt = dt_frame / steps
    damp_c = 2.0 * damping * math.sqrt(max(stiffness, 1e-9))
    max_swing = 0.8  # radians from the rigid direction; a safety ceiling
    _, anchor0, tip0 = series[0]
    tip = Vector(tip0)
    vel = Vector((0.0, 0.0, 0.0))
    length = max((tip0 - anchor0).length, 1e-9)
    result = []
    for index, (frame, anchor, rigid_tip) in enumerate(series):
        next_anchor, next_rigid = anchor, rigid_tip
        if index + 1 < len(series):
            _, next_anchor, next_rigid = series[index + 1]
        rigid_vel = (next_rigid - rigid_tip) / dt_frame
        for step in range(steps):
            frac = step / steps
            cur_anchor = anchor.lerp(next_anchor, frac)
            cur_rigid = rigid_tip.lerp(next_rigid, frac)
            accel = (cur_rigid - tip) * stiffness - (vel - rigid_vel) * damp_c
            accel.z -= gravity
            vel += accel * dt
            tip += vel * dt
            offset = tip - cur_anchor
            rigid_offset = cur_rigid - cur_anchor
            if offset.length > 1e-12 and rigid_offset.length > 1e-12:
                swing = offset.normalized().angle(rigid_offset.normalized())
                if swing > max_swing:
                    axis = rigid_offset.normalized().cross(offset.normalized())
                    if axis.length > 1e-12:
                        clamped = Quaternion(axis.normalized(), max_swing) @ rigid_offset.normalized()
                        tip = cur_anchor + clamped * length
                        offset = tip - cur_anchor
                tip = cur_anchor + offset.normalized() * length
        result.append((frame, Vector(tip), Vector(anchor)))
    return result


def _render_previews(preview_dir, armature, secondary_names, frame_range, size):
    if not preview_dir:
        return {}
    os.makedirs(preview_dir, exist_ok=True)
    scene = bpy.context.scene
    meshes = _meshes_for(armature)
    points = []
    for mesh in meshes:
        for corner in mesh.bound_box:
            points.append(mesh.matrix_world @ Vector(corner))
    if not points:
        return {}
    low = Vector((min(p.x for p in points), min(p.y for p in points), min(p.z for p in points)))
    high = Vector((max(p.x for p in points), max(p.y for p in points), max(p.z for p in points)))
    centre = (low + high) / 2
    span = max(high.z - low.z, 0.1)
    hidden = {}
    for obj in bpy.data.objects:
        hidden[obj.name] = obj.hide_render
        if obj.name.startswith(("WGT-", "cs_")) or obj.type == "ARMATURE":
            obj.hide_render = True
    cam_data = bpy.data.cameras.new("AF_Jiggle_Cam")
    cam = bpy.data.objects.new("AF_Jiggle_Cam", cam_data)
    bpy.context.collection.objects.link(cam)
    cam.location = (centre.x, centre.y - span * 2.2, centre.z + span * 0.05)
    cam.rotation_euler = (centre - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = span * 1.15
    cam_data.clip_end = span * 30
    sun_data = bpy.data.lights.new("AF_Jiggle_Sun", "SUN")
    sun_data.energy = 3.0
    sun = bpy.data.objects.new("AF_Jiggle_Sun", sun_data)
    bpy.context.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(55), 0, math.radians(25))
    cam.hide_render = False
    sun.hide_render = False
    previous = (scene.camera, scene.render.engine, scene.world,
                scene.render.resolution_x, scene.render.resolution_y)
    # A temporary World: tinting the scene's own one would ship the preview
    # background in the saved copy.
    world = bpy.data.worlds.new("AF_Jiggle_World")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.10, 0.10, 0.12, 1)
    scene.camera = cam
    _use_eevee(scene)
    scene.render.resolution_x = max(160, int(size * 0.57))
    scene.render.resolution_y = size
    scene.render.film_transparent = False
    start, end = frame_range
    # Rest frames cannot show runtime deformation: besides the first frame, render the frames where
    # the secondary bones swing furthest from rest (the deformation limits a viewer will see).
    peaks = _peak_frames(scene, armature, secondary_names, start, end)
    picks = sorted({start, end, *[frame for frame, _ in peaks]} or {start})
    if len(picks) < 4:
        picks = sorted(set(picks) | {start + (end - start) // 2})
    peak_set = {frame for frame, _ in peaks}
    written = []
    try:
        for frame in picks:
            scene.frame_set(frame)
            name = f"jiggle-frame-{frame:04d}{'-peak' if frame in peak_set else ''}.png"
            _still(scene, os.path.join(preview_dir, name))
            written.append(name)
    finally:
        scene.camera, scene.render.engine, scene.world = previous[0], previous[1], previous[2]
        scene.render.resolution_x, scene.render.resolution_y = previous[3], previous[4]
        bpy.data.worlds.remove(world)
        for obj in bpy.data.objects:
            if obj.name in hidden:
                obj.hide_render = hidden[obj.name]
        for extra in (cam, sun):
            bpy.data.objects.remove(extra, do_unlink=True)
        bpy.data.cameras.remove(cam_data)
        bpy.data.lights.remove(sun_data)
    return {"previews": written, "peak_frames": [{"frame": f, "deflection_deg": round(a, 2)} for f, a in peaks]}


def _peak_frames(scene, armature, names, start, end, count=2):
    """The `count` frames (at least 3 apart) where a secondary bone is rotated furthest from rest."""
    scores = []
    for frame in range(start, end + 1):
        scene.frame_set(frame)
        worst = 0.0
        for name in names:
            bone = armature.pose.bones.get(name)
            if bone is not None:
                worst = max(worst, bone.matrix_basis.to_quaternion().angle)
        scores.append((math.degrees(worst), frame))
    picked = []
    for angle, frame in sorted(scores, reverse=True):
        if angle <= 0.01:
            break
        if all(abs(frame - other) >= 3 for other, _ in picked):
            picked.append((frame, angle))
        if len(picked) == count:
            break
    return picked


def main() -> int:
    args = _args()
    if args.input:
        afblender.empty_scene()
        bpy.ops.import_scene.gltf(filepath=args.input)
    regions = [item.strip() for item in args.regions.split(",") if item.strip()]
    if regions == ["all"]:
        regions = ["chest", "hair", "skirt"]
    explicit = [item.strip() for item in args.bones.split(",") if item.strip()]
    career = []
    secondaries = {}
    painted = {}
    previews = {}
    fps = bpy.context.scene.render.fps / max(bpy.context.scene.render.fps_base, 1e-9)
    for armature in _armatures():
        drivers = _find_drivers(armature, regions, explicit)
        if not drivers:
            continue
        meshes = _meshes_for(armature)
        if not meshes:
            continue  # a rig no target mesh binds to cannot jiggle anything
        verts_by_mesh = _verts_in_armature_space(meshes, armature)
        frame_range = _frame_range(armature, tuple(int(p) for p in args.frames.split("-")) if args.frames else None)
        specs = {}
        # The armature may sit in a collection outside the active view
        # layer (Daz exports do), where mode_set silently no-ops even under
        # a temp override. Link it into the scene collection and make it
        # the real active object for the edit session, then undo both.
        linked = _link_to_scene(armature)
        bpy.context.view_layer.objects.active = armature
        armature.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        if not armature.data.edit_bones:
            raise RuntimeError(f"could not enter edit mode on armature {armature.name}")
        for region, driver in drivers:
            driver_name = _bone_name(driver)
            driver_edit = armature.data.edit_bones[driver_name]
            bone_length = max(driver.length, 1e-6)
            radius = bone_length * 2.4
            weights = _region_weights(driver.head_local, verts_by_mesh, radius)
            # Weighted centroid over all verts near the driver.
            near = []
            for mesh, points in verts_by_mesh:
                for point in points:
                    dist = (point - driver.head_local).length
                    if dist < radius * 2:
                        near.append((point, math.exp(-((dist / radius) ** 2))))
            centroid = _weighted_centroid(near) or Vector(driver.head_local)
            sides = [(None, centroid, weights)]
            if region in ("chest", "custom") and bone_side(driver_name) == "C":
                left = [(p, w) for p, w in near if p.x < centroid.x]
                right = [(p, w) for p, w in near if p.x >= centroid.x]
                if left and right and min(
                        sum(w for _, w in left), sum(w for _, w in right)) > 0.15 * sum(w for _, w in near):
                    sides = [("L", _weighted_centroid(left) or centroid, None),
                             ("R", _weighted_centroid(right) or centroid, None)]
            for side, centre_pt, _ in sides:
                name = SECONDARY_PREFIX + driver_name + (f".{side}" if side else "")
                if name in armature.data.bones:
                    continue
                if region in ("hair", "skirt"):
                    head = Vector(driver.head_local)
                    tail = Vector(driver.tail_local)
                    secondary = _add_secondary(armature, name, head, tail, driver_edit)
                    for child in list(driver_edit.children):
                        if child.name != name:
                            child.parent = secondary
                else:
                    direction = centre_pt - driver.head_local
                    if direction.length < 1e-9:
                        direction = Vector((0.0, -0.7, -0.7))
                    direction.normalize()
                    head = centre_pt
                    tail = head + direction * bone_length * 0.55
                    secondary = _add_secondary(armature, name, head, tail, driver_edit)
                specs[name] = {
                    "driver": driver_name,
                    "driver_groups": _chain_group_names(driver, region),
                    "segments": [(Vector(armature.data.bones[g].head_local),
                                  Vector(armature.data.bones[g].tail_local))
                                 for g in _chain_group_names(driver, region) if g in armature.data.bones],
                    "region": region,
                    "head_rest": Vector(secondary.head),
                    "tail_rest": Vector(secondary.tail),
                    "driver_rest_inv": driver.matrix_local.inverted(),
                    "weights": weights if side is None else None,
                    "side_centre": centre_pt,
                    "radius": radius,
                }
                secondaries[name] = {"armature": armature.name, "driver": driver_name, "region": region}
        bpy.ops.object.mode_set(mode="OBJECT")
        armature.select_set(False)
        if linked:
            bpy.context.scene.collection.objects.unlink(armature)
        if not specs:
            continue
        # Paint weights: scale existing deform weights down, add ours.
        # Chest shares come from each vertex's existing weight on the driver
        # chain (every clothing layer over the same skin then takes the
        # identical share and moves as one piece); hair/skirt shares come
        # from proximity to the strand polyline (spine-weighted back hair
        # still swings). A per-vertex cumulative cap at `amplitude` stops
        # many overlapping strands stacking a vertex to ~100% secondary,
        # which read as the whole hair mass swinging detached.
        share_by_mesh: dict[str, list[float]] = {}
        deform_names = {bone.name for bone in armature.data.bones if bone.use_deform}
        deform_indexes: dict[str, set[int]] = {}
        # Dominant skinning group per vertex, snapshot before any painting
        # mutates weights. Strand painting must never reach face/head verts:
        # eligibility below checks this snapshot, not proximity alone.
        dominant_by_mesh: dict[str, list[str | None]] = {}
        for mesh, _points in verts_by_mesh:
            dominants: list[str | None] = []
            for vertex in mesh.data.vertices:
                best_name, best_weight = None, -1.0
                for entry in vertex.groups:
                    if entry.weight > best_weight:
                        best_weight = entry.weight
                        best_name = mesh.vertex_groups[entry.group].name
                dominants.append(best_name)
            dominant_by_mesh[mesh.name] = dominants
        for name, spec in specs.items():
            is_strand = spec["region"] in ("hair", "skirt")
            segments = spec.get("segments") or []
            # Local falloff from the root bone's own length, NOT the total
            # chain length: a long chain's 35% would paint half the head.
            root_len = (segments[0][1] - segments[0][0]).length if segments else 0.1
            paint_radius = min(max(0.6 * root_len, 0.035), 0.10)
            chain_center = None
            chain_bound = 0.0
            if segments:
                endpoints = [point for seg in segments for point in seg]
                chain_center = sum(endpoints, Vector((0.0, 0.0, 0.0))) / len(endpoints)
                chain_bound = max((point - chain_center).length for point in endpoints) + paint_radius * 3.0
            for mesh, points in verts_by_mesh:
                group = mesh.vertex_groups.get(name) or mesh.vertex_groups.new(name=name)
                driver_group = mesh.vertex_groups.get(spec["driver"])
                existing = None
                chain_groups = [mesh.vertex_groups.get(group_name) for group_name in spec.get("driver_groups", [])]
                chain_groups = [group for group in chain_groups if group is not None]
                if chain_groups:
                    chain_indexes = {group.index for group in chain_groups}
                    existing = [0.0] * len(points)
                    for vertex in mesh.data.vertices:
                        total = 0.0
                        for entry in vertex.groups:
                            if entry.group in chain_indexes:
                                total += entry.weight
                        existing[vertex.index] = total
                elif driver_group is not None:
                    existing = [0.0] * len(points)
                    for vertex in mesh.data.vertices:
                        for entry in vertex.groups:
                            if entry.group == driver_group.index:
                                existing[vertex.index] = entry.weight
                                break
                per_mesh = dict((m.name, w) for m, w in spec["weights"]) if spec["weights"] is not None else None
                mesh_weights = per_mesh.get(mesh.name) if per_mesh else None
                mesh_has_chain = existing is not None and sum(1 for w in existing if w > 0.02) > max(1, len(points) // 100)
                for index, point in enumerate(points):
                    if is_strand:
                        # Proximity to the strand polyline: back hair weighted
                        # to spine bones (rigid by skinning) still gets a
                        # secondary share near the chain, so long hair swings
                        # instead of staying glued to the torso. The bounding
                        # sphere rejects distant verts before segment math.
                        # Eligibility: only verts already on the chain, or
                        # dominantly spine/neck weighted (back hair). Face and
                        # head verts dominantly weighted elsewhere are never
                        # painted — proximity alone would make the face ride
                        # the hair springs.
                        chain_weight = existing[index] if existing is not None else 0.0
                        dominant = dominant_by_mesh.get(mesh.name, [None] * len(points))[index]
                        # Spine/neck eligibility only on meshes that already
                        # participate in this chain's skinning: temple skin
                        # on the body mesh is dominantly spine-weighted too,
                        # and proximity alone would make it ride the springs.
                        eligible = chain_weight > 0.02 or (
                            mesh_has_chain
                            and dominant is not None
                            and ("spine" in dominant.lower() or "neck" in dominant.lower()))
                        if not eligible or chain_center is None or (point - chain_center).length > chain_bound:
                            weight = 0.0
                        else:
                            best = None
                            for seg_head, seg_tail in segments:
                                seg = seg_tail - seg_head
                                seg_len2 = seg.dot(seg)
                                if seg_len2 < 1e-12:
                                    dist = (point - seg_head).length
                                else:
                                    t = max(0.0, min(1.0, (point - seg_head).dot(seg) / seg_len2))
                                    dist = (point - (seg_head + seg * t)).length
                                if best is None or dist < best:
                                    best = dist
                            proximity = math.exp(-((best / paint_radius) ** 2)) if best is not None else 0.0
                            weight = args.amplitude * 0.5 * proximity
                    elif existing is not None:
                        weight = args.amplitude * min(1.0, existing[index] * 1.8)
                        if mesh_weights is None:
                            dist = (point - spec["side_centre"]).length
                            weight *= math.exp(-((dist / max(spec["radius"] * 1.6, 1e-9)) ** 2))
                    elif mesh_weights is not None:
                        weight = args.amplitude * mesh_weights[index]
                    else:
                        dist = (point - spec["side_centre"]).length
                        weight = args.amplitude * math.exp(-((dist / max(spec["radius"], 1e-9)) ** 2))
                    weight = min(weight, 0.85)
                    share = share_by_mesh.setdefault(mesh.name, [0.0] * len(points))
                    weight = min(weight, max(0.0, args.amplitude - share[index]))
                    if weight <= 0.01:
                        continue
                    vertex = mesh.data.vertices[index]
                    # Only skinning weights make room for the secondary:
                    # masks and other non-deform groups keep their values.
                    for group_entry in vertex.groups:
                        if group_entry.group in deform_indexes.setdefault(mesh.name, {
                                g.index for g in mesh.vertex_groups if g.name in deform_names}):
                            group_entry.weight *= (1.0 - weight)
                    group.add([index], weight, "REPLACE")
                    share[index] += weight
                    painted[mesh.name] = painted.get(mesh.name, 0) + 1
        # Bake the spring onto the secondaries.
        if armature.animation_data is None:
            armature.animation_data_create()
        if armature.animation_data.action is None:
            armature.animation_data.action = bpy.data.actions.new(f"{armature.name}_AF_Jiggle")
        series = _driver_world_series(armature, specs, frame_range)
        max_lag = 0.0
        keyed = 0
        simulated_by_name = {
            # Hair and skirts are lighter than chest mass: scale the spring
            # per region so shipped defaults lag visibly instead of tracking
            # rigidly (at stiffness 90 a gentle head sway lags ~3 mm).
            name: _simulate(series[name], args.stiffness * {"hair": 0.45, "skirt": 0.6}.get(spec["region"], 1.0),
                            args.damping, args.gravity, fps)
            for name, spec in specs.items()
        }
        for pose_bone_name in specs:
            armature.pose.bones[pose_bone_name].rotation_mode = "QUATERNION"
        # Frame-major: one depsgraph evaluation per frame for every
        # secondary (27 hair strands would otherwise re-evaluate per bone).
        frames = [frame for frame, _, _ in next(iter(series.values()))] if series else []
        for index, frame in enumerate(frames):
            scene = bpy.context.scene
            scene.frame_set(frame)
            dg = bpy.context.evaluated_depsgraph_get()
            evaluated = armature.evaluated_get(dg)
            pose_rots = {}
            for spec in specs.values():
                if spec["driver"] not in pose_rots:
                    pose_rots[spec["driver"]] = evaluated.pose.bones[spec["driver"]].matrix.to_3x3()
            for name, spec in specs.items():
                _, tip_world, anchor_world = simulated_by_name[name][index]
                pose_bone = armature.pose.bones[name]
                secondary_rest = armature.data.bones[name]
                # tail dir in armature space = pose_rot @ rest_rot^-1 @ sec_rest_rot @ q @ +Y
                # => q @ +Y = sec_rest_rot^-1 @ rest_rot @ pose_rot^-1 @ arm_dir
                world_dir = (tip_world - anchor_world)
                if world_dir.length < 1e-12:
                    continue
                world_dir.normalize()
                arm_dir = (armature.matrix_world.inverted().to_3x3() @ world_dir).normalized()
                pose_rot = pose_rots[spec["driver"]]
                rest_rot = armature.data.bones[spec["driver"]].matrix_local.to_3x3()
                target_local = (secondary_rest.matrix_local.to_3x3().inverted()
                                @ (rest_rot @ (pose_rot.inverted() @ arm_dir))).normalized()
                q = Vector((0.0, 1.0, 0.0)).rotation_difference(target_local)
                pose_bone.rotation_quaternion = q
                pose_bone.keyframe_insert("rotation_quaternion", frame=frame)
                keyed += 1
                angle = math.degrees(q.angle) if hasattr(q, "angle") else 0.0
                # lag vs identity rotation is small when tracking rigidly;
                # report the largest applied secondary angle instead.
                max_lag = max(max_lag, angle)
        career.append({
            "armature": armature.name,
            "drivers": sorted({spec["driver"] for spec in specs.values()}),
            "secondaries": sorted(specs),
            "frames": list(frame_range),
            "keyed": keyed,
            "max_angle_deg": round(max_lag, 2),
        })
        if args.preview_dir:
            previews = _render_previews(args.preview_dir, armature, sorted(specs), frame_range, args.preview_size)
    if not career:
        raise RuntimeError("no driver bones matched; name them with bones= or pick regions chest/hair/skirt")
    os.makedirs(os.path.dirname(os.path.abspath(args.out_blend)) or ".", exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=args.out_blend)
    payload = {
        "ok": True,
        "regions": regions,
        "secondaries": secondaries,
        "painted_vertices": painted,
        "bakes": career,
        "blend": os.path.basename(args.out_blend),
        **previews,
    }
    print("JIGGLE " + json.dumps(payload))
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except BaseException as exc:
        if isinstance(exc, SystemExit) and not exc.code:
            raise
        print("JIGGLE " + json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        sys.stdout.flush()
        os._exit(1)
    raise SystemExit(code)
