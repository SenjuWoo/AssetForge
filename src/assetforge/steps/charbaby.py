"""Keep CharBaby's model dependencies and long-running work in its own interpreter."""

from __future__ import annotations

from pathlib import Path

from .. import audio, glb
from ..util import read_json, run, write_json
from .base import Context, RunFailed, _provider


def _master(work: Path, result: dict, key: str) -> Path:
    raw = result.get(key)
    if isinstance(raw, str) and Path(raw).is_absolute():
        path = Path(raw).resolve()
        if path.is_relative_to(work) and path.suffix.lower() == "." + key and path.is_file() and path.stat().st_size:
            return path
    raise RunFailed(f"CharBaby returned no usable .{key} inside its work directory")


def generate_character(ctx: Context) -> dict:
    provider = _provider(ctx, "charbaby")
    blender = _provider(ctx, "blender")
    work = ctx.asset.path("work", "charbaby").resolve()
    if not work.is_relative_to(ctx.project.root.resolve()):
        raise RunFailed("CharBaby work directory must be inside the project")
    work.mkdir(parents=True, exist_ok=True)
    config = work / "request.json"
    result_path = work / "result.json"
    result_path.unlink(missing_ok=True)
    write_json(config, {
        "refs": {name: str(path.resolve()) for name, path in ctx.copied.items()},
        "work": str(work), "blender": str(Path(blender["path"]).resolve()), "params": ctx.params,
    })
    worker = Path(__file__).resolve().parents[1] / "charbaby_worker.py"
    try:
        with audio.gpu_lock():
            proc = run([provider["details"]["python"], str(worker), str(config)], cwd=Path(provider["path"]),
                       timeout=float(ctx.params.get("timeout", 3600)), isolate_python=True, end_tree=True,
                       env={"PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"})
    except audio.AudioError as exc:
        raise RunFailed(str(exc)) from exc
    log = work / "worker.log"
    output = "\n".join(str(proc.get(key) or "") for key in ("stdout", "stderr", "error")).strip()
    log.write_text(output, encoding="utf-8")
    if proc["timed_out"]:
        raise RunFailed(f"CharBaby timed out after {ctx.params['timeout']}s. See {log}")
    if proc["returncode"] != 0:
        raise RunFailed(f"CharBaby failed (exit {proc['returncode']}). See {log}. {output[-1000:]}")
    try:
        result = read_json(result_path)
    except (OSError, ValueError) as exc:
        raise RunFailed(f"CharBaby returned no readable result. See {log}. {exc}") from exc
    if (not isinstance(result, dict) or not isinstance(result.get("metrics"), dict)
            or not isinstance(result.get("body_fit"), dict) or not isinstance(result.get("warnings"), list)
            or not all(isinstance(item, str) for item in result["warnings"])):
        raise RunFailed(f"Invalid CharBaby report. See {log}")
    master = _master(work, result, "glb")
    blend = _master(work, result, "blend")
    ctx.outputs["mesh"] = master
    ctx.artifact(blend, "blend", "master")
    ctx.report("character-generation.json", {
        "version": provider.get("version"), "views": sorted(ctx.copied),
        "glb": master.name, "blend": blend.name, "body_fit": result["body_fit"],
        "metrics": result["metrics"], "warnings": result["warnings"],
    })
    warnings = result["warnings"]
    detail = "; ".join(warnings) if warnings else f"{master.name} and {blend.name}"
    status = "WARNING" if warnings else "PASS"
    ctx.validation.append({"artifact": master.name, "id": "CHARACTER-001", "status": status, "detail": detail})
    return {"status": status, "detail": detail}


def _controls(path: Path) -> tuple[set[str], set[str]]:
    """Count named controls on skinned meshes, ignoring unattached skeletons and unrelated morphs."""
    doc, _, _ = glb._parse(path)
    nodes, meshes, skins = (doc.get(key, []) for key in ("nodes", "meshes", "skins"))
    bones, morphs = set(), set()
    for node in nodes:
        if "mesh" not in node or "skin" not in node:
            continue
        mesh = meshes[node["mesh"]]
        prims = mesh.get("primitives", [])
        if not any({"WEIGHTS_0", "JOINTS_0"} <= set(p.get("attributes", {})) for p in prims):
            continue
        for joint in skins[node["skin"]].get("joints", []):
            if name := nodes[joint].get("name"):
                bones.add(name)
        count = max((len(p.get("targets", [])) for p in prims), default=0)
        morphs.update(mesh.get("extras", {}).get("targetNames", [])[:count])
    return bones, morphs


def check_character(ctx: Context) -> dict:
    target = ctx.mesh()
    try:
        bones, morphs = _controls(ctx.outputs["source_mesh"])
        kept_bones, kept_morphs = _controls(target)
    except (IndexError, KeyError, TypeError, AttributeError, glb.GlbError) as exc:
        raise RunFailed(f"Could not inspect CharBaby rig: {exc}") from exc
    missing_bones, missing_morphs = sorted(bones - kept_bones), sorted(morphs - kept_morphs)
    detail = f"{len(kept_bones)} named joints and {len(kept_morphs)} named morphs on skinned meshes"
    if not bones or not morphs:
        detail += ". Master has no named rig or no named morphs"
    if missing_bones or missing_morphs:
        detail += f". Lost joints {missing_bones[:6]}, lost morphs {missing_morphs[:6]}"
    status = "FAIL" if not bones or not morphs or missing_bones or missing_morphs else "PASS"
    ctx.validation.append({"id": "CHARACTER-002", "status": status, "detail": detail, "artifact": target.name})
    ctx.validation.append({"id": "CHARACTER-VISUAL", "status": "NOT_TESTED", "artifact": target.name,
                           "detail": "Inspect the fit, hair, expressions and posed character in the target engine."})
    return {"status": status, "detail": detail}
