"""blender-skills steps: procedural build, PBR material, the mandatory asset-QA gate, skill scripts and export.

Moved out of runner.py unchanged; runner.HANDLERS maps step names to these functions.
"""

from __future__ import annotations

import shutil

from pathlib import Path

from .. import adapters
from ..glb import inspect_glb
from ..util import human_bytes, now_iso
from .base import _param_float, _provider, Context, RunFailed, ValidationFailed


def _blender_skills(ctx: Context) -> tuple[dict, dict, Path]:
    skills = _provider(ctx, "blender-skills")
    blender = _provider(ctx, "blender")
    skills_dir = Path((skills.get("details") or {}).get("skills_dir") or "")
    if not skills_dir.is_dir():
        raise RunFailed(f"blender-skills catalog is missing: {skills_dir}")
    return skills, blender, skills_dir


def _blender_blend(ctx: Context) -> Path:
    blend = ctx.outputs.get("blend")
    if blend is None:
        blend = ctx.input("blend")
    blend = Path(blend)
    if not blend.is_file():
        raise RunFailed(f"Blender source file is missing: {blend}")
    return blend


def _blender_skills_build(ctx: Context) -> dict:
    skills, blender, _ = _blender_skills(ctx)
    script = Path(__file__).resolve().parent.parent / "data" / "blender" / "procedural_crate.py"
    target = ctx.asset.path("outputs", "blender-asset.blend")
    data, _ = adapters.blender_skills_exec(
        skills, blender, script, ["--out", str(target)],
        timeout=float(ctx.params.get("timeout") or 300), cwd=ctx.project.root,
    )
    if not target.is_file() or target.stat().st_size < 1000:
        raise RunFailed("blender-skills build reported success but wrote no .blend")
    ctx.outputs["blend"] = target
    ctx.artifact(target, "source", "blend")
    return {"status": "PASS", "detail": f"{data.get('polygons', 0)} polygons; {target.name}"}


def _drop_save_backup(blend: Path) -> None:
    """Saving over an existing .blend makes Blender write `<name>.blend1`.
    That copy is the pre-step file, already kept as its own artifact, so it is
    removed instead of left unrecorded in the asset."""
    backup = blend.with_name(blend.name + "1")
    if backup.is_file():
        backup.unlink()


def _blender_skills_material(ctx: Context) -> dict:
    skills, blender, skills_dir = _blender_skills(ctx)
    built = _blender_blend(ctx)
    # Keep the build stage immutable: material edits get their own .blend so the
    # recorded hash for the build artifact never goes stale.
    blend = ctx.asset.path("outputs", "blender-asset-material.blend")
    shutil.copy2(built, blend)
    script = skills_dir / "blender-pbr-materials" / "scripts" / "build_pbr_material.py"
    preset = str(ctx.params.get("preset") or "wood")
    data, _ = adapters.blender_skills_exec(
        skills, blender, script,
        ["--name", "M_BlenderAsset", "--preset", preset, "--objects", "SM_Crate", "--save", str(blend)],
        blend=blend, timeout=float(ctx.params.get("timeout") or 300), cwd=ctx.project.root,
    )
    _drop_save_backup(blend)
    assigned = data.get("assigned") or []
    if "SM_Crate" not in assigned:
        raise RunFailed(f"blender-skills did not assign the material: {data}")
    ctx.outputs["blend"] = blend
    ctx.artifact(blend, "source", "blend-material")
    ctx.report("blender-material.json", data)
    return {"status": "PASS", "detail": f"{data.get('material')} preset={preset}"}


def _blender_qa_gate(data: dict, warning_note: str) -> tuple[bool, str]:
    """A QA pass is not a clean pass while warnings are unacknowledged."""
    objects = data.get("objects") or {}
    triangles = sum(int(item.get("tris") or 0) for item in objects.values() if isinstance(item, dict))
    errors = data.get("errors") or []
    warnings = data.get("warnings") or []
    accepted = bool(warnings and warning_note)
    passed = bool(data.get("pass")) and not errors and (not warnings or accepted)
    detail = f"{triangles} tris; ground_z={data.get('ground_z')}; {len(errors)} error(s), {len(warnings)} warning(s)"
    if warnings and not accepted:
        detail += "; warnings need a fix or --set warning_note=<reason>"
    return passed, detail


