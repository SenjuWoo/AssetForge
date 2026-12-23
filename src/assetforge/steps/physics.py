"""Collision and a physics proof: convex hulls made in Blender, then a drop test in Godot running Jolt Physics."""

from __future__ import annotations

import math
from pathlib import Path

from .. import adapters
from ..adapters import AdapterError
from .base import Context, RunFailed, _base, _num_param, _provider, _worst

GRAVITY = 9.8


def physics_verdict(result: dict, drop: float) -> list[dict]:
    """Checks from one drop-test report (godot_physics_check). Pure, so it is unit-tested."""
    checks = []
    server = str(result.get("physics_server") or "")
    setting = str(result.get("physics_engine_setting") or "")
    jolt = bool(result.get("jolt_registered")) and "jolt" in setting.lower()
    checks.append({"id": "PHYS-ENGINE", "status": "PASS" if jolt else "WARNING",
                   "detail": f"physics server {server or '?'} (project setting {setting or '?'})"
                             + ("" if jolt else "; Jolt Physics was asked for but this Godot did not run it")})
    extent = float(result.get("extent") or 1.0)
    expected = math.sqrt(2 * GRAVITY * max(drop, 0.0))
    max_speed = float(result.get("max_speed") or 0.0)
    exploded = bool(result.get("nan")) or max_speed > expected * 3 + 5
    checks.append({"id": "PHYS-STABLE", "status": "FAIL" if exploded else "PASS",
                   "detail": ("the simulation produced NaN" if result.get("nan") else
                              f"top speed {max_speed:.2f} m/s for a {drop:g} m drop (free fall reaches {expected:.2f} m/s)")
                             + ("; the body was flung, the collision shape is broken" if exploded and not result.get("nan") else "")})
    low = float(result.get("final_lowest") if result.get("final_lowest") is not None else 0.0)
    tolerance = max(0.05, 0.1 * extent)
    tunneled = low < -tolerance
    checks.append({"id": "PHYS-TUNNEL", "status": "FAIL" if tunneled else "PASS",
                   "detail": f"lowest collision point ends {low:+.3f} m from the floor top (tolerance {tolerance:.3f} m)"
                             + ("; it went through the floor" if tunneled else "")})
    settled = int(result.get("settled_frame", -1))
    seconds = float(result.get("settled_seconds", -1.0))
    if settled >= 0:
        checks.append({"id": "PHYS-SETTLE", "status": "PASS",
                       "detail": f"at rest after {seconds:.2f} s ({result.get('collision_source')}, {result.get('shapes')} shape(s), "
                                 f"{result.get('points')} point(s))"})
    else:
        checks.append({"id": "PHYS-SETTLE", "status": "WARNING",
                       "detail": f"still moving after {int(result.get('frames') or 0)} ticks (final speed "
                                 f"{float(result.get('final_speed') or 0):.3f} m/s, spin {float(result.get('final_spin') or 0):.3f} rad/s); "
                                 "a round shape rolls on, anything else should rest"})
    return checks


def _blender_collision(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    source = ctx.mesh()
    mode = str(ctx.params.get("mode") or "per-mesh")
    if mode not in ("per-mesh", "single"):
        raise RunFailed("mode must be per-mesh or single")
    max_verts = int(ctx.params.get("max_points") or 64)
    if not 8 <= max_verts <= 255:
        raise RunFailed("max_points must be from 8 to 255 (Jolt and Godot accept at most 255 hull points)")
    target = ctx.asset.path("outputs", f"{_base(source)}-collision.glb")
    try:
        result = adapters.blender_script(provider, "collision.py", "COLLISION ",
                                         ["--out", str(target), "--mode", mode, "--max-verts", str(max_verts)],
                                         source=Path(source), cwd=ctx.project.root,
                                         timeout=float(ctx.params.get("timeout") or 600), what="build collision")
    except AdapterError as exc:
        raise RunFailed(str(exc)) from exc
    report = result.get("report") or result
    if not target.is_file():
        raise RunFailed("Blender reported success but wrote no GLB")
    hulls = report.get("hulls") or []
    ctx.outputs["mesh"] = target
    ctx.outputs["collision"] = report
    ctx.artifact(target, "mesh", "with collision")
    ctx.asset.set_primary("mesh", target)
    ctx.report(f"{_base(source)}-collision.json", report)
    flat = report.get("flat_hulls") or []
    over = report.get("over_cap") or []
    skipped = report.get("skipped") or []
    status = "FAIL" if flat else ("WARNING" if report.get("existing_hints") or over or skipped else "PASS")
    points = ", ".join(f"{h['name']} {h['points']} pts" for h in hulls[:6])
    ctx.validation.append({"artifact": target.name, "id": "COLLISION-HULL", "status": status,
                           "detail": f"{len(hulls)} convex hull(s) named <mesh>-convcolonly for Godot's importer ({points})"
                                     + (f"; flat hull(s): {', '.join(flat)}" if flat else "")
                                     + (f"; above {max_verts} points after reduction: {', '.join(over[:4])}" if over else "")
                                     + (f"; no hull for {len(skipped)} mesh(es) under 4 points: {', '.join(skipped[:4])}" if skipped else "")
                                     + (f"; the file already had collision hints: {', '.join(report['existing_hints'][:4])}"
                                        if report.get("existing_hints") else "")})
    return {"status": status, "detail": f"{len(hulls)} hull(s), mode {mode}, at most {max_verts} points each"}


def _godot_physics(ctx: Context) -> dict:
    provider = _provider(ctx, "godot")
    source = ctx.mesh()
    drop = _num_param(ctx.params, "drop", 1.0, 0.0, 100_000.0)
    seconds = _num_param(ctx.params, "seconds", 10.0, 0.1, 86_400.0)
    tilt = _num_param(ctx.params, "tilt", 7.0, 0.0, 180.0)
    try:
        result = adapters.godot_physics_check(provider, Path(source), drop=drop, seconds=seconds, tilt=tilt,
                                              timeout=float(ctx.params.get("timeout") or 300))
    except AdapterError as exc:
        raise RunFailed(str(exc)) from exc
    ctx.outputs["physics"] = result
    ctx.report(f"{_base(Path(source))}-physics.json", result)
    checks = physics_verdict(result, drop)
    for check in checks:
        ctx.validation.append({"artifact": Path(source).name, **check})
    status = _worst(check["status"] for check in checks)
    settled = result.get("settled_seconds", -1)
    return {"status": status,
            "detail": f"{result.get('physics_server')}: {drop:g} m drop, "
                      + (f"at rest after {settled:.2f} s" if settled is not None and settled >= 0 else "not at rest")
                      + f", top speed {float(result.get('max_speed') or 0):.2f} m/s"}
