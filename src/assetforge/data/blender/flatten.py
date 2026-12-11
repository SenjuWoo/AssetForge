"""Export a .blend as a GLB with flat, engine-safe materials.

blender -b FILE.blend --python flatten.py -- --out-glb=OUT.glb [--decimate=0.3] [--decimate-over=40000]
    [--objects=A,B] [--emission-cap=5]

Procedural shader graphs (noise, mix, ramps, layer weights) do not survive glTF:
the exporter writes white or a lone texture. For each material this script
makes a flat twin (exported under the original material name): a plain
Principled BSDF with flat values, taken in
this order:
  1. custom properties on the material: gl_color [r,g,b(,a)], gl_rough, gl_metal,
     gl_emit [r,g,b], gl_emit_strength (capped at --emission-cap: bloom in
     engines blows out above that), gl_vcol "AttrName" (a colour attribute
     drives Base Color, exported as COLOR_0)
  2. constants found in the graph: an unlinked Principled input, an RGB node, or a
     Mix node of two unlinked colours (blended by its factor)
  3. the material's viewport colour, roughness and metallic
Heavy meshes (more vertices than --decimate-over) get a temporary Decimate
modifier. The twins and modifiers are removed afterwards; the .blend on disk
is never saved. The last stdout line is `FLATTEN {json}`.

--bake=SIZE (1024, 2048, 4096) keeps the look instead: bakekit.py bakes each
hero into normal, base colour, roughness (and metallic, coat, emission when
used) maps on a lighter unwrapped copy (--bake-tris, 0 = same density), saved
as PNGs in OUT-textures/ next to the GLB and embedded as JPEG (--bake-jpeg-quality,
0 = PNG). Shape keys and their actions move to the copy. Cycles on the GPU.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import afblender  # noqa: E402

PREFIX = "FLATTEN "


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out-glb", required=True)
    p.add_argument("--decimate", type=float, default=0.3)
    p.add_argument("--decimate-over", type=int, default=40000)
    p.add_argument("--bake", type=int, default=0)
    p.add_argument("--bake-tris", type=int, default=0)
    p.add_argument("--bake-samples", type=int, default=16)
    p.add_argument("--bake-jpeg-quality", type=int, default=92)
    p.add_argument("--anim-mode", default="actions", choices=("actions", "scene"))
    p.add_argument("--objects", default="")
    p.add_argument("--emission-cap", type=float, default=5.0)
    return p.parse_args(argv)


def _prop(mat, key, size=None):
    if key not in mat.keys():
        return None
    value = mat[key]
    try:
        values = [float(v) for v in value]
    except TypeError:
        return float(value) if size is None else None
    if size is not None and len(values) < size:
        return None
    return values


def _constant(socket, depth=4):
    """A constant colour/value a socket evaluates to, or None when it depends on anything varying."""
    if not socket.is_linked:
        value = socket.default_value
        try:
            return [float(v) for v in value]
        except TypeError:
            return float(value)
    if depth <= 0:
        return None
    link = socket.links[0]
    node = link.from_node
    if node.type == "RGB":
        return [float(v) for v in node.outputs[0].default_value]
    if node.type == "VALUE":
        return float(node.outputs[0].default_value)
    if node.type in ("MIX", "MIX_RGB"):
        if node.type == "MIX":
            if getattr(node, "data_type", "RGBA") != "RGBA":
                return None
            fac_socket, a_socket, b_socket = node.inputs[0], node.inputs[6], node.inputs[7]
        else:
            fac_socket, a_socket, b_socket = node.inputs[0], node.inputs[1], node.inputs[2]
        fac = _constant(fac_socket, depth - 1)
        a = _constant(a_socket, depth - 1)
        b = _constant(b_socket, depth - 1)
        if not isinstance(fac, float) or not isinstance(a, list) or not isinstance(b, list):
            return None
        if getattr(node, "blend_type", "MIX") != "MIX":
            return None
        return [x * (1.0 - fac) + y * fac for x, y in zip(a, b)]
    if node.type == "REROUTE":
        return _constant(node.inputs[0], depth - 1)
    return None


def _principled(mat):
    if not mat.use_nodes or mat.node_tree is None:
        return None
    out = next((n for n in mat.node_tree.nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output), None)
    if out is not None and out.inputs["Surface"].is_linked:
        node = out.inputs["Surface"].links[0].from_node
        if node.type == "BSDF_PRINCIPLED":
            return node
    return next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def flat_values(mat, cap):
    """(values, where each came from) for one material."""
    source = {}
    bsdf = _principled(mat)
    color = _prop(mat, "gl_color", 3)
    if color is not None:
        source["color"] = "gl_color"
    elif bsdf is not None and isinstance(_constant(bsdf.inputs["Base Color"]), list):
        color = _constant(bsdf.inputs["Base Color"])
        source["color"] = "graph constant"
    else:
        color = list(mat.diffuse_color)
        source["color"] = "viewport colour"
    color = (list(color) + [1.0])[:4] if len(color) == 3 else list(color)[:4]

    def scalar(key, socket_name, viewport):
        value = _prop(mat, key)
        if isinstance(value, float):
            source[socket_name] = key
            return value
        if bsdf is not None and socket_name in bsdf.inputs:
            found = _constant(bsdf.inputs[socket_name])
            if isinstance(found, float):
                source[socket_name] = "graph constant"
                return found
        source[socket_name] = "viewport"
        return float(viewport)

    rough = scalar("gl_rough", "Roughness", mat.roughness)
    metal = scalar("gl_metal", "Metallic", mat.metallic)
    emit = _prop(mat, "gl_emit", 3)
    strength = _prop(mat, "gl_emit_strength")
    if emit is None and bsdf is not None and "Emission Color" in bsdf.inputs:
        found = _constant(bsdf.inputs["Emission Color"])
        found_strength = _constant(bsdf.inputs["Emission Strength"]) if "Emission Strength" in bsdf.inputs else None
        if isinstance(found, list) and isinstance(found_strength, float) and found_strength > 0 and any(v > 0 for v in found[:3]):
            emit, strength = found[:3], found_strength
            source["emission"] = "graph constant"
    elif emit is not None:
        source["emission"] = "gl_emit"
    capped = False
    if emit is not None:
        strength = 1.0 if not isinstance(strength, float) else strength
        if strength > cap:
            strength, capped = cap, True
    vcol = mat.get("gl_vcol") if "gl_vcol" in mat.keys() else None
    return {"color": color, "roughness": rough, "metallic": metal, "emission": emit[:3] if emit else None,
            "emission_strength": strength if emit else 0.0, "emission_capped": capped,
            "vertex_color": str(vcol) if vcol else None}, source


def twin(mat, values):
    flat = bpy.data.materials.new(f"GLB_{mat.name}")
    flat.use_nodes = True
    nodes, links = flat.node_tree.nodes, flat.node_tree.links
    bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = values["color"]
    bsdf.inputs["Roughness"].default_value = min(max(values["roughness"], 0.0), 1.0)
    bsdf.inputs["Metallic"].default_value = min(max(values["metallic"], 0.0), 1.0)
    if values["color"][3] < 1.0:
        bsdf.inputs["Alpha"].default_value = values["color"][3]
        if hasattr(flat, "surface_render_method"):
            flat.surface_render_method = "BLENDED"
    if values["emission"]:
        bsdf.inputs["Emission Color"].default_value = (*values["emission"], 1.0)
        bsdf.inputs["Emission Strength"].default_value = values["emission_strength"]
    if values["vertex_color"]:
        attr = nodes.new("ShaderNodeVertexColor")
        attr.layer_name = values["vertex_color"]
        links.new(attr.outputs["Color"], bsdf.inputs["Base Color"])
    return flat


def main() -> dict:
    a = _args()
    wanted = [name.strip() for name in a.objects.split(",") if name.strip()]
    scene = bpy.context.scene
    if wanted:
        missing = [name for name in wanted if name not in bpy.data.objects]
        if missing:
            raise ValueError(f"no object named {', '.join(missing)}")
        objects = [bpy.data.objects[name] for name in wanted]
    else:
        objects = [ob for ob in scene.objects if ob.type == "MESH" and ob.visible_get()]
    if not objects:
        raise ValueError("no visible mesh object to export")
    if a.bake:
        return bake_main(a, [ob for ob in objects if ob.type == "MESH"])
    twins, report, restore, modifiers, decimated = {}, [], [], [], []
    missing_vcol = []
    for ob in objects:
        if ob.type != "MESH":
            continue
        for slot in ob.material_slots:
            mat = slot.material
            if mat is None:
                continue
            if mat.name not in twins:
                values, source = flat_values(mat, a.emission_cap)
                if values["vertex_color"] and values["vertex_color"] not in ob.data.color_attributes:
                    missing_vcol.append(f"{ob.name}: {values['vertex_color']}")
                twins[mat.name] = twin(mat, values)
                report.append({"material": mat.name, "values": values, "source": source})
            restore.append((slot, mat))
            slot.material = twins[mat.name]
        if a.decimate and 0.0 < a.decimate < 1.0 and len(ob.data.vertices) > a.decimate_over:
            mod = ob.modifiers.new("AF_Flatten_Decimate", "DECIMATE")
            mod.ratio = a.decimate
            modifiers.append((ob, mod))
            decimated.append({"object": ob.name, "vertices": len(ob.data.vertices), "ratio": a.decimate})
    bpy.ops.object.select_all(action="DESELECT")
    for ob in objects:
        ob.select_set(True)
    out = os.path.abspath(a.out_glb)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    # Engines key materials by name: the twins take the original names for the export.
    renamed = []
    for name, flat in twins.items():
        source = bpy.data.materials[name]
        source.name = f"{name}__af_source"
        flat.name = name
        renamed.append((source, flat, name))
    try:
        bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", use_selection=True, export_apply=True)
    finally:
        for source, flat, name in renamed:
            flat.name = f"GLB_{name}"
            source.name = name
        for slot, mat in restore:
            slot.material = mat
        for ob, mod in modifiers:
            ob.modifiers.remove(mod)
        for flat in twins.values():
            bpy.data.materials.remove(flat)
    if not os.path.isfile(out):
        raise RuntimeError("the glTF exporter wrote no file")
    approx = [r["material"] for r in report if r["source"].get("color") == "viewport colour"]
    return {"ok": True, "out": out, "objects": [ob.name for ob in objects], "materials": report,
            "decimated": decimated, "viewport_fallback": approx, "missing_vertex_colors": missing_vcol,
            "export_loss": afblender.export_loss(objects, "flatten")}


def _export_options(a) -> dict:
    options = dict(afblender.ANIMATED_EXPORT)
    if a.anim_mode == "scene":
        options.update(export_animation_mode="SCENE", export_anim_scene_split_object=False,
                       export_frame_range=True)
    return options


def bake_main(a, objects) -> dict:
    import bakekit

    if a.bake not in (512, 1024, 2048, 4096, 8192):
        raise ValueError(f"--bake must be 512, 1024, 2048, 4096 or 8192, got {a.bake}")
    out = os.path.abspath(a.out_glb)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    stem = os.path.splitext(os.path.basename(out))[0]
    loss = afblender.export_loss(objects, "bake")
    baked = bakekit.bake_objects(objects, os.path.join(os.path.dirname(out), f"{stem}-textures"), stem,
                                 a.bake, a.bake_tris, samples=a.bake_samples)
    # Engines key nodes by name: the baked copies take the hero names for the export.
    renamed = []
    for hero, low in baked["lows"]:
        name, mesh_name = hero.name, hero.data.name
        hero.name, hero.data.name = f"{name}__af_source", f"{mesh_name}__af_source"
        low.name, low.data.name = name, mesh_name
        renamed.append((hero, low, name, mesh_name))
    lows = [low for _, low in baked["lows"]]
    armatures = {m.object for low in lows for m in low.modifiers if m.type == "ARMATURE" and m.object is not None}
    options = _export_options(a)
    if a.bake_jpeg_quality > 0:
        options.update(export_image_format="JPEG", export_image_quality=int(a.bake_jpeg_quality))
    try:
        with afblender.select_only(lows + sorted(armatures, key=lambda ob: ob.name)):
            exported = afblender.gltf_export(out, export_format="GLB", use_selection=True, export_apply=False,
                                             export_yup=True, export_tangents=True, **options)
    finally:
        for hero, low, name, mesh_name in renamed:
            low.name, low.data.name = f"{name}__af_low", f"{mesh_name}__af_low"
            hero.name, hero.data.name = name, mesh_name
    if not os.path.isfile(out):
        raise RuntimeError("the glTF exporter wrote no file")
    return {"ok": True, "out": out, "mode": "bake", "objects": [ob.name for ob in objects], "bake": baked["report"],
            "export_loss": loss, "export_options_dropped": exported["dropped_options"], "materials": [],
            "decimated": [], "viewport_fallback": [], "missing_vertex_colors": []}


if __name__ == "__main__":
    try:
        result = main()
    except Exception as exc:
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()[-3000:]}
    print(PREFIX + json.dumps(result, default=str), flush=True)
    if not result.get("ok"):
        os._exit(1)