def _blender_visual_review(visual_review: str, approval_note: str) -> tuple[str, str]:
    if visual_review not in ("pending", "approved"):
        raise RunFailed("visual_review must be pending or approved")
    if visual_review == "approved":
        if not approval_note:
            raise RunFailed("visual_review=approved requires approval_note describing the inspection")
        return "PASS", f"visual review approved: {approval_note}"
    return "NOT_TESTED", "review sheets generated; visual inspection pending"


def _qa_objects(recipe: dict, params: dict) -> list[str]:
    """Objects the QA gate checks. `blender-pipeline` builds SM_Crate and has no
    `object` parameter; a recipe that declares one (blender-qa) checks the
    named objects, or every mesh when it is left empty."""
    if "object" not in (recipe.get("params") or {}):
        return ["SM_Crate"]
    return str(params.get("object") or "").split()


QA_VIEWS = ("front", "right", "back", "left", "top", "bottom", "three_quarter")


def review_sheets(script: Path, data: dict) -> tuple[list[str], list[str]]:
    """(arguments, modes) for upstream's review_shots.py: every side, and the materials when the file has any.
    A version of the script without these views or this mode keeps its own defaults."""
    try:
        source = Path(script).read_text(encoding="utf-8", errors="replace")
    except OSError:
        source = ""
    views = ["--views", *QA_VIEWS] if "--views" in source and all(f'"{view}"' in source for view in QA_VIEWS) else []
    slots = [item.get("materials") for item in (data.get("objects") or {}).values() if isinstance(item, dict)]
    # Only a count of zero on every object says there is nothing to show; a report without counts does not.
    shown = '"material"' in source and any(count != 0 for count in slots)
    return views, ["random", "wire", *(["material"] if shown else [])]


def _blender_skills_qa(ctx: Context) -> dict:
    skills, blender, skills_dir = _blender_skills(ctx)
    blend = _blender_blend(ctx)
    objects = _qa_objects(ctx.recipe, ctx.params)
    selection = ["--objects", *objects] if objects else []
    warning_note = str(ctx.params.get("warning_note") or "").strip()
    visual_review = str(ctx.params.get("visual_review") or "pending")
    approval_note = str(ctx.params.get("approval_note") or "").strip()
    visual_status, visual_detail = _blender_visual_review(visual_review, approval_note)

    qa_script = skills_dir / "blender-asset-qa" / "scripts" / "qa_check.py"
    profile = str(ctx.params.get("profile") or "game")
    if profile not in ("game", "render", "print", "roblox"):
        raise RunFailed(f"profile must be game, render, print or roblox, got {profile!r}")
    # qa_check skips its overlap checks above --max-tris and still passes; a print shell is often
    # over the 300k default, so print runs with no cap (AssetForge's print checks follow).
    args = ["--profile", profile, *(["--max-tris", "100000000"] if profile == "print" else []), *selection]
    data, _ = adapters.blender_skills_exec(
        skills, blender, qa_script, args, blend=blend,
        timeout=float(ctx.params.get("timeout") or 300), cwd=ctx.project.root,
    )
    qa_report = ctx.report("blender-qa.json", data)
    passed, detail = _blender_qa_gate(data, warning_note)
    errors = data.get("errors") or []
    warnings = data.get("warnings") or []
    warnings_accepted = bool(warnings and warning_note)
    triangles = sum(int(item.get("tris") or 0) for item in (data.get("objects") or {}).values() if isinstance(item, dict))
    ctx.validation.append({
        "artifact": blend.name,
        "id": "BLENDER-QA",
        "status": "PASS" if passed else "FAIL",
        "detail": detail,
    })

    reviews = []
    review_script = skills_dir / "blender-asset-qa" / "scripts" / "review_shots.py"
    views, modes = review_sheets(review_script, data)
    for mode in modes:
        target = ctx.asset.path("previews", f"blender-qa-{mode}.png")
        adapters.blender_skills_exec(
            skills, blender, review_script,
            ["--out", str(target), "--mode", mode, "--res", "512", *views, *selection],
            blend=blend, timeout=float(ctx.params.get("timeout") or 300), cwd=ctx.project.root,
        )
        if not target.is_file() or target.stat().st_size < 1000:
            raise RunFailed(f"blender-asset-qa wrote no {mode} review sheet")
        ctx.artifact(target, "preview", f"blender-qa-{mode}")
        reviews.append({"mode": mode, "path": ctx.asset.relative(target)})

    ctx.validation.append({
        "artifact": blend.name,
        "id": "BLENDER-QA-RENDER",
        "status": "PASS",
        "detail": f"{', '.join(modes)} review sheets generated, {f'{len(views) - 1} views each' if views else 'the default views'}; "
                  "rendering is not visual approval",
    })
    ctx.validation.append({
        "artifact": blend.name,
        "id": "BLENDER-QA-VISUAL",
        "status": visual_status,
        "detail": visual_detail,
    })

    details = skills.get("details") or {}
    ctx.asset.manifest.setdefault("provenance", {})["blender_skills"] = {
        "version": skills.get("version"),
        "revision": details.get("revision"),
        "skills": details.get("skills"),
        "qa": {
            "pass": passed,
            "triangles": triangles,
            "ground_z": data.get("ground_z"),
            "errors": errors,
            "warnings": warnings,
            "warnings_accepted": warnings_accepted,
            "warning_note": warning_note if warnings else "",
            "report": qa_report.name,
        },
        "visual_review": {
            "status": visual_review,
            "note": approval_note if visual_review == "approved" else "",
            "recorded": now_iso() if visual_review == "approved" else None,
        },
        "reviews": reviews,
    }
    ctx.asset.save()
    if errors and profile == "print" and "blender.print_qa" in (ctx.recipe.get("steps") or []):
        # Let the print checks run and name the real cause (upstream calls a sealed void "normals pointing
        # inward"); BLENDER-QA stays FAIL and the print step fails the job afterwards.
        ctx.outputs["qa_failed"] = f"blender-asset-qa gate failed: {errors[0]}"
        return {"status": "WARNING", "detail": ctx.outputs["qa_failed"] + "; AssetForge print checks follow"}
    if errors:
        raise ValidationFailed(f"blender-asset-qa gate failed: {errors[0]}")
    if warnings and not warnings_accepted:
        raise ValidationFailed(
            f"blender-asset-qa reported {len(warnings)} warning(s); fix them or "
            "pass --set warning_note=<reason for accepting>"
        )
    if not passed:
        raise ValidationFailed("blender-asset-qa reported failure without error or warning details")
    return {
        "status": "PASS",
        "detail": f"{triangles} tris; QA {len(warnings)} warning(s); {len(reviews)} review sheets; visual {visual_review}",
    }


