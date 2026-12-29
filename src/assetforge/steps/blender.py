"""Headless Blender steps: game-ready collapse, conversion, sprites, lattice, jiggle, retarget, SDF sculpt, print QA, clay sheets, flatten.

Moved out of runner.py unchanged; runner.HANDLERS maps step names to these functions.
"""

from __future__ import annotations

from pathlib import Path

from .. import adapters, audio, gameready, images, lattice, renderqa
from ..glb import inspect_glb, repair_unit_vectors
from ..util import read_json, write_json
from .base import (_base, _contact_sheet, _gpu_render_turn, _num_param, _param_float, _provider, _render_cwd, _views_param,
                   Context, RunFailed, ValidationFailed)
from .blender_skills import _blender_skills, _blender_visual_review
from .glb import _genus_param


def _blender_gameready(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    source = ctx.mesh()
    ctx.outputs.setdefault("source_mesh", source)
    budget_name = str(ctx.params.get("budget") or "game")
    try:
        target_tris, texture_cap, hard_cap = gameready.resolve_budget(
            budget_name,
            int(ctx.params.get("tris") or 0),
            int(ctx.params.get("texture") or 0),
        )
        bake = gameready.bake_mode(ctx.params.get("bake"))
    except ValueError as exc:
        raise RunFailed(str(exc)) from exc
    target = ctx.asset.path("outputs", f"{source.stem}-gameready.glb")
    result = adapters.blender_gameready(
        provider,
        source,
        target,
        target_tris,
        texture_cap,
        timeout=float(ctx.params.get("timeout") or 900),
        animations=bool(ctx.params.get("animations", True)),
        bake=bake,
    )
    # Blender writes a zero tangent where the collapse left a triangle with no
    # UV area; glTF needs unit vectors and the official validator insists.
    repaired = repair_unit_vectors(target)
    stats = inspect_glb(target)
    before = int((ctx.outputs.get("stats") or {}).get("triangles") or 0)
    try:
        gameready.reject_over_cap(stats["triangles"], hard_cap, budget_name)
    except ValueError as exc:
        target.unlink(missing_ok=True)
        raise ValidationFailed(f"{exc} Source had {before}.") from exc
    ctx.outputs["mesh"] = target
    ctx.outputs["changed"] = (f"the mesh was collapsed from {before} to {stats['triangles']} triangles"
                              if stats["triangles"] < before else "Blender rebuilt the mesh")
    report = result.get("report") or {}
    report["triangle_cap"] = hard_cap
    report["triangles"] = stats["triangles"]
    report["repaired"] = repaired
    ctx.outputs["gameready"] = report
    ctx.artifact(target, "mesh", "gameready")
    ctx.asset.set_primary("mesh", target)
    shrunk = [
        item for item in (report.get("textures") or [])
        if item.get("before") != item.get("after")
    ]
    dropped = int((ctx.outputs.get("stats") or {}).get("animations") or 0) - stats["animations"]
    detail = (
        f"{stats['triangles']} tris (from {before}; cap {hard_cap or 'none'}, asked {target_tris or 'all'}); "
        f"texture cap {texture_cap or 'none'}; {len(shrunk)} texture(s) resized"
    )
    if not int(ctx.params.get("tris") or 0) and stats["triangles"] < before:
        # Nobody chose this number: say whose it is, so a stronger engine is not held to it unknowingly.
        whose = "Roblox's limit" if budget_name in ("game", "accessory") else "an AssetForge default"
        detail += f"; collapsed to the {budget_name} budget ({whose}, not Unreal's, Unity's or Godot's): set tris for another, budget=full to keep all"
    if repaired["normals"] or repaired["tangents"]:
        detail += f"; {repaired['tangents']} tangent(s) and {repaired['normals']} normal(s) that were not unit length rewritten"
    baked = report.get("baked") or {}
    if baked:
        detail += f"; surface detail baked into {baked['size']}px maps on {baked['device']}"
    elif stats["triangles"] < before:
        detail += f"; no detail baked ({report.get('not_baked')})"
    check = gameready.shape_check(report.get("shape"), bool(baked), str(report.get("not_baked") or ""))
    if check:
        ctx.validation.append({"artifact": target.name, **check})
    morphs = report.get("morphs") or []
    if morphs:
        detail += "; shape keys kept: " + ", ".join(
            f"{item['object']} {len(item['keys'])}" + (" (rebuilt on the collapsed mesh)" if item.get("transferred") else "")
            for item in morphs[:6])
    if dropped > 0:
        why = "animations=false" if not ctx.params.get("animations", True) else "the exporter wrote fewer clips"
        return {"status": "WARNING", "detail": detail + f"; {dropped} animation(s) were NOT carried over ({why})"}
    return {"status": "PASS", "detail": detail}


def _blender_convert(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    name = (ctx.recipe.get("input") or {}).get("name") or "source"
    original = ctx.inputs.get(name) or next(iter(ctx.inputs.values()), None)
    if original is None or not Path(original).is_file():
        raise RunFailed("mesh-convert needs one mesh file as --input")
    original = Path(original)
    if original.suffix.lower() not in adapters.CONVERTIBLE:
        raise RunFailed(f"{original.suffix or 'this file'} is not a convertible mesh format; supported: {', '.join(adapters.CONVERTIBLE)}")
    target = ctx.asset.path("outputs", f"{original.stem}.glb")
    # Read the source where it lies: an .obj needs its .mtl, a .gltf its .bin
    # and textures. The project keeps a copy of the main file as provenance.
    result = adapters.blender_convert(
        provider, original, target,
        animations=bool(ctx.params.get("animations", True)),
        timeout=float(ctx.params.get("timeout") or 900),
    )
    report = result.get("report") or {}
    ctx.outputs["mesh"] = target
    ctx.outputs["convert"] = report
    ctx.outputs["changed"] = f"the model was converted from {original.suffix.lower()}"
    ctx.report(f"{original.stem}-convert.json", {"source_format": original.suffix.lower(), **report})
    return {
        "status": "PASS",
        "detail": (f"{original.suffix.lower()} -> glb via {report.get('importer', 'Blender')}; "
                   f"{report.get('meshes', '?')} mesh(es), {report.get('armatures', 0)} armature(s), {report.get('actions', 0)} action(s)"),
    }


def _blender_sample(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    target = ctx.asset.path("outputs", "blender-sample.glb")
    adapters.blender_build(provider, target, timeout=float(ctx.params.get("timeout") or 240))
    stats = inspect_glb(target)
    ctx.outputs["mesh"] = target
    ctx.artifact(target, "mesh", "blender-sample")
    ctx.asset.set_primary("mesh", target)
    return {"status": "PASS", "detail": f"Blender {provider.get('version')}; {stats['triangles']} tris"}


def _blender_sprites(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    source = ctx.mesh()
    ctx.outputs.setdefault("source_mesh", source)
    size = int(ctx.params.get("size", 128))
    frames_dir = ctx.asset.path("outputs", "frames")
    report = adapters.blender_sprites(
        provider, source, frames_dir, directions=int(ctx.params.get("directions", 8)),
        pitch=_param_float(ctx, "pitch", "30"), yaw=_param_float(ctx, "yaw", "0"), size=size,
        frames=int(ctx.params.get("frames", 8)), animations=str(ctx.params.get("animations") or "all").strip(),
        engine=str(ctx.params.get("engine") or "workbench"), antialias=bool(ctx.params.get("antialias", True)),
        outline=bool(ctx.params.get("outline") or False), pivot=str(ctx.params.get("pivot") or "auto"),
        timeout=float(ctx.params.get("timeout") or 1800),
    )
    empty, clipped = [], []
    for item in report["files"]:
        path = frames_dir / item["file"]
        ctx.artifact(path, "sprite-frame", f"frames/{item['file']}", save=False)
        box = images.open_image(path).convert("RGBA").getchannel("A").getbbox()
        if box is None:
            empty.append(item["file"])
        elif box[0] == 0 or box[1] == 0 or box[2] == size or box[3] == size:
            clipped.append(item["file"])
    ctx.asset.save()
    anchors = {facing["name"]: facing["anchor"] for facing in report["directions"]}
    # A moving model gets a row per animation and facing, frames left to
    # right. A still one has a single frame per facing, so its facings share a row.
    still = all(animation["frames"] == 1 for animation in report["animations"])
    rows, order = [], []
    for animation in report["animations"]:
        strips = []
        for facing in report["directions"]:
            strips.append(sorted((item for item in report["files"] if item["animation"] == animation["name"] and item["direction"] == facing["name"]),
                                 key=lambda item: item["index"]))
        for row in ([[item for strip in strips for item in strip]] if still else strips):
            rows.append([frames_dir / item["file"] for item in row])
            order.extend(row)
    sheet_path = ctx.asset.path("outputs", f"{_base(source)}-sheet.png")
    sheet = images.make_sheet(rows, sheet_path, padding=int(ctx.params.get("padding", 0)))
    frames = [{"name": cell["name"], "animation": item["animation"], "direction": item["direction"], "index": item["index"],
               "x": cell["x"], "y": cell["y"], "w": cell["w"], "h": cell["h"], "anchor": anchors[item["direction"]]}
              for cell, item in zip(sheet["frames"], order)]
    metadata = ctx.asset.path("outputs", f"{_base(source)}-sheet.json")
    write_json(metadata, {
        "schema": 1, "image": sheet_path.name, "width": sheet["width"], "height": sheet["height"],
        "frame_size": [size, size], "padding": sheet["padding"], "pixels_per_unit": report["pixels_per_unit"],
        "pitch": report["pitch"], "engine": report["engine"], "pivot": report.get("pivot"), "directions": report["directions"],
        "animations": [dict(animation, loop=True) for animation in report["animations"]],
        "layout": "one row per animation, facings left to right" if still else "one row per animation and facing, frames left to right",
        "frames": frames,
    })
    ctx.artifact(sheet_path, "texture", "sheet")
    ctx.artifact(metadata, "data", "sprite-metadata")
    ctx.set_pictures([sheet_path])
    ctx.report("sprite-render.json", {key: value for key, value in report.items() if key != "command"})
    name = sheet_path.name
    ctx.validation.append({"artifact": name, "id": "SPRITE-RENDER", "status": "PASS",
                           "detail": f"{len(report['files'])} frame(s) of {size}px rendered by Blender {report['blender']} ({report['engine']}), "
                                     f"{len(report['directions'])} facing(s) at pitch {report['pitch']:g}"})
    ctx.validation.append({"artifact": name, "id": "SPRITE-EMPTY", "status": "FAIL" if empty else "PASS",
                           "detail": f"{len(empty)} frame(s) show nothing: {', '.join(empty[:5])}" if empty else "every frame shows the model"})
    ctx.validation.append({"artifact": name, "id": "SPRITE-CLIP", "status": "WARNING" if clipped else "PASS",
                           "detail": f"{len(clipped)} frame(s) touch the frame edge: {', '.join(clipped[:5])}" if clipped else "no frame touches its edge"})
    notes = report.get("notes") or []
    ctx.validation.append({"artifact": name, "id": "SPRITE-ANIM", "status": "WARNING" if notes else "PASS",
                           "detail": "; ".join(notes) if notes else
                                     ", ".join(f"{a['name']} {a['frames']} frame(s)" for a in report["animations"])})
    ctx.validation.append({"artifact": name, "id": "SPRITE-VISUAL", "status": "NOT_TESTED",
                           "detail": "frames were rendered, not looked at; open the sheet before using it"})
    if empty:
        raise ValidationFailed(f"{len(empty)} rendered frame(s) are empty: {', '.join(empty[:5])}")
    return {"status": "WARNING" if clipped or notes else "PASS",
            "detail": f"{len(report['files'])} frame(s), sheet {sheet['width']}x{sheet['height']}"
                      + (f"; {len(clipped)} touch the edge" if clipped else "") + (f"; {'; '.join(notes)}" if notes else "")}


SCULPT_VIEWS = ("front", "q34", "side", "back", "q34back", "top")
CLAY_VIEWS = SCULPT_VIEWS + ("closeup",)


def _sdf_sculpt_args(params: dict) -> dict:
    return {
        "voxel": _num_param(params, "voxel", 0.0, 0.0, 1000.0),
        "scale": _num_param(params, "scale", 1.0, 1e-6, 1e6),
        "decimate": _num_param(params, "decimate_glb", 0.25, 0.01, 1.0),
        "smooth": int(params.get("smooth_iters") if params.get("smooth_iters") is not None else 4),
        "views": _views_param(params, "front,q34,side,back", SCULPT_VIEWS),
        "slices": int(params.get("slices") or 0),
    }


def _blender_sdf_sculpt(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    spec = ctx.input("spec") if "spec" in ctx.copied else next(
        (path for path in ctx.copied.values() if path.suffix.lower() == ".json"), None)
    if spec is None:
        raise RunFailed("sdf-sculpt needs the JSON field description as --input")
    try:
        doc = read_json(spec)
    except (OSError, ValueError) as exc:
        raise RunFailed(f"{spec.name} is not readable JSON: {exc}") from exc
    if not isinstance(doc, dict) or "root" not in doc:
        raise RunFailed(f"{spec.name} needs a \"root\" node (see docs/SCULPT.md)")
    clean = _sdf_sculpt_args(ctx.params)
    tier = str(ctx.params.get("tier") or "final").strip().lower()
    if tier not in ("preview", "final"):
        raise RunFailed(f"tier must be preview or final, got {tier!r}")
    if tier == "preview":
        # Iteration tier: twice the voxel (8x fewer cells), cheap renders, no STL. Re-run with
        # tier=final once the preview sheet reads right.
        try:
            doc_voxel = float(doc.get("voxel") or 0.002)
        except (TypeError, ValueError):
            doc_voxel = 0.002
        clean["voxel"] = (clean["voxel"] or doc_voxel) * 2.0
    base = _base(spec)
    out_blend = ctx.asset.path("outputs", f"{base}.blend")
    out_glb = ctx.asset.path("outputs", f"{base}.glb")
    out_stl = (ctx.asset.path("outputs", f"{base}.stl")
               if ctx.params.get("export_stl", True) and tier == "final" else None)
    previews = bool(ctx.params.get("previews", True))
    preview_dir = ctx.asset.path("previews", f"{base}-sculpt")
    args = [f"--spec={spec}", f"--out-blend={out_blend}", f"--out-glb={out_glb}",
            f"--voxel={clean['voxel']:g}", f"--scale={clean['scale']:g}", f"--smooth-iters={clean['smooth']}",
            f"--keep-largest={1 if ctx.params.get('keep_largest', True) else 0}",
            f"--decimate-glb={clean['decimate']:g}", f"--front={ctx.params.get('front') or '-y'}"]
    if _genus_param(ctx.params) is not None:
        args.append(f"--expect-genus={_genus_param(ctx.params)}")
    if out_stl is not None:
        args.append(f"--out-stl={out_stl}")
    if previews:
        size = int(ctx.params.get('preview_size') or 600)
        samples = int(ctx.params.get('samples') or 32)
        if tier == "preview":
            # The recipe's own defaults drop; a size or sample count the caller chose stays.
            size, samples = 400 if size == 600 else size, 16 if samples == 32 else samples
        args += [f"--preview-dir={preview_dir}", f"--preview-size={size}",
                 f"--samples={samples}", f"--views={','.join(clean['views'])}",
                 f"--slices={clean['slices']}"]
    try:
        with _gpu_render_turn(previews):
            result = adapters.blender_script(provider, "sdf_sculpt.py", "SDFSCULPT ", args,
                                             cwd=_render_cwd() if previews else ctx.project.root,
                                             timeout=float(ctx.params.get("timeout") or 1800), what="mesh the field")
    except audio.AudioError as exc:
        raise RunFailed(str(exc)) from exc
    report = result["report"]
    ctx.report(f"{base}-sculpt.json", report)
    ctx.outputs["blend"] = out_blend
    ctx.artifact(out_blend, "source", "sculpt blend")
    ctx.outputs["mesh"] = out_glb
    ctx.artifact(out_glb, "mesh", "sculpt GLB (decimated)")
    ctx.asset.set_primary("mesh", out_glb)
    if out_stl is not None and out_stl.is_file():
        ctx.artifact(out_stl, "print", "sculpt STL (full resolution)")
    views = []
    for name in report.get("previews") or []:
        path = preview_dir / name
        if path.is_file():
            ctx.artifact(path, "preview", name)
            if name.startswith("sculpt-"):
                views.append(path)
    sheet = _contact_sheet(ctx, views, ctx.asset.path("previews", f"{base}-sculpt-sheet.png"),
                           "CLAY: " + " | ".join(path.stem.removeprefix("sculpt-") for path in views)) if views else None
    if views:
        exposure = renderqa.exposure_check(views, lit_median=renderqa.CLAY_LIT_MEDIAN)
        if exposure is not None:
            ctx.validation.append({"artifact": (sheet or out_blend).name, **exposure})
    for name, info in (report.get("masks") or {}).items():
        ctx.validation.append({"artifact": out_blend.name, "id": "SDF-MASK",
                               "status": "WARNING" if not info.get("covered_share") else "PASS",
                               "detail": f"vertex attribute {name}: {info.get('covered_share', 0) * 100:.1f}% of vertices "
                                         f"inside (falloff {info.get('falloff'):g} m)"
                                         + ("" if info.get("covered_share") else "; the masked node misses the surface")})
    printed = report.get("print") or {}
    for check in printed.get("checks") or []:
        ctx.validation.append({"artifact": out_blend.name, **check})
    for note in report.get("warnings") or []:
        ctx.validation.append({"artifact": out_blend.name, "id": "SDF-WALL", "status": "WARNING", "detail": note})
    visual_status, visual_detail = _blender_visual_review(
        str(ctx.params.get("visual_review") or "pending"), str(ctx.params.get("approval_note") or ""))
    ctx.validation.append({"artifact": (sheet or out_blend).name, "id": "SDF-VISUAL", "status": visual_status,
                           "detail": visual_detail if previews else "previews off; render and look before shipping"})
    field, mesh = report.get("field") or {}, report.get("mesh") or {}
    removed = (report.get("keep_largest") or {}).get("removed") or 0
    detail = (f"{field.get('voxel_mm')} mm voxels over {field.get('grid')} ({field.get('evaluated_share', 0) * 100:.0f}% "
              f"evaluated) -> {mesh.get('faces')} faces (GLB {mesh.get('glb_faces')}); print checks {printed.get('status')}"
              + (f"; {removed} small island(s) removed" if removed else "") + f"; {report.get('seconds')} s"
              + ("; PREVIEW tier (2x voxel, no STL): run tier=final before shipping" if tier == "preview" else ""))
    failed = [check["id"] for check in printed.get("checks") or [] if check["status"] == "FAIL"]
    if failed:
        return {"status": "FAIL", "detail": detail + "; failing: " + ", ".join(failed)}
    return {"status": "WARNING" if printed.get("status") == "WARNING" or report.get("warnings") else "PASS",
            "detail": detail}


def _blender_print_qa(ctx: Context) -> dict:
    profile = str(ctx.params.get("profile") or "print")
    if profile != "print":
        return {"status": "NOT_TESTED", "detail": f"profile {profile}: the 3D-print checks run with profile=print"}
    provider = _provider(ctx, "blender")
    source = ctx.outputs.get("blend")
    if source is None:
        source = next((path for path in ctx.copied.values() if path.is_file()), None)
    if source is None:
        raise RunFailed("print checks need a .blend, .stl, .obj, .ply or .glb as --input")
    source = Path(source)
    args = [f"--objects={ctx.params.get('object') or ctx.params.get('objects') or ''}"]
    if str(ctx.params.get("rim_below") or "").strip():
        args.append(f"--rim-below={_num_param(ctx.params, 'rim_below', 0.0, -100.0, 100.0):g}")
    if str(ctx.params.get("rim_margin") or "").strip():
        args.append(f"--rim-margin={_num_param(ctx.params, 'rim_margin', 0.0, 0.0, 1.0):g}")
    if _genus_param(ctx.params) is not None:
        args.append(f"--expect-genus={_genus_param(ctx.params)}")
    result = adapters.blender_script(provider, "print_qa.py", "PRINTQA ", args, source=source, cwd=ctx.project.root,
                                     timeout=float(ctx.params.get("timeout") or 600), what="check the mesh for printing")
    report = result["report"]
    ctx.report(f"{_base(source)}-print-qa.json", report)
    failing = []
    for item in report.get("objects") or []:
        for check in item.get("checks") or []:
            ctx.validation.append({"artifact": f"{source.name}:{item.get('name')}", **check})
            if check["status"] == "FAIL":
                failing.append(f"{item.get('name')} {check['id']}")
    facts = [f"{item.get('name')}: {item['facts'].get('triangles')} tris, {item['facts'].get('islands')} island(s), "
             f"{item['facts'].get('volume_cm3')} cm3" for item in report.get("objects") or [] if item.get("facts")]
    detail = "; ".join(facts[:4]) or "no mesh facts"
    upstream = ctx.outputs.get("qa_failed")
    if failing or upstream:
        return {"status": "FAIL", "detail": detail + ("; failing: " + ", ".join(failing[:6]) if failing else "")
                + (f"; {upstream}" if upstream else "")}
    return {"status": report.get("status") or "PASS", "detail": detail}


def _blender_clay_sheet(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    source = ctx.input("model") if "model" in ctx.copied else next(
        (path for name, path in ctx.copied.items() if name != "reference" and path.is_file()), None)
    if source is None:
        raise RunFailed("blender-clay-sheet needs a model (.blend, .glb, .stl, .obj, .ply, .fbx) as --input")
    views = _views_param(ctx.params, "front,q34,side,back,closeup", CLAY_VIEWS)
    closeup = _num_param(ctx.params, "closeup", 0.82, 0.05, 0.98)
    out_dir = ctx.asset.path("previews", f"{_base(source)}-clay")
    args = [f"--out-dir={out_dir}", f"--views={','.join(views)}", f"--samples={int(ctx.params.get('samples') or 48)}",
            f"--width={int(ctx.params.get('width') or 600)}", f"--height={int(ctx.params.get('height') or 800)}",
            f"--closeup={closeup:g}", f"--objects={ctx.params.get('objects') or ''}",
            f"--front={ctx.params.get('front') or '-y'}"]
    if ctx.params.get("keep_materials"):
        args.append("--keep-materials")
    try:
        with _gpu_render_turn(True):
            result = adapters.blender_script(provider, "clay_sheet.py", "CLAYSHEET ", args, source=source,
                                             cwd=_render_cwd(), timeout=float(ctx.params.get("timeout") or 1200),
                                             what="render the clay views")
    except audio.AudioError as exc:
        raise RunFailed(str(exc)) from exc
    report = result["report"]
    ctx.report(f"{_base(source)}-clay.json", report)
    pictures = []
    reference = ctx.copied.get("reference")
    if reference is not None and reference.is_file():
        pictures.append(reference)
    for name in report.get("views") or []:
        path = out_dir / name
        if not path.is_file():
            raise RunFailed(f"Blender reported {name} but it is not on disk")
        ctx.artifact(path, "preview", name)
        pictures.append(path)
    labels = (["reference"] if reference is not None else []) + [name.removeprefix("clay-").removesuffix(".png")
                                                                 for name in report.get("views") or []]
    sheet = _contact_sheet(ctx, pictures, ctx.asset.path("previews", f"{_base(source)}-clay-sheet.png"),
                           " | ".join(labels).upper())
    if sheet is not None:
        ctx.asset.set_primary("image", sheet)
    ctx.validation.append({"artifact": (sheet or out_dir).name, "id": "CLAY-RENDER", "status": "PASS",
                           "detail": f"{len(report.get('views') or [])} clay view(s) at {report.get('size')} with "
                                     f"{report.get('samples')} samples on {report.get('render_backend')}"
                                     + ("; reference placed first" if reference is not None else "")})
    visual_status, visual_detail = _blender_visual_review(
        str(ctx.params.get("visual_review") or "pending"), str(ctx.params.get("approval_note") or ""))
    ctx.validation.append({"artifact": (sheet or out_dir).name, "id": "CLAY-VISUAL", "status": visual_status,
                           "detail": visual_detail})
    return {"status": "PASS", "detail": f"{len(report.get('views') or [])} view(s), {report.get('seconds')} s"
                                        + (f"; sheet {sheet.name}" if sheet else "")}


def _blender_flatten(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    source = ctx.outputs.get("blend") or next((path for path in ctx.copied.values() if path.is_file()), None)
    if source is None or Path(source).suffix.lower() != ".blend":
        raise RunFailed("blender-flatten needs a .blend as --input")
    source = Path(source)
    bake = str(ctx.params.get("bake") or "0").strip().lower()
    bake_size = {"0": 0, "off": 0, "false": 0, "": 0, "1k": 1024, "2k": 2048, "4k": 4096}.get(bake)
    if bake_size is None:
        try:
            bake_size = int(bake)
        except ValueError as exc:
            raise RunFailed(f"bake must be 0, 1024, 2048 or 4096, got {bake!r}") from exc
    if bake_size not in (0, 512, 1024, 2048, 4096, 8192):
        raise RunFailed(f"bake must be 0, 512, 1024, 2048, 4096 or 8192, got {bake_size}")
    anim_mode = str(ctx.params.get("anim_mode") or "actions").strip().lower()
    if anim_mode not in ("actions", "scene"):
        raise RunFailed(f"anim_mode must be actions or scene, got {anim_mode!r}")
    out_glb = ctx.asset.path("outputs", f"{_base(source)}-{'baked' if bake_size else 'flat'}.glb")
    decimate = _num_param(ctx.params, "decimate", 0.3, 0.0, 1.0)
    cap = _num_param(ctx.params, "emission_cap", 5.0, 0.0, 1000.0)
    args = [f"--out-glb={out_glb}", f"--decimate={decimate:g}",
            f"--decimate-over={int(ctx.params.get('decimate_over') or 40000)}",
            f"--objects={ctx.params.get('objects') or ''}", f"--emission-cap={cap:g}", f"--anim-mode={anim_mode}"]
    if bake_size:
        args += [f"--bake={bake_size}", f"--bake-tris={int(ctx.params.get('bake_tris') or 0)}",
                 f"--bake-samples={int(_num_param(ctx.params, 'bake_samples', 16, 1, 4096))}",
                 f"--bake-jpeg-quality={int(_num_param(ctx.params, 'bake_jpeg_quality', 92, 0, 100))}"]
    timeout = float(ctx.params.get("timeout") or (3600 if bake_size else 900))
    result = adapters.blender_script(provider, "flatten.py", "FLATTEN ", args, blend=source, cwd=ctx.project.root,
                                     timeout=timeout, what="bake the materials" if bake_size else "flatten the materials")
    report = result["report"]
    ctx.report(f"{_base(source)}-flatten.json", report)
    ctx.outputs["mesh"] = out_glb
    ctx.outputs["changed"] = "the materials were baked into textures" if bake_size else "the materials were flattened to plain colours"
    ctx.artifact(out_glb, "mesh", "baked-texture GLB" if bake_size else "flat-material GLB")
    ctx.asset.set_primary("mesh", out_glb)
    loss = report.get("export_loss") or []
    if loss:
        ctx.validation.append({"artifact": out_glb.name, "id": "EXPORT-LOSS", "status": "WARNING",
                               "detail": "the GLB drops: " + "; ".join(f"{item['material']} ({', '.join(item['lost'])})"
                                                                         for item in loss[:8])
                                         + ("" if bake_size else "; bake=2048 keeps procedural looks, normals and coat")})
    if bake_size:
        baked = report.get("bake") or {}
        maps_dir = Path(baked.get("maps_dir") or "")
        for item in baked.get("objects") or []:
            for kind, path in ((kind, maps_dir / name) for kind, name in (item.get("maps") or {}).items()):
                if path.is_file():
                    record = ctx.asset.add_artifact(path, "texture", f"baked map {path.name}", save=False)
                    if kind == "normal":  # Blender bakes green up
                        record["normal_convention"] = "opengl"
        ctx.asset.save()
        parts = [f"{item['object']} {item['hero_triangles']}->{item['triangles']} tris, "
                 f"{len(item.get('maps') or {})} maps ({', '.join(item.get('maps') or {})}) in {item['seconds']:g}s"
                 + (f", {len(item['shape_keys'])} shape key(s)" if item.get("shape_keys") else "")
                 for item in baked.get("objects") or []]
        detail = f"baked at {baked.get('size')}px on {baked.get('device')}: " + "; ".join(parts[:6])
        status = "WARNING" if baked.get("device") == "CPU" else "PASS"
        if status == "WARNING":
            detail += "; no GPU backend found, Cycles baked on the CPU"
        ctx.validation.append({"artifact": out_glb.name, "id": "FLATTEN-001", "status": status, "detail": detail})
        return {"status": status, "detail": detail}
    materials = report.get("materials") or []
    fallback = report.get("viewport_fallback") or []
    missing = report.get("missing_vertex_colors") or []
    capped = [item["material"] for item in materials if (item.get("values") or {}).get("emission_capped")]
    status = "WARNING" if fallback or missing else "PASS"
    detail = f"{len(materials)} material(s) flattened"
    if fallback:
        detail += (f"; {len(fallback)} took the viewport colour because their graph has no constant colour "
                   f"({', '.join(fallback[:6])}): set gl_color on them for an exact value")
    if missing:
        detail += f"; gl_vcol names a colour attribute the mesh lacks: {', '.join(missing[:6])}"
    if capped:
        detail += f"; emission capped at {cap:g} on {', '.join(capped[:6])}"
    if report.get("decimated"):
        detail += "; decimated: " + ", ".join(f"{item['object']} ({item['vertices']} verts x{item['ratio']:g})"
                                              for item in report["decimated"][:6])
    ctx.validation.append({"artifact": out_glb.name, "id": "FLATTEN-001", "status": status, "detail": detail})
    return {"status": status, "detail": detail}


def _blender_lattice(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    source = ctx.outputs.get("blend")
    if source is None:
        try:
            source = ctx.input("source")
        except RunFailed:
            source = next((path for path in ctx.copied.values() if path.is_file()), None)
    if source is None or not Path(source).is_file():
        raise RunFailed("mesh-lattice needs one .blend or .glb as --input")
    source = Path(source)
    try:
        clean = lattice.validate_params(ctx.params, three_dimensional=True)
    except lattice.LatticeError as exc:
        raise RunFailed(str(exc)) from exc
    out_blend = ctx.asset.path("outputs", f"{_base(source)}-lattice.blend")
    export_glb = bool(ctx.params.get("export_glb"))
    out_glb = ctx.asset.path("outputs", f"{_base(source)}-lattice.glb") if export_glb else None
    preview_dir = ctx.asset.path("previews", f"{_base(source)}-lattice")
    result = adapters.blender_lattice(
        provider, source, out_blend, out_glb,
        region=clean["region"], amount=clean["amount"], depth=clean["depth"],
        falloff=clean["falloff"], center=clean["center"], front=clean["front"],
        anchor=clean["anchor"],
        objects=",".join(clean["objects"]), preview_dir=preview_dir,
        preview_size=int(ctx.params.get("preview_size") or 640),
        timeout=float(ctx.params.get("timeout") or 900),
    )
    report = result.get("report") or {}
    ctx.outputs["lattice"] = report
    ctx.outputs["blend"] = out_blend
    ctx.artifact(out_blend, "source", "lattice-reshaped blend")
    if out_glb is not None:
        ctx.outputs["mesh"] = out_glb
        ctx.artifact(out_glb, "mesh", "lattice baked to GLB")
        ctx.asset.set_primary("mesh", out_glb)
    compare = None
    views = {}
    for name in report.get("previews") or []:
        path = preview_dir / name
        if path.is_file():
            ctx.artifact(path, "preview", name)
            views[name] = path
    front_pair = [views[item] for item in ("lattice-front-before.png", "lattice-front-after.png") if item in views]
    tq_pair = [views[item] for item in ("lattice-threequarter-before.png", "lattice-threequarter-after.png") if item in views]
    rows = [pair for pair in (front_pair, tq_pair) if len(pair) == 2]
    if rows:
        compare = ctx.asset.path("previews", f"{_base(source)}-lattice-compare.png")
        lattice.compare_grid(rows, compare, labels=["FRONT: before | after", "THREE-QUARTER: before | after"][:len(rows)])
        ctx.artifact(compare, "preview", "lattice comparison")
    targets = report.get("targets") or []
    failed = report.get("failed") or []
    before_band, after_band = report.get("band_before") or {}, report.get("band_after") or {}
    band_detail = "band not measured"
    status = "PASS"
    if before_band.get("x_rms") and after_band.get("x_rms"):
        change = (after_band["x_rms"] - before_band["x_rms"]) / before_band["x_rms"] * 100
        band_detail = (f"primary band RMS width {before_band['x_rms']:.3f} -> {after_band['x_rms']:.3f} "
                       f"({change:+.1f}%, extent {before_band.get('x')} -> {after_band.get('x')})")
        if abs(change) < 0.5 and clean["amount"] != 0:
            status = "WARNING"
    elif clean["amount"] != 0:
        status = "WARNING"
    if failed:
        status = "WARNING"
    ctx.validation.append({"artifact": out_blend.name, "id": "LATTICE-001", "status": status,
                           "detail": f"lattice cage on {len(targets)} object(s) ({clean['region']}, "
                                     f"amount {clean['amount']:g}%, front {clean['front']}); {band_detail}"
                                     + (f"; {len(failed)} target(s) refused the modifier" if failed else "")})
    visual_status, visual_detail = _blender_visual_review(
        str(ctx.params.get("visual_review") or "pending"), str(ctx.params.get("approval_note") or ""))
    ctx.validation.append({"artifact": (compare or out_blend).name, "id": "LATTICE-VISUAL",
                           "status": visual_status, "detail": visual_detail})
    ctx.report(f"{_base(source)}-lattice.json", report)
    detail = f"{len(targets)} target(s) reshaped ({clean['region']}); {band_detail}"
    if report.get("skipped_count"):
        detail += f"; {report['skipped_count']} object(s) skipped (widgets, hidden or unrigged)"
    if failed:
        detail += f"; {len(failed)} refused"
    return {"status": status, "detail": detail}


def _blender_jiggle(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    source = ctx.outputs.get("blend") or ctx.outputs.get("jiggle_blend")
    if source is None:
        try:
            source = ctx.input("source")
        except RunFailed:
            source = next((path for path in ctx.copied.values() if path.is_file()), None)
    if source is None or not Path(source).is_file():
        raise RunFailed("mesh-jiggle needs one .blend or .glb as --input")
    source = Path(source)
    try:
        clean = lattice.validate_jiggle_params(ctx.params)
    except lattice.LatticeError as exc:
        raise RunFailed(str(exc)) from exc
    out_blend = ctx.asset.path("outputs", f"{_base(source)}-jiggle.blend")
    preview_dir = ctx.asset.path("previews", f"{_base(source)}-jiggle")
    result = adapters.blender_jiggle(
        provider, source, out_blend,
        regions=",".join(clean["regions"]), bones=",".join(clean["bones"]),
        stiffness=clean["stiffness"], damping=clean["damping"],
        amplitude=clean["amplitude"], gravity=clean["gravity"],
        frames=clean["frames"], preview_dir=preview_dir,
        preview_size=int(ctx.params.get("preview_size") or 480),
        timeout=float(ctx.params.get("timeout") or 900),
    )
    report = result.get("report") or {}
    ctx.outputs["jiggle"] = report
    ctx.outputs["blend"] = out_blend
    ctx.artifact(out_blend, "source", "jiggle-boned blend")
    views = []
    for name in report.get("previews") or []:
        path = preview_dir / name
        if path.is_file():
            ctx.artifact(path, "preview", name)
            views.append(path)
    compare = None
    if len(views) >= 2:
        compare = ctx.asset.path("previews", f"{_base(source)}-jiggle-strip.png")
        lattice.compare_grid([views], compare, labels=["JIGGLE BAKE: frames across the range"])
        ctx.artifact(compare, "preview", "jiggle motion strip")
    secondaries = report.get("secondaries") or {}
    bakes = report.get("bakes") or []
    keyed = sum(int(bake.get("keyed") or 0) for bake in bakes)
    max_angle = max((float(bake.get("max_angle_deg") or 0) for bake in bakes), default=0.0)
    status = "PASS" if secondaries and keyed else "WARNING"
    ctx.validation.append({"artifact": out_blend.name, "id": "JIGGLE-001", "status": status,
                           "detail": f"{len(secondaries)} secondary bone(s) baked over {keyed} key(s) "
                                     f"(stiffness {clean['stiffness']:g}, damping {clean['damping']:g}, "
                                     f"max applied angle {max_angle:.1f}°); drivers: "
                                     + ", ".join(sorted({spec.get('driver', '?') for spec in secondaries.values()}))})
    visual_status, visual_detail = _blender_visual_review(
        str(ctx.params.get("visual_review") or "pending"), str(ctx.params.get("approval_note") or ""))
    ctx.validation.append({"artifact": (compare or out_blend).name, "id": "JIGGLE-VISUAL",
                           "status": visual_status, "detail": visual_detail})
    ctx.report(f"{_base(source)}-jiggle.json", report)
    return {"status": status,
            "detail": f"{len(secondaries)} jiggle bone(s) baked ({keyed} keys, max {max_angle:.1f}°)"}


def _retarget_frames(value: str) -> tuple[int, int] | None:
    """`start-end` (or `start,end`) frames, or None for the clip's range."""
    text = str(value or "").strip()
    if not text:
        return None
    pieces = [piece.strip() for piece in text.replace(",", "-").split("-") if piece.strip()]
    try:
        start, end = (int(piece) for piece in pieces)
    except ValueError:
        raise RunFailed(f"frames must be START-END, got {text!r}") from None
    if start < 0 or end < start:
        raise RunFailed(f"frames must be START-END with START <= END, got {text!r}")
    return start, end


def _retarget_scale(value) -> float:
    """BVH unit scale: a number from 0.0001 to 1000 (empty is 1.0)."""
    try:
        scale = float(value or 1.0)
    except (TypeError, ValueError):
        raise RunFailed(f"bvh_scale must be a number, got {value!r}") from None
    if not 0.0001 <= scale <= 1000:
        raise RunFailed(f"bvh_scale must be between 0.0001 and 1000, got {scale:g}")
    return scale


def _blender_retarget(ctx: Context) -> dict:
    skills, provider, skills_dir = _blender_skills(ctx)
    try:
        target = ctx.input("target")
    except RunFailed:
        raise RunFailed("motion-retarget needs the rigged character as --input target=PATH "
                        "(.blend, .glb, .gltf, .vrm or .fbx)") from None
    try:
        bvh = ctx.input("bvh")
    except RunFailed:
        bvh = ctx.outputs.get("bvh")
    if bvh is None or not Path(bvh).is_file():
        raise RunFailed("motion-retarget needs a .bvh clip as --input bvh=PATH "
                        "(motion-generate writes one)")
    bvh = Path(bvh)
    frames = _retarget_frames(ctx.params.get("frames"))
    scale = _retarget_scale(ctx.params.get("bvh_scale"))
    name = str(ctx.params.get("name") or "").strip() or _base(bvh)
    bone_map = str(ctx.params.get("map") or "auto").strip() or "auto"
    if bone_map != "auto":
        candidate = Path(bone_map)
        if not candidate.is_file():
            raise RunFailed(f"map must be auto or a JSON bone-map file, got {bone_map!r}")
        bone_map = str(candidate.resolve())
    stem = f"{_base(target)}-{_base(bvh)}"
    out_glb = ctx.asset.path("outputs", f"{stem}.glb")
    out_blend = ctx.asset.path("outputs", f"{stem}.blend")
    preview_dir = ctx.asset.path("previews", f"{stem}-retarget")
    result = adapters.blender_retarget(
        provider, target, bvh, skills_dir, out_glb, out_blend=out_blend, name=name,
        in_place=bool(ctx.params.get("in_place")), bone_map=bone_map, frames=frames,
        armature=str(ctx.params.get("armature") or "").strip(), bvh_scale=scale,
        preview_dir=preview_dir, preview_size=int(ctx.params.get("preview_size") or 360),
        align_rest=bool(ctx.params.get("align_rest", True)),
        timeout=float(ctx.params.get("timeout") or 900),
    )
    report = result.get("report") or {}
    ctx.outputs["retarget"] = report
    ctx.outputs["mesh"] = out_glb
    ctx.outputs["blend"] = out_blend
    ctx.artifact(out_glb, "mesh", "retargeted animated GLB")
    ctx.asset.set_primary("mesh", out_glb)
    if out_blend.is_file():
        ctx.artifact(out_blend, "source", "retargeted blend")
    bone_map_file = out_glb.parent / str(report.get("bone_map") or "")
    if report.get("bone_map") and bone_map_file.is_file():
        ctx.artifact(bone_map_file, "data", "bone map used (pass back as map=)")
    views = []
    for preview in report.get("previews") or []:
        path = preview_dir / preview
        if path.is_file():
            ctx.artifact(path, "preview", preview)
            views.append(path)
    strip = None
    if len(views) >= 2:
        strip = ctx.asset.path("previews", f"{stem}-retarget-strip.png")
        lattice.compare_grid([views], strip, labels=[f"RETARGET {name}: frames across the clip"])
        ctx.artifact(strip, "preview", "retarget motion strip")
    stats = inspect_glb(out_glb)
    mapped = report.get("mapped") or {}
    mapped_count = len(mapped) if isinstance(mapped, (dict, list)) else int(mapped or 0)
    missing = list(report.get("unmapped_key_parts") or [])
    error = report.get("max_error_deg")
    if not stats.get("animations") or not stats.get("skins") or not mapped_count:
        status = "FAIL"
    elif missing or (error is not None and float(error) > 5.0):
        status = "WARNING"
    else:
        status = "PASS"
    span = report.get("frames") or ["?", "?"]
    detail = (f"{mapped_count} of {report.get('target_bones', '?')} target bones driven over frames "
              f"{span[0]}-{span[-1]} at {report.get('fps', '?')} fps; {stats.get('animations')} animation(s), "
              f"{stats.get('skins')} skin(s) in the GLB; worst solver error "
              f"{'?' if error is None else f'{float(error):.2f}'}°")
    if report.get("travel") is not None:
        detail += f"; hips travel {float(report['travel']):.2f} m"
    alignment = report.get("rest_alignment") or {}
    if alignment.get("aligned"):
        detail += (f"; rest aligned on {alignment['aligned']} bone(s) (motion drift "
                   f"{float(alignment.get('pose_drift') or 0) * 1000:.3f} mm)")
    if report.get("limb_repairs"):
        detail += "; mapped by structure: " + "; ".join(report["limb_repairs"])
    if missing:
        detail += "; key body parts with no source bone: " + ", ".join(missing)
    ctx.validation.append({"artifact": out_glb.name, "id": "RETARGET-001", "status": status, "detail": detail})
    visual_status, visual_detail = _blender_visual_review(
        str(ctx.params.get("visual_review") or "pending"), str(ctx.params.get("approval_note") or ""))
    ctx.validation.append({"artifact": (strip or out_glb).name, "id": "RETARGET-VISUAL",
                           "status": visual_status, "detail": visual_detail})
    ctx.report(f"{stem}-retarget.json", {**report, "glb": stats})
    return {"status": status, "detail": f"{name}: {mapped_count} bones retargeted, {report.get('keys', 0)} keys"}
