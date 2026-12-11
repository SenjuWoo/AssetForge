"""Helpers shared by AssetForge's Blender scripts.

Import it the way the scripts import meshkit: put this folder on sys.path first.
Only bpy, numpy and mathutils are used, so it loads in any Blender 4.2+.

- empty_scene(): a clean scene without bpy.ops.wm.read_factory_settings, which
  resets the preferences, sees every user extension as disabled and lets
  Blender's wheel sync delete their extracted wheels from the shared
  site-packages (reported on Blender 5.3.1 by a field project; not reproduced
  here, so AssetForge also redirects BLENDER_USER_EXTENSIONS for every child).
- eevee_engine(): the EEVEE id for this Blender (BLENDER_EEVEE in 4.1- and
  5.x, BLENDER_EEVEE_NEXT in 4.2-4.5). Never assign one id inside a bare
  try/except: a miss silently leaves Cycles (or Workbench) rendering.
- preview_profile(): a cheap render profile for review renders, recorded so a
  slow render is explained by its settings.
- material_features() / export_loss(): what a material carries that a glTF
  route drops, so "it looks flatter in the engine" is attributable.
- transfer_shape_keys(): carry shape keys (and the action driving them) from a
  dense mesh to its decimated copy by k-nearest averaging.
- gltf_export(): the glTF exporter with keyword arguments filtered to the ones
  this Blender knows, so a renamed option is reported instead of raising.
"""
from __future__ import annotations

import contextlib
import math

import bpy
import numpy as np

EEVEE_IDS = ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT")


def empty_scene() -> None:
    """An empty scene with factory startup data, leaving preferences and extensions alone."""
    if bpy.context.mode != "OBJECT" and bpy.context.object is not None:
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.wm.read_homefile(use_empty=True, use_factory_startup=True)


def eevee_engine(scene) -> str:
    """Set EEVEE under the id this Blender uses and return it; raise when there is none."""
    known = scene.render.bl_rna.properties["engine"].enum_items.keys()
    for name in EEVEE_IDS:
        if name in known:
            scene.render.engine = name
            if scene.render.engine != name:
                raise RuntimeError(f"Blender refused render engine {name}")
            return name
    raise RuntimeError(f"this Blender has no EEVEE engine (engines: {', '.join(known)})")


def cycles_gpu(scene, samples: int) -> str:
    """Cycles on the best GPU backend found (OptiX, CUDA, HIP, oneAPI, Metal), else CPU."""
    scene.render.engine = "CYCLES"
    picked = "CPU"
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
            try:
                prefs.compute_device_type = kind
            except TypeError:
                continue
            prefs.get_devices()
            if any(d.type == kind for d in prefs.devices):
                for d in prefs.devices:
                    d.use = d.type == kind
                picked = kind
                break
    except (KeyError, AttributeError):
        pass
    scene.cycles.device = "GPU" if picked != "CPU" else "CPU"
    scene.cycles.samples = int(samples)
    return picked


def render_settings(scene) -> dict:
    """What a render will actually cost: engine, samples, size, the largest subdivision level."""
    engine = scene.render.engine
    if engine == "CYCLES":
        samples = int(scene.cycles.samples)
    elif engine in EEVEE_IDS:
        samples = int(getattr(scene.eevee, "taa_render_samples", 0))
    else:
        samples = 0
    levels = [m.render_levels for ob in scene.objects if ob.type == "MESH"
              for m in ob.modifiers if m.type == "SUBSURF" and m.show_render]
    pct = scene.render.resolution_percentage / 100.0
    return {"engine": engine, "samples": samples,
            "size": [int(scene.render.resolution_x * pct), int(scene.render.resolution_y * pct)],
            "subdivision_render_levels": max(levels) if levels else 0,
            "raytracing": bool(getattr(scene.eevee, "use_raytracing", False)) if engine in EEVEE_IDS else None}