def _res_margin_args(ctx: Context) -> list[str]:
    res = int(ctx.params.get("res") or 2048)
    margin = int(ctx.params.get("margin_px") or 8)
    if not 16 <= res <= 16384:
        raise RunFailed("res must be between 16 and 16384")
    if margin < 0:
        raise RunFailed("margin_px must be 0 or more")
    return ["--res", str(res), "--margin-px", str(margin)]


def _blender_skills_run(ctx: Context) -> dict:
    skills, blender, skills_dir = _blender_skills(ctx)
    blend = _blender_blend(ctx)
    recipe_id = str(ctx.recipe.get("id") or "")
    operation = str(ctx.params.get("operation") or "").strip()
    # Keep the runner surface explicit: each whitelisted operation maps to one
    # upstream script and only its documented arguments.
    operations = {
        "blender-optimize": {
            "mesh-stats": ("blender-game-optimization", "mesh_stats.py", False),
            "make-lods": ("blender-game-optimization", "make_lods.py", True),
        },
        "blender-retopo-uv": {
            "auto-retopo": ("blender-retopology-uv", "auto_retopo.py", True),
            "uv-pack": ("blender-retopology-uv", "uv_pack.py", True),
            "texel-density": ("blender-retopology-uv", "texel_density.py", bool(str(ctx.params.get("target") or "").strip())),
        },
    }
    mapping = operations.get(recipe_id, {}).get(operation)
    if mapping is None:
        raise RunFailed(f"unsupported blender-skills operation for {recipe_id}: {operation}")
    skill, script_name, mutating = mapping
    script = skills_dir / skill / "scripts" / script_name
    args = []
    for item in str(ctx.params.get("objects") or "").split():
        args.append(item)
    if args:
        args = ["--objects", *args]
    if operation == "mesh-stats" and ctx.params.get("budget"):
        args += ["--budget", str(ctx.params["budget"])]
    result_blend = ctx.asset.path("outputs", f"blender-{operation}.blend") if mutating else None
    if operation == "make-lods":
        ratios = str(ctx.params.get("ratios") or "0.5 0.25").split()
        try:
            ratio_values = [float(item) for item in ratios]
        except ValueError as exc:
            raise RunFailed("ratios must be space-separated numbers between 0 and 1") from exc
        if not ratio_values or any(not 0.0 < item < 1.0 for item in ratio_values):
            raise RunFailed("ratios must be space-separated numbers between 0 and 1")
        args += ["--ratios", *(str(item) for item in ratio_values)]
        if ctx.params.get("symmetry"):
            args.append("--symmetry")
        if ctx.params.get("cleanup"):
            args.append("--cleanup")
        if ctx.params.get("rename"):
            args.append("--rename")
        if ctx.params.get("collection"):
            args += ["--collection", str(ctx.params["collection"])]
    elif operation == "auto-retopo":
        method = (str(ctx.params.get("method") or "").strip() or "decimate")
        if method not in {"quadriflow", "decimate", "planar"}:
            raise RunFailed("method must be one of quadriflow, decimate, planar")
        args += ["--method", method]
        tris = _param_float(ctx, "tris", "10000")
        if tris < 1:
            raise RunFailed("tris must be at least 1")
        args += ["--tris", str(int(tris))]
        if str(ctx.params.get("voxel") or "").strip():
            voxel = _param_float(ctx, "voxel", "0")
            if voxel < 0:
                raise RunFailed("voxel must be zero or positive")
            args += ["--voxel", str(voxel)]
        if ctx.params.get("symmetry"):
            args.append("--symmetry")
    elif operation == "uv-pack":
        method = (str(ctx.params.get("method") or "").strip() or "smart")
        if method not in {"smart", "seams", "min_stretch"}:
            raise RunFailed("method must be one of smart, seams, min_stretch")
        args += ["--method", method]
        args += ["--angle", str(_param_float(ctx, "angle", "66"))]
        if str(ctx.params.get("seams_from_sharp") or "").strip():
            args += ["--seams-from-sharp", str(_param_float(ctx, "seams_from_sharp", "60"))]
        args += _res_margin_args(ctx)
        if ctx.params.get("lightmap"):
            args.append("--lightmap")
        args += ["--shape", str(ctx.params.get("shape") or "AABB")]
    elif operation == "texel-density":
        args += _res_margin_args(ctx)
        if str(ctx.params.get("target") or "").strip():
            target = _param_float(ctx, "target", "512")
            if target <= 0:
                raise RunFailed("target must be at least 1 px/m")
            args += ["--set", str(target)]
    if result_blend is not None:
        args += ["--save", str(result_blend)]
    data, _ = adapters.blender_skills_exec(
        skills, blender, script, args, blend=blend,
        timeout=float(ctx.params.get("timeout") or 300), cwd=ctx.project.root,
    )
    report = ctx.report(f"blender-{operation}.json", data)
    if data.get("ok") is not True:
        raise RunFailed(f"blender-skills {operation} reported failure: {data}")
    ctx.validation.append({
        "artifact": result_blend.name if result_blend else blend.name,
        "id": "BLENDER-SKILL",
        "status": "PASS",
        "detail": f"{recipe_id} {operation}",
    })
    if result_blend is not None:
        _drop_save_backup(result_blend)
        if not result_blend.is_file() or result_blend.stat().st_size < 1000:
            raise RunFailed(f"blender-skills {operation} wrote no output .blend")
        ctx.outputs["blend"] = result_blend
        ctx.artifact(result_blend, "source", f"blender-{operation}")
    return {"status": "PASS", "detail": f"{operation}; report {report.name}"}


def _blender_skills_export(ctx: Context) -> dict:
    skills, blender, skills_dir = _blender_skills(ctx)
    blend = _blender_blend(ctx)
    target = ctx.asset.path("outputs", "blender-asset.glb")
    script = skills_dir / "blender-export-pipelines" / "scripts" / "export_asset.py"
    data, _ = adapters.blender_skills_exec(
        skills, blender, script,
        ["--preset", "gltf", "--objects", "SM_Crate", "--out", str(target)],
        blend=blend, timeout=float(ctx.params.get("timeout") or 300), cwd=ctx.project.root,
    )
    if not target.is_file() or target.stat().st_size < 100:
        raise RunFailed(f"blender-skills export wrote no GLB: {data}")
    stats = inspect_glb(target)
    ctx.outputs["mesh"] = target
    ctx.artifact(target, "mesh", "deliverable")
    ctx.asset.set_primary("mesh", target)
    return {"status": "PASS", "detail": f"{stats['triangles']} tris; {human_bytes(target.stat().st_size)}"}
