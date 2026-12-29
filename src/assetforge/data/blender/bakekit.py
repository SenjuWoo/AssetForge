"""Bake a hero mesh's look into texture maps on a lighter copy (blender-flatten --bake).

The flat path of flatten.py keeps one constant per material, so noise, masks, veins
and wetness vanish in the GLB. This path keeps them: per object, a copy of the
evaluated hero (rest pose, basis shape) is decimated to a triangle budget, unwrapped
(smart project + pack), and Cycles bakes hero -> copy with selected-to-active:

  normal     NORMAL (tangent space)
  base       the Base Color input, EMIT (a DIFFUSE bake is black on metal)
  roughness  ROUGHNESS
  metallic   the Metallic input, EMIT     (when any material uses it)
  coat       the Coat Weight input, EMIT  (when any material uses it)
  occlusion  the Occlusion input of the glTF importer's extra node, EMIT  (when any material has one)
  emission   the real emission, EMIT                           (when any material emits)

A plain Principled material on the copy reads the maps; its shape keys are rebuilt
from the hero's by k-nearest averaging with the action that drives them. Subsurface,
sheen and transmission have no map here and are reported as export loss.
"""
from __future__ import annotations

import math
import os
import time

import bpy

import afblender

MAPS = ("normal", "base", "roughness", "metallic", "coat", "occlusion", "emission")


def _occlusion_node(mat):
    """glTF keeps occlusion beside the shader: Blender's importer and exporter use a group node for it."""
    return next((node for node in (mat.node_tree.nodes if mat.use_nodes else ())
                 if node.type == "GROUP" and node.inputs.get("Occlusion") and node.inputs["Occlusion"].is_linked), None)


def _socket(mat, name: str):
    node = _occlusion_node(mat) if name == "Occlusion" else afblender.principled(mat)
    return node.inputs.get(name) if node is not None else None


def _uses(materials, socket_name: str) -> bool:
    for mat in materials:
        socket = _socket(mat, socket_name)
        if socket is None:
            continue
        if socket.is_linked:
            return True
        value = socket.default_value
        try:
            if max(float(v) for v in list(value)[:3]) > 1e-4:
                return True
        except TypeError:
            if float(value) > 1e-4:
                return True
    return False


def _emits(materials) -> bool:
    for mat in materials:
        bsdf = afblender.principled(mat)
        if bsdf is None or "Emission Strength" not in bsdf.inputs:
            continue
        strength = bsdf.inputs["Emission Strength"]
        if (strength.is_linked or float(strength.default_value) > 1e-4) and _uses([mat], "Emission Color"):
            return True
    return False


class _Route:
    """Temporarily show one Principled input as pure light on every hero material, so an EMIT bake
    records it: an Emission shader of its own takes the output, free of coat, alpha and
    transmission. None shows the real emission, colour times strength. Restored on exit."""

    def __init__(self, materials, socket_name: str | None):
        self.materials, self.socket_name, self.saved = materials, socket_name, []

    def __enter__(self):
        for mat in dict.fromkeys(self.materials):
            tree = mat.node_tree if mat.use_nodes else None
            out = tree.get_output_node("CYCLES") if tree is not None else None
            if out is None:
                continue
            bsdf = afblender.principled(mat)
            if bsdf is None and self.socket_name in ("Base Color", None):
                continue    # an unlit material already is its colour
            surface = out.inputs["Surface"]
            was = surface.links[0].from_socket if surface.is_linked else None
            node = tree.nodes.new("ShaderNodeEmission")
            node.inputs["Strength"].default_value = 1.0
            self._show(tree, _socket(mat, self.socket_name or "Emission Color"), node.inputs["Color"],
                       missing=1.0 if self.socket_name == "Occlusion" else 0.0)
            if self.socket_name is None and bsdf is not None:
                self._show(tree, bsdf.inputs.get("Emission Strength"), node.inputs["Strength"])
            tree.links.new(node.outputs[0], surface)
            self.saved.append((tree, node, was, surface))
        return self

    @staticmethod
    def _show(tree, source, target, missing: float = 0.0) -> None:
        if source is not None and source.is_linked:
            tree.links.new(source.links[0].from_socket, target)
            return
        value = source.default_value if source is not None else missing
        if target.type == "RGBA":
            try:
                value = (*[float(v) for v in value][:3], 1.0)
            except TypeError:
                value = (float(value),) * 3 + (1.0,)
        target.default_value = value

    def __exit__(self, *exc):
        for tree, node, was, surface in self.saved:
            tree.nodes.remove(node)
            if was is not None:
                tree.links.new(was, surface)
        return False


