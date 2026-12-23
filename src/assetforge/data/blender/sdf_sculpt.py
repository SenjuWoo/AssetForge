"""Mesh a JSON signed-distance tree into a printable, game-exportable sculpt.

blender -b --factory-startup --python sdf_sculpt.py -- --spec=FIGURE.json --out-blend=OUT.blend [...]

Steps: bounded block evaluation (sdf_field) with a cliff scan, OpenVDB zero-level
quads, outward orientation, keep the largest island, Taubin smoothing, an
`inner_wall` tag for hollow shells, print checks (meshkit), then .blend, STL and
a decimated GLB, clay previews and optional field slices. The last stdout line
is `SDFSCULPT {json}`.

An optional "material" in the document builds one Principled material in the
.blend, layered by the node masks (bake it with blender-flatten bake=2048):
  {"base": [r,g,b], "roughness": 0.5, "metallic": 0, "subsurface": 0.0, "coat": 0.0,
   "bump": {"scale": 40, "strength": 0.2},
   "layers": [{"mask": "rim", "color": [r,g,b], "roughness": 0.2, "coat": 0.5, "emission": [r,g,b]}]}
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
import numpy as np  # noqa: E402

import claykit  # noqa: E402
import meshkit  # noqa: E402
import sdf_field  # noqa: E402

PREFIX = "SDFSCULPT "


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--spec", required=True)
    p.add_argument("--out-blend", required=True)
    p.add_argument("--out-glb", default="")
    p.add_argument("--out-stl", default="")
    p.add_argument("--voxel", type=float, default=0.0)
    p.add_argument("--scale", type=float, default=1.0)
    p.add_argument("--smooth-iters", type=int, default=4)
    p.add_argument("--keep-largest", type=int, default=1)
    p.add_argument("--decimate-glb", type=float, default=0.25)
    p.add_argument("--preview-dir", default="")
    p.add_argument("--preview-size", type=int, default=600)
    p.add_argument("--samples", type=int, default=32)
    p.add_argument("--views", default="front,q34,side,back")
    p.add_argument("--front", default="-y")
    p.add_argument("--slices", type=int, default=0)
    p.add_argument("--expect-genus", default="")
    return p.parse_args(argv)


def _slices(node, sampled_bounds, voxel, count, out_dir):
    """PNG cross-sections of the field at evenly spaced heights: inside dark, outside light,
    the surface band in orange. Shows sealed voids and walls that are too thin before printing."""
    lo, hi = sampled_bounds
    written = []
    step = float(max(hi[0] - lo[0], hi[1] - lo[1])) / 480.0
    xs = np.arange(lo[0], hi[0], step, dtype=np.float32)
    ys = np.arange(lo[1], hi[1], step, dtype=np.float32)
    for n in range(count):
        z = lo[2] + (hi[2] - lo[2]) * (n + 1) / (count + 1)
        X, Y = np.meshgrid(xs, ys, indexing="xy")
        P = np.stack([X.ravel(), Y.ravel(), np.full(X.size, z, np.float32)], axis=1)
        d = sdf_field.evaluate(node, P).reshape(X.shape)
        rgb = np.where(d[..., None] < 0, np.array([0.12, 0.12, 0.14]), np.array([0.85, 0.85, 0.82]))
        band = np.abs(d) < step * 1.2
        rgb[band] = (0.95, 0.5, 0.1)
        rgba = np.concatenate([rgb, np.ones(d.shape + (1,))], axis=2).astype(np.float32)
        h, w = d.shape
        img = bpy.data.images.new(f"slice{n}", width=w, height=h, alpha=False)
        img.pixels.foreach_set(rgba.ravel())
        path = os.path.abspath(os.path.join(out_dir, f"slice-{n + 1:02d}-z{int(round(z * 1000))}mm.png"))
        img.filepath_raw = path
        img.file_format = "PNG"
        img.save()
        if not os.path.isfile(path):
            raise RuntimeError(f"slice image was not written: {path}")
        written.append(os.path.basename(path))
    return written


def _color(value, path):
    if not isinstance(value, (list, tuple)) or len(value) not in (3, 4):
        raise sdf_field.SpecError(f"{path}: needs [r, g, b] in 0..1")
    rgb = [float(v) for v in value[:3]]
    if any(not 0.0 <= v <= 1.0 for v in rgb):
        raise sdf_field.SpecError(f"{path}: colour values are 0..1")
    return (*rgb, 1.0)


def _unit(spec, key, path, default):
    value = float(spec.get(key, default))
    if not 0.0 <= value <= 1.0:
        raise sdf_field.SpecError(f"{path}.{key}: 0..1")
    return value


def build_material(ob, spec: dict, mask_names: list[str]):
    """One Principled material from the document's "material" block; layers blend by mask attributes."""
    if not isinstance(spec, dict):
        raise sdf_field.SpecError("material: needs an object")
    mat = bpy.data.materials.new(str(spec.get("name") or "Sculpt"))
    mat.use_nodes = True
    tree = mat.node_tree
    bsdf = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    color_out = None
    base = _color(spec.get("base", [0.8, 0.8, 0.8]), "material.base")
    bsdf.inputs["Base Color"].default_value = base
    bsdf.inputs["Roughness"].default_value = _unit(spec, "roughness", "material", 0.5)
    bsdf.inputs["Metallic"].default_value = _unit(spec, "metallic", "material", 0.0)
    sss = _unit(spec, "subsurface", "material", 0.0)
    if sss and "Subsurface Weight" in bsdf.inputs:
        bsdf.inputs["Subsurface Weight"].default_value = sss
    bsdf.inputs["Coat Weight"].default_value = _unit(spec, "coat", "material", 0.0)

    def mix(kind, a_value, a_link, b_value, fac_link):
        node = tree.nodes.new("ShaderNodeMix")
        node.data_type = kind
        sockets = {"RGBA": (6, 7, 2), "FLOAT": (2, 3, 0)}[kind]
        if a_link is not None:
            tree.links.new(a_link, node.inputs[sockets[0]])
        else:
            node.inputs[sockets[0]].default_value = a_value
        node.inputs[sockets[1]].default_value = b_value
        tree.links.new(fac_link, node.inputs["Factor"])
        return node.outputs[sockets[2]]

    rough_out = coat_out = emit_out = None
    for i, layer in enumerate(spec.get("layers") or []):
        here = f"material.layers[{i}]"
        if not isinstance(layer, dict) or str(layer.get("mask") or "") not in mask_names:
            raise sdf_field.SpecError(f"{here}.mask: names a node mask ({', '.join(mask_names) or 'none defined'})")
        attr = tree.nodes.new("ShaderNodeAttribute")
        attr.attribute_name = layer["mask"]
        fac = attr.outputs["Fac"]
        if "color" in layer:
            color_out = mix("RGBA", base, color_out, _color(layer["color"], f"{here}.color"), fac)
        if "roughness" in layer:
            rough_out = mix("FLOAT", bsdf.inputs["Roughness"].default_value, rough_out,
                            _unit(layer, "roughness", here, 0.5), fac)
        if "coat" in layer:
            coat_out = mix("FLOAT", bsdf.inputs["Coat Weight"].default_value, coat_out, _unit(layer, "coat", here, 0.0), fac)
        if "emission" in layer:
            emit_out = mix("RGBA", (0, 0, 0, 1), emit_out, _color(layer["emission"], f"{here}.emission"), fac)
    if color_out is not None:
        tree.links.new(color_out, bsdf.inputs["Base Color"])
    if rough_out is not None:
        tree.links.new(rough_out, bsdf.inputs["Roughness"])
    if coat_out is not None:
        tree.links.new(coat_out, bsdf.inputs["Coat Weight"])
    if emit_out is not None:
        tree.links.new(emit_out, bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = float(spec.get("emission_strength", 1.0))
    bump = spec.get("bump")
    if bump:
        noise = tree.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = float(bump.get("scale", 40.0))
        node = tree.nodes.new("ShaderNodeBump")
        node.inputs["Strength"].default_value = float(bump.get("strength", 0.2))
        tree.links.new(noise.outputs["Fac"], node.inputs["Height"])
        tree.links.new(node.outputs["Normal"], bsdf.inputs["Normal"])
    ob.data.materials.append(mat)
    return mat.name


def main() -> dict:
    a = _args()
    t0 = time.time()
    with open(a.spec, encoding="utf-8") as handle:
        doc = json.load(handle)
    node, settings = sdf_field.build_spec(doc)
    voxel = float(a.voxel or doc.get("voxel") or 0.002)
    if not 0.0 < voxel < float("inf"):
        raise ValueError(f"voxel {voxel:g} m must be more than 0")
    warnings = []
    hollow = settings["hollow"]
    if hollow and hollow["wall"] < 2.4 * voxel:
        warnings.append(f"hollow wall {hollow['wall'] * 1000:.2f} mm is under 2.4 voxels ({2.4 * voxel * 1000:.2f} mm): "
                        "the mesher can punch pin-holes through it; use a smaller voxel or a thicker wall")
    lo, hi = node.bounds
    cells = float(np.prod((hi - lo) / voxel))
    asked = os.environ.get("ASSETFORGE_SDF_MAX_CELLS", "").strip() or "1.2e9"
    try:
        limit = float(asked)
    except ValueError:
        limit = 0.0
    if not limit > 0:
        raise ValueError(f"ASSETFORGE_SDF_MAX_CELLS={asked!r} is not a number above 0 (inf switches the guard off)")
    if cells > limit:
        raise ValueError(f"{cells:.2g} voxels at {voxel * 1000:g} mm is above {limit:.2g} (hours, and tens of GB): use a larger "
                         "voxel (preview 0.004), or set ASSETFORGE_SDF_MAX_CELLS on a machine that can take it")

    sampled = sdf_field.sample_blocks(node, voxel, pad=voxel * 6)
    stats = sampled["stats"]
    if stats["inside_voxels"] == 0:
        raise ValueError("the field has no inside voxels: every node is empty at this voxel size")
    co, quads = sdf_field.mesh_arrays(sampled, voxel)
    del sampled
    if not len(quads):
        raise ValueError("OpenVDB found no surface")

    afblender.empty_scene()
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    ob = meshkit.new_mesh_object(str(doc.get("name") or "Sculpt"), co, quads, 4)
    me = ob.data
    data = meshkit.arrays(me)
    if meshkit.tri_volumes(data["co"], data["tris"]).sum() < 0:
        me.flip_normals()
    removed = {"removed": 0, "removed_volumes_cm3": []}
    if a.keep_largest:
        removed = meshkit.keep_largest(me)
    # Tag on the exact iso-surface, before smoothing moves vertices off it.
    masks = {}
    if settings.get("masks"):
        P = meshkit.arrays(me)["co"].astype(np.float32)
        for name, mnode, falloff in settings["masks"]:
            d = sdf_field.evaluate(mnode, P)
            value = np.clip(1.0 - np.maximum(d, 0.0) / falloff, 0.0, 1.0).astype(np.float32)
            attr = me.attributes.new(name, "FLOAT", "POINT")
            attr.data.foreach_set("value", value)
            masks[name] = {"falloff": falloff, "covered_share": round(float(np.mean(value > 0.5)), 4)}
    if hollow:
        data = meshkit.arrays(me)
        outer, cavity = [], []
        P = data["co"].astype(np.float32)
        for s in range(0, len(P), 200_000):
            part = P[s:s + 200_000]
            d, c = node.parts(part, (part.min(axis=0), part.max(axis=0)))
            outer.append(d)
            cavity.append(c)
        tag = (np.concatenate(cavity) > np.concatenate(outer)).astype(np.float32)
        attr = me.attributes.new("inner_wall", "FLOAT", "POINT")
        attr.data.foreach_set("value", tag)
    if a.smooth_iters > 0:
        data = meshkit.arrays(me)
        meshkit.set_positions(me, meshkit.taubin(data["co"], data["edges"], a.smooth_iters))
    if a.scale != 1.0:
        data = meshkit.arrays(me)
        meshkit.set_positions(me, data["co"] * a.scale)
    meshkit.set_smooth(me)
    material = None
    if doc.get("material") is not None:
        material = build_material(ob, doc["material"], [name for name, _, _ in settings.get("masks") or []])

    rim = hollow["open_below"] * a.scale if hollow and hollow["open_below"] is not None else None
    margin = max(3.0 * voxel, hollow["wall"]) * a.scale if hollow else None
    # Kept on the object so a later print-qa run knows the intended opening and the voxel size.
    ob["af_voxel"] = voxel * a.scale
    if rim is not None:
        ob["af_rim_below"] = rim
        ob["af_rim_margin"] = margin
    expect = int(a.expect_genus) if str(a.expect_genus).strip() else None
    report = meshkit.print_report(me, ob.name, rim_below=rim, voxel=voxel * a.scale, rim_margin=margin,
                                  expect_genus=expect)
    if hollow:
        for check in report["checks"]:
            if check["id"] == "PRINT-VOIDS" and check["status"] == "FAIL":
                if hollow["open_below"] is None:
                    check["detail"] += ("; the hollow cavity has no opening: crop the body where the opening should be "
                                        "(root = intersect[body, crop]) and set hollow.open_below to that height, or "
                                        "give hollow.inner a shape that reaches past the outer surface there")
                elif hollow["inner"] == "root":
                    check["detail"] += ("; hollow.open_below is set but the root is not intersect[body, crop], so the "
                                        "cavity is the whole model shrunk by the wall and stays closed: crop the body "
                                        "with an intersect, or give hollow.inner")
                else:
                    check["detail"] += (f"; the crop at open_below={hollow['open_below']:g} does not cut through the "
                                        f"body: the cavity floor sits one wall ({hollow['wall']:g}) above the body's "
                                        "lowest point, so the crop must remove more than that from the body's bottom")
    if stats["cliff_pairs"]:
        report["checks"].insert(0, {"id": "SDF-CLIFF", "status": "FAIL",
                                    "detail": f"{stats['cliff_pairs']} neighbour voxel pair(s) of opposite sign differ by "
                                              f"more than 3 voxels: the field jumps there (a cutter or relief placed off "
                                              f"the surface, or an unbounded node); it meshes as cracks and slivers. "
                                              f"Clusters (30 mm cells): {stats['cliff_clusters']}"})
        report["status"] = "FAIL"
    else:
        report["checks"].insert(0, {"id": "SDF-CLIFF", "status": "PASS", "detail": "the field is continuous across the surface"})

    os.makedirs(os.path.dirname(os.path.abspath(a.out_blend)), exist_ok=True)
    out_blend = os.path.abspath(a.out_blend)
    bpy.ops.wm.save_as_mainfile(filepath=out_blend, check_existing=False)
    outputs = {"blend": out_blend}
    bpy.ops.object.select_all(action="DESELECT")
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    if a.out_stl:
        path = os.path.abspath(a.out_stl)
        bpy.ops.wm.stl_export(filepath=path, export_selected_objects=True, apply_modifiers=True)
        if not os.path.isfile(path):
            raise RuntimeError("STL export wrote no file")
        outputs["stl"] = path
    glb_faces = len(me.polygons)
    if a.out_glb:
        path = os.path.abspath(a.out_glb)
        mod = None
        if 0.0 < a.decimate_glb < 1.0:
            mod = ob.modifiers.new("AF_Decimate", "DECIMATE")
            mod.ratio = a.decimate_glb
            depsgraph = bpy.context.evaluated_depsgraph_get()
            glb_faces = len(ob.evaluated_get(depsgraph).data.polygons)
        bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True, export_apply=True,
                                  export_attributes=False)
        if mod is not None:
            ob.modifiers.remove(mod)
        if not os.path.isfile(path):
            raise RuntimeError("GLB export wrote no file")
        outputs["glb"] = path

    previews, backend = [], None
    if a.preview_dir:
        os.makedirs(a.preview_dir, exist_ok=True)
        backend = claykit.enable_gpu(scene, a.samples)
        frame = claykit.setup_stage(scene, [ob])
        width = int(a.preview_size)
        for view in [v.strip() for v in a.views.split(",") if v.strip()]:
            if view not in claykit.VIEWS:
                raise ValueError(f"unknown view {view!r}; choose from {', '.join(claykit.VIEWS)}")
            claykit.camera_for(scene, frame, view, a.front)
            claykit.render_still(scene, os.path.join(a.preview_dir, f"sculpt-{view}.png"), width, int(width * 4 / 3))
            previews.append(f"sculpt-{view}.png")
        if a.slices > 0:
            previews += _slices(node, (lo, hi), voxel, a.slices, a.preview_dir)

    return {
        "ok": True, "name": ob.name, "voxel": voxel, "scale": a.scale, "field": stats, "hollow": hollow,
        "keep_largest": removed, "smooth_iters": a.smooth_iters, "warnings": warnings, "masks": masks,
        "material": material,
        "mesh": {"vertices": len(me.vertices), "faces": len(me.polygons), "glb_faces": glb_faces},
        "print": report, "outputs": outputs, "previews": previews, "render_backend": backend,
        "seconds": round(time.time() - t0, 2),
    }


if __name__ == "__main__":
    try:
        result = main()
    except sdf_field.SpecError as exc:
        result = {"ok": False, "error": f"spec: {exc}", "kind": "spec"}
    except Exception as exc:
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()[-3000:]}
    print(PREFIX + json.dumps(result, default=str), flush=True)
    if not result.get("ok"):
        # Blender turns an exception or sys.exit inside --python into exit code 0; leave hard.
        os._exit(1)
