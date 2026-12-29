"""Import a GLB, collapse it to a triangle budget, shrink textures, export GLB (0 = no limit).

Runs inside Blender. AssetForge sets ASSETFORGE_SRC so the triangle and
texture limits stay in assetforge.gameready and are not copied here.

What the collapse takes away from the surface goes into textures: with --bake the welded source
stays, a collapsed copy gets fresh UVs, and Cycles bakes normal, colour, roughness and metal from
one onto the other (bakekit). MESH-DETAIL measures the result either way (shapecheck).

Shape keys survive: a mesh with keys is decimated without them (the Decimate
modifier refuses a mesh with shape keys) and its keys are rebuilt on the
collapsed mesh by k-nearest averaging from the original, with the action that
drives them. Animations (skeletal and morph) are exported unless --animations 0.

    blender -b --factory-startup -P gameready.py -- --input in.glb --out out.glb --tris 17000 --texture 1024 --bake auto
"""

import json
import os
import shutil
import sys
import tempfile

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import afblender  # noqa: E402

_src = os.environ.get("ASSETFORGE_SRC")
if not _src:
    raise SystemExit("ASSETFORGE_SRC is not set")
if _src not in sys.path:
    sys.path.insert(0, _src)

import bakekit  # noqa: E402
import shapecheck  # noqa: E402

from assetforge.gameready import fit_size  # noqa: E402

# Below this share of the triangles a collapse visibly loses folds, straps and edges.
BAKE_BELOW = 0.5
MOST_BAKED = 8


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--tris", type=int, required=True)
    parser.add_argument("--texture", type=int, required=True)
    parser.add_argument("--animations", type=int, default=1)
    parser.add_argument("--bake", default="0", help="auto, 0 or the size of the maps")
    return parser.parse_args(argv)


def _meshes():
    return [obj for obj in bpy.data.objects if obj.type == "MESH" and obj.data]


def _activate(obj):
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for other in bpy.data.objects:
        other.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    return bpy.context.temp_override(object=obj, active_object=obj, selected_objects=[obj])


def _faces(obj) -> int:
    return len(obj.data.polygons)


def _weld(obj, threshold: float = 1e-4) -> None:
    """Merge coincident vertices so a collapse cannot tear UV seams apart.

    glTF stores a separate vertex per UV seam, and the importer keeps those
    splits, so the mesh is topologically open along every seam. A collapse
    then moves each side of a seam independently and the surface cracks into
    shards. Blender keeps UVs per loop, so merging the vertices closes the
    surface while every loop keeps its own UV: the seam stays, the crack does
    not. 1e-4 is the distance the source welds to zero open edges at.
    """
    with _activate(obj):
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.remove_doubles(threshold=threshold)
        bpy.ops.object.mode_set(mode="OBJECT")


def _decimate(obj, ratio: float) -> None:
    mod = obj.modifiers.new("AF_Decimate", "DECIMATE")
    mod.decimate_type = "COLLAPSE"
    mod.ratio = ratio
    with _activate(obj):
        bpy.ops.object.modifier_apply(modifier=mod.name)


def _why_no_bake(meshes, ratio: float, mode: str) -> str:
    """The reason to keep the collapse without a bake, or '' to bake. A size asked for by hand skips
    the two judgements about whether it is worth it, never the ones about what a bake would break."""
    if mode == "0":
        return "bake=off"
    if ratio >= 1.0:
        return "every triangle was kept"
    if mode == "auto" and ratio > BAKE_BELOW:
        return f"the collapse keeps {ratio:.0%} of the triangles"
    if any(obj.data.shape_keys is not None for obj in meshes):
        return "the mesh has shape keys"
    if bpy.data.actions or any(mod.type == "ARMATURE" for obj in meshes for mod in obj.modifiers):
        return "the mesh is rigged or animated"
    if len(meshes) > MOST_BAKED:
        return f"{len(meshes)} meshes would each need their own maps"
    for mat in {slot.material for obj in meshes for slot in obj.material_slots if slot.material}:
        bsdf = afblender.principled(mat)
        if bsdf is None:
            return f"{mat.name} is not a standard material"
        alpha, through = bsdf.inputs["Alpha"], bsdf.inputs.get("Transmission Weight")
        if alpha.is_linked or alpha.default_value < 0.999 or (through is not None and (through.is_linked or through.default_value > 0.001)):
            return f"{mat.name} is see-through"
    return ""