@contextlib.contextmanager
def preview_profile(scene, tier: str = "preview", max_size: int = 512):
    """Cheap review renders: subdivision render levels capped at 1, EEVEE 8 samples and no ray tracing,
    Cycles at most 16 samples, the longer side at most `max_size`. Everything is restored on exit, so
    a .blend saved afterwards keeps its hero settings. `tier="final"` changes nothing. Yields the
    effective settings dict, filled in on entry."""
    if tier != "preview":
        yield render_settings(scene)
        return
    saved_mods = []
    for ob in scene.objects:
        if ob.type != "MESH":
            continue
        for m in ob.modifiers:
            if m.type == "SUBSURF" and m.render_levels > 1:
                saved_mods.append((m, m.render_levels))
                m.render_levels = 1
    saved = {"x": scene.render.resolution_x, "y": scene.render.resolution_y,
             "pct": scene.render.resolution_percentage}
    long_side = max(scene.render.resolution_x, scene.render.resolution_y) * scene.render.resolution_percentage / 100
    if long_side > max_size:
        scene.render.resolution_percentage = max(1, int(100 * max_size / max(scene.render.resolution_x,
                                                                              scene.render.resolution_y)))
    eevee = {}
    if scene.render.engine in EEVEE_IDS:
        for key, value in (("taa_render_samples", 8), ("use_raytracing", False), ("use_shadows", True)):
            if hasattr(scene.eevee, key):
                eevee[key] = getattr(scene.eevee, key)
                if key == "taa_render_samples":
                    value = min(int(eevee[key]), value)
                setattr(scene.eevee, key, value)
    cycles = None
    if scene.render.engine == "CYCLES":
        cycles = scene.cycles.samples
        scene.cycles.samples = min(int(cycles), 16)
    try:
        settings = render_settings(scene)
        settings["tier"] = "preview"
        yield settings
    finally:
        for m, level in saved_mods:
            m.render_levels = level
        scene.render.resolution_x, scene.render.resolution_y = saved["x"], saved["y"]
        scene.render.resolution_percentage = saved["pct"]
        for key, value in eevee.items():
            setattr(scene.eevee, key, value)
        if cycles is not None:
            scene.cycles.samples = cycles


# ------------------------------------------------------------------ material inventory
PROCEDURAL_NODES = {"TEX_NOISE", "TEX_VORONOI", "TEX_WAVE", "TEX_MAGIC", "TEX_GRADIENT", "TEX_CHECKER",
                    "TEX_BRICK", "TEX_MUSGRAVE", "TEX_WHITE_NOISE", "TEX_GABOR", "ATTRIBUTE", "VALTORGB",
                    "BUMP", "AMBIENT_OCCLUSION", "LAYER_WEIGHT", "FRESNEL", "GEOMETRY"}
FEATURE_SOCKETS = {"subsurface": "Subsurface Weight", "coat": "Coat Weight", "sheen": "Sheen Weight",
                   "transmission": "Transmission Weight"}


def _upstream(socket, seen=None):
    seen = set() if seen is None else seen
    for link in socket.links:
        node = link.from_node
        if node.name in seen:
            continue
        seen.add(node.name)
        yield node
        for inp in node.inputs:
            if inp.is_linked:
                yield from _upstream(inp, seen)