def _rest_copy(hero, name: str):
    """A mesh object from the evaluated hero at rest pose and basis shape, in the hero's place."""
    restore = []
    if hero.data.shape_keys is not None:
        restore.append((hero, "show_only_shape_key", hero.show_only_shape_key))
        restore.append((hero, "active_shape_key_index", hero.active_shape_key_index))
        hero.show_only_shape_key = True
        hero.active_shape_key_index = 0
    for mod in hero.modifiers:
        if mod.type == "ARMATURE" and mod.object is not None:
            restore.append((mod.object.data, "pose_position", mod.object.data.pose_position))
            mod.object.data.pose_position = "REST"
    try:
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        me = bpy.data.meshes.new_from_object(hero.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    finally:
        for owner, attr, value in reversed(restore):
            setattr(owner, attr, value)
    me.name = name
    low = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(low)
    low.matrix_world = hero.matrix_world.copy()
    low.parent = hero.parent
    if hero.parent is not None:
        low.matrix_parent_inverse = hero.matrix_parent_inverse.copy()
    for mod in hero.modifiers:
        if mod.type == "ARMATURE":
            new = low.modifiers.new(mod.name, "ARMATURE")
            new.object = mod.object
            new.use_vertex_groups = mod.use_vertex_groups
    return low


def _decimate(low, tris: int) -> None:
    current = sum(len(p.vertices) - 2 for p in low.data.polygons)
    if tris <= 0 or current <= tris:
        return
    mod = low.modifiers.new("AF_Bake_Decimate", "DECIMATE")
    mod.ratio = max(tris / current, 1.0 / current)
    mod.use_collapse_triangulate = True
    low.modifiers.move(low.modifiers.find(mod.name), 0)
    with afblender.select_only([low]):
        bpy.ops.object.modifier_apply(modifier=mod.name)


def _unwrap(low, margin: float) -> None:
    while low.data.uv_layers:
        low.data.uv_layers.remove(low.data.uv_layers[0])
    low.data.uv_layers.new(name="UVMap")
    with afblender.select_only([low]):
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(58), island_margin=0.0)
        try:
            bpy.ops.uv.pack_islands(rotate=True, margin=margin)
        except TypeError:
            bpy.ops.uv.pack_islands(margin=margin)
        bpy.ops.object.mode_set(mode="OBJECT")


def _image(name: str, size: int, data: bool):
    img = bpy.data.images.new(name, size, size, alpha=False, float_buffer=False)
    img.colorspace_settings.name = "Non-Color" if data else "sRGB"
    return img


def _bake(hero, low, img, kind, samples, extrusion, distance, margin_px) -> float:
    mat = low.data.materials[0]
    node = mat.node_tree.nodes.new("ShaderNodeTexImage")
    node.image = img
    mat.node_tree.nodes.active = node
    scene = bpy.context.scene
    scene.cycles.samples = int(samples)
    bake = scene.render.bake
    bake.use_selected_to_active = True
    bake.cage_extrusion = extrusion
    bake.max_ray_distance = distance
    bake.margin = int(margin_px)
    bake.margin_type = "EXTEND"
    bake.use_clear = True
    if kind == "NORMAL":
        bake.normal_space = "TANGENT"
    started = time.time()
    with afblender.select_only([hero, low], active=low):
        bpy.ops.object.bake(type=kind)
    mat.node_tree.nodes.remove(node)
    return round(time.time() - started, 2)