def _stand_in(obj) -> None:
    """A bake reads a material; a mesh without one gets the plain look it had, vertex colours included."""
    if any(slot.material for slot in obj.material_slots):
        return
    mat = bpy.data.materials.new(f"{obj.name}_plain")
    mat.use_nodes = True
    bsdf = afblender.principled(mat)
    bsdf.inputs["Base Color"].default_value = (0.8, 0.8, 0.8, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.8
    if obj.data.color_attributes:
        colour = mat.node_tree.nodes.new("ShaderNodeVertexColor")
        colour.layer_name = obj.data.color_attributes[0].name
        mat.node_tree.links.new(colour.outputs["Color"], bsdf.inputs["Base Color"])
    obj.data.materials.clear()
    obj.data.materials.append(mat)


def _shape_map(hero, low, size: int):
    """The normal map to measure with: the shipped one, or, when the source brings a normal map of
    its own, a second one of its geometry alone, because the geometry is what it is compared with."""
    own = [bsdf.inputs["Normal"] for slot in hero.material_slots
           for bsdf in [afblender.principled(slot.material)] if bsdf is not None and bsdf.inputs["Normal"].is_linked]
    if not own:
        return next(node.image for node in low.data.materials[0].node_tree.nodes
                    if node.type == "TEX_IMAGE" and node.image.name.endswith("_Normal"))
    was = [(socket, socket.links[0].from_socket) for socket in own]
    for socket, _ in was:
        socket.id_data.links.remove(socket.links[0])
    image = bakekit._image("shape_only", min(size, 2048), True)
    diag = max(hero.dimensions.length, 1e-3)
    bakekit._bake(hero, low, image, "NORMAL", 4, diag * 0.006, diag * 0.016, 8)
    for socket, source in was:
        socket.id_data.links.new(source, socket)
    return image


def _bake(meshes, ratio: float, size: int) -> tuple[dict, dict | None]:
    """Collapsed, unwrapped copies that carry the sources' look in maps; the sources are removed."""
    for obj in meshes:
        _stand_in(obj)
    largest = max(meshes, key=_faces)
    maps = tempfile.mkdtemp(prefix="af_bake_")
    try:
        done = bakekit.bake_objects(meshes, maps, "AF", size, [max(1, int(_faces(obj) * ratio)) for obj in meshes])
        shape = None
        for hero, low in done["lows"]:
            for node in low.data.materials[0].node_tree.nodes:
                if node.type == "TEX_IMAGE" and node.image is not None:
                    node.image.pack()
            if hero is largest:
                shape = shapecheck.deviation(hero, low, _shape_map(hero, low, size))
        for hero, low in done["lows"]:
            name = hero.name
            bpy.data.objects.remove(hero, do_unlink=True)
            low.name = low.data.name = name
    finally:
        shutil.rmtree(maps, ignore_errors=True)
    for image in [image for image in bpy.data.images if not image.name.startswith("AF_")]:
        bpy.data.images.remove(image)
    report = done["report"]
    report.pop("maps_dir", None)
    return report, shape


def _resize_images(cap: int) -> list[dict]:
    report = []
    for image in bpy.data.images:
        width, height = int(image.size[0]), int(image.size[1])
        if width <= 0 or height <= 0:
            continue
        new_w, new_h = fit_size(width, height, cap)
        if (new_w, new_h) == (width, height):
            report.append({"name": image.name, "before": [width, height], "after": [width, height]})
            continue
        image.scale(new_w, new_h)
        report.append({"name": image.name, "before": [width, height], "after": [new_w, new_h]})
    return report


def main() -> int:
    args = _args()
    afblender.empty_scene()
    bpy.ops.import_scene.gltf(filepath=args.input)
    meshes = _meshes()
    if not meshes:
        raise RuntimeError("imported GLB has no mesh")

    # Nodes that share one mesh (instances) make transform_apply refuse with
    # "Cannot apply to a multi user". Give each object its own mesh first:
    # the operator's isolate_users option where this Blender has it (probed,
    # not version-pinned), else a copy of the data.
    isolate = "isolate_users" in bpy.ops.object.transform_apply.get_rna_type().properties.keys()
    for obj in meshes:
        if obj.data.users > 1 and not isolate:
            obj.data = obj.data.copy()
        with _activate(obj):
            if isolate:
                bpy.ops.object.transform_apply(location=False, rotation=True, scale=True, isolate_users=True)
            else:
                bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)

    before = sum(_faces(obj) for obj in meshes)
    # tris 0 keeps every triangle.
    ratio = 1.0 if not args.tris or before <= args.tris else max(args.tris / before, 1.0 / before)
    morphs = []
    baked, shape, no_bake = None, None, _why_no_bake(meshes, ratio, args.bake)
    if ratio < 1.0:
        # Shape keys block the collapse: keep a copy of the keyed mesh, decimate without keys,
        # then rebuild the keys on the collapsed mesh from that copy.
        keyed = {}
        for obj in list(meshes):
            if obj.data.shape_keys is not None and len(obj.data.shape_keys.key_blocks) > 1:
                keyed[obj.name] = obj.data.copy()
                obj.shape_key_clear()
        # Weld the UV-seam splits first, or the collapse tears the surface open.
        for obj in list(meshes):
            _weld(obj)
        no_bake = "the mesh has shape keys" if keyed else _why_no_bake(meshes, ratio, args.bake)
        if not no_bake:
            size = args.texture if args.bake == "auto" else int(args.bake)
            if not size:        # no texture cap: as fine as the source's own maps, within reason
                size = min(4096, max([2048] + [max(image.size) for image in bpy.data.images]))
            size = fit_size(size, size, 8192)[0]
            baked, shape = _bake(meshes, ratio, 1 << (size.bit_length() - 1))
        else:
            largest = max(meshes, key=_faces)
            source = largest.copy()
            source.data = largest.data.copy()
            for obj in list(meshes):
                if _faces(obj) > 1:
                    _decimate(obj, ratio)
            shape = shapecheck.deviation(source, largest)
            bpy.data.objects.remove(source, do_unlink=True)
        for name, source in keyed.items():
            obj = bpy.data.objects[name]
            names = afblender.transfer_shape_keys(source, obj)
            morphs.append({"object": name, "keys": names, "transferred": True})
            bpy.data.meshes.remove(source)
    for obj in _meshes():
        if obj.data.shape_keys is not None and len(obj.data.shape_keys.key_blocks) > 1:
            if not any(item["object"] == obj.name for item in morphs):
                morphs.append({"object": obj.name, "keys": [k.name for k in obj.data.shape_keys.key_blocks[1:]],
                               "transferred": False})
    # Engines build tangents from UVs: a morph mesh without them logs an error per blend shape (Godot).
    uv_added = [obj.name for obj in _meshes() if any(item["object"] == obj.name for item in morphs)
                and afblender.ensure_uv(obj)]

    meshes = _meshes()
    after = sum(_faces(obj) for obj in meshes)
    textures = _resize_images(args.texture)
    has_uv = any(mesh.data.uv_layers for mesh in meshes)

    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    keep = bool(args.animations)
    # export_apply=True would apply modifiers and, on a keyed mesh, drop its shape keys.
    exported = afblender.gltf_export(
        os.path.abspath(args.out),
        export_format="GLB",
        export_apply=not morphs,
        export_yup=True,
        export_texcoords=True,
        export_normals=True,
        export_tangents=has_uv or bool(uv_added),
        export_materials="EXPORT",
        export_image_format="AUTO",
        export_cameras=False,
        export_lights=False,
        export_unused_images=False,
        export_unused_textures=False,
        **(afblender.ANIMATED_EXPORT if keep else {"export_animations": False, "export_morph": True}),
    )
    actions = [action.name for action in bpy.data.actions]
    print("GAMEREADY " + json.dumps({
        "ok": True,
        "faces_before": before,
        "faces_after": after,
        "tris_target": args.tris,
        "texture_cap": args.texture,
        "textures": textures,
        "baked": baked,
        "not_baked": no_bake,
        "shape": shape,
        "morphs": morphs,
        "uv_added": uv_added,
        "animations": keep,
        "actions": actions[:32],
        "export_options_dropped": exported["dropped_options"],
    }))
    return 0


if __name__ == "__main__":
    # Blender exits 0 after a script raises, so a failure is reported twice:
    # as the payload the adapter reads first, and as a non-zero exit code.
    try:
        code = main()
    except BaseException as exc:
        if isinstance(exc, SystemExit) and not exc.code:
            raise
        print("GAMEREADY " + json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        sys.stdout.flush()
        os._exit(1)
    raise SystemExit(code)