def principled(mat):
    if mat is None or not mat.use_nodes or mat.node_tree is None:
        return None
    out = next((n for n in mat.node_tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None)
    if out is not None and out.inputs["Surface"].is_linked:
        node = out.inputs["Surface"].links[0].from_node
        if node.type == "BSDF_PRINCIPLED":
            return node
    return next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def material_features(mat) -> set[str]:
    """Look features a material uses: subsurface, coat, sheen, transmission (weight > 0 or driven),
    normal (a Normal input driven by a map or bump), procedural (a texture/attribute/ramp graph
    upstream of the shader instead of image textures)."""
    found: set[str] = set()
    bsdf = principled(mat)
    if bsdf is None:
        return found
    for feature, name in FEATURE_SOCKETS.items():
        socket = bsdf.inputs.get(name)
        if socket is None:
            continue
        if socket.is_linked or float(socket.default_value) > 1e-4:
            found.add(feature)
    if bsdf.inputs.get("Normal") is not None and bsdf.inputs["Normal"].is_linked:
        found.add("normal")
    for socket in bsdf.inputs:
        if socket.is_linked and any(node.type in PROCEDURAL_NODES for node in _upstream(socket)):
            found.add("procedural")
            break
    return found


# What each export route keeps. glTF from Blender writes clearcoat, sheen, transmission and normal
# maps (KHR extensions) but no subsurface, and cannot evaluate a procedural graph.
ROUTE_KEEPS = {
    "gltf": {"coat", "sheen", "transmission", "normal"},
    "flatten": set(),
    "bake": {"coat", "normal", "procedural"},
}


def export_loss(objects, route: str) -> list[dict]:
    """Per material, the features the route drops (empty list when nothing is lost)."""
    keeps = ROUTE_KEEPS[route]
    seen, out = set(), []
    for ob in objects:
        if ob.type != "MESH":
            continue
        for slot in ob.material_slots:
            mat = slot.material
            if mat is None or mat.name in seen:
                continue
            seen.add(mat.name)
            lost = sorted(material_features(mat) - keeps)
            if lost:
                out.append({"material": mat.name, "lost": lost})
    return out


# ------------------------------------------------------------------ mesh helpers
def vertex_positions(me) -> np.ndarray:
    a = np.empty(len(me.vertices) * 3, np.float64)
    me.vertices.foreach_get("co", a)
    return a.reshape(-1, 3)


def key_positions(block, count: int) -> np.ndarray:
    a = np.empty(count * 3, np.float64)
    block.data.foreach_get("co", a)
    return a.reshape(-1, 3)


def copy_shape_key_animation(src_me, dst_me) -> bool:
    """Point the destination's shape-key datablock at the source's action (and slot)."""
    src = src_me.shape_keys.animation_data if src_me.shape_keys else None
    if src is None or src.action is None or dst_me.shape_keys is None:
        return False
    dst = dst_me.shape_keys.animation_data_create()
    dst.action = src.action
    with contextlib.suppress(AttributeError, TypeError, RuntimeError):
        if getattr(src, "action_slot", None) is not None:
            dst.action_slot = src.action_slot
    return True


def transfer_shape_keys(src_me, dst_ob, k: int = 4) -> list[str]:
    """Rebuild src_me's shape keys on dst_ob (a decimated copy in the same space): each destination
    vertex takes the inverse-square-distance weighted offset of its k nearest source vertices. Values,
    ranges, mutes and the driving action are copied. Returns the key names."""
    from mathutils.kdtree import KDTree

    if src_me.shape_keys is None or len(src_me.shape_keys.key_blocks) < 2:
        return []
    src = vertex_positions(src_me)
    tree = KDTree(len(src))
    for i, c in enumerate(src):
        tree.insert(c, i)
    tree.balance()
    dst_me = dst_ob.data
    dst = vertex_positions(dst_me)
    k = max(1, min(int(k), len(src)))
    idx = np.zeros((len(dst), k), np.int64)
    w = np.zeros((len(dst), k))
    for j, c in enumerate(dst):
        for m, (_, i, d) in enumerate(tree.find_n(c, k)):
            idx[j, m] = i
            w[j, m] = 1.0 / max(d, 1e-4) ** 2
    w /= w.sum(axis=1, keepdims=True)
    if dst_me.shape_keys is None:
        dst_ob.shape_key_add(name=src_me.shape_keys.key_blocks[0].name, from_mix=False)
    names = []
    for block in src_me.shape_keys.key_blocks[1:]:
        offset = key_positions(block, len(src)) - src
        moved = dst + (offset[idx] * w[..., None]).sum(axis=1)
        new = dst_ob.shape_key_add(name=block.name, from_mix=False)
        new.data.foreach_set("co", moved.astype(np.float32).ravel())
        for attr in ("value", "slider_min", "slider_max", "mute", "interpolation"):
            with contextlib.suppress(AttributeError, TypeError):
                setattr(new, attr, getattr(block, attr))
        names.append(block.name)
    copy_shape_key_animation(src_me, dst_me)
    return names


def ensure_uv(ob) -> bool:
    """Give a mesh a UV map (smart project) when it has none: engines build tangents from UVs, and
    Godot logs an error per blend shape on a mesh without them. Returns True when one was added."""
    if ob.type != "MESH" or ob.data.uv_layers:
        return False
    ob.data.uv_layers.new(name="UVMap")
    with select_only([ob]):
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(58), island_margin=0.002)
        bpy.ops.object.mode_set(mode="OBJECT")
    return True


@contextlib.contextmanager
def select_only(objects, active=None):
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for other in bpy.context.view_layer.objects:
        other.select_set(False)
    for ob in objects:
        ob.select_set(True)
    bpy.context.view_layer.objects.active = active or (objects[0] if objects else None)
    yield


def gltf_export(path: str, **kwargs) -> dict:
    """bpy.ops.export_scene.gltf with only the options this Blender knows. Returns the options that
    were dropped, so a renamed option shows up in the report instead of failing the export."""
    known = set(bpy.ops.export_scene.gltf.get_rna_type().properties.keys())
    used = {key: value for key, value in kwargs.items() if key in known}
    dropped = sorted(set(kwargs) - known)
    bpy.ops.export_scene.gltf(filepath=path, **used)
    return {"dropped_options": dropped}


# Morphs and animation kept. The caller picks export_animation_mode: "ACTIONS" (the default) keeps one
# clip per action, as imported; "SCENE" with export_anim_scene_split_object=False writes the whole
# timeline as one clip across every object (a hero loop driving several meshes).
ANIMATED_EXPORT = dict(
    export_morph=True, export_morph_normal=True, export_animations=True, export_force_sampling=True,
)
