"""GLB steps: inspect, validate (structural and official), optimize with glTF-Transform, compare before and after.

Moved out of runner.py unchanged; runner.HANDLERS maps step names to these functions.
"""

from __future__ import annotations

from pathlib import Path

from .. import official, sides
from ..glb import compare_glb, GlbError, inspect_glb, validate_glb
from .base import _provider, Context, RunFailed


def _glb_inspect(ctx: Context) -> dict:
    source = ctx.mesh()
    ctx.outputs["source_mesh"] = source
    ctx.artifact(source, "mesh", "converted" if "convert" in ctx.outputs else "source")
    if ctx.asset.primary("mesh") is None:
        ctx.asset.set_primary("mesh", source)
    try:
        stats = inspect_glb(source)
    except GlbError as exc:
        # A file that cannot be read as a GLB is a validation result, not a crash.
        ctx.validation.append({"id": "GLB-001", "status": "FAIL", "artifact": source.name, "detail": str(exc)})
        return {"status": "FAIL", "detail": str(exc)}
    ctx.outputs["stats"] = stats
    ctx.report(f"{source.stem}-inspect.json", stats)
    return {
        "status": "PASS",
        "detail": f"{stats['triangles']} tris, {stats['vertices']} verts, {stats['materials']} materials, {stats['bytes']} bytes",
    }


def _genus_param(params: dict) -> int | None:
    raw = str(params.get("expect_genus") if params.get("expect_genus") is not None else "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise RunFailed(f"expect_genus must be a whole number of handles (0 solid, 1 ring), got {raw!r}") from exc
    if not 0 <= value <= 10_000:
        raise RunFailed(f"expect_genus must be 0 or more, got {value}")
    return value


def record_checks(ctx: Context, source: Path) -> dict:
    """Every structural check of one GLB (and the official validator's, when installed), on the asset's record."""
    report = validate_glb(source, _genus_param(ctx.params))
    if official.available(ctx.project):
        report["checks"] = [
            official.check(ctx.project, source) if check["id"] == "GLB-014" else check
            for check in report["checks"]
        ]
        summary = {status: 0 for status in ("PASS", "WARNING", "FAIL", "NOT_TESTED")}
        for item in report["checks"]:
            summary[item["status"]] += 1
        report["summary"] = summary
        report["status"] = "FAIL" if summary["FAIL"] else ("WARNING" if summary["WARNING"] else "PASS")
    ctx.report(f"{source.stem}-validation.json", report)
    for check in report["checks"]:
        ctx.validation.append({"artifact": source.name, **check})
    return report


def check_sides(ctx: Context, source: Path, status: str) -> dict:
    """MESH-SIDES of a model this run delivers, with the sheet of its sides as a preview."""
    done = sum(1 for item in ctx.validation if item.get("id") == sides.CHECK)
    if status == "FAIL":
        row = sides.not_measured("the file fails its structural checks", source.name)
    elif done >= sides.MOST:
        row = sides.not_measured(f"only the first {sides.MOST} models of a run are", source.name)
    else:
        row = sides.of_asset(ctx.project, ctx.asset, source, source.name)
    ctx.validation.append({"artifact": source.name, **row})
    return row


def _ask_for_a_look(ctx: Context, source: Path) -> None:
    """A step that rebuilt the mesh leaves the judgement open, unless a step of this recipe asks for one itself."""
    changed = ctx.outputs.get("changed")
    if not changed or "charbaby.check" in (ctx.recipe.get("steps") or []) \
            or any(str(item.get("id") or "").endswith("-VISUAL") for item in ctx.validation):
        return
    ctx.validation.append({
        "artifact": source.name, "id": "MESH-VISUAL", "status": "NOT_TESTED",
        "detail": f"{changed}, and nobody has looked at the result: `assetforge look` draws every side, `assetforge review` "
                  "records the judgement. Look for smeared or missing paint, holes, clipping parts and a side nobody modelled"})


def _glb_validate(ctx: Context) -> dict:
    source = ctx.mesh()
    report = record_checks(ctx, source)
    measured = check_sides(ctx, source, report["status"])
    _ask_for_a_look(ctx, source)
    detail = ", ".join(f"{key}={value}" for key, value in report["summary"].items())
    failing = [check for check in report["checks"] if check["status"] == "FAIL"]
    if failing:
        detail += "; " + "; ".join(f"{check['id']}: {check['detail']}" for check in failing[:3])
    if measured["status"] == "WARNING":
        detail += "; " + sides.CHECK + " suspects " + ", ".join(dict.fromkeys(item["kind"] for item in measured["suspects"]))
    return {"status": "WARNING" if report["status"] == "PASS" and measured["status"] == "WARNING" else report["status"], "detail": detail}


def _glb_optimize(ctx: Context) -> dict:
    provider = _provider(ctx, "gltf-transform")
    source = ctx.mesh()
    target = ctx.asset.path("outputs", f"{source.stem}-optimized.glb")
    command = list(provider.get("command") or [provider["path"]]) + [
        "optimize",
        str(source),
        str(target),
        "--compress",
        "false",
        "--flatten",
        "false",
        "--instance",
        "false",
        "--join",
        "false",
        "--palette",
        "false",
        "--simplify",
        "false",
        "--texture-compress",
        "false",
        "--prune",
        "true",
        "--prune-solid-textures",
        "false",
        "--weld",
        "true",
    ]
    from ..util import run

    result = run(command, timeout=float(ctx.params.get("timeout") or 300), cwd=ctx.project.root)
    ctx.job.log("gltf-transform: " + " ".join(command))
    if result.get("timed_out"):
        raise RunFailed("gltf-transform timed out")
    if result["returncode"] != 0:
        raise RunFailed(f"gltf-transform exited {result['returncode']}: {(result['stderr'] or result['stdout'])[-800:]}")
    stats = inspect_glb(target)
    ctx.outputs["mesh"] = target
    ctx.outputs["optimized_stats"] = stats
    ctx.outputs["changed"] = "glTF-Transform rewrote the mesh"
    ctx.artifact(target, "mesh", "optimized")
    ctx.asset.set_primary("mesh", target)
    return {"status": "PASS", "detail": f"{stats['triangles']} tris, {stats['bytes']} bytes"}


def _glb_compare(ctx: Context) -> dict:
    source = Path(ctx.outputs.get("source_mesh") or ctx.mesh())
    optimized = ctx.outputs.get("mesh")
    if not optimized or Path(optimized) == source:
        raise RunFailed("glb.compare needs an optimized mesh")
    report = compare_glb(source, optimized)
    ctx.report(f"{source.stem}-comparison.json", report)
    delta = report["delta"]
    return {
        "status": "PASS",
        "detail": f"bytes {delta['bytes']:+d}, triangles {delta['triangles']:+d}, vertices {delta['vertices']:+d}",
    }
