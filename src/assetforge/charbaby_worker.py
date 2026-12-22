"""Run the optional CharBaby build in its own interpreter and report one asset."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

VIEW_FILES = {
    "front": "front.png",
    "three_quarter": "three_quarter_left.png",
    "profile": "profile_left.png",
    "back": "back.png",
    "body_front": "body_front.png",
    "body_profile": "body_profile.png",
}


def _cli() -> list[str]:
    exe = Path(sys.executable).with_name("charbaby.exe" if os.name == "nt" else "charbaby")
    if exe.exists():
        return [str(exe)]
    return [sys.executable, "-c", "from charbaby.cli import app; app()"]


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def _refs_dir(work: Path, refs: dict[str, str]) -> Path:
    folder = work / "refs"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    for name, raw in refs.items():
        if name not in VIEW_FILES:
            raise ValueError(f"Unsupported CharBaby reference input {name!r}")
        source = Path(raw)
        if not source.is_file():
            raise ValueError(f"Reference image is missing: {source}")
        suffix = source.suffix.lower() or ".png"
        target = folder / Path(VIEW_FILES[name]).with_suffix(suffix)
        shutil.copyfile(source, target)
    if not any(folder.glob("front.*")):
        raise ValueError("CharBaby needs a front reference image")
    return folder


def _run_child(argv: list[str], cwd: Path, log_path: Path) -> None:
    """Run one CharBaby command and append its output to a stage log."""
    with log_path.open("a", encoding="utf-8") as log:
        log.write("\n$ " + " ".join(argv) + "\n")
        log.flush()
        proc = subprocess.run(argv, cwd=str(cwd), stdout=log, stderr=subprocess.STDOUT, check=False)
    if proc.returncode:
        tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-30:]
        raise RuntimeError(f"CharBaby command exited {proc.returncode}: " + " | ".join(tail))


def _fit(refs: dict[str, str], base: dict, model: Path) -> dict:
    path = Path(__file__).with_name("charbaby_fit.py")
    spec = importlib.util.spec_from_file_location("_assetforge_charbaby_fit", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Unable to load the AssetForge body fitter")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.fit_body(refs, base, model_path=str(model) if model.is_file() else None)


def _warnings(audit: dict, skin: dict, fit: dict, hair: dict | None) -> list[str]:
    out: list[str] = []
    out.extend(str(item) for item in audit.get("warnings", []))
    for item in skin.get("warnings", []):
        if isinstance(item, dict):
            code = item.get("code") or "skin warning"
            effect = item.get("effect")
            out.append(f"Skin bake: {code}" + (f" ({effect})" if effect else ""))
        elif item:
            out.append(f"Skin bake: {item}")
    out.extend(str(item) for item in fit.get("warnings", []))
    if hair and hair.get("silhouette_fit_applied") is False:
        out.append("Hair silhouette fit skipped; archetype volume used")
    seen: set[str] = set()
    return [line for line in out if line and not (line in seen or seen.add(line))]


def build(config: dict) -> dict:
    work = Path(config["work"]).resolve()
    work.mkdir(parents=True, exist_ok=True)
    refs = {str(name): str(Path(path)) for name, path in config["refs"].items()}
    params = config.get("params") or {}
    log = work / "charbaby.log"
    started = time.time()
    folder = _refs_dir(work, refs)
    run_dir = work / "run"
    if run_dir.exists():
        shutil.rmtree(run_dir)
    print("[charbaby] initializing build", flush=True)
    _run_child(_cli() + ["init", str(run_dir.resolve()), str(folder.resolve()), "--name", "character"],
               Path(config.get("cwd") or os.getcwd()), log)
    recipe = _read(run_dir / "recipe.json")
    base = recipe.setdefault("base", {})
    fit_warnings: list[str] = []
    if params.get("body_fit", True):
        try:
            fit = _fit(refs, base, Path.cwd() / "assets" / "pose_landmarker_full.task")
        except Exception as exc:  # noqa: BLE001 - a failed fit must not discard the character
            fit = {"warnings": [f"Body fitting failed: {type(exc).__name__}: {exc}"], "measurements": {},
                   "confidence": {}, "evidence": {}, "status": "unchanged", "targets": base.get("targets", {})}
            fit_warnings.append(fit["warnings"][0])
        base["targets"] = fit.get("targets", base.get("targets", {}))
        print(f"[charbaby] body fit: {fit.get('status')} "
              f"({len(fit.get('measurements', {}))} measurements)", flush=True)
    else:
        fit = {"warnings": ["Body fitting disabled"], "measurements": {}, "confidence": {}, "evidence": {},
               "status": "disabled", "targets": base.get("targets", {})}

    hair_mode = str(params.get("hair") or "auto")
    if hair_mode not in ("auto", "long", "short", "none"):
        raise ValueError("hair must be auto, long, short or none")
    hair = recipe.setdefault("hair", {})
    if hair_mode == "long":
        hair["archetype"] = "long_straight"
    elif hair_mode == "short":
        hair["archetype"] = "short_textured_crop"
    _write(run_dir / "recipe.json", recipe)

    to_stage = "skin" if hair_mode == "none" else "hair"
    cmd = _cli() + ["build", str(run_dir.resolve()), "--from", "ingest", "--to", to_stage]
    if str(params.get("device") or "auto") == "cpu":
        cmd.append("--cpu-only")
    print(f"[charbaby] building through {to_stage}", flush=True)
    _run_child(cmd, Path.cwd(), log)

    if hair_mode == "none":
        glb_path = run_dir / "03_skin" / "skin_baked.glb"
        blend_path = run_dir / "03_skin" / "skin_baked.blend"
        hair_report = None
    else:
        glb_path = run_dir / "04_hair" / "character_final.glb"
        blend_path = run_dir / "04_hair" / "character_final.blend"
        hair_file = run_dir / "04_hair" / "hair_report.json"
        hair_report = _read(hair_file) if hair_file.is_file() else None
    if not glb_path.is_file() or not glb_path.stat().st_size:
        raise RuntimeError(f"CharBaby produced no GLB at {glb_path}")
    if not blend_path.is_file() or not blend_path.stat().st_size:
        raise RuntimeError(f"CharBaby produced no Blender master at {blend_path}")
    master, master_blend = work / "character.glb", work / "character.blend"
    shutil.copyfile(glb_path, master)
    shutil.copyfile(blend_path, master_blend)

    audit_file = run_dir / "00_ingest" / "audit.json"
    manifest_file = run_dir / "01_base" / "base_manifest.json"
    skin_file = run_dir / "03_skin" / "skin_bake_report.json"
    audit = _read(audit_file) if audit_file.is_file() else {}
    manifest = _read(manifest_file) if manifest_file.is_file() else {}
    skin = _read(skin_file) if skin_file.is_file() else {}
    warnings = _warnings(audit, skin, fit, hair_report)
    metrics = {
        "base_vertices": manifest.get("vertex_count"),
        "base_faces": manifest.get("face_count"),
        "morphs": len(manifest.get("morph_names", [])),
        "joints": manifest.get("rig_spec", {}).get("bone_count"),
        "hair_triangles": (hair_report or {}).get("hair_triangles", 0),
        "hair_archetype": (hair_report or {}).get("archetype") if hair_report else None,
        "glb_bytes": master.stat().st_size,
        "blend_bytes": master_blend.stat().st_size,
        "seconds": round(time.time() - started, 1),
    }
    return {"glb": str(master.resolve()), "blend": str(master_blend.resolve()), "warnings": warnings,
            "body_fit": fit, "metrics": metrics}


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: charbaby_worker.py REQUEST.json", file=sys.stderr)
        return 2
    config_path = Path(sys.argv[1]).resolve()
    try:
        config = _read(config_path)
        result = build(config)
        _write(Path(config["work"]) / "result.json", result)
        print(f"[charbaby] wrote {result['glb']}", flush=True)
        return 0
    except Exception as exc:  # noqa: BLE001 - worker boundary must report the real failure
        traceback.print_exc()
        print(f"[charbaby] FAILED: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
