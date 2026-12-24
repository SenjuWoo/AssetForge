"""`blender.script`: the caller's own Blender Python, run as a tracked job.

The recipes cover known work. This one has no ceiling: whatever bpy can build, a
person or a model can write, and the result still gets a job record, checks, a
look and an export like any other asset.

The script is code with the rights of the user who runs it, exactly like
starting Blender with it by hand. It is therefore never part of a recipe file:
only an explicit `--input script=FILE` names it, and ASSETFORGE_ALLOW_SCRIPTS=0
switches the step off for a machine or a host that must not run it.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .. import adapters, audio
from ..recipes import RecipeError
from ..util import run, safe_name, write_text
from .base import Context, RunFailed, _gpu_render_turn, _provider
from .glb import check_sides, record_checks

ROLES = ("mesh", "texture", "image", "preview", "audio", "video", "data", "source", "report")
BY_SUFFIX = {".glb": "mesh", ".blend": "source", ".wav": "audio", ".ogg": "audio", ".mp3": "audio", ".flac": "audio",
             ".opus": "audio", ".m4a": "audio", ".mp4": "video", ".webm": "video", ".mov": "video", ".mkv": "video",
             ".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image", ".gif": "image", ".json": "report"}


def allowed() -> bool:
    return os.environ.get("ASSETFORGE_ALLOW_SCRIPTS", "1").strip().lower() not in ("0", "false", "no", "off")


def check_params(params: dict) -> dict:
    """The `args` object. Raised before a job exists: a switched-off step, or args that are not a JSON object."""
    if not allowed():
        raise RecipeError("running scripts is switched off here (ASSETFORGE_ALLOW_SCRIPTS=0)")
    raw = str(params.get("args") or "").strip() or "{}"
    try:
        found = json.loads(raw)
    except ValueError as exc:
        raise RecipeError(f"args must be a JSON object, e.g. {{\"height\": 1.8}}: {exc}") from None
    if not isinstance(found, dict):
        raise RecipeError("args must be a JSON object, e.g. {\"height\": 1.8}")
    return found


def _own_file(ctx: Context, name: str) -> Path:
    """Where AssetForge writes its own record: never over a file of that name the script made."""
    path = ctx.asset.path("outputs", name)
    while path.exists():
        path = path.with_name(f"assetforge-{path.name}")
    return path


def _command(provider: dict, ctx: Context, script: Path, source: Path | None, out: Path, args: dict) -> list[str]:
    command = [provider["path"], "-b"]
    user = str(ctx.params.get("startup") or "factory") == "user"
    if not user:
        command.append("--factory-startup")
    if source is not None and source.suffix.lower() == ".blend":
        command.append(str(source))
        source = None
    if source is not None and source.suffix.lower() not in adapters.BLEND_IMPORTS:
        raise RunFailed(f"{source.suffix or 'this file'} is not a model Blender can open here; "
                        f"use .blend or {', '.join(adapters.BLEND_IMPORTS)}")
    others = {name: str(path) for name, path in {**ctx.inputs, **ctx.copied}.items() if name not in ("script", "model")}
    command += ["--python", str(Path(adapters.__file__).resolve().parent / "data" / "blender" / "run_script.py"), "--",
                f"--script={script}", f"--out-dir={out}", f"--name={safe_name(ctx.asset.manifest['name'])}",
                f"--params={json.dumps(args)}", f"--inputs={json.dumps(others)}",
                f"--export={ctx.params.get('export') or 'auto'}"]
    return command + ([f"--input={source}"] if source is not None else [])


def _blender_script(ctx: Context) -> dict:
    args = check_params(ctx.params)
    provider = _provider(ctx, "blender")
    script = ctx.input("script")
    source = ctx.copied.get("model")
    out = ctx.asset.path("outputs")
    timeout = float(ctx.params.get("timeout") or 3600)
    # A user-profile Blender keeps its own extensions; every other run is isolated from them.
    env = {"BLENDER_USER_EXTENSIONS": None} if str(ctx.params.get("startup") or "") == "user" else None
    try:
        with _gpu_render_turn(bool(ctx.params.get("gpu", False))):
            done = run(_command(provider, ctx, script, source, out, args), timeout=timeout,
                       cwd=Path(tempfile.gettempdir()), env=env, end_tree=True)
    except audio.AudioError as exc:
        raise RunFailed(str(exc)) from exc
    printed = done.get("stdout") or ""
    log = _own_file(ctx, "script.log")
    write_text(log, printed + ("\n--- stderr ---\n" + done["stderr"] if done.get("stderr") else ""))
    ctx.artifact(log, "report", "script-log")
    if done.get("timed_out"):
        raise RunFailed(f"the script ran past {timeout:g} s (raise `timeout`); its output so far is in {log.name}")
    report = next((line[len("AFSCRIPT "):] for line in reversed(printed.splitlines()) if line.startswith("AFSCRIPT ")), "")
    try:
        result = json.loads(report)
    except ValueError:
        tail = (done.get("stderr") or printed or done.get("error") or "")[-1200:]
        raise RunFailed(f"Blender ended (exit {done.get('returncode')}) before the script finished: {tail}") from None
    if not result.get("ok"):
        raise RunFailed(f"the script failed: {result.get('error')}\n{result.get('traceback', '')}")
    return _collect(ctx, out, result)


def _collect(ctx: Context, out: Path, result: dict) -> dict:
    """Record what the script wrote, by the role it gave each file or the file's type."""
    files = list(result["files"])
    checks, primary = record_files(ctx, out, files, result.get("roles") or {}, result.get("primary") or result.get("exported") or "",
                                   "the script finished but left nothing: no geometry in the scene and no file in AF.out")
    ctx.report(_own_file(ctx, "script.json").name, {key: result.get(key) for key in ("report", "files", "exported", "seconds", "blender")})
    ctx.validation.append({"artifact": primary or files[0], "id": "SCRIPT-VISUAL", "status": "NOT_TESTED",
                           "detail": "a script made this; `assetforge look` shows it, `assetforge review` records the judgement"})
    status = "FAIL" if "FAIL" in checks else "WARNING" if "WARNING" in checks else "PASS"
    return {"status": status, "detail": f"{len(files)} file(s) in {result.get('seconds')} s"
                                        + (f"; result {primary}" if primary else "")
                                        + ("; a GLB fails its structural checks" if status == "FAIL" else "")}


