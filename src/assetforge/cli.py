"""AssetForge command line interface.

Exit codes are part of the public contract:
    0 success, 2 usage/recipe error, 3 missing project/asset/job,
    4 provider unavailable, 5 validation or budget failure, 6 run failure.

With `--json`, a successful command prints its report and a failing one
prints exactly one `{"schema": 1, "error": {...}, "fix", "next"}` object on
stdout; without it, one `error: ...` line on stderr.

Imports of the working modules happen inside each command, so `--version`
and `--help` start without loading the runner, the exporters or providers.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

from . import __version__
from .util import PROFILE_ID

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_NOT_FOUND = 3
EXIT_PROVIDER = 4
EXIT_VALIDATION = 5
EXIT_RUN = 6

ERROR_KINDS = {
    EXIT_USAGE: "usage",
    EXIT_NOT_FOUND: "not_found",
    EXIT_PROVIDER: "provider",
    EXIT_VALIDATION: "validation",
    EXIT_RUN: "run",
}

# Set by main(): whether this invocation asked for JSON, its argv (so an
# argparse error, raised before the arguments exist, can still answer in JSON)
# and the sub-command it named (so an error can name the help to read next).
_JSON = False
_ARGV: list[str] = []
_COMMAND = ""

# What to do about an error of each kind when the error itself names no fix.
FIXES = {
    EXIT_USAGE: "correct the command line; `next` shows the arguments this command takes",
    EXIT_NOT_FOUND: "check the name or path, then run `next`",
    EXIT_PROVIDER: "install the missing tool or set the variable that selects it; `next` names it",
    EXIT_VALIDATION: "read the failing checks and fix the input, the parameters or the budget",
    EXIT_RUN: "read the failed step's message, then run `next`",
}


def _pretty() -> bool:
    """Indented JSON for a person at a terminal (or ASSETFORGE_PRETTY=1);
    compact when stdout is a pipe or a file, which is how agents read it."""
    flag = os.environ.get("ASSETFORGE_PRETTY", "").strip().lower()
    if flag in ("1", "true", "yes"):
        return True
    if flag in ("0", "false", "no"):
        return False
    try:
        return bool(sys.stdout.isatty())
    except (AttributeError, ValueError):
        return False


def _dumps(value) -> str:
    return json.dumps(value, indent=2) if _pretty() else json.dumps(value, separators=(",", ":"))


def _emit(value) -> None:
    print(_dumps(value))


def _default_next(code: int) -> str:
    command = _COMMAND or ""
    if code == EXIT_PROVIDER:
        return "assetforge doctor --json"
    if code == EXIT_NOT_FOUND and not command:
        return "assetforge brief --json"
    if code in (EXIT_VALIDATION, EXIT_RUN) and command in ("run", "status"):
        return "assetforge status --last --summary"
    return f"assetforge {command} --help" if command else "assetforge brief --json"


def _fail(message: str, code: int, hint: str | None = None, job: dict | None = None,
          next_command: str | None = None, facts: dict | None = None) -> int:
    """Report an error and return its exit code. Without --json: one plain
    `error:` line on stderr. With --json: one envelope on stdout and nothing on
    stderr, carrying `error` (message, code, kind, hint), `fix` (what to do) and
    `next` (the exact command to run next); `facts` are added beside them."""
    if not _JSON:
        print(f"error: {message}", file=sys.stderr)
        return code
    error = {"message": message, "code": code, "kind": ERROR_KINDS.get(code, "run")}
    if hint:
        error["hint"] = hint
    hint_is_command = bool(hint and hint.startswith("assetforge "))
    follow = next_command or (hint.split("  ")[0].strip() if hint_is_command else _default_next(code))
    payload: dict = {"schema": 1, "error": error,
                     "fix": (f"run `{follow}`, then retry" if hint_is_command
                             else hint or FIXES.get(code, FIXES[EXIT_RUN])),
                     "next": follow}
    if job is not None:
        payload["job"] = job
    payload.update(facts or {})
    _emit(payload)
    return code


def _project(required: bool = True):
    from .store import Project

    project = Project.find()
    if project is None and required:
        raise SystemExit(_fail("no AssetForge project here; run `assetforge init` first", EXIT_NOT_FOUND,
                               hint="assetforge init . --json"))
    return project


def _soft_project():
    """(project or None, problem or None). Commands that work without a
    project must not fail because a parent folder holds a bad project file."""
    from .store import Project, StoreError

    try:
        return Project.find(), None
    except StoreError as exc:
        return None, str(exc)


def _parse_inputs(values: list[str], recipe: dict) -> dict:
    """`--input PATH` or `--input NAME=PATH` against the recipe's declared
    inputs. An undeclared name is an error with the declared names and a
    suggestion; a recipe with named inputs only needs `NAME=`."""
    import re
    from pathlib import Path

    from .recipes import RecipeError, suggest

    rid = recipe["id"]
    spec = recipe.get("input") or {}
    # A main input spec without a name is called "input", as the runner calls it.
    spec_name = (spec.get("name") or "input") if spec else None
    declared = ([spec_name] if spec_name else []) + [name for name in (recipe.get("inputs") or {}) if name != spec_name]

    def undeclared(name: str) -> RecipeError:
        if not declared:
            return RecipeError(f"recipe {rid} takes no --input (got {name!r})")
        return RecipeError(f"recipe {rid} has no input {name!r}{suggest(name, declared)}; its inputs: {', '.join(declared)}")

    parsed: list[tuple[str | None, str]] = []
    for raw in values:
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)=(.+)$", raw)
        if match:
            name, value = match.group(1), match.group(2)
            whole_exists = Path(raw).expanduser().exists()
            if name in declared:
                if Path(value).expanduser().exists():
                    parsed.append((name, value))
                    continue
                if not whole_exists:
                    # A path may contain '=', so only a declared name counts here.
                    raise RecipeError(f"input {name!r}: no such file or folder: {value}")
            elif not whole_exists:
                raise undeclared(name)
        parsed.append((None, raw))

    unnamed = sum(1 for name, _ in parsed if name is None)
    taken = {name for name, _ in parsed if name}
    inputs: dict = {}
    for name, value in parsed:
        path = Path(value).expanduser().resolve()
        if name is None:
            if not declared:
                raise RecipeError(f"recipe {rid} takes no --input (got {value})")
            if unnamed == 1 and spec_name and spec_name not in taken:
                name = spec_name
            elif path.stem in declared:
                # occlusion.png, roughness.png, metallic.png name themselves.
                name = path.stem
            elif not spec_name:
                raise RecipeError(f"recipe {rid} takes named inputs ({', '.join(declared)}); "
                                  f"pass --input {declared[0]}=<path>")
            else:
                raise RecipeError(f"say which input {value} is: --input NAME={value} with NAME one of {', '.join(declared)}")
        if name in inputs:
            raise RecipeError(f"input {name!r} was given twice")
        inputs[name] = path
    return inputs


def _parse_sets(values: list[str]) -> dict[str, str]:
    from .recipes import RecipeError

    overrides = {}
    for item in values:
        name, sep, value = item.partition("=")
        if not sep or not name:
            raise RecipeError(f"--set expects key=value, got {item!r}")
        overrides[name] = value
    return overrides


# ------------------------------------------------------------------ doctor
def install_record_check(root: Path | None = None) -> dict | None:
    """What Install.ps1 recorded, and whether the paths it configured still
    exist (the base Python .venv was built from). None outside an installed
    checkout (a wheel, CI)."""
    root = root or Path(__file__).resolve().parents[2]
    record = root / "INSTALLATION.json"
    if not record.is_file():
        return None
    fix = "powershell -NoProfile -ExecutionPolicy Bypass -File Install.ps1 (rebuilds .venv from a base Python)"
    try:
        data = json.loads(record.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return {"id": "install", "group": "toolchain", "status": "WARNING",
                "detail": f"INSTALLATION.json cannot be read: {exc}", "fix": fix}
    gone = []
    python_path = str(data.get("python_path") or "")
    if python_path and not Path(python_path).is_file():
        gone.append(f"python_path {python_path}")
    cfg = root / ".venv" / "pyvenv.cfg"
    if cfg.is_file():
        for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "home" and value.strip() and not Path(value.strip()).is_dir():
                gone.append(f".venv home {value.strip()}")
    if gone:
        return {"id": "install", "group": "toolchain", "status": "WARNING",
                "detail": "configured path(s) no longer exist: " + "; ".join(gone), "fix": fix}
    detail = f"installed {data.get('version')} with Python {data.get('python')}"
    return {"id": "install", "group": "toolchain", "status": "PASS",
            "detail": detail + (f" ({python_path})" if python_path else "")}


def cmd_doctor(args) -> int:
    from . import providers, recipes, selfcheck

    project, problem = _soft_project()
    checks = []
    python_ok = sys.version_info >= (3, 11)
    checks.append({
        "id": "python",
        "group": "toolchain",
        "status": "PASS" if python_ok else "FAIL",
        "detail": f"{sys.version.split()[0]} ({sys.executable})",
        **({} if python_ok else {"fix": "install Python 3.11 or newer and reinstall AssetForge with it"}),
    })
    checks.append({"id": "core", "group": "toolchain", "status": "PASS", "detail": f"assetforge {__version__} imports"})
    install = install_record_check()
    if install:
        checks.append(install)
    for item in selfcheck.payload_checks():
        checks.append({key: value for key, value in item.items() if key in ("id", "status", "detail", "fix", "file")}
                      | {"group": "payload"})
    if problem:
        checks.append({"id": "project", "group": "project", "status": "FAIL", "detail": problem,
                       "fix": "repair or remove that assetforge.json, or run AssetForge from another folder"})
    elif project:
        checks.append({"id": "project", "group": "project", "status": "PASS", "detail": str(project.root)})
        for item in recipes.problems(project):
            checks.append({"id": f"project-recipe:{item['stem']}", "group": "project", "status": "FAIL",
                           "detail": item["error"], "file": item["file"],
                           "fix": f"repair or remove {item['file']}; the other recipes still work"})
    else:
        checks.append({"id": "project", "group": "project", "status": "WARNING",
                       "detail": "no project in this folder", "fix": "run `assetforge init` in the folder that will hold the assets"})
    provider_list = providers.detect(project)
    # The bounded listing stays under 8 KB on a bare machine, where every optional provider is a WARNING: the
    # missing ones share one allowance, so a new provider shortens the fixes instead of tipping the listing over.
    room = max(60, min(160, 4200 // max(1, sum(not item["available"] for item in provider_list))))
    for item in provider_list:
        check = {
            "id": item["id"],
            "group": "providers",
            "status": "PASS" if item["available"] else "WARNING",
            "detail": (f"{item.get('version') or 'available'} {item.get('path') or ''}").strip()
            if item["available"]
            else "not available",
        }
        if not item["available"]:
            # The reason already says what to install or which variable to set.
            check["fix"] = item.get("reason") or f"install {item['id']} or set the variable that selects it"
            if not getattr(args, "full", False):
                # The command or variable comes first; --full and `providers --full` give the whole reason.
                check["fix"] = _clip(check["fix"], room)
                # "not available" repeats what WARNING and the fix already say; on a bare
                # machine it is 26 copies, so the bounded listing leaves it out.
                del check["detail"]
        checks.append(check)
        if item.get("notice"):
            # Something beside the provider will mislead an agent, e.g. a stale pointer skill.
            checks.append({"id": f"{item['id']}-notice", "group": "providers", "status": "WARNING",
                           "detail": item["notice"], "fix": item["notice"]})
    failed = any(item["status"] == "FAIL" for item in checks)
    # A folder without a project is a next step, not a fault of the install.
    degraded = any(item["status"] == "WARNING" and item["group"] != "project" for item in checks)
    report = {
        "schema": 1,
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "project": str(project.root) if project else None,
        "checks": checks,
        # The checks already carry each provider's version, path and fix; the
        # full provider records (capabilities, details) come with --full.
        "providers": provider_list if getattr(args, "full", False) else {
            "available": [item["id"] for item in provider_list if item.get("available")],
            "missing": [item["id"] for item in provider_list if not item.get("available")]},
        "state": "BLOCKED" if failed else ("DEGRADED" if degraded else "READY"),
    }
    if not getattr(args, "full", False):
        report["full"] = "assetforge doctor --json --full"
    if args.json:
        _emit(report)
    else:
        print(f"AssetForge {__version__}  {report['state']}")
        for group in ("toolchain", "payload", "project", "providers"):
            items = [item for item in checks if item["group"] == group]
            if not items:
                continue
            print(f"{group}:")
            for item in items:
                print(f"  {item['status']:<9} {item['id']:<16} {item.get('detail') or item.get('fix', '')}")
                if item.get("fix") and item["fix"] != item.get("detail", item["fix"]):
                    print(f"  {'':<9} {'':<16} fix: {item['fix']}")
    return EXIT_VALIDATION if failed else EXIT_OK


def cmd_verify(args) -> int:
    from . import selfcheck

    project, _ = _soft_project()
    payload = selfcheck.run(quick=args.quick, project=project)
    if args.json:
        _emit(payload)
    else:
        for item in payload["checks"]:
            print(f"{item['status']:<8} {item['id']:<28} {item['seconds']:>6.2f}s  {item['detail']}")
        for item in payload["failures"]:
            where = f" ({item['file']})" if item.get("file") else ""
            print(f"FAILURE  {item['check']}{where}: {item['cause']}", file=sys.stderr)
        print(f"{payload['mode']} verify: {len(payload['failures'])} failure(s) in {payload['seconds']:.1f}s")
    return EXIT_OK if not payload["failures"] else EXIT_VALIDATION


def capabilities_payload(project=None, refresh: bool = False) -> dict:
    from . import providers
    from . import probe as probe_lib

    now = {item["id"]: item for item in providers.detect_cached(project, refresh=refresh)}
    capabilities = [
        {"id": "image-processing", "status": "IMPLEMENTED", "provider": "pillow", "available": now["pillow"]["available"]},
        {"id": "texture-tileable", "status": "IMPLEMENTED", "provider": "pillow", "available": now["pillow"]["available"], "note": "seamless repeat with a measured seam; no AI model"},
        {"id": "texture-pbr", "status": "IMPLEMENTED", "provider": "pillow", "available": now["pillow"]["available"], "note": "normal, height, roughness, occlusion, metallic and ORM estimated from a colour map"},
        {"id": "texture-generate", "status": "IMPLEMENTED", "provider": "comfy-forge", "available": now["comfy-forge"]["available"] and now["pillow"]["available"], "note": "prompt to a tileable PBR set through comfy-forge's SwarmUI (running, or started for the job); nobody looks at it"},
        {"id": "image-cutout", "status": "IMPLEMENTED", "provider": "pillow", "available": now["pillow"]["available"], "note": "flat background to transparency, trimmed, with an anchor; no AI model"},
        {"id": "sprite-generate", "status": "IMPLEMENTED", "provider": "comfy-forge", "available": now["comfy-forge"]["available"] and now["pillow"]["available"], "note": "prompt to a cut-out sprite through comfy-forge"},
        {"id": "pixel-art", "status": "IMPLEMENTED", "provider": "pillow", "available": now["pillow"]["available"], "note": "downscale onto a fixed palette or picked colours"},
        {"id": "sprite-slice", "status": "IMPLEMENTED", "provider": "pillow", "available": now["pillow"]["available"]},
        {"id": "sprite-atlas", "status": "IMPLEMENTED", "provider": "pillow", "available": now["pillow"]["available"]},
        {"id": "sprite-render", "status": "IMPLEMENTED", "provider": "blender", "available": now["blender"]["available"] and now["pillow"]["available"], "note": "a GLB rendered as sprite frames in any number of facings at a fixed camera pitch, per animation, with anchors"},
        {"id": "image-dds", "status": "IMPLEMENTED", "provider": "imagemagick", "available": now["imagemagick"]["available"], "note": "image-prep format=dds: DXT1/DXT5 with mipmaps"},
        {"id": "glb-inspect", "status": "IMPLEMENTED", "provider": "core", "available": True},
        {"id": "glb-validate-structural", "status": "IMPLEMENTED", "provider": "core", "available": True},
        {"id": "glb-validate-official", "status": "IMPLEMENTED", "provider": "gltf-validator", "available": now["gltf-validator"]["available"]},
        {"id": "glb-optimize", "status": "IMPLEMENTED", "provider": "gltf-transform", "available": now["gltf-transform"]["available"]},
        {"id": "source-probe", "status": "IMPLEMENTED", "provider": "core", "available": True},
        {"id": "audio-edit", "status": "IMPLEMENTED", "provider": "ffmpeg", "available": now["ffmpeg"]["available"], "note": "assetforge audio: info, trim a hit to its transient, keep a one-shot's first event, seamless crossfade loop, muffle presets (sand, wall, underwater), fade"},
        {"id": "video-edit", "status": "IMPLEMENTED", "provider": "ffmpeg", "available": now["ffmpeg"]["available"], "note": "assetforge video: info, edit (cut, crop, scale, speed, reverse, boomerang), seamless loop, exact-length motion-interpolated retime, timecode strip stamp/read, frames for atlases; H.264 yuv420p out"},
        {"id": "glb-rig-validation", "status": "IMPLEMENTED", "provider": "core", "available": True, "note": "skin, weight and animation data consistency; deformation is not rendered"},
        {"id": "glb-material-validation", "status": "IMPLEMENTED", "provider": "core", "available": True},
        {"id": "mesh-convert", "status": "IMPLEMENTED", "provider": "blender", "available": now["blender"]["available"], "formats": list(probe_lib.CONVERTIBLE)},
        {"id": "mesh-gameready", "status": "IMPLEMENTED", "provider": "blender", "available": now["blender"]["available"]},
        {"id": "blender-export", "status": "IMPLEMENTED", "provider": "blender", "available": now["blender"]["available"]},
        {"id": "blender-skills", "status": "IMPLEMENTED", "provider": "blender-skills", "available": now["blender-skills"]["available"]},
        {"id": "blender-asset-qa", "status": "IMPLEMENTED", "provider": "blender-skills", "available": now["blender-skills"]["available"]},
        {"id": "comfy-forge-images", "status": "IMPLEMENTED", "provider": "comfy-forge", "available": now["comfy-forge"]["available"], "note": "comfy-generate; SwarmUI is used when running, else started for the job and stopped; newer comfy-forge options (negative, image to image, transparent, lora) are passed when it has them"},
        {"id": "img2threejs-probe", "status": "IMPLEMENTED", "provider": "img2threejs", "available": now["img2threejs"]["available"]},
        {"id": "img2threejs-codegen", "status": "IMPLEMENTED", "provider": "img2threejs", "available": now["img2threejs"]["available"]},
        {"id": "export-roblox", "status": "IMPLEMENTED", "engine_import": "NOT_TESTED"},
        {"id": "export-godot", "status": "IMPLEMENTED", "engine_import": "NOT_TESTED", "note": "run `assetforge engine-check <file.glb>` for a real Godot import"},
        {"id": "export-unreal", "status": "IMPLEMENTED", "engine_import": "NOT_TESTED", "note": "run `assetforge engine-check <file.glb> --engine unreal` for a real Unreal import"},
        {"id": "export-unity", "status": "IMPLEMENTED", "engine_import": "NOT_TESTED", "note": "Unity imports GLB through glTFast (com.unity.cloud.gltfast) or UnityGLTF; run `assetforge engine-check <file.glb> --engine unity` for a real import"},
        {"id": "godot-import-check", "status": "IMPLEMENTED", "provider": "godot", "available": now["godot"]["available"], "note": "headless import and load; rendering is not tested"},
        {"id": "unreal-import-check", "status": "IMPLEMENTED", "provider": "unreal", "available": now["unreal"]["available"], "note": "UnrealEditor-Cmd imports the GLB through Interchange, a second process loads and measures the saved assets; rendering is not tested"},
        {"id": "unity-import-check", "status": "IMPLEMENTED", "provider": "unity", "available": now["unity"]["available"], "note": "batch-mode import with glTFast, a second process loads and measures the asset; needs an active Unity licence; rendering is not tested"},
        {"id": "engine-mcp-routes", "status": "IMPLEMENTED", "provider": "core", "available": True, "note": "`assetforge engines`: read-only routes for Unreal MCP (built into UE 5.9, http://127.0.0.1:8000/mcp, Unreal Assistant runs ACP agents), Unity's own `unity mcp` (Unity-MCP as the alternative) and godot-mcp, with per-agent registration snippets; nothing is registered"},
        {"id": "teardown-build", "status": "IMPLEMENTED", "provider": "teardown", "available": now["teardown"]["available"], "note": "a sim folder becomes one offline HTML page; it is not a game-engine asset"},
        {"id": "teardown-film", "status": "IMPLEMENTED", "provider": "teardown", "available": now["teardown"]["available"] and now["ffmpeg"]["available"], "note": "frame-accurate mp4 or a review sheet rendered in headless Chromium; visual quality is not judged"},
        {"id": "ffmpeg", "status": "IMPLEMENTED", "provider": "ffmpeg", "available": now["ffmpeg"]["available"], "note": "audio finishing and measurement; teardown-film encodes through it"},
        {"id": "audio-voice", "status": "IMPLEMENTED", "provider": "audio-speech", "available": now["audio-speech"]["available"] and now["ffmpeg"]["available"], "note": "Qwen3-TTS voice design and cloning, Dia nonverbals; Whisper checks the words; nobody listens"},
        {"id": "audio-voice-fast", "status": "IMPLEMENTED", "provider": "audio-kokoro", "available": now["audio-kokoro"]["available"] and now["ffmpeg"]["available"], "note": "Kokoro preset voices"},
        {"id": "audio-sfx", "status": "IMPLEMENTED", "provider": "audio-sfx", "available": now["audio-sfx"]["available"] and now["ffmpeg"]["available"], "note": "MOSS-SoundEffect v2; CLAP ranks each take against kinds of sound and its prompt; nobody listens"},
        {"id": "audio-process", "status": "IMPLEMENTED", "provider": "ffmpeg", "available": now["ffmpeg"]["available"], "note": "trim, level, convert and measure existing audio"},
        {"id": "audio-music-edit", "status": "IMPLEMENTED", "provider": "ace-step", "available": now["ace-step"]["available"] and now["ffmpeg"]["available"], "note": "change existing music through ACE-Step 1.5: repaint a stretch, extend, close into a loop, cover, extract or add an instrument (audio-setup music-edit); samples outside a repainted stretch are proved unchanged; nobody listens"},
        {"id": "audio-music", "status": "IMPLEMENTED", "provider": "comfy-forge", "available": bool(now["comfy-forge"].get("details", {}).get("music")) and now["ffmpeg"]["available"], "note": "music through comfy-forge's ComfyUI (running, or started for the job); CLAP scores the takes when audio-sfx is installed, tempo and steady tones are measured, the metre is not; nobody listens"},
        {"id": "export-generic", "status": "IMPLEMENTED", "engine_import": "NOT_TESTED"},
        {"id": "export-minecraft-sounds", "status": "IMPLEMENTED", "engine_import": "NOT_TESTED", "note": "Ogg sounds plus sounds.json for a resource pack or mod; sounds only"},
        {"id": "character-generate", "status": "IMPLEMENTED", "provider": "charbaby", "available": bool(now.get("charbaby", {}).get("available") and now["blender"]["available"]), "note": "WIP, experimental reference photos to a rigged character GLB; optional and not fully tested. Requires MPFB, faceunits01/visemes01 and visual review."},
        {"id": "comfy-workflow", "status": "IMPLEMENTED", "provider": "comfy-forge", "available": bool(now["comfy-forge"].get("details", {}).get("workflow")), "note": "any workflow the installed ComfyUI can run (image, video, sound, 3D), as a recorded asset; needs comfy-forge 0.20.0 or later"},
        {"id": "comfy-3d", "status": "IMPLEMENTED", "provider": "comfy-forge", "available": bool(now["comfy-forge"].get("details", {}).get("model3d")) and now["blender"]["available"], "note": "one picture to a game-ready GLB: comfy-forge's image-to-3D (0.11.0 or later, its ComfyUI running or started for the job), then mesh-gameready; nobody looks at the model"},
        {"id": "image-edit", "status": "IMPLEMENTED", "provider": "comfy-forge", "available": now["comfy-forge"]["available"] and now["pillow"]["available"], "note": "prompt img2img at native size; mask/protect pictures, paste-back outside the mask, EDIT-OUTSIDE/EDIT-PROTECT measured on the final picture"},
        {"id": "image-finish", "status": "IMPLEMENTED", "provider": "pillow", "available": now["pillow"]["available"], "note": "one shared colour, grain and edge finish over a picture made from mixed sources"},
        {"id": "image-lattice", "status": "IMPLEMENTED", "provider": "pillow", "available": now["pillow"]["available"], "note": "2D B-spline cage per body region; exact inverse (0.05 px), directional LATTICE-2D evidence"},
        {"id": "mesh-lattice", "status": "IMPLEMENTED", "provider": "blender", "available": now["blender"]["available"], "note": "Blender lattice cage before the Armature (Grease Pencil included); before/after renders, measured band widths"},
        {"id": "mesh-jiggle", "status": "IMPLEMENTED", "provider": "blender", "available": now["blender"]["available"], "note": "secondary bones under chest/hair/skirt drivers with a baked spring; no addon at runtime"},
        {"id": "sdf-sculpt", "status": "IMPLEMENTED", "provider": "blender", "available": now["blender"]["available"], "note": "JSON signed-distance tree meshed with OpenVDB; hollow shells with an open rim, cliff scan, print checks, .blend/STL/GLB"},
        {"id": "print-qa", "status": "IMPLEMENTED", "provider": "blender", "available": now["blender"]["available"], "note": "3D-print checks at any triangle count: watertight, sealed voids, inverted parts, islands, wall holes"},
        {"id": "blender-clay-sheet", "status": "IMPLEMENTED", "provider": "blender", "available": now["blender"]["available"], "note": "clay renders from several views beside a reference picture (Cycles on the GPU)"},
        {"id": "blender-flatten", "status": "IMPLEMENTED", "provider": "blender", "available": now["blender"]["available"], "note": "procedural materials as flat glTF values for export; the .blend is not saved"},
        {"id": "gpu-tenants", "status": "IMPLEMENTED", "provider": "nvidia-smi", "available": True, "note": "GPU jobs name other programs on the card (GPU-TENANTS), and audio-sfx waits for memory they hold (ASSETFORGE_GPU_MEMORY_WAIT seconds); ASSETFORGE_GPU_PREFLIGHT=0 turns it off"},
        {"id": "gimp-text", "status": "IMPLEMENTED", "provider": "gimp", "available": now["gimp"]["available"], "note": "text layer through gimp-mcp with headless GIMP"},
        {"id": "gimp-cutout", "status": "IMPLEMENTED", "provider": "gimp", "available": now["gimp"]["available"], "note": "fuzzy-select cut-out through gimp-mcp with headless GIMP"},
        {"id": "gimp-mcp-server", "status": "IMPLEMENTED", "provider": "gimp", "available": now["gimp"]["available"], "note": "assetforge gimp-mcp: gimp-mcp's stdio server with a headless GIMP behind it"},
        {"id": "motion-generate", "status": "IMPLEMENTED", "provider": "kimodo", "available": now["kimodo"]["available"], "note": "text to a SOMA-77 BVH + NPZ through Kimodo (motion-setup); needs a text-encoder route"},
        {"id": "motion-inbetween", "status": "IMPLEMENTED", "provider": "motionbricks", "available": now["motionbricks"]["available"], "note": "join two SOMA BVH clips, close a loop, walk a gait along a path, or meet key poses through MotionBricks (motion-setup motionbricks, NVIDIA card); seam, foot slide and read-back measured"},
        {"id": "motion-retarget", "status": "IMPLEMENTED", "provider": "blender-skills", "available": now["blender"]["available"] and now["blender-skills"]["available"], "note": "a BVH onto a rigged character as an animated GLB; rest aligned, limbs matched by structure, drift measured"},
        {"id": "rig-deformation-preview", "status": "IMPLEMENTED", "provider": "blender", "available": now["blender"]["available"], "note": "posed-mesh frame strips from mesh-jiggle and motion-retarget, sprite-render per animation; whoever looks answers *-VISUAL with `assetforge review`"},
        {"id": "texture-procedural", "status": "IMPLEMENTED", "provider": "material-maker", "available": now["material-maker"]["available"], "note": "a Material Maker .ptex graph (43 examples ship) to engine PBR maps + material file for Godot/Unity/Unreal/Blender/glTF; install with material-maker-setup"},
        {"id": "mesh-collision", "status": "IMPLEMENTED", "provider": "blender", "available": now["blender"]["available"] and now["godot"]["available"], "note": "convex hulls named -convcolonly (Godot import hint), proven by a Jolt drop test in headless Godot"},
        {"id": "physics-check", "status": "IMPLEMENTED", "provider": "godot", "available": now["godot"]["available"], "note": "drop a GLB in headless Godot with Jolt Physics: engine, stable, no tunnelling, comes to rest"},
        {"id": "navmesh-check", "status": "IMPLEMENTED", "provider": "godot", "available": now["godot"]["available"], "note": "bake a navmesh over a level GLB in headless Godot (Recast): walkable area, islands, spawn points reachable"},
        {"id": "glb-web", "status": "IMPLEMENTED", "provider": "gltfpack", "available": now["gltfpack"]["available"], "note": "pack a GLB for browsers with gltfpack: meshopt geometry, quantization, KTX2 or WebP textures; decode proven by glTF-Transform; LOADER.md for three.js/Babylon; install with tool-setup gltfpack"},
        {"id": "terrain-generate", "status": "IMPLEMENTED", "provider": "godot", "available": now["godot"]["available"], "note": "terrain heightmap + splat for unreal, unity, godot (Terrain3D, reload-checked) or generic; presets, erosion, 16-bit PNG/RAW"},
        {"id": "mcp-server", "status": "IMPLEMENTED", "provider": "python", "available": True, "note": "opt-in stdio MCP server: `assetforge mcp` or `python forge_mcp.py` (plan, brief, probe, run_recipe, blender_script, job, look, review, validate, export, run and more; `look` returns the picture itself); `assetforge gimp-mcp` serves GIMP"},
        {"id": "look", "status": "IMPLEMENTED", "provider": "core", "available": True, "note": "`assetforge look`: one picture a vision model can judge, of an asset or any file: a mesh from ten sides, its triangles, animation strips and the reference beside its view (Blender), images, sound waveform and spectrogram, video contact sheet (FFmpeg)"},
        {"id": "mesh-sides", "status": "IMPLEMENTED", "provider": "eyeproof", "available": now["eyeproof"]["available"], "note": "MESH-SIDES: eyeproof measures every side of a finished model and draws them on one sheet; what it suspects is a WARNING, without it the check is NOT_TESTED"},
        {"id": "review", "status": "IMPLEMENTED", "provider": "core", "available": True, "note": "`assetforge review`: a person or a model answers *-VISUAL and *-LISTEN checks; kept with the files' SHA-256 and open again when they change; says which sides nobody looked at"},
        {"id": "blender-script", "status": "IMPLEMENTED", "provider": "blender", "available": now["blender"]["available"], "note": "your own Blender Python as a tracked job with checks and export; ASSETFORGE_ALLOW_SCRIPTS=0 switches it off"},
        {"id": "project-profiles", "status": "IMPLEMENTED", "provider": "core", "available": True, "note": "`<project>/profiles/<id>.json` adds or `extends` an export target"},
        {"id": "detached-jobs", "status": "IMPLEMENTED", "provider": "core", "available": True, "note": "`run --detach` starts a job in its own process and returns its id; `status --wait` polls it (and exits with its code), `cancel` stops it and its tools, `jobs --active` lists what is running"},
    ]
    return {"schema": 1, "version": __version__, "capabilities": capabilities, "commands": command_list()}


def _bounded_capabilities(payload: dict) -> dict:
    """The default listing: one short row per capability and the command names.
    Notes, providers and every command's flags come with --full."""
    rows = []
    for item in payload["capabilities"]:
        row = {"id": item["id"], "status": item["status"]}
        if "available" in item:
            row["available"] = bool(item["available"])
        rows.append(row)
    return {"schema": payload["schema"], "version": payload["version"], "capabilities": rows,
            "commands": [item["name"] for item in payload["commands"]],
            "full": "assetforge capabilities --json --full",
            "next": "assetforge <command> --help for one command's options"}