def _final_material(mat, images: dict, occlusion=None) -> None:
    tree = mat.node_tree
    tree.nodes.clear()
    out = tree.nodes.new("ShaderNodeOutputMaterial")
    out.location = (900, 0)
    bsdf = tree.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (500, 0)
    tree.links.new(bsdf.outputs[0], out.inputs["Surface"])

    def tex(key, y):
        node = tree.nodes.new("ShaderNodeTexImage")
        node.image = images[key]
        node.location = (-500, y)
        return node

    def channel(key, y, socket):
        sep = tree.nodes.new("ShaderNodeSeparateColor")
        sep.location = (-100, y)
        tree.links.new(tex(key, y).outputs["Color"], sep.inputs[0])
        tree.links.new(sep.outputs[0], bsdf.inputs[socket])

    tree.links.new(tex("base", 400).outputs["Color"], bsdf.inputs["Base Color"])
    channel("roughness", 100, "Roughness")
    nm = tree.nodes.new("ShaderNodeNormalMap")
    nm.location = (100, -200)
    tree.links.new(tex("normal", -200).outputs["Color"], nm.inputs["Color"])
    tree.links.new(nm.outputs[0], bsdf.inputs["Normal"])
    if "metallic" in images:
        channel("metallic", -500, "Metallic")
    else:
        bsdf.inputs["Metallic"].default_value = 0.0
    if "coat" in images:
        channel("coat", -800, "Coat Weight")
        bsdf.inputs["Coat Roughness"].default_value = 0.05
    if "occlusion" in images:
        extra = tree.nodes.new("ShaderNodeGroup")
        extra.node_tree = occlusion
        extra.location = (500, -900)
        red = tree.nodes.new("ShaderNodeSeparateColor")
        red.location = (100, -900)
        tree.links.new(tex("occlusion", -900).outputs["Color"], red.inputs[0])
        tree.links.new(red.outputs[0], extra.inputs["Occlusion"])
    if "emission" in images:
        tree.links.new(tex("emission", -1100).outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = 1.0


def bake_objects(objects, out_dir: str, stem: str, size: int, tris: int, samples: int = 16,
                 extrusion_share: float = 0.006, distance_share: float = 0.016) -> dict:
    """Bake every object; returns {"lows": [objects to export], "report": {...}}. Cage extrusion and
    ray distance scale with each hero's bounding-box diagonal (0.6% and 1.6%: 3 cm and 8 cm on a 5 m
    model). tris is one number for every object or a list with one per object."""
    scene = bpy.context.scene
    device = afblender.cycles_gpu(scene, samples)
    os.makedirs(out_dir, exist_ok=True)
    lows, report = [], []
    margin = 0.0015 if size >= 2048 else 0.003
    margin_px = max(4, size // 256)
    for index, hero in enumerate(objects):
        started = time.time()
        materials = [slot.material for slot in hero.material_slots if slot.material is not None]
        if not materials:
            raise ValueError(f"{hero.name} has no material to bake")
        diag = max(hero.dimensions.length, 1e-3)
        extrusion, distance = diag * extrusion_share, diag * distance_share
        low = _rest_copy(hero, f"{hero.name}__af_low")
        _decimate(low, tris[index] if isinstance(tris, (list, tuple)) else tris)
        # The normal map corrects the shading the copy will ship with: settle that first.
        if low.data.has_custom_normals:
            with afblender.select_only([low]):
                bpy.ops.mesh.customdata_custom_splitnormals_clear()
        low.data.shade_smooth()
        _unwrap(low, margin)
        mat = bpy.data.materials.new(f"{hero.name}_baked")
        mat.use_nodes = True
        low.data.materials.clear()
        low.data.materials.append(mat)
        base = f"{stem}_{hero.name}".replace(" ", "_")
        images = {"normal": _image(f"{base}_Normal", size, True), "base": _image(f"{base}_BaseColor", size, False),
                  "roughness": _image(f"{base}_Roughness", size, True)}
        timings = {"normal": _bake(hero, low, images["normal"], "NORMAL", 4, extrusion, distance, margin_px),
                   "roughness": _bake(hero, low, images["roughness"], "ROUGHNESS", 4, extrusion, distance, margin_px)}
        with _Route(materials, "Base Color"):
            timings["base"] = _bake(hero, low, images["base"], "EMIT", samples, extrusion, distance, margin_px)
        for key, socket, label in (("metallic", "Metallic", "Metallic"), ("coat", "Coat Weight", "Coat"),
                                   ("occlusion", "Occlusion", "Occlusion")):
            if _uses(materials, socket):
                images[key] = _image(f"{base}_{label}", size, True)
                with _Route(materials, socket):
                    timings[key] = _bake(hero, low, images[key], "EMIT", 4, extrusion, distance, margin_px)
        if _emits(materials):
            images["emission"] = _image(f"{base}_Emission", size, False)
            with _Route(materials, None):
                timings["emission"] = _bake(hero, low, images["emission"], "EMIT", samples, extrusion, distance,
                                            margin_px)
        files = {}
        for key, img in images.items():
            path = os.path.abspath(os.path.join(out_dir, f"{img.name}.png"))
            img.filepath_raw = path
            img.file_format = "PNG"
            img.save()
            if not os.path.isfile(path):
                raise RuntimeError(f"baked map was not written: {path}")
            files[key] = os.path.basename(path)
        extra = next((node for node in map(_occlusion_node, materials) if node is not None), None)
        _final_material(mat, images, extra.node_tree if extra is not None else None)
        keys = afblender.transfer_shape_keys(hero.data, low) if hero.data.shape_keys is not None else []
        lows.append((hero, low))
        report.append({"object": hero.name, "triangles": sum(len(p.vertices) - 2 for p in low.data.polygons),
                       "hero_triangles": sum(len(p.vertices) - 2 for p in hero.data.polygons),
                       "maps": files, "bake_seconds": timings, "shape_keys": keys,
                       "cage_extrusion_m": round(extrusion, 5), "max_ray_m": round(distance, 5),
                       "seconds": round(time.time() - started, 2)})
    return {"lows": lows, "report": {"size": size, "device": device, "samples": samples, "objects": report,
                                     "maps_dir": os.path.abspath(out_dir)}}