def record_files(ctx: Context, out: Path, files: list[str], given: dict, primary: str, nothing: str) -> tuple[list[str], str]:
    """Files of any kind a tool left in `out`, as artifacts with primaries. Returns the status of every GLB check and
    the name of the result. `given` holds roles the maker chose; every other file goes by its type."""
    roles = {}
    for name in files:
        role = given.get(name) or BY_SUFFIX.get(Path(name).suffix.lower(), "source")
        if role not in ROLES:
            raise RunFailed(f"AF.role gave {name} the role {role!r}; roles are {', '.join(ROLES)}")
        roles[name] = role
    meshes = [name for name in files if roles[name] == "mesh"]
    if meshes:
        # A picture beside a model is a render of it unless its maker says it is a texture.
        roles.update({name: "preview" for name in files if roles[name] == "image" and name not in given})
    if not any(role in ("mesh", "image", "texture", "audio", "video") for role in roles.values()):
        raise RunFailed(nothing)
    checks = []
    for name in files:
        ctx.artifact(out / name, roles[name], name, save=False)
        if roles[name] == "mesh" and name.lower().endswith(".glb"):
            checks.append(record_checks(ctx, out / name)["status"])
            check_sides(ctx, out / name, checks[-1])
    primary = primary or (max(meshes, key=lambda name: (out / name).stat().st_size) if meshes else "")
    for kind, wanted in (("mesh", ("mesh",)), ("image", ("texture", "image")), ("audio", ("audio",)), ("video", ("video",))):
        chosen = primary if primary and roles.get(primary) in wanted else next(
            (name for name in files if roles[name] in wanted), "")
        if chosen:
            ctx.asset.set_primary(kind, out / chosen)
            if kind == "mesh":
                ctx.outputs["mesh"] = out / chosen
    return checks, primary