def cmd_capabilities(args) -> int:
    project, _ = _soft_project()
    payload = capabilities_payload(project, refresh=getattr(args, "refresh", False))
    if args.json:
        _emit(payload if getattr(args, "full", False) else _bounded_capabilities(payload))
    else:
        for item in payload["capabilities"]:
            extra = " available" if item.get("available") else ""
            print(f"{item['status']:<12} {item['id']:<28}{extra}")
    return 0


# Where a recipe's input comes from when the request starts with nothing on disk.
_INPUT_FROM = {
    "mesh": "a .glb: comfy-3d makes one from a picture, mesh-convert from FBX/OBJ/USD/.blend, sdf-sculpt from a "
            "field document, or build it in Blender with bpy (any detail the engine takes) and export GLB",
    "image": "a picture: comfy-generate makes one from a prompt, or use your own",
}


def cmd_plan(args) -> int:
    """Route a plain-language request to the recipes and commands that fit. Always one JSON object."""
    from . import adapters, agent, providers
    from . import recipes as recipe_lib

    project, _ = _soft_project()
    request = " ".join(args.request)
    available = {item["id"]: item for item in providers.detect_cached(project)}
    extra = []
    for item in recipe_lib.load_all(project, []).values():
        row = _recipe_row(item, available)
        extra.append({"kind": "recipe", "id": item["id"], "help": item.get("title", ""), "text": item.get("description", ""),
                      **{key: row[key] for key in ("input", "ready", "needs") if row.get(key) is not None},
                      "next": f"assetforge recipes show {item['id']} --json"})
    result = agent.plan(request, build_parser(), "assetforge", extra, limit=6)
    kinds = {row.get("input") for row in result["matches"]}
    sources = {kind: text for kind, text in _INPUT_FROM.items() if kind in kinds}
    if sources:
        result["input_from"] = sources
    engine = next((name for name in _profile_ids(project)
                   if re.search(rf"(?<![\w-]){re.escape(name)}(?![a-z_-])", request, re.IGNORECASE)), None)
    if engine:
        # The part a request about an engine leaves unsaid: package for it, then prove the import.
        result["finish"] = [f"assetforge export <asset> --target {engine} --dry-run --json"] + (
            [f"assetforge engine-check <file.glb> --engine {engine} --json"] if engine in adapters.ENGINE_CHECKS else [])
    result["start"] = "assetforge probe <file-or-folder> names the recipes for an existing file"
    _emit(result)
    return 0


