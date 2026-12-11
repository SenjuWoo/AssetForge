"""Mesh a JSON signed-distance tree into a printable, game-exportable sculpt.

blender -b --factory-startup --python sdf_sculpt.py -- --spec=FIGURE.json --out-blend=OUT.blend [...]

Steps: bounded block evaluation (sdf_field) with a cliff scan, OpenVDB zero-level
quads, outward orientation, keep the largest island, Taubin smoothing, an
`inner_wall` tag for hollow shells, print checks (meshkit), then .blend, STL and
a decimated GLB, clay previews and optional field slices. The last stdout line
is `SDFSCULPT {json}`.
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


def main() -> dict:
    a = _args()
    t0 = time.time()
    with open(a.spec, encoding="utf-8") as handle:
        doc = json.load(handle)
    node, settings = sdf_field.build_spec(doc)
    voxel = float(a.voxel or doc.get("voxel") or 0.002)
    if not 0.0002 <= voxel <= 0.05:
        raise ValueError(f"voxel {voxel:g} m is outside 0.0002..0.05")
    warnings = []
    hollow = settings["hollow"]
    if hollow and hollow["wall"] < 2.4 * voxel:
        warnings.append(f"hollow wall {hollow['wall'] * 1000:.2f} mm is under 2.4 voxels ({2.4 * voxel * 1000:.2f} mm): "
                        "the mesher can punch pin-holes through it; use a smaller voxel or a thicker wall")
    lo, hi = node.bounds
    cells = float(np.prod((hi - lo) / voxel))
    if cells > 1.2e9:
        raise ValueError(f"{cells:.2g} voxels at {voxel * 1000:g} mm: too many; use a larger voxel (preview 0.004)")

    sampled = sdf_field.sample_blocks(node, voxel, pad=voxel * 6)
    stats = sampled["stats"]
    if stats["inside_voxels"] == 0:
        raise ValueError("the field has no inside voxels: every node is empty at this voxel size")
    co, quads = sdf_field.mesh_arrays(sampled, voxel)
    del sampled
    if not len(quads):
        raise ValueError("OpenVDB found no surface")

    bpy.ops.wm.read_factory_settings(use_empty=True)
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

    rim = hollow["open_below"] * a.scale if hollow and hollow["open_below"] is not None else None
    margin = max(3.0 * voxel, hollow["wall"]) * a.scale if hollow else None
    # Kept on the object so a later print-qa run knows the intended opening and the voxel size.
    ob["af_voxel"] = voxel * a.scale
    if rim is not None:
        ob["af_rim_below"] = rim
        ob["af_rim_margin"] = margin
    report = meshkit.print_report(me, ob.name, rim_below=rim, voxel=voxel * a.scale, rim_margin=margin)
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
        "keep_largest": removed, "smooth_iters": a.smooth_iters, "warnings": warnings,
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