def cmd_providers(args) -> int:
    from . import providers

    project, _ = _soft_project()
    items = providers.detect_cached(project, refresh=getattr(args, "refresh", False))
    if args.json:
        if getattr(args, "full", False):
            _emit({"schema": 1, "providers": items})
        else:
            _emit({"schema": 1, "providers": [_short_provider(item) for item in items],
                   "full": "assetforge providers --json --full"})
    else:
        for item in items:
            state = "available" if item["available"] else "missing"
            version = f" {item['version']}" if item.get("version") else ""
            print(f"{item['id']:<16} {state:<9}{version}  {item.get('path') or item.get('reason', '')}")
    return 0


def _clip(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return cut + "..."


def _short_provider(item: dict) -> dict:
    row = {"id": item.get("id"), "available": bool(item.get("available")), "version": item.get("version")}
    if item.get("available"):
        row["path"] = item.get("path")
    else:
        # First 160 characters (what to install or set comes first); `providers --full` has the rest.
        row["reason"] = _clip(item.get("reason") or "not available", 160)
    return row


def cmd_blender_skills(args) -> int:
    from pathlib import Path

    from . import blenderskills, providers

    if args.route and args.route not in blenderskills.ROUTES:
        return _fail(f"unknown route {args.route!r}; choose from {', '.join(sorted(blenderskills.ROUTES))}", EXIT_USAGE)
    project, _ = _soft_project()
    provider = providers.get("blender-skills", project)
    if not provider.get("available"):
        if args.json:
            _emit({
                "schema": 1,
                "provider": provider if args.full else _short_provider(provider),
                "skills": [],
                "routes": blenderskills.ROUTES,
            })
        else:
            print(f"blender-skills unavailable: {provider.get('reason')}", file=sys.stderr)
        return EXIT_PROVIDER
    details = provider.get("details") or {}
    catalog = blenderskills.catalog(Path(details["skills_dir"]))
    selected = blenderskills.route(args.route, catalog) if args.route else catalog
    payload = {
        "schema": 1,
        "provider": provider,
        "route": args.route,
        "skills": selected,
        "routes": blenderskills.ROUTES,
    }
    if not args.full:
        # One short row per skill; each SKILL.md is <skills_dir>/<name>/SKILL.md.
        payload["provider"] = _short_provider(provider)
        payload["skills_dir"] = details.get("skills_dir")
        payload["skills"] = [{"name": item["name"], "version": item.get("version"),
                              "summary": _clip(item.get("description") or "", 100)} for item in selected]
        payload["full"] = "assetforge blender-skills --json --full"
    if args.json:
        _emit(payload)
    else:
        for item in selected:
            version = f" {item['version']}" if item.get("version") else ""
            print(f"{item['name']:<34}{version:<10}{item['description']}")
        print(f"{len(catalog)} skill(s); tested upstream revision in docs/PROVIDERS.md")
    return 0


def _gib(value: int) -> str:
    return f"{value / 2**30:.2f} GiB"


def _progress_log(as_json: bool):
    """(collected, log) for a long setup command. With --json the progress
    lines go into the JSON document (`progress`), so stdout stays one
    document and stderr stays empty on success, as the contract says;
    otherwise they print as they happen."""
    if not as_json:
        return None, print
    collected: list[str] = []
    return collected, collected.append


def cmd_audio_setup(args) -> int:
    from . import acestep, audio

    names = args.runtime or ["speech", "sfx", "kokoro"]
    unknown = [name for name in names if name not in audio.RUNTIMES and name != "music-edit"]
    if unknown:
        return _fail(f"unknown audio runtime(s) {', '.join(unknown)}; choose from {', '.join(audio.RUNTIMES)}, music-edit", EXIT_USAGE)
    music = "music-edit" in names or not args.runtime and args.list
    names = [name for name in names if name != "music-edit"]
    if args.link:
        progress, log = _progress_log(args.json)
        before = audio.disk_usage(audio.shared_roots())
        result = audio.link_duplicates(audio.shared_roots(), log=log)
        after = audio.disk_usage(audio.shared_roots())
        payload = {"schema": 1, "home": str(audio.home()), "before": before, "after": after, **result}
        if progress is not None:
            payload["progress"] = progress
        if args.json:
            _emit(payload)
        else:
            print(f"linked {result['linked']} identical files; {_gib(before['disk_bytes'])} -> {_gib(after['disk_bytes'])} on disk"
                  + (f"; {result['failed']} could not be linked" if result["failed"] else ""))
        return 0 if not result["failed"] else EXIT_RUN
    if args.list:
        # Adding up the sizes reads about 99,000 file records: seconds, so only on request.
        usage = {}
        if args.sizes:
            usage = {"runtimes": audio.disk_usage([audio.home() / "envs"]), "models": audio.disk_usage([audio.hf_home()])}
            if music:
                usage["music editing"] = audio.disk_usage([acestep.home()])
        payload = {"schema": 1, "home": str(audio.home()), "runtimes": [audio.runtime_state(name) for name in names] + ([acestep.runtime_state()] if music else [])}
        if usage:
            payload["disk"] = usage
        if args.json:
            _emit(payload)
        else:
            print(f"audio home {payload['home']}")
            for item in payload["runtimes"]:
                state = "ready" if item["available"] else "missing"
                print(f"  {item['id']:<14} {state:<8} {item['details']['licenses']}  {item.get('reason') or ''}")
            for label, item in usage.items():
                print(f"  {label:<14} {_gib(item['disk_bytes'])} on disk ({_gib(item['listed_bytes'])} counting each hardlink)")
        return 0
    progress, log = _progress_log(args.json)
    try:
        results = audio.setup(names, device=args.device, log=log) if names else []
        if music:
            results.append(acestep.setup(log=log))
    except audio.AudioError as exc:
        return _fail(str(exc), EXIT_PROVIDER)
    ok = all(item["ok"] for item in results)
    if args.json:
        _emit({"schema": 1, "home": str(audio.home()), "results": results, "ok": ok,
               "progress": progress})
    else:
        for item in results:
            if item["ok"]:
                print(f"ready   {item['runtime']:<8} torch {item.get('torch')} {'GPU ' + str(item.get('gpu')) if item.get('cuda') else 'CPU only'}")
            else:
                print(f"FAILED  {item['runtime']:<8} {item.get('error')}")
        if names:
            print("Models download on first use into " + str(audio.hf_home()))
    return 0 if ok else EXIT_PROVIDER


def cmd_motion_setup(args) -> int:
    from . import motion, motionbricks

    names = args.runtime or ["kimodo"]
    unknown = [name for name in names if name not in ("kimodo", "motionbricks")]
    if unknown:
        return _fail(f"unknown motion runtime(s) {', '.join(unknown)}; choose from kimodo, motionbricks", EXIT_USAGE)
    if args.list:
        states = [motion.runtime_state(), motionbricks.runtime_state()]
        payload = {"schema": 1, "home": str(motion.home()), "runtimes": states}
        if args.sizes:
            payload["disk"] = motion.audio.disk_usage([motion.home()])
        if args.json:
            _emit(payload)
        else:
            print(f"motion home {payload['home']}")
            for state in states:
                print(f"  {state['id']:<14} {'ready' if state['available'] else 'missing':<8} {state['details']['licenses']}  {state.get('reason') or ''}")
        return 0
    progress, log = _progress_log(args.json)
    try:
        results = motion.setup(device=args.device, log=log) if "kimodo" in names else []
        if "motionbricks" in names:
            results.append(motionbricks.setup(log=log))
    except (motion.MotionError, motionbricks.MotionBricksError) as exc:
        return _fail(str(exc), EXIT_PROVIDER)
    ok = all(item["ok"] for item in results)
    if args.json:
        _emit({"schema": 1, "home": str(motion.home()), "results": results, "ok": ok,
               "progress": progress})
    else:
        for item in results:
            if not item["ok"]:
                print(f"FAILED  {item['runtime']:<12} {item.get('error')}")
            elif item["runtime"] == "motionbricks":
                print(f"ready   motionbricks {item.get('note') or 'GPU ' + str(item.get('gpu'))}")
            else:
                print(f"ready   kimodo       torch {item.get('torch')} {'GPU ' + str(item.get('gpu')) if item.get('cuda') else 'CPU only'}")
                print("Kimodo's model weights (public) download on first generation into " + str(motion.hf_home()))
    return 0 if ok else EXIT_PROVIDER


def cmd_material_maker_setup(args) -> int:
    from pathlib import Path

    from . import matmaker

    if args.list:
        state = matmaker.state()
        payload = {"schema": 1, "pinned": matmaker.VERSION, "provider": state}
        if args.json:
            _emit(payload)
        else:
            print(f"material-maker {'ready' if state['available'] else 'missing'}  {state.get('path') or ''}  {state.get('reason') or ''}")
        return 0
    progress, log = _progress_log(args.json)
    try:
        result = matmaker.setup(archive=Path(args.archive) if args.archive else None, log=log)
    except (matmaker.MaterialMakerError, OSError) as exc:
        return _fail(str(exc), EXIT_PROVIDER)
    state = matmaker.state()
    if args.json:
        _emit({"schema": 1, **result, "available": state["available"], "progress": progress})
    else:
        print(("installed " if result["installed"] else "already installed ")
              + f"Material Maker {result['version']} at {result['path']} (command-line export fix in place)")
    return 0 if state["available"] else EXIT_PROVIDER


def cmd_tool_setup(args) -> int:
    from pathlib import Path

    from . import checkouts, pins

    if args.list or not args.tool:
        rows = pins.listing() + checkouts.listing()
        if args.json:
            _emit({"schema": 1, "tools": rows})
        else:
            for row in rows:
                print(f"{row['id']:<16}{row['version']:<15}{'installed' if row['installed'] else 'missing':<11}"
                      f"{row['megabytes']:>7} MB  {', '.join(row['recipes'])}")
        return 0
    if args.tool == "material-maker":
        return cmd_material_maker_setup(args)
    progress, log = _progress_log(args.json)
    try:
        if args.tool in checkouts.TOOLS:
            if args.archive:
                return _fail(f"{args.tool} is built from its pinned Git commit; it takes no --archive", EXIT_USAGE)
            result = checkouts.install(args.tool, log=log)
        else:
            result = pins.install(args.tool, archive=Path(args.archive) if args.archive else None, log=log)
    except checkouts.CheckoutError as exc:
        return _fail(str(exc), EXIT_PROVIDER)
    except pins.PinError as exc:
        return _fail(str(exc), EXIT_USAGE if "unknown tool" in str(exc) else EXIT_PROVIDER)
    except OSError as exc:
        return _fail(f"{args.tool}: {exc}", EXIT_PROVIDER)
    if args.json:
        _emit({"schema": 1, **result, "progress": progress})
    else:
        print(("installed " if result["installed"] else "already installed ")
              + f"{result['id']} {result['version']} at {result['folder']}")
    return 0


def cmd_probe(args) -> int:
    from pathlib import Path

    from . import probe as probe_lib

    try:
        report = probe_lib.probe(Path(args.path), _soft_project()[0])
    except FileNotFoundError as exc:
        return _fail(f"no such file or folder: {exc}", EXIT_NOT_FOUND)
    if args.json:
        _emit(report)
    else:
        print(probe_lib.render(report))
    return EXIT_VALIDATION if any(item["status"] == "FAIL" for item in report["findings"]) else 0


def _recipe_row(recipe: dict, available: dict | None = None) -> dict:
    """One recipe in one line: what it is called, what it eats, whether it can
    run here. The compact index `brief` and `recipes --compact` share, so an
    agent can scan every recipe for the cost of a paragraph."""
    from . import runner

    spec = recipe.get("input") or {}
    kind = spec.get("kind")
    if not kind:
        others = [item.get("kind") for item in (recipe.get("inputs") or {}).values()]
        kind = next((item for item in others if item), None)
    row = {"id": recipe["id"], "title": recipe.get("title", ""), "input": kind}
    # Params stay out of this index: `recipes --compact` carries their names, and
    # one recipe's contract is read with `recipes show <id>` when chosen.
    if available is not None:
        required, _optional = runner.needs(recipe, {})
        missing = [name for name in required if not (available.get(name) or {}).get("available")]
        row["ready"] = not missing
        if missing:
            row["needs"] = missing
    return row


def brief_payload(project=None, problem: str | None = None, refresh: bool = False) -> dict:
    """The one small document an agent reads first: is this machine able to run
    what, and what is the next command. A few KB by design (the recipes are one
    line each, providers are ready/missing lists), so cold-start discovery
    costs tokens once instead of on every command's full report."""
    from . import agent, engines, providers
    from . import recipes as recipe_lib

    items = providers.detect_cached(project, refresh=refresh)
    available = {item["id"]: item for item in items}
    engine_rows = [{"id": name, "ready": bool(available.get(name, {}).get("available")),
                    "version": available.get(name, {}).get("version"),
                    "mcp": engines.summary(name, available.get(name))}
                   for name in engines.ENGINES if name in available]
    # The input kind stays in `recipes --json`; brief keeps id, title and readiness.
    # A recipe that cannot run says what it needs; that already says it is not ready.
    rows = [{key: _clip(value, 64) if key == "title" else value for key, value in _recipe_row(recipe, available).items()
             if key != "input" and not (key == "ready" and value is False)}
            for recipe in sorted(recipe_lib.load_all(project, []).values(), key=lambda item: item["id"])]
    ready = available["pillow"].get("available")
    state = "BLOCKED" if problem or sys.version_info < (3, 11) else "READY" if ready else "DEGRADED"
    if problem:
        following = f"repair or remove the project file ({problem}); `assetforge doctor --json` says which"
    elif project is None:
        following = "assetforge init . --json   (then: assetforge probe <file> --json)"
    elif not available["pillow"]["available"]:
        following = available["pillow"].get("reason") or "install Pillow, then `assetforge verify --quick --json`"
    else:
        following = "assetforge probe <file> --json, then assetforge run <recipe> --detach --json"
    return {
        "schema": 1,
        "tool": "assetforge",
        "version": __version__,
        "state": state,
        "project": str(project.root) if project else None,
        "project_error": problem,
        "providers": {
            "ready": sorted(item["id"] for item in items if item.get("available")),
            # Ids only: `doctor --json` names each one's fix; brief stays small on
            # a machine where most optional tools are absent.
            "missing": sorted(item["id"] for item in items if not item.get("available")),
            "why": "assetforge doctor --json",
        },
        "recipes": rows,
        "engines": engine_rows,
        # Top-level command names; `assetforge <command> --help` (or
        # `capabilities --json --full`) has each one's help and flags.
        "commands": [name for name in agent.brief(build_parser()) if " " not in name],
        "targets": _profile_ids(project),
        "exit_codes": {"0": "success", "2": "usage or recipe error", "3": "missing project, asset or job",
                       "4": "provider unavailable", "5": "validation or budget failed", "6": "run failed"},
        "workflow": [
            "assetforge brief --json: this document (start here)",
            "assetforge probe <file> --json: which recipes fit a file you have",
            "assetforge recipes --search <words>: find a recipe by what it does",
            "assetforge run <recipe> --detach --json: start a job; returns its id at once",
            "assetforge status <job> --wait 30 --json: poll (exits with the job's code once done)",
            "assetforge cancel <job> --json: stop a running job and its tools",
            "assetforge look <asset> --json: pictures of the result (models, sounds, clips too); open them",
            "assetforge review <asset> --verdict pass|fail --by NAME --note TEXT --json: record what you saw",
            "assetforge validate <asset> --json: re-check a result; assetforge export packages it",
            "assetforge engines --print-config: engine MCP routes (Unreal 5.9 built-in, UnrealClaude for 5.7, Unity-MCP, godot-mcp) for every agent",
        ],
        "next": following,
    }


def cmd_brief(args) -> int:
    project, problem = _soft_project()
    payload = brief_payload(project, problem, refresh=args.refresh)
    if args.json:
        _emit(payload)
    else:
        print(f"AssetForge {payload['version']}  {payload['state']}")
        print(f"project: {payload['project'] or '(none; assetforge init . )'}")
        print(f"providers ready: {', '.join(payload['providers']['ready'])}")
        missing = payload["providers"]["missing"]
        if missing:
            print(f"providers missing: {', '.join(missing)} (assetforge doctor --json says why)")
        for row in payload["recipes"]:
            state = "ready" if row.get("ready") else f"needs {', '.join(row['needs'])}"
            print(f"  {row['id']:<24} [{state}] {row['title']}")
        print(f"next: {payload['next']}")
    return 0


def cmd_mcp(args) -> int:
    """This tool's own MCP server (`forge_mcp.py` at the repo root is the same
    server for hosts that register a file). `--print-config` emits the
    registration snippets instead of serving, so wiring a host up is one copy."""
    if args.print_config:
        import shutil

        forge_root = Path(__file__).resolve().parents[2]
        entry = shutil.which("assetforge")
        # On Windows the PATH launcher is a .cmd shim (or a POSIX-only script),
        # which a stdio MCP host spawns without a shell and fails to start. The
        # interpreter running this command always starts the server.
        if entry and os.name != "nt":
            command, mcp_args = "assetforge", ["mcp"]
        else:
            command, mcp_args = sys.executable, ["-P", "-m", "assetforge", "mcp"]
        cli_command = f'"{command}"' if " " in command else command
        cli_args = " ".join(f'"{arg}"' if " " in arg else arg for arg in mcp_args)
        print(json.dumps({"mcpServers": {"assetforge": {
            "command": command, "args": mcp_args,
            "env": {"ASSETFORGE_PROJECT": "<folder with assetforge.json, optional>"}}}}, indent=2))
        print("\n# Codex (~/.codex/config.toml)\n[mcp_servers.assetforge]\n"
              f"command = {json.dumps(command)}\nargs = {json.dumps(mcp_args)}\n")
        print("# Grok (~/.grok/config.toml) takes the same table as Codex.\n")
        print("# Antigravity (~/.gemini/config/mcp_config.json) and Kimi (~/.kimi-code/mcp.json) take the mcpServers JSON above.\n")
        print(f"# Claude Code\nclaude mcp add assetforge -- {cli_command} {cli_args}\n")
        print("# Hermes (config.yaml)\nmcp_servers:\n  assetforge:\n"
              f"    command: {command}\n    args: {json.dumps(mcp_args)}\n")
        print(f"# Or the standalone bridge in a source checkout:\n#   command: {sys.executable}\n#   args: [\"{forge_root / 'forge_mcp.py'}\"]")
        return 0
    from . import mcp as mcp_server

    return mcp_server.serve()


def cmd_gimp_mcp(args) -> int:
    """gimp-mcp's MCP server with a headless GIMP behind it, on stdin/stdout."""
    from . import gimp, providers

    item = providers.get("gimp")
    try:
        return gimp.serve_mcp(root=args.root, gimp_exe=item.get("path"))
    except gimp.GimpError as exc:
        print(f"[assetforge gimp-mcp] {exc}", file=sys.stderr)
        return EXIT_PROVIDER


def _ffmpeg(providers):
    """The FFmpeg path, or the exit code after reporting why there is none."""
    item = providers.get("ffmpeg")
    if item.get("available") and item.get("path"):
        return item["path"]
    reason = item.get("reason") or "ffmpeg is not on PATH"
    return _fail(f"ffmpeg is not available: {reason}", EXIT_PROVIDER,
                 hint="install FFmpeg, or set FFMPEG_EXE to the real ffmpeg executable")


def _video_usage(args) -> str | None:
    """A value FFmpeg would reject with its own text; named here instead (exit 2)."""
    import re as _re

    for name in ("duration", "fps", "speed", "fade", "crf"):
        value = getattr(args, name, None)
        if value is not None and name in ("duration", "fps", "speed") and value <= 0:
            return f"--{name} must be greater than 0 (got {value:g})"
        if value is not None and name == "fade" and value < 0:
            return f"--{name} cannot be negative (got {value:g})"
        # libx264 takes 0..51, but 0 is lossless, which the High profile every encode asks for refuses.
        if value is not None and name == "crf" and not 1 <= value <= 51:
            return f"--crf must be between 1 and 51 (got {value:g})"
    crop = getattr(args, "crop", None)
    if crop and not _re.fullmatch(r"\d+:\d+:\d+:\d+", crop):
        return f"--crop expects W:H:X:Y in pixels, e.g. --crop 640:360:0:0 (got {crop!r})"
    scale = getattr(args, "scale", None)
    if scale and not _re.fullmatch(r"-?\d+x-?\d+", scale):
        return f"--scale expects WxH, e.g. --scale 1280x-2 (got {scale!r})"
    if getattr(args, "count", None) is not None and args.count < 1:
        return f"--count must be at least 1 (got {args.count})"
    if getattr(args, "frame", None) is not None and args.frame < 0:
        return f"--frame cannot be negative (got {args.frame})"
    return None


def cmd_video(args) -> int:
    """Video editing through FFmpeg; prints one JSON object."""
    from pathlib import Path

    from . import providers
    from . import video as video_lib

    problem = _video_usage(args)
    if problem:
        return _fail(problem, EXIT_USAGE)
    ff = _ffmpeg(providers)
    if isinstance(ff, int):
        return ff
    src = Path(args.src).expanduser().resolve()
    if not src.exists():
        return _fail(f"no such file: {src}", EXIT_NOT_FOUND)
    out = Path(args.out).expanduser().resolve() if getattr(args, "out", None) else None
    try:
        if args.op == "info":
            result = video_lib.info(ff, src, count_frames=args.count_frames)
        elif args.op == "edit":
            result = video_lib.edit(ff, src, out, start=args.start, end=args.end, crop=args.crop, scale=args.scale,
                                    fps=args.fps, speed=args.speed, reverse=args.reverse, boomerang=args.boomerang,
                                    mute=args.mute, crf=args.crf)
        elif args.op == "loop":
            result = video_lib.loop(ff, src, out, fade=args.fade, start=args.start, end=args.end, crf=args.crf)
        elif args.op == "retime":
            result = video_lib.retime(ff, src, out, duration=args.duration, fps=args.fps, smooth=not args.no_smooth,
                                      looped=not args.not_looped, crf=args.crf)
        elif args.op == "timecode":
            result = video_lib.timecode_stamp(ff, src, out, crf=args.crf)
        elif args.op == "timecode-read":
            result = video_lib.timecode_read(ff, src, args.frame)
        else:
            result = video_lib.frames(ff, src, out, args.count, crop=args.crop, scale=args.scale, gray=args.gray)
    except video_lib.VideoError as exc:
        return _fail(str(exc), EXIT_RUN)
    _emit({"schema": 1, **result})
    return 0


def cmd_audio(args) -> int:
    """Small audio edits through FFmpeg; prints one JSON object."""
    from pathlib import Path

    from . import audioedit, providers

    if args.op == "muffle" and args.preset not in audioedit.MUFFLE:
        return _fail(f"unknown muffle preset {args.preset!r}; choose from {', '.join(sorted(audioedit.MUFFLE))}", EXIT_USAGE)
    ff = _ffmpeg(providers)
    if isinstance(ff, int):
        return ff
    src = Path(args.src).expanduser().resolve()
    if not src.is_file():
        return _fail(f"no such file: {src}", EXIT_NOT_FOUND)
    out = Path(args.out).expanduser().resolve() if getattr(args, "out", None) else None
    try:
        if args.op == "info":
            result = audioedit.info(ff, src)
        elif args.op == "trim":
            result = audioedit.trim(ff, src, out, pre=args.pre, threshold_db=args.threshold)
        elif args.op == "first-event":
            result = audioedit.first_event(ff, src, out, fade=args.fade)
        elif args.op == "loop":
            result = audioedit.loop(ff, src, out, fade=args.fade, start=args.start, end=args.end)
        elif args.op == "muffle":
            result = audioedit.muffle(ff, src, out, preset=args.preset)
        else:
            result = audioedit.fade(ff, src, out, fade_in=args.fade_in, fade_out=args.fade_out)
    except audioedit.AudioEditError as exc:
        return _fail(str(exc), EXIT_RUN)
    _emit({"schema": 1, **result})
    return 0


def cmd_engine_check(args) -> int:
    from pathlib import Path

    from . import adapters, providers
    from . import glb as glb_lib

    source = Path(args.path)
    if not source.is_file():
        return _fail(f"no such file: {source}", EXIT_NOT_FOUND)
    if source.suffix.lower() != ".glb":
        return _fail("engine-check reads a .glb; convert other formats first with the mesh-convert recipe", EXIT_USAGE,
                     hint=f"assetforge run mesh-convert --input {source.name} --json")
    started = time.monotonic()
    project, _ = _soft_project()
    provider = providers.get(args.engine, project)
    if not provider["available"]:
        return _fail(provider["reason"], EXIT_PROVIDER)
    label, evidence, untested = {
        "godot": ("Godot", "godot --headless --import, then load and instantiate the imported scene", []),
        "unreal": ("Unreal", "UnrealEditor-Cmd imports the GLB through Interchange and saves the assets; a second process loads them "
                             "from disk and compares triangles and size with the GLB", ["placement of the parts in a level"]),
        "unity": ("Unity", "Unity in batch mode imports the GLB with glTFast; a second process loads and instantiates the asset and "
                           "compares triangles and size with the GLB", ["shaders of URP and HDRP projects"]),
    }[args.engine]
    timeout = args.timeout or adapters.ENGINE_TIMEOUTS[args.engine]
    about = {"source": str(source), "engine": args.engine, "engine_version": provider.get("version")}
    try:
        try:
            glb_lib.inspect_glb(source)
        except glb_lib.GlbError as exc:
            # No engine reads it either, and starting one to hear that takes up to a minute.
            raise adapters.AdapterError(f"not a readable GLB, {label} was not started: {exc}") from exc
        result = adapters.ENGINE_CHECKS[args.engine](provider, source, timeout=timeout)
    except adapters.EngineNotTested as exc:
        # The engine said nothing about the file, so this is neither a pass nor a FAIL.
        longer = f" --timeout {timeout * 2:g}" if exc.hint == adapters.LONGER else ""
        return _fail(f"NOT_TESTED: {exc}", EXIT_PROVIDER if exc.unavailable else EXIT_RUN, hint=exc.hint or None,
                     next_command=f"assetforge engine-check {_quote_arg(args.path)} --engine {args.engine}{longer} --json",
                     facts={"status": "NOT_TESTED", **about})
    except adapters.AdapterError as exc:
        report = {"schema": 1, **about, "status": "FAIL", "error": str(exc)}
        if args.json:
            _emit(report)
        else:
            print(f"FAIL  {label} {provider.get('version')} could not use {source.name}: {exc}", file=sys.stderr)
        return EXIT_VALIDATION
    for key, name in (("triangles", "triangles against the GLB"), ("size_m", "size against the GLB")):
        if (result.get("in_glb") or {}).get(key) is None or result.get(key) is None:
            untested.append(name)
    result.setdefault("warnings", [])
    if not result["meshes"]:
        # A scene with no mesh loads, but it is not what an asset export means.
        result["warnings"].append("no mesh was imported")
    # An engine loads the model without a damaged picture; Unity and Unreal do not say so.
    result["warnings"] += glb_lib.picture_faults(*glb_lib._parse(source)[:2], source.parent)[1]
    problems = [*result["warnings"], *result["engine_errors"]]
    status = "WARNING" if problems else "PASS"
    report = {"schema": 1, "source": str(source), "status": status, "engine": args.engine, "evidence": evidence,
              "seconds": round(time.monotonic() - started, 1),
              "not_tested": ["rendering", "materials on screen", "animation playback", "physics", *untested], **result}
    if args.json:
        _emit(report)
    else:
        print(f"{status}  {label} {result['engine_version']} imported and loaded {source.name} in {report['seconds']:g} s")
        print(f"  meshes {result['meshes']}  skeletons {result['skeletons']}  animations {len(result['animations'])}"
              + (f"  triangles {result['triangles']}" if result.get("triangles") is not None else "")
              + ("  size " + " x ".join(f"{side:g}" for side in result["size_m"]) + " m" if result.get("size_m") else ""))
        for line in problems:
            print(f"  {line}")
        print("  not tested: " + ", ".join(report["not_tested"]))
    return 0


def cmd_engines(args) -> int:
    """Installed game engines and their live-MCP routes. Read-only: nothing is
    registered, started or written; `--print-config` prints the snippets for
    each agent host to paste into its own config when that engine is in use."""
    from . import engines as engine_lib
    from . import providers

    project, _ = _soft_project()
    if args.print_config:
        items = providers.detect_cached(project, refresh=args.refresh)
        by_id = {item["id"]: item for item in items}
        wanted = [args.engine] if args.engine else list(engine_lib.ENGINES)
        if args.json:
            _emit({"schema": 1,
                   "snippets": {name: engine_lib.snippets_for(name, by_id.get(name)) for name in wanted}})
        else:
            print("\n".join(engine_lib.render(name, by_id.get(name)) for name in wanted))
        return 0
    try:
        payload = engine_lib.payload(project, args.engine, refresh=args.refresh)
    except KeyError:
        return _fail(f"unknown engine {args.engine!r}", EXIT_USAGE, hint="engines are: unreal, unity, godot")
    if args.json:
        _emit(payload)
    else:
        for row in payload["engines"]:
            state = "ready" if row["available"] else "missing"
            version = f" {row['version']}" if row.get("version") else ""
            print(f"{row['id']:<7} {state:<8}{version}  {row['path'] or row['reason']}")
            mcp = row["mcp"]
            where = mcp.get("url") or (f"{mcp.get('command')} {' '.join(mcp.get('args') or [])}").strip()
            print(f"  mcp: {mcp.get('name')}  {where}")
            print(f"  turn on: {mcp.get('starts')}")
            for key in ("acp", "warning"):
                if mcp.get(key):
                    print(f"  {key}: {mcp[key]}")
        print("note: " + payload["note"])
    return 0


def cmd_measure_profile(args) -> int:
    from pathlib import Path

    from . import fidelity

    source = Path(args.image)
    if not source.is_file():
        return _fail(f"no such file: {source}", EXIT_NOT_FOUND)
    rows = None
    if args.rows:
        try:
            first, last = (int(v) for v in args.rows.split(":"))
        except ValueError:
            return _fail("--rows is FIRST:LAST image rows, e.g. 300:615", EXIT_USAGE)
        rows = (first, last)
    try:
        table = fidelity.measure_profile(source, args.scale, rows=rows, center=args.center, mode=args.mode,
                                         threshold=args.threshold, step=args.step, plane=args.plane)
    except fidelity.FidelityError as exc:
        return _fail(str(exc), EXIT_USAGE)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(table, indent=2) + "\n", encoding="utf-8")
    if args.json:
        _emit(table)
    else:
        print(f"{len(table['rows'])} rows, {table['height_m']:g} m tall, up to {table['max_width_m']:g} m wide"
              + (f" -> {args.out}" if args.out else ""))
        print('  use as: {"profile": {"rows": <rows>, "plane": "' + table["plane"] + '", "depth": ...}} in an sdf-sculpt spec')
    return 0


def cmd_fidelity(args) -> int:
    from pathlib import Path

    from . import fidelity
    from .glb import GlbError

    mesh, profile_path = Path(args.mesh), Path(args.profile)
    for path in (mesh, profile_path):
        if not path.is_file():
            return _fail(f"no such file: {path}", EXIT_NOT_FOUND)
    try:
        profile = json.loads(profile_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return _fail(f"{profile_path.name} is not readable JSON: {exc}", EXIT_USAGE)
    if isinstance(profile, dict) and "profile" in profile and "rows" not in profile:
        profile = profile["profile"]
    if args.plane:
        profile["plane"] = args.plane
    try:
        result = fidelity.compare(mesh, profile, cell=args.cell, offset=(args.offset_u, args.offset_v),
                                  overlay=Path(args.overlay) if args.overlay else None)
    except (fidelity.FidelityError, GlbError) as exc:
        return _fail(str(exc), EXIT_USAGE)
    result["mesh"] = str(mesh)
    if args.json:
        _emit(result)
    else:
        print(f"{result['status']}  {result['detail']}")
        if result.get("overlay"):
            print(f"  overlay {result['overlay']} (orange: mesh too wide, blue: too thin, red: reference outline)")
    return EXIT_VALIDATION if result["status"] == "FAIL" else 0


def cmd_init(args) -> int:
    from pathlib import Path

    from .store import Project

    root = Path(args.path).expanduser().resolve()
    if root.exists() and not root.is_dir():
        return _fail(f"{root} is a file; `assetforge init` needs a folder (new or existing)", EXIT_USAGE,
                     hint=f"assetforge init {root.parent / (root.stem + '-assets')} --json")
    project = Project.init(root, args.name)
    if args.json:
        _emit({"schema": 1, "project": project.data["name"], "root": str(project.root)})
    else:
        print(f"project {project.data['name']} at {project.root}")
    return 0


def _show_recipe(recipe: dict, as_json: bool) -> None:
    if as_json:
        _emit(recipe)
        return
    print(f"{recipe['id']}  {recipe['title']}")
    print(recipe.get("description", ""))
    spec = recipe.get("input") or {}
    inputs = ([f"{spec['name']} ({spec.get('kind', 'file')}{', required' if spec.get('required') else ''})"] if spec.get("name") else [])
    inputs += [f"{name} ({item.get('kind', 'file')}{', required' if item.get('required') else ''})"
               for name, item in (recipe.get("inputs") or {}).items() if name != spec.get("name")]
    print("inputs: " + (", ".join(inputs) or "none"))
    print("params: " + (", ".join(recipe.get("params", {})) or "none"))
    print("steps:  " + " -> ".join(recipe["steps"]))


def cmd_guide(args) -> int:
    """One `## ` section of docs/*.md, so a 67 KB guide need not be read whole."""
    import re

    docs = Path(__file__).resolve().parents[2] / "docs"
    sections = [(path, *part.split("\n", 1)) for path in sorted(docs.glob("*.md"))
                for part in re.split(r"(?m)^## ", path.read_text(encoding="utf-8"))[1:]]
    if not sections:
        return _fail(f"no guides beside this install ({docs})", EXIT_NOT_FOUND)
    # The two reference guides first: a recipe or provider name means its own section there.
    sections.sort(key=lambda row: ("RECIPES.md", "PROVIDERS.md").index(row[0].name) if row[0].name in ("RECIPES.md", "PROVIDERS.md") else 2)
    words = args.topic.lower().split()
    named = [row for row in sections if all(word in re.findall(r"[a-z0-9.+-]+", row[1].lower()) for word in words)]
    hits = named or [row for row in sections if all(word in row[1].lower() for word in words)]
    if not hits:
        body = [row for row in sections if all(word in row[2].lower() for word in words)]
        return _fail(f"no section titled {args.topic!r}" + (f"; it is mentioned in: {', '.join(row[1].strip('`') for row in body[:6])}" if body else ""),
                     EXIT_NOT_FOUND, hint=f"assetforge guide {body[0][1].split('`')[1] if '`' in body[0][1] else body[0][1]}" if body else "assetforge recipes --json")
    path, title, text = hits[0]
    if args.json:
        _emit({"schema": 1, "file": f"docs/{path.name}", "title": title, "text": text.strip(),
               "also": [f"docs/{row[0].name}: {row[1]}" for row in hits[1:6]]})
    else:
        print(f"## {title}\n{text.rstrip()}")
        for row in hits[1:6]:
            print(f"\n(also: docs/{row[0].name}, {row[1]})")
    return 0


def cmd_recipes(args) -> int:
    from . import recipes as recipe_lib

    project, _ = _soft_project()
    if args.recipe == "show":
        if not args.name:
            return _fail("`recipes show` needs a recipe id", EXIT_USAGE, hint="assetforge recipes show image-prep --json")
        _show_recipe(recipe_lib.get(args.name, project), args.json)
        return 0
    if args.recipe and args.recipe != "list":
        _show_recipe(recipe_lib.get(args.recipe, project), args.json)
        return 0
    broken: list[dict] = []
    items = list(recipe_lib.load_all(project, broken).values())
    if getattr(args, "search", ""):
        # Every word must appear somewhere in the recipe (id, title, steps,
        # params): a filter, unlike `plan`'s ranking, so what it returns is
        # exactly what matched.
        terms = args.search.lower().split()

        def matches(recipe: dict) -> bool:
            haystack = " ".join([recipe["id"], recipe.get("title", ""), recipe.get("description", ""),
                                 recipe.get("kind", ""), " ".join(recipe.get("steps") or []),
                                 " ".join(recipe.get("params") or {})]).lower()
            return all(term in haystack for term in terms)

        items = [item for item in items if matches(item)]
    if args.json:
        if args.compact:
            rows = []
            for item in sorted(items, key=lambda row: row["id"]):
                row = _recipe_row(item)
                row["params"] = sorted(item.get("params") or {})
                rows.append(row)
            _emit(rows)
        elif args.full:
            # Every recipe's whole contract; broken project recipes are reported by doctor and verify.
            _emit(items)
        else:
            # A bare list of one-line rows; `recipes show ID` (or --full) is the contract.
            _emit([_recipe_row(item) for item in sorted(items, key=lambda row: row["id"])])
    elif args.compact:
        for item in sorted(items, key=lambda row: row["id"]):
            row = _recipe_row(item)
            kinds = f" [{row['input']}]" if row["input"] else ""
            params = f"  ({', '.join(sorted(item.get('params') or {}))})" if item.get("params") else ""
            print(f"{item['id']:<24} {item['title']}{kinds}{params}")
        for item in broken:
            print(f"warning: skipped {item['file']}: {item['error']}", file=sys.stderr)
    else:
        for item in items:
            print(f"{item['id']:<24} {item['title']}")
        for item in broken:
            print(f"warning: skipped {item['file']}: {item['error']}", file=sys.stderr)
    return 0


def _validation_failures(asset) -> list[dict]:
    return [item for item in (asset.manifest.get("validation") or []) if isinstance(item, dict) and item.get("status") == "FAIL"]


def cmd_run(args) -> int:
    from . import jobs as job_lib
    from . import recipes as recipe_lib
    from . import runner as runner_lib
    from .runner import ProviderMissing, ValidationFailed, execute
    from .store import Job

    project = _project()
    recipe = recipe_lib.get(args.recipe, project)
    inputs = _parse_inputs(args.input, recipe)
    params = recipe_lib.resolve_params(recipe, _parse_sets(args.set))
    if args.dry_run:
        report, _, _ = execute(project, recipe, inputs, params, args.asset, dry_run=True)
        if args.json:
            _emit(report)
        else:
            print(f"dry run: {recipe['id']}")
            for step in report["steps"]:
                print(f"  {step}")
            optional = set(report.get("optional_providers") or [])
            for name, item in report["providers"].items():
                state = "available" if item and item.get("available") else "MISSING"
                print(f"  provider {name}: {state}{' (optional)' if name in optional else ''}")
        return 0

    # A detached worker runs this same command with --job <id> against the
    # QUEUED record its starter wrote, and its --json answer lands in the job
    # folder's result.json.
    existing = Job.load(project, args.job) if getattr(args, "job", None) else None

    def record_exit(code: int) -> None:
        # The job record carries the process's own exit code (0.21.0), so
        # `status --wait` can hand it back without re-deriving it.
        if existing is not None:
            existing.data["exit_code"] = code
            try:
                existing.save()
            except Exception:  # noqa: BLE001 - the record is already written; never mask the result
                pass

    if args.detach and existing is None:
        # Fail here, with this command's exit codes, before anything is queued:
        # a bad input or a missing provider must not become a zombie job.
        try:
            runner_lib._check_inputs(recipe, inputs)
            runner_lib._check_params(recipe, params, inputs)
            runner_lib._check_providers(recipe, params, project)
        except ProviderMissing as exc:
            return _fail(str(exc), EXIT_PROVIDER, hint="assetforge doctor --json")
        except recipe_lib.RecipeError as exc:
            return _fail(str(exc), EXIT_USAGE, hint=f"assetforge recipes show {recipe['id']} --json")
        argv = ["run", recipe["id"], "--json"]
        for name, path in inputs.items():
            argv += ["--input", f"{name}={path}"]
        argv += [item for pair in (["--set", value] for value in args.set) for item in pair]
        if args.asset:
            argv += ["--asset", args.asset]
        sources = {name: {"original": str(Path(path).resolve())} for name, path in inputs.items()}
        job, pid = job_lib.spawn(project, recipe["id"], params, argv, sources=sources)
        view = job_lib.summarize(project, job)
        if args.json:
            _emit({"schema": 1, "job": view,
                   "next": [f"assetforge status {job.id} --wait 30 --json"]})
        else:
            print(f"job {job.id} QUEUED (worker pid {pid})")
            print(f"poll: assetforge status {job.id} --wait 30")
        return 0

    def job_of(exc):
        job = getattr(exc, "job", None)
        return job.data if job is not None else None

    try:
        job, asset, _ = execute(project, recipe, inputs, params, args.asset, dry_run=False, job=existing)
    except ProviderMissing as exc:
        record_exit(EXIT_PROVIDER)
        return _fail(str(exc), EXIT_PROVIDER, hint="assetforge doctor --json", job=job_of(exc))
    except recipe_lib.RecipeError as exc:
        # A missing or wrong input is a usage error (exit 2), as documented.
        record_exit(EXIT_USAGE)
        return _fail(str(exc), EXIT_USAGE, hint=f"assetforge recipes show {recipe['id']} --json", job=job_of(exc))
    except ValidationFailed as exc:
        record_exit(EXIT_VALIDATION)
        return _fail(str(exc), EXIT_VALIDATION, job=job_of(exc))
    except Exception as exc:
        # RunFailed, StoreError, a tool's own error, OSError: the run broke.
        record_exit(EXIT_RUN)
        return _fail(str(exc) or type(exc).__name__, EXIT_RUN, hint="assetforge status --last --json", job=job_of(exc))
    failures = _validation_failures(asset)
    if job.data["status"] != "SUCCEEDED":
        code = EXIT_RUN
    elif failures:
        # The job finished, but part of what it made failed a check (an audio
        # batch with a lost item): the asset is not clean, so exit 5.
        code = EXIT_VALIDATION
    else:
        code = EXIT_OK
    if existing is not None:
        existing.data["exit_code"] = code
        existing.save()
    if args.summary:
        _emit(job_lib.summarize(project, job, asset))
    elif args.json:
        _emit({"job": job.data, "asset": asset.manifest,
               "summary": job_lib.summarize(project, job, asset)})
    else:
        print(f"job {job.id} {job.data['status']}")
        print(f"asset {asset.id}")
        for step in job.data["steps"]:
            print(f"  {step['status']:<4} {step['name']:<20} {step.get('detail', '')}")
        if failures:
            print(f"validation: {len(failures)} FAIL check(s) in the asset; see `assetforge validate {asset.id}`", file=sys.stderr)
    return code


def cmd_status(args) -> int:
    from . import jobs as job_lib
    from .store import Job, StoreError

    project = _project()
    try:
        if getattr(args, "wait", 0):
            # --last with --wait polls the newest job; without an id it is the
            # only sensible target, and it is also how a detached starter's
            # caller follows work it did not start itself.
            if args.last or not args.job_id:
                latest = Job.latest(project)
                if latest is None:
                    return _fail("no jobs yet", EXIT_NOT_FOUND)
                job = job_lib.wait(project, latest.id, args.wait)
            else:
                job = job_lib.wait(project, args.job_id, args.wait)
        else:
            loaded = Job.latest(project) if args.last or not args.job_id else Job.load(project, args.job_id)
            job = job_lib.reconcile(project, loaded) if loaded is not None else None
    except StoreError as exc:
        return _fail(str(exc), EXIT_NOT_FOUND)
    if job is None:
        return _fail("no jobs yet", EXIT_NOT_FOUND)
    if args.summary or getattr(args, "tail", 0):
        view = job_lib.summarize(project, job, tail_lines=args.tail)
        print(_dumps(view) if args.json or args.summary else _status_text(job, view))
    elif args.json:
        data = dict(job.data)
        data["done"] = job.data.get("status") in job_lib.TERMINAL
        data["alive"] = job_lib.alive(job)
        _emit(data)
    else:
        print(_status_text(job, job_lib.summarize(project, job)))
    if getattr(args, "wait", 0) and job.data.get("status") in job_lib.TERMINAL:
        return job_lib.exit_code(job)
    return 0


def _status_text(job, view: dict) -> str:
    lines = [f"{job.id}  {job.data['recipe']}  {job.data['status']}"]
    if job.data.get("current"):
        lines.append(f"  running: {job.data['current']}" + (f" ({view['waiting']})" if view.get("waiting") else ""))
    for step in job.data["steps"]:
        lines.append(f"  {step['status']:<4} {step['name']:<20} {step.get('detail', '')}")
    if job.data.get("error"):
        lines.append(f"error: {job.data['error']}")
    return "\n".join(lines)


def cmd_jobs(args) -> int:
    from . import jobs as job_lib
    from .store import Job

    project = _project()
    rows = []
    for job in Job.all(project)[: args.limit]:
        job = job_lib.reconcile(project, job)
        if args.active and job.data.get("status") not in job_lib.ACTIVE:
            continue
        rows.append(job_lib.summarize(project, job, load_asset=False))
    if args.json:
        _emit({"schema": 1, "jobs": rows,
               "active": sum(1 for row in rows if not row["done"])})
    else:
        for row in rows:
            current = f"  ({row['current']})" if row.get("current") else ""
            print(f"{row['id']}  {row['recipe']:<22} {row['status']:<10}{current}")
        if not rows:
            print("no jobs yet" if not args.active else "no active jobs")
    return 0


def cmd_cancel(args) -> int:
    from . import jobs as job_lib
    from .store import Job, StoreError

    project = _project()
    try:
        job = Job.load(project, args.job_id)
    except StoreError as exc:
        return _fail(str(exc), EXIT_NOT_FOUND)
    cancelled, message = job_lib.cancel(project, job)
    job = job_lib.reconcile(project, Job.load(project, job.id))
    if job.data.get("status") == "CANCELLED" and not isinstance(job.data.get("exit_code"), int):
        job.data["exit_code"] = job_lib.exit_code(job)
        job.save()
    if args.json:
        if cancelled or job.data.get("status") in job_lib.TERMINAL:
            _emit({"schema": 1, "cancelled": cancelled, "message": message,
                   "job": job_lib.summarize(project, job)})
            return 0
        return _fail(message, EXIT_RUN, hint=f"assetforge status {job.id} --json")
    if cancelled or job.data.get("status") in job_lib.TERMINAL:
        print(message)
        return 0
    return _fail(message, EXIT_RUN, hint=f"assetforge status {job.id} --json")


def cmd_inspect(args) -> int:
    from .store import StoreError
    from .util import human_bytes

    project = _project()
    try:
        asset = project.asset(args.asset)
    except StoreError as exc:
        return _fail(str(exc), EXIT_NOT_FOUND)
    if args.json:
        _emit(asset.manifest)
    else:
        manifest = asset.manifest
        print(f"{manifest['id']}  {manifest['name']}  [{manifest.get('status', 'UNKNOWN')}]")
        print(f"source: {manifest.get('source', {}).get('recipe') or 'none'}")
        for item in manifest.get("inputs", []):
            print(f"  input    {item['path']}  {human_bytes(item['bytes'])}")
        for item in manifest.get("artifacts", []):
            print(f"  artifact {item['role']:<8} {item['path']}  {human_bytes(item['bytes'])}")
        for item in manifest.get("exports", []):
            print(f"  export   {item['target']:<8} {item['path']}  {item['status']}")
        validation = manifest.get("validation") or []
        if validation:
            counts = {}
            for item in validation:
                counts[item["status"]] = counts.get(item["status"], 0) + 1
            print("validation: " + ", ".join(f"{key}={value}" for key, value in sorted(counts.items())))
    return 0


def _validate_loose_file(path: Path, expect_genus: int | None = None, reference: Path | None = None,
                         front: float | None = None, flat: bool = False) -> dict | int:
    """`validate FILE` for a model file that is not a project asset: the same
    structural report `probe` runs, so a loose file never needs `init` first."""
    from . import sides
    from .glb import validate_glb

    suffix = path.suffix.lower()
    if suffix == ".gltf":
        # The structural checks read the binary container; a text glTF with
        # external buffers is packed into one GLB first.
        return _fail(f"{path.name} is a text glTF; validate checks loose binary .glb files",
                     EXIT_USAGE, hint=f"assetforge run mesh-convert --input {_quote_arg(str(path))}, then validate the GLB")
    if suffix != ".glb":
        return _fail(f"{path.name} is not a project asset and validate checks loose .glb files only; "
                     "probe tells what it is", EXIT_USAGE, hint=f"assetforge probe {_quote_arg(str(path))} --json")
    report = validate_glb(path, expect_genus, flat)
    if report["status"] == "FAIL":
        row = sides.not_measured("the file fails its structural checks", path.name)
    else:
        project, _ = _soft_project()
        sheet = _look_folder(project, path) / f"{path.stem}-sides.png"
        row = sides.check(project, path, reference, front, flat, sheet)
        if row.get("measured") and sheet.is_file():
            row["sheet"] = str(sheet)
    report["checks"].append(row)
    report["summary"][row["status"]] += 1
    if row["status"] == "WARNING":
        report["status"] = "WARNING"
    report["open_looks"] = []
    report["mode"] = "file"
    for item in report["checks"]:
        item.setdefault("artifact", path.name)
    return report


def _resolve_asset(project, target: str | None, last: bool = False):
    """The asset a target names: an asset id, a job id, or the newest job's asset."""
    from .store import Job, StoreError

    if target and not last:
        try:
            return project.asset(target)
        except StoreError as missing:
            try:
                job = Job.load(project, target)
            except StoreError:
                raise missing from None
    else:
        job = Job.latest(project)
        if job is None:
            raise StoreError("no jobs yet, so there is no last asset")
    if not job.data.get("asset"):
        raise StoreError(f"job {job.id} ({job.data.get('status')}) has no asset")
    return project.asset(job.data["asset"])


def _look_folder(project, path: Path) -> Path:
    """Where pictures of a loose file go: never beside the file itself."""
    import tempfile

    from .util import safe_name, sha256_file

    root = (project.root / ".assetforge" / "look" if project is not None
            else Path(tempfile.gettempdir()) / "assetforge-look")
    return root / f"{safe_name(path.stem)[:40]}-{sha256_file(path)[:8]}"


def cmd_look(args) -> int:
    """Pictures of an asset, a job's result or any file; judging them is `review`."""
    from . import look, review

    project, _ = _soft_project()
    reference = Path(args.reference).expanduser().resolve() if args.reference else None
    options = {"views": args.views, "animations": args.animations, "frames": args.frames, "engine": args.engine,
               "timeout": args.timeout, "reference": reference, "reference_view": args.reference_view}
    if not 64 <= args.size <= 16384:
        return _fail(f"--size is 64 to 16384 pixels, the largest picture graphics hardware takes (got {args.size})", EXIT_USAGE)
    if look.bad_view(args.views):
        return _fail(f"unknown view {look.bad_view(args.views)!r}; choose from {', '.join(look.VIEW_NAMES)}, "
                     "or AZIMUTH:ELEVATION in degrees", EXIT_USAGE)
    if reference is not None and not reference.is_file():
        return _fail(f"no such reference picture: {args.reference}", EXIT_NOT_FOUND)
    if args.reference_view and look.direction(args.reference_view) is None:
        return _fail(f"--reference-view is one side, such as front, front-right or 40:10, got {args.reference_view!r}", EXIT_USAGE)
    if bool(args.target) == bool(args.last):
        return _fail("look needs an asset id, a job id, a file, or --last (one of them)", EXIT_USAGE)
    out = Path(args.out).expanduser().resolve() if args.out else None
    targets = args.target or [None]
    looked, previews, skipped, open_ids, assets = [], [], [], [], []
    unavailable = False
    for index, target in enumerate(targets):
        folder = out / f"{index + 1:02d}" if out is not None and len(targets) > 1 else out
        path = Path(target).expanduser() if target else None
        if path is not None and path.is_file():
            try:
                looked.append(look.file(project, path, folder or _look_folder(project, path), args.size, **options))
            except look.LookError as exc:
                unavailable = unavailable or isinstance(exc, look.LookUnavailable)
                skipped.append({"file": str(path), "why": str(exc)})
            continue
        if project is None:
            return _fail(f"no such file: {target} (and no AssetForge project here to look for an asset in)" if target
                         else "no AssetForge project here; run `assetforge init` first", EXIT_NOT_FOUND)
        if path is not None and not path.exists() and (look.kind_of(path) or len(path.parts) > 1):
            return _fail(f"no such file: {target}", EXIT_NOT_FOUND)
        asset = _resolve_asset(project, target, args.last)
        result = look.asset(project, asset, folder, args.size, **options)
        looked += result["looked"]
        previews += result["previews"]
        skipped += result["skipped"]
        open_ids += [str(check["id"]) for check in review.open_checks(asset)]
        assets.append(asset.id)
    pictures = [picture for item in looked for picture in item["pictures"]]
    if not pictures and not previews:
        why = "; ".join(f"{item['file']}: {item['why']}" for item in skipped[:3]) or "the asset has nothing that can be drawn"
        return _fail(f"no picture could be made: {why}", EXIT_PROVIDER if unavailable else EXIT_RUN)
    payload = {"schema": 1, "assets": assets, "pictures": pictures, "previews": previews,
               "files": [{key: item[key] for key in ("file", "kind", "facts")} for item in looked], "skipped": skipped,
               "to_review": sorted(set(open_ids)),
               "next": [f"assetforge review {name} --verdict pass|fail --by NAME --note TEXT --json" for name in assets]
               if open_ids else []}
    if args.json:
        _emit(payload)
        return 0
    for picture in [*pictures, *previews]:
        print(f"{picture['path']}\n    {picture['of']}: {picture['what']}")
    for item in looked:
        for key in ("suspected", "note"):
            if item["facts"].get(key):
                print(f"{Path(item['file']).name}: {item['facts'][key]}")
    for item in skipped:
        print(f"skipped {item['file']}: {item['why']}")
    if payload["to_review"]:
        print(f"open: {', '.join(payload['to_review'])}; answer with `{payload['next'][0]}`")
    return 0


def cmd_review(args) -> int:
    """List or answer the look and listen checks a run leaves open."""
    from . import review

    project = _project()
    if not args.target and not args.last:
        if args.verdict:
            return _fail("name the asset or job the verdict is for, or use --last", EXIT_USAGE)
        rows = [{"asset": asset.id, "open": sorted({str(check["id"]) for check in found})}
                for asset in project.assets() if (found := review.open_checks(asset))]
        if args.json:
            _emit({"schema": 1, "open": rows[-50:], "total": len(rows),
                   "next": f"assetforge look {rows[-1]['asset']} --json" if rows else "nothing is waiting for a review"})
        else:
            print("\n".join(f"{row['asset']}  {', '.join(row['open'])}" for row in rows) or "nothing is waiting for a review")
        return 0
    asset = _resolve_asset(project, args.target, args.last)
    if not args.verdict:
        found = [{key: check.get(key) for key in ("id", "artifact", "detail")} for check in review.open_checks(asset)]
        if args.json:
            _emit({"schema": 1, "asset": asset.id, "open": found, "reviews": asset.manifest.get("reviews") or [],
                   "next": [f"assetforge look {asset.id} --json",
                            f"assetforge review {asset.id} --verdict pass|fail --by NAME --note TEXT --json"] if found else []})
            return 0
        for check in found:
            print(f"open  {check['id']:<18} {check['artifact'] or ''}  {check['detail']}")
        for item in asset.manifest.get("reviews") or []:
            print(f"{item['verdict']}  {item['id']:<18} {item['by']} {item['at']}: {item['note']}")
        print(f"look first: assetforge look {asset.id}" if found else "no look or listen check is open")
        return 0
    try:
        result = review.record(project, asset, args.verdict, args.by, args.note, args.check)
    except review.ReviewError as exc:
        return _fail(str(exc), EXIT_USAGE, next_command=f"assetforge review {asset.id} --json")
    report = result["report"]
    failed = [f"{check['id']}: {check['detail']}" for check in report["checks"] if check["status"] == "FAIL"]
    if args.json:
        _emit({"schema": 1, "asset": asset.id, "answered": result["answered"], "status": report["status"],
               "summary": report["summary"], "failed": failed[:10], "warnings": result["warnings"][:10],
               "still_open": sorted({str(check["id"]) for check in review.open_checks(asset)})})
    else:
        print(f"{asset.id}: {args.verdict} recorded for {', '.join(item['id'] for item in result['answered'])}; "
              f"validation {report['status']}")
        for gap in result["warnings"]:
            print(f"noted with it: {gap}")
    return EXIT_VALIDATION if report["status"] == "FAIL" else 0


def _quote_arg(text: str) -> str:
    return f'"{text}"' if any(ch in text for ch in ' &()!^%') else text


def cmd_validate(args) -> int:
    from pathlib import Path

    from . import exporters
    from .store import Project, StoreError

    loose = Path(args.asset)
    reference = Path(args.reference).expanduser().resolve() if args.reference else None
    if reference is not None and not reference.is_file():
        return _fail(f"no such reference picture: {args.reference}", EXIT_NOT_FOUND)
    if loose.is_file() and loose.suffix:
        report = _validate_loose_file(loose, args.expect_genus, reference, args.front, bool(args.flat))
        if isinstance(report, int):
            return report
    else:
        project = Project.find()
        if project is None:
            return _fail("no AssetForge project here; run `assetforge init` first (a loose model file: pass its path)",
                         EXIT_NOT_FOUND, hint="assetforge init . --json")
        try:
            asset = project.asset(args.asset)
            report = exporters.validate_asset(project, asset, expect_genus=args.expect_genus, reference=reference,
                                              front=args.front, flat=args.flat)
        except (StoreError, exporters.ExportError) as exc:
            return _fail(str(exc), EXIT_NOT_FOUND)
    if args.json:
        _emit(report)
    else:
        for item in report["checks"]:
            print(f"{item['status']:<10} {item['id']:<12} {item.get('artifact') or ''}  {item['detail']}")
        print("summary: " + ", ".join(f"{key}={value}" for key, value in report["summary"].items()))
        waiting = report["open_looks"]
        print(report["status"] + (f", {len(waiting)} look{'s' if len(waiting) > 1 else ''} open: {', '.join(waiting)}; "
                                  f"`assetforge look {args.asset}` shows it" if waiting else ""))
    return EXIT_VALIDATION if report["status"] == "FAIL" else 0


def cmd_export(args) -> int:
    from . import exporters
    from .glb import GlbError
    from .store import StoreError

    project = _project()
    try:
        asset = project.asset(args.asset)
        result = exporters.export(project, asset, args.target, dry_run=args.dry_run, namespace=args.namespace or "")
    except StoreError as exc:
        return _fail(str(exc), EXIT_NOT_FOUND)
    except exporters.ExportBlocked as exc:
        return _fail(str(exc), EXIT_VALIDATION, hint=f"assetforge validate {args.asset} --json")
    except exporters.ExportError as exc:
        return _fail(str(exc), EXIT_USAGE)
    except (GlbError, OSError) as exc:
        return _fail(str(exc), EXIT_VALIDATION)
    if args.json:
        _emit(result)
    else:
        print(f"{'dry run: ' if args.dry_run else ''}export {asset.id} -> {args.target}  {result['status']}")
        for item in result["checks"]:
            print(f"  {item['status']:<10} {item['id']:<22} {item['detail']}")
        if result.get("out_dir"):
            print(f"  written to {result['out_dir']}")
        if result.get("open_looks"):
            print(f"  still open: {', '.join(result['open_looks'])}; nobody has judged how it looks or sounds")
    return EXIT_VALIDATION if result["status"] == "FAIL" else 0


# ------------------------------------------------------------------ parser
_PARSER_CLASS = None


def _parser_class():
    """argparse.ArgumentParser whose usage errors answer in JSON when the
    command line holds --json (exit 2 either way). Subparsers inherit it."""
    global _PARSER_CLASS
    if _PARSER_CLASS is None:
        import argparse

        class AssetForgeParser(argparse.ArgumentParser):
            def error(self, message):
                if "--json" in _ARGV:
                    # One envelope on stdout, stderr empty; `next` names the
                    # sub-command's own help (or the closest command to a typo),
                    # never the whole listing.
                    global _JSON
                    _JSON = True
                    # An unknown flag is reported by the top parser: the command before it is what to look up.
                    named = f" {_COMMAND}" if _COMMAND and self.prog == "assetforge" else ""
                    follow = f"{self.prog}{named} --help"
                    import re

                    typo = re.search(r"invalid choice: '([^']*)'", message)
                    choices = next((list(action.choices) for action in self._actions
                                    if isinstance(action, argparse._SubParsersAction)), [])
                    if typo and choices:
                        import difflib

                        close = difflib.get_close_matches(typo.group(1), choices, n=1, cutoff=0.5)
                        follow = (f"{self.prog} {close[0]} --help" if close
                                  else "assetforge brief --json" if self.prog == "assetforge" else follow)
                    self.exit(_fail(f"{self.prog}: {message}", EXIT_USAGE, next_command=follow))
                super().error(message)

        _PARSER_CLASS = AssetForgeParser
    return _PARSER_CLASS


def _profile_ids(project=None) -> list[str]:
    """Export targets: the profile file names, the project's own included. Read without importing the exporters."""
    folders = [Path(__file__).resolve().parent / "data" / "profiles"]
    if project is not None:
        folders.append(project.root / "profiles")
    # The project's Roblox.json replaces the built-in roblox: both would export into one folder on Windows.
    return sorted({path.stem.lower(): path.stem for folder in folders for path in sorted(folder.glob("*.json"))
                   if PROFILE_ID.match(path.stem)}.values())


JSON_HELP = "print JSON; errors become one {\"schema\":1,\"error\":{...}} object on stdout"


def build_parser():
    import argparse

    parser = _parser_class()(
        prog="assetforge", description="AI-assisted asset production, validation and export",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=("agents: start with `assetforge brief --json` (state, ready providers, every recipe, next command),\n"
                "then `assetforge plan \"<goal>\"` or `assetforge probe PATH --json`; self-check `assetforge verify --quick --json`.\n"
                "--json output is compact when piped (ASSETFORGE_PRETTY=1 indents); listings take --full.\n"
                "exit codes: 0 ok, 2 usage, 3 missing, 4 provider unavailable, 5 validation, 6 run failed."))
    parser.add_argument("--version", action="version", version=f"assetforge {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def command(name: str, text: str, func, json_flag: bool = True, parent=None):
        item = (parent or sub).add_parser(name, help=text, description=text)
        if json_flag:
            item.add_argument("--json", action="store_true", help=JSON_HELP)
        if func is not None:
            item.set_defaults(func=func)
        return item

    doctor = command("doctor", "report core, payload, project and provider status, grouped by cause", cmd_doctor)
    doctor.add_argument("--full", action="store_true", help="include every provider's full record (capabilities, details)")

    verify = command("verify", "run every self-check (tables, recipes, dry runs, an end-to-end smoke) and list failures", cmd_verify)
    verify.add_argument("--quick", action="store_true", help="skip provider probes and external tools (about 3 s)")

    caps = command("capabilities", "list implemented and planned capabilities, and every command", cmd_capabilities)
    caps.add_argument("--refresh", action="store_true", help="re-detect providers instead of using the 2-minute discovery cache")
    caps.add_argument("--full", action="store_true", help="every capability's note and provider, and every command's flags")
    prov = command("providers", "detect external providers", cmd_providers)
    prov.add_argument("--refresh", action="store_true", help="re-detect instead of using the 2-minute discovery cache")
    prov.add_argument("--full", action="store_true", help="every provider's full record (capabilities, details, use)")
    plan = command("plan", "route a plain-language request to the recipes and commands that fit (always JSON)", cmd_plan)
    plan.add_argument("request", nargs="+", help='what you want, e.g. "game-ready mesh from a photo"')

    brief = command("brief", "the small cold-start document: state, providers, every recipe in one line, next command", cmd_brief)
    brief.add_argument("--refresh", action="store_true", help="re-detect providers instead of using the 2-minute discovery cache")

    mcp = command("mcp", "run AssetForge's own stdio MCP server (no --json; --print-config prints host snippets)",
                  cmd_mcp, json_flag=False)
    mcp.add_argument("--print-config", action="store_true", help="print MCP host registration snippets and exit")

    bskills = command("blender-skills", "list or route blender-skills workflows", cmd_blender_skills)
    bskills.add_argument("--route", help="a route name; `blender-skills --json` lists them")
    bskills.add_argument("--full", action="store_true", help="every skill's whole record and the full provider record")

    probe = command("probe", "inspect a file or folder and name the recipes that fit (no project needed)", cmd_probe)
    probe.add_argument("path")

    asetup = command("audio-setup", "install or check the local audio runtimes (speech, sfx, kokoro; music-edit changes existing music) with uv", cmd_audio_setup)
    asetup.add_argument("runtime", nargs="*", help="speech, sfx, kokoro, music-edit; default the first three")
    asetup.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    asetup.add_argument("--list", action="store_true", help="show what is installed and its size on disk, without changing anything")
    asetup.add_argument("--sizes", action="store_true", help="with --list: add up what they take on disk (slow)")
    asetup.add_argument("--link", action="store_true",
                        help="replace identical files in the runtimes and the model cache with hardlinks to one copy; nothing is downloaded")

    msetup = command("motion-setup", "install or check the local motion runtimes with uv: kimodo (words to motion), "
                                     "motionbricks (motion between poses)", cmd_motion_setup)
    msetup.add_argument("runtime", nargs="*", help="kimodo, motionbricks; default kimodo")
    msetup.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    msetup.add_argument("--list", action="store_true", help="show what is installed, without changing anything")
    msetup.add_argument("--sizes", action="store_true", help="with --list: add up what they take on disk (slow)")

    mmsetup = command("material-maker-setup", "install the pinned Material Maker (SHA-256 checked) into .tools with its "
                                              "command-line export fix, for the texture-procedural recipe", cmd_material_maker_setup)
    mmsetup.add_argument("--archive", help="use an already downloaded material_maker_<ver>_windows.zip (still SHA-256 checked)")
    mmsetup.add_argument("--list", action="store_true", help="show what is installed, without changing anything")

    tsetup = command("tool-setup", "install a pinned tool (archive checked by SHA-256, or built from a pinned Git commit) into "
                                   "AssetForge's .tools folder: material-maker, gltfpack, terrain3d, godot-mcp", cmd_tool_setup)
    tsetup.add_argument("tool", nargs="?", help="material-maker | gltfpack | terrain3d | godot-mcp (none: list them)")
    tsetup.add_argument("--archive", help="use an already downloaded release zip (still SHA-256 checked)")
    tsetup.add_argument("--list", action="store_true", help="show the pinned tools and what is installed, changing nothing")

    gmcp = command("gimp-mcp", "run gimp-mcp's MCP server on stdio with a headless GIMP behind it "
                               "(register this as the MCP server; no GIMP window needed; a stdio server, so no --json)",
                   cmd_gimp_mcp, json_flag=False)
    gmcp.add_argument("--root", help="a gimp-mcp checkout (default GIMP_MCP_ROOT, else the published package "
                                     "at the installed plug-in's version)")

    aud = command("audio", "edit an audio clip with FFmpeg: info, trim to the hit, keep the first event, seamless loop, muffle, fade (no project needed)",
                  cmd_audio, json_flag=False)
    asub = aud.add_subparsers(dest="op", required=True)
    a = command("info", "codec, sample rate, channels, duration", None, parent=asub)
    a.add_argument("src")
    a = command("trim", "cut the silence before a hit (start just before its transient)", None, parent=asub)
    a.add_argument("src")
    a.add_argument("out")
    a.add_argument("--pre", type=float, default=0.04, help="seconds kept before the transient (default 0.04)")
    a.add_argument("--threshold", type=float, default=-24.0, help="dB below the peak that counts as the transient (default -24)")
    a = command("first-event", "end a one-shot before a second hit that starts after it died away", None, parent=asub)
    a.add_argument("src")
    a.add_argument("out")
    a.add_argument("--fade", type=float, default=0.08, help="fade-out seconds before the cut (default 0.08)")
    a = command("loop", "seamless loop: crossfade the tail into the head", None, parent=asub)
    a.add_argument("src")
    a.add_argument("out")
    a.add_argument("--fade", type=float, default=2.0, help="crossfade seconds (default 2)")
    a.add_argument("--start", type=float, default=0.0)
    a.add_argument("--end", type=float)
    a = command("muffle", "as if heard through sand, a wall or water", None, parent=asub)
    a.add_argument("src")
    a.add_argument("out")
    a.add_argument("--preset", default="sand", help="muffle preset (default sand); an unknown name lists the presets")
    a = command("fade", "fade in and/or out", None, parent=asub)
    a.add_argument("src")
    a.add_argument("out")
    a.add_argument("--in", dest="fade_in", type=float, default=0.0, help="fade-in seconds")
    a.add_argument("--out-fade", dest="fade_out", type=float, default=1.5, help="fade-out seconds (default 1.5)")

    vid = command("video", "edit video with FFmpeg: info, edit, loop, retime, timecode, frames (no project needed)",
                  cmd_video, json_flag=False)
    vsub = vid.add_subparsers(dest="op", required=True)
    v = command("info", "size, fps, duration, codec, pixel format", None, parent=vsub)
    v.add_argument("src")
    v.add_argument("--count-frames", action="store_true", help="decode to count frames exactly")
    v = command("edit", "cut, crop, scale, speed, reverse, boomerang, frame rate; H.264 yuv420p out", None, parent=vsub)
    v.add_argument("src")
    v.add_argument("out")
    v.add_argument("--start", type=float)
    v.add_argument("--end", type=float)
    v.add_argument("--crop", help="W:H:X:Y")
    v.add_argument("--scale", help="WxH; -2 keeps the aspect (1280x-2)")
    v.add_argument("--fps", type=float)
    v.add_argument("--speed", type=float, default=1.0, help="2 = twice as fast (drops audio)")
    v.add_argument("--reverse", action="store_true")
    v.add_argument("--boomerang", action="store_true", help="forward then backward; loops seamlessly")
    v.add_argument("--mute", action="store_true")
    v.add_argument("--crf", type=int, default=18)
    v = command("loop", "seamless loop: crossfade the tail into the head", None, parent=vsub)
    v.add_argument("src")
    v.add_argument("out")
    v.add_argument("--fade", type=float, default=1.0, help="crossfade seconds (default 1)")
    v.add_argument("--start", type=float, default=0.0)
    v.add_argument("--end", type=float)
    v.add_argument("--crf", type=int, default=18)
    v = command("retime", "exact length and frame count, motion-interpolated by default", None, parent=vsub)
    v.add_argument("src")
    v.add_argument("out")
    v.add_argument("--duration", type=float, required=True, help="target seconds")
    v.add_argument("--fps", type=float, default=30.0)
    v.add_argument("--no-smooth", action="store_true", help="repeat/drop frames instead of interpolating")
    v.add_argument("--not-looped", action="store_true", help="the source is not a seamless loop")
    v.add_argument("--crf", type=int, default=18)
    v = command("timecode", "stamp a readable timecode strip into the bottom 24 rows", None, parent=vsub)
    v.add_argument("src")
    v.add_argument("out")
    v.add_argument("--crf", type=int, default=17)
    v = command("timecode-read", "decode the timecode strip of one frame", None, parent=vsub)
    v.add_argument("src")
    v.add_argument("--frame", type=int, default=0)
    v = command("frames", "N evenly spaced frames as PNG (for atlases)", None, parent=vsub)
    v.add_argument("src")
    v.add_argument("out", help="output folder")
    v.add_argument("--count", type=int, default=64)
    v.add_argument("--crop", help="W:H:X:Y")
    v.add_argument("--scale", help="WxH")
    v.add_argument("--gray", action="store_true")

    engine = command("engine-check", "import a GLB into a real engine (Godot 4, Unreal 5 or Unity 6, headless) and load it", cmd_engine_check)
    engine.add_argument("path")
    engine.add_argument("--engine", choices=("godot", "unreal", "unity"), default="godot", help="the engine to launch (Godot 4, Unreal 5 or Unity 6)")
    engine.add_argument("--timeout", type=float, help="seconds for each of the engine's two starts (default: godot 300, unreal 900, unity 1800)")

    eng = command("engines", "installed game engines and their live-MCP routes (read-only; --print-config prints per-agent snippets)", cmd_engines)
    eng.add_argument("--engine", choices=("unreal", "unity", "godot"), help="one engine (default all three)")
    eng.add_argument("--print-config", action="store_true", help="print MCP registration snippets for Claude, Codex, Antigravity, Hermes, Grok, Kimi and generic JSON")
    eng.add_argument("--refresh", action="store_true", help="re-detect providers instead of using the 2-minute discovery cache")

    mp = command("measure-profile", "measure a reference photo into a profile table (half widths per height, metres)",
                 cmd_measure_profile)
    mp.add_argument("image")
    mp.add_argument("--scale", type=float, required=True, help="metres per pixel")
    mp.add_argument("--rows", default="", help="FIRST:LAST image rows of the subject")
    mp.add_argument("--center", type=int, default=None, help="column the widths are measured from")
    mp.add_argument("--mode", choices=("red", "dark", "light", "alpha"), default="red",
                    help="subject pixels: red (r-g above threshold), dark/light (luminance), alpha")
    mp.add_argument("--threshold", type=float, default=40.0)
    mp.add_argument("--step", type=int, default=4, help="measure every Nth row")
    mp.add_argument("--plane", choices=("xz", "yz", "xy"), default="xz", help="xz = front view")
    mp.add_argument("--out", default="", help="write the table here (a JSON file)")

    fid = command("fidelity", "compare a GLB's silhouette with a profile table: IoU and edge error (gate, not eyeballing)",
                  cmd_fidelity)
    fid.add_argument("mesh")
    fid.add_argument("--profile", required=True, help="table from measure-profile (or an object holding \"profile\")")
    fid.add_argument("--plane", choices=("xz", "yz", "xy"), default="")
    fid.add_argument("--cell", type=float, default=0.01, help="grid cell in metres")
    fid.add_argument("--offset-u", type=float, default=0.0, help="profile origin across the plane (metres)")
    fid.add_argument("--offset-v", type=float, default=0.0, help="profile origin up the plane (metres)")
    fid.add_argument("--overlay", default="", help="write a PNG overlay here")

    init = command("init", "create a project", cmd_init)
    init.add_argument("path", nargs="?", default=".")
    init.add_argument("--name")

    rec = command("recipes", "list recipes (`recipes`, `recipes list`) or show one (`recipes ID`, `recipes show ID`)", cmd_recipes)
    rec.add_argument("recipe", nargs="?", help="list, show, or a recipe id")
    rec.add_argument("name", nargs="?", help="the recipe id after `show`")
    rec.add_argument("--search", default="", help="keep only recipes whose id, title, description, steps or params contain every word")
    rec.add_argument("--compact", action="store_true", help="one line per recipe with its parameter names")
    rec.add_argument("--full", action="store_true", help="with --json: every recipe's whole contract instead of one row each")

    guide = command("guide", "print the one guide section about a recipe, a provider or a topic", cmd_guide)
    guide.add_argument("topic")

    run = command("run", "run a recipe", cmd_run)
    run.add_argument("recipe")
    run.add_argument("--input", action="append", default=[], help="path or name=path")
    run.add_argument("--set", action="append", default=[], help="parameter override key=value")
    run.add_argument("--asset", help="asset name override")
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--summary", action="store_true", help="print the compact job view (always JSON) instead of the full record")
    run.add_argument("--detach", action="store_true",
                     help="start the job in its own process and return its id at once (poll with `assetforge status ID --wait`)")
    run.add_argument("--job", metavar="ID", help="run against an existing job record (the detached worker's form; `run --detach` writes it)")

    status = command("status", "show a job", cmd_status)
    status.add_argument("job_id", nargs="?")
    status.add_argument("--last", action="store_true")
    status.add_argument("--wait", type=float, default=0.0, metavar="SECONDS",
                        help="poll until the job finishes or SECONDS pass; exits with the job's exit code once finished")
    status.add_argument("--summary", action="store_true", help="print the compact job view (always JSON) instead of the full record")
    status.add_argument("--tail", type=int, default=0, metavar="N", help="add the last N lines of the job's run log (implies --summary)")

    jobs = command("jobs", "list recent jobs", cmd_jobs)
    jobs.add_argument("--active", action="store_true", help="only jobs that have not finished")
    jobs.add_argument("--limit", type=int, default=20)

    cancel = command("cancel", "stop a running job and the tools it started", cmd_cancel)
    cancel.add_argument("job_id")

    inspect = command("inspect", "show an asset manifest", cmd_inspect)
    inspect.add_argument("asset")

    validate = command("validate", "validate a project asset, or a loose .glb file by path", cmd_validate)
    validate.add_argument("asset")
    validate.add_argument("--expect-genus", type=int, default=None, metavar="N",
                          help="GLB-019 fails when a closed surface has another genus (0 solid prop, 1 ring or portal)")
    validate.add_argument("--reference", metavar="PICTURE", help="the picture the model was made after, for MESH-SIDES (needs eyeproof)")
    validate.add_argument("--front", type=float, default=None, metavar="DEG", help="degrees the model is turned away from +Z, for MESH-SIDES")
    validate.add_argument("--flat", action=argparse.BooleanOptionalAction, default=None,
                          help="the model is meant to have no depth (a card, a decal); remembered on an asset, --no-flat takes it back")

    look = command("look", "make pictures of an asset, a job's result or any image, model, sound or clip", cmd_look)
    look.add_argument("target", nargs="*", help="asset id, job id or file path (several: one after another)")
    look.add_argument("--last", action="store_true", help="the newest job's asset")
    look.add_argument("--out", help="folder for the pictures (default: the asset's previews/look; a loose file: the project or temp folder)")
    look.add_argument("--size", type=int, default=1568, help="longest side of a sheet in pixels (default 1568)")
    look.add_argument("--views", default="", help="model views (default round,wire): round is front, front-right, right, back-right, back, "
                      "back-left, left, front-left, top and bottom; also q34, side, q34back, closeup, wire or AZIMUTH:ELEVATION in degrees")
    look.add_argument("--reference", metavar="PICTURE", help="the picture the model was made after, laid beside the side it shows "
                      "(an image-to-3D asset knows its own)")
    look.add_argument("--reference-view", default="", metavar="VIEW", help="the side the reference shows (default front)")
    look.add_argument("--animations", default="", help="all (default), none, or a comma list of clip names")
    look.add_argument("--frames", type=int, default=0, help="moments per animation (default 8) or per clip (default 12)")
    look.add_argument("--engine", choices=("auto", "eevee", "cycles"), default="auto", help="renderer for models")
    look.add_argument("--timeout", type=float, default=0, help="seconds per model render (default 1800)")

    rev = command("review", "list the look and listen checks a run left open, or answer them with a verdict", cmd_review)
    rev.add_argument("target", nargs="?", help="asset id or job id (none: every asset still waiting)")
    rev.add_argument("--last", action="store_true", help="the newest job's asset")
    rev.add_argument("--verdict", choices=("pass", "fail"), help="what the look or listen found")
    rev.add_argument("--by", default="", help="who judged: a person, or the model that opened the pictures")
    rev.add_argument("--note", default="", help="what was seen or heard")
    rev.add_argument("--check", action="append", default=[], metavar="ID",
                     help="answer this NOT_TESTED check only (repeatable; default: every open look and listen check)")

    export = command("export", "package an asset for an engine", cmd_export)
    export.add_argument("asset")
    export.add_argument("--target", required=True, help=f"{', '.join(_profile_ids())}, or the project's own profiles/<name>.json")
    export.add_argument("--dry-run", action="store_true")
    export.add_argument("--namespace", help="minecraft target: the mod or resource-pack namespace for sounds.json")
    return parser


def command_list(parser=None) -> list[dict]:
    """Every command and sub-command with its help and flags, read from the
    parser itself so the list is never kept by hand."""
    import argparse

    parser = parser or build_parser()
    found: list[dict] = []

    def walk(node, prefix: str) -> None:
        for action in node._actions:
            if not isinstance(action, argparse._SubParsersAction):
                continue
            helps = {choice.dest: choice.help for choice in action._choices_actions}
            for name, child in action.choices.items():
                full = f"{prefix}{name}"
                found.append({
                    "name": full,
                    "help": helps.get(name) or "",
                    "flags": [flag for item in child._actions for flag in item.option_strings if flag not in ("-h", "--help")],
                    "args": [item.dest for item in child._actions
                             if not item.option_strings and not isinstance(item, argparse._SubParsersAction)],
                })
                walk(child, full + " ")

    walk(parser, "")
    return found


def _recipe_help(args) -> str | None:
    """What answers a rejected `run`: the contract of the recipe asked for (or the one it was a typo of),
    else the list. None for every other command."""
    import difflib

    from . import recipes as recipe_lib

    if getattr(args, "command", None) != "run":
        return None
    names = list(recipe_lib.load_all(_soft_project()[0], []))
    meant = args.recipe if args.recipe in names else next(iter(difflib.get_close_matches(args.recipe, names, n=1)), None)
    return f"assetforge recipes show {meant} --json" if meant else "assetforge recipes --json"


def main(argv=None) -> int:
    global _JSON, _ARGV, _COMMAND
    _ARGV = list(sys.argv[1:] if argv is None else argv)
    # Set early so an error before parsing finishes can still answer in JSON.
    _JSON = "--json" in _ARGV
    parser = build_parser()
    known = next((action.choices for action in parser._actions if hasattr(action, "choices") and isinstance(action.choices, dict)), {})
    _COMMAND = next((word for word in _ARGV if word in known), "")
    args = parser.parse_args(_ARGV)
    _JSON = bool(getattr(args, "json", False))
    _COMMAND = " ".join(str(part) for part in (getattr(args, "command", None), getattr(args, "op", None)) if part)
    if _JSON:
        # Library code that would print a notice (the GPU wait) records it instead:
        # a successful --json command keeps stderr empty.
        os.environ["ASSETFORGE_JSON"] = "1"

    from . import providers
    from .recipes import RecipeError
    from .store import StoreError

    try:
        with providers.snapshot():
            return int(args.func(args))
    except RecipeError as exc:
        return _fail(str(exc), EXIT_USAGE, next_command=_recipe_help(args))
    except StoreError as exc:
        return _fail(str(exc), EXIT_NOT_FOUND)
    except KeyboardInterrupt:
        return _fail("cancelled", EXIT_RUN)
    except Exception as exc:  # noqa: BLE001 - the last line of defence: an error object, not a traceback
        if os.environ.get("ASSETFORGE_DEBUG") == "1":
            import traceback

            traceback.print_exc()
        return _fail(f"unexpected {type(exc).__name__}: {exc}", EXIT_RUN,
                     hint="set ASSETFORGE_DEBUG=1 for the traceback")


if __name__ == "__main__":
    raise SystemExit(main())
