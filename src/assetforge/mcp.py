"""AssetForge's own MCP server (stdio), standard library only.

One implementation, two entry points: `assetforge mcp` and the repo-root
`forge_mcp.py` bridge both call `serve()` here, so the tool surface can never
drift between them. Tools shell out to the CLI (never a shell string) in a
project folder, so a tool call, a terminal command and a script all run the
same code with the same exit codes; the server only adds shaping: compact
answers, a bounded wait for recipes, and the handshake.

Protocol: modern clients (2026-07-28, stateless, `server/discover`, a
`protocolVersion` in each request's `_meta`) and legacy clients
(`initialize` handshake, 2024-11-05 .. 2025-11-25) are both served. Requests
run on a small thread pool so a recipe that takes minutes does not block a
`ping`; at EOF the server drains in-flight calls before exiting, so a client
that closes stdin right after asking still gets its answers.

stdout is the protocol channel: nothing may print there. Diagnostics go to
stderr, and the CLI subprocesses run with ASSETFORGE_JSON=1 so they keep
their own stderr quiet as well.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import io
import json
import math
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SERVER_VERSION = "1.4.0"  # bridge version; bump when tools or protocol handling change
T = "assetforge"
OUTPUT_LIMIT = 60_000
MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
SUPPORTED = (MODERN, *LEGACY)
DEFAULT_WAIT = 20.0  # what a call waits when it does not say; a caller that knows its host's timeout may ask for more
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
AUDIO_TYPES = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".flac": "audio/flac"}

INSTRUCTIONS = (
    "AssetForge makes game assets (images, GLB meshes, textures, sprites, audio, motion) as jobs in a project folder.\n"
    "Start with assetforge_brief (state, providers, every recipe in one line, next command), or assetforge_plan(request) "
    "to route a plain-language ask. assetforge_probe(path) names the recipes that fit a file you already have.\n"
    "assetforge_look returns pictures you can see: of an asset, or of any image, model (views, wireframe, animation strips), "
    "sound (waveform, spectrogram) or clip. assetforge_review records what you saw; without it a look check stays open.\n"
    "assetforge_blender_script runs bpy code you write as a job, for anything no recipe covers.\n"
    "assetforge_run_recipe runs in the background and returns when the job finishes or wait_s passes; poll with "
    "assetforge_job. Pass project=<folder> to work in one (created with init when missing); otherwise the server's "
    "ASSETFORGE_PROJECT folder, else the folder the server started in.\n"
    "assetforge_engines lists installed game engines and prints the MCP registration snippet for each agent host "
    "(Unreal 5.9's built-in Unreal MCP, Unity's own `unity mcp`, godot-mcp); it is read-only and registers nothing.\n"
    "assetforge_run([\"engine-check\", \"<file.glb>\", \"--engine\", \"godot|unreal|unity\"]) imports a GLB into the real engine and loads it.\n"
    "assetforge_run(args) is the escape hatch for every other CLI command. Results are JSON with ok and exit_code; "
    "exit 5 means the work finished but failed a check, not that the call broke."
)


def _python() -> str:
    """The interpreter for CLI subprocesses: this process's own, so an installed
    server and the CLI it spawns are the same installation."""
    return sys.executable


def _root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def _version() -> str:
    try:
        from . import __version__

        return __version__
    except Exception:  # noqa: BLE001 - a source checkout run by path still answers
        return "unknown"


def _project_dir(args: dict, create: bool = False) -> tuple[Path, dict | None]:
    """The folder a tool call works in: its `project` argument, else
    ASSETFORGE_PROJECT, else the server's working directory. With `create`, a
    named folder that is not a project yet is made and initialised (the caller asked
    for that folder by name, so making it a project is what they meant)."""
    named = str(args.get("project") or "").strip()
    if named:
        folder = Path(named).expanduser().resolve()
    elif os.environ.get("ASSETFORGE_PROJECT"):
        folder = Path(os.environ["ASSETFORGE_PROJECT"]).expanduser().resolve()
    else:
        folder = Path.cwd()
    if not folder.is_dir() and not (create and named and folder.parent.is_dir()):
        # A typo high up in the path must not grow a tree of folders.
        return folder, {"ok": False, "exit_code": 3, "error": f"no such folder: {folder}",
                        "fix": "name an existing folder, or a new one inside an existing folder with assetforge_run_recipe, which creates it"}
    if create and named and not (folder / "assetforge.json").is_file():
        init = run_cli(["init", str(folder)], cwd=_root())
        if not init.get("ok"):
            return folder, init
    return folder, None


def run_cli(args: list[str], cwd: Path | None = None, timeout: float = 300, extra_env: dict | None = None) -> dict:
    """Run the CLI with argv (never a shell string) and return one result object."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8", NO_COLOR="1", ASSETFORGE_JSON="1", **(extra_env or {}))
    cmd = [_python(), "-P", "-m", "assetforge", *[str(a) for a in args]]
    try:
        proc = subprocess.run(cmd, cwd=str(cwd or Path.cwd()), env=env, capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        code, out, err = proc.returncode, proc.stdout.decode("utf-8", "replace"), proc.stderr.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or b"").decode("utf-8", "replace")
        return {"ok": False, "exit_code": None, "error": f"timed out after {timeout:g}s", "stdout": out[-4000:]}
    except OSError as exc:
        return {"ok": False, "exit_code": None, "error": f"could not start the CLI: {exc}", "command": cmd}
    res: dict = {"ok": code == 0, "exit_code": code}
    text = out.strip()
    if text:
        try:
            res["data"] = json.loads(text)
        except ValueError:
            res["text"] = text
    if err.strip():
        res["stderr"] = err.strip()[-4000:]
    blob = json.dumps(res, ensure_ascii=False)
    if len(blob) > OUTPUT_LIMIT:
        res = {"ok": code == 0, "exit_code": code, "truncated": True,
               "note": f"output was {len(blob)} chars; narrow the call (a sub-command, a filter flag or a --help)",
               "head": (text or "")[:OUTPUT_LIMIT - 2000]}
        if err.strip():
            res["stderr"] = err.strip()[-1500:]
    return res


def _with_project(args: dict, argv: list[str], timeout: float = 300) -> dict:
    folder, problem = _project_dir(args)
    if problem is not None:
        return problem
    return run_cli(argv, cwd=folder, timeout=timeout)


def _wait_of(args: dict, default: float = DEFAULT_WAIT) -> float:
    try:
        wait = float(args.get("wait_s") if args.get("wait_s") is not None else default)
    except (TypeError, ValueError):
        wait = default
    return max(0.0, wait) if math.isfinite(wait) else default


def _megabytes(args: dict) -> float:
    """max_mb, or its default when it is missing or not a number."""
    try:
        value = float(args.get("max_mb") or 12)
    except (TypeError, ValueError):
        return 12.0
    return value if value > 0 else 12.0


def _set_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return json.dumps(value)
    return str(value)


# --- tools ------------------------------------------------------------------

def tool_plan(a: dict) -> dict:
    req = str(a.get("request") or "").strip()
    if not req:
        return {"ok": False, "error": 'request is required, e.g. plan(request="make a new weapon mod")'}
    return _with_project(a, ["plan", req], timeout=120)


def tool_brief(a: dict) -> dict:
    return _with_project(a, ["brief", "--json"], timeout=180)


def tool_capabilities(a: dict) -> dict:
    cmd = str(a.get("command") or "").strip()
    if a.get("full"):
        return _with_project(a, ["capabilities", "--json", "--full"], timeout=120)
    if cmd:
        return _with_project(a, [*cmd.split(), "--help"], timeout=60)
    result = _with_project(a, ["brief", "--json"], timeout=180)
    data = result.get("data") or {}
    commands = data.get("commands") or {}
    if commands:
        return {"ok": True, "exit_code": result.get("exit_code"), "commands": commands,
                "next": "capabilities(command=...) for one command's options; run(args=[...]) to call it"}
    return result


def tool_doctor(a: dict) -> dict:
    return _with_project(a, ["doctor", "--json"], timeout=300)


def tool_probe(a: dict) -> dict:
    path = str(a.get("path") or "").strip()
    if not path:
        return {"ok": False, "error": "path is required (a file or folder to inspect)"}
    return _with_project(a, ["probe", path, "--json"], timeout=180)


def tool_recipe(a: dict) -> dict:
    recipe_id = str(a.get("id") or "").strip()
    search = str(a.get("search") or "").strip()
    if recipe_id:
        return _with_project(a, ["recipes", "show", recipe_id, "--json"], timeout=120)
    if search:
        return _with_project(a, ["recipes", "--search", search, "--compact", "--json"], timeout=120)
    return _with_project(a, ["recipes", "--compact", "--json"], timeout=120)


def tool_run_recipe(a: dict) -> dict:
    """Start a recipe detached and wait a bounded time for it. Polling with
    assetforge_job afterwards is the normal path for anything slow."""
    recipe = str(a.get("recipe") or "").strip()
    if not recipe:
        return {"ok": False, "error": "recipe is required (assetforge_recipe lists them)"}
    folder, problem = _project_dir(a, create=True)
    if problem is not None:
        return problem
    # Code goes through assetforge_blender_script, which a host can ask about on its own: an "always allow"
    # given to this tool never came to mean "run any script".
    if recipe == "blender-script":
        return {"ok": False, "error": "run scripts with assetforge_blender_script (code or path), not run_recipe"}
    return _start(a, folder, recipe, {"ASSETFORGE_ALLOW_SCRIPTS": "0"})


def _start(a: dict, folder: Path, recipe: str, extra_env: dict | None = None) -> dict:
    argv = ["run", recipe, "--detach", "--json"]
    inputs = a.get("inputs")
    if isinstance(inputs, str):
        argv += ["--input", inputs]
    elif isinstance(inputs, dict):
        for name, path in inputs.items():
            argv += ["--input", f"{name}={path}"]
    params = a.get("params") if isinstance(a.get("params"), dict) else {}
    for key, value in params.items():
        argv += ["--set", f"{key}={_set_value(value)}"]
    if a.get("asset"):
        argv += ["--asset", str(a["asset"])]
    started = run_cli(argv, cwd=folder, timeout=180, extra_env=extra_env)
    job = ((started.get("data") or {}).get("job") or {})
    job_id = job.get("id")
    if not job_id:
        return started
    wait = _wait_of(a)
    if wait <= 0 or job.get("done"):
        return {"ok": started.get("ok", False), "exit_code": started.get("exit_code"),
                "job": job, "project": str(folder)}
    polled = run_cli(["status", job_id, "--summary", "--wait", str(wait)], cwd=folder, timeout=wait + 60)
    view = polled.get("data") or job
    # A job still running when the wait ran out is a successful call with a
    # running answer, not a failure; a finished job reports its exit code.
    return {"ok": not view.get("done") or view.get("exit_code") in (0, None),
            "exit_code": view.get("exit_code"), "job": view, "project": str(folder),
            **({"stderr": polled["stderr"]} if polled.get("stderr") else {})}


def tool_job(a: dict) -> dict:
    job_id = str(a.get("id") or "").strip()
    argv = ["status"]
    if job_id:
        argv.append(job_id)
    else:
        argv.append("--last")
    argv += ["--summary"]
    wait = _wait_of(a, default=0.0)
    if wait:
        argv += ["--wait", str(wait)]
    if a.get("tail"):
        argv += ["--tail", str(int(a["tail"]))]
    return _with_project(a, argv, timeout=wait + 120)


def tool_blender_script(a: dict) -> dict:
    """Write the code to the project and run it through the blender-script recipe."""
    code, path = str(a.get("code") or ""), str(a.get("path") or "").strip()
    if bool(code.strip()) == bool(path):
        return {"ok": False, "error": "give code (Python source for Blender) or path (a script file), one of them"}
    folder, problem = _project_dir(a, create=True)
    if problem is not None:
        return problem
    if not (folder / "assetforge.json").is_file():
        return {"ok": False, "error": f"{folder} is not an AssetForge project; pass project=<folder>"}
    if code.strip():
        name = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in str(a.get("asset") or "script"))[:48] or "script"
        # Kept beside the jobs, named by content: the job record can always say which code made an asset.
        target = folder / ".assetforge" / "scripts" / f"{name}-{hashlib.sha256(code.encode('utf-8')).hexdigest()[:10]}.py"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(code, encoding="utf-8", newline="\n")
        path = str(target)
    params = {key: a[key] for key in ("export", "startup", "gpu", "timeout") if a.get(key) is not None}
    if a.get("args") is not None:
        params["args"] = a["args"] if isinstance(a["args"], str) else json.dumps(a["args"])
    inputs = {"script": path, **({"model": str(a["model"])} if a.get("model") else {}),
              **({"reference": str(a["reference"])} if a.get("reference") else {})}
    return _start({**a, "inputs": inputs, "params": params}, folder, "blender-script")


def _media(paths: list[str], types: dict, kind: str, limit: float) -> tuple[list[dict], list[str]]:
    """Content blocks for files, and which ones were left out because the answer would pass `limit` megabytes."""
    blocks, left, used = [], [], 0
    for path in paths:
        file = Path(path)
        mime = types.get(file.suffix.lower())
        try:
            size = file.stat().st_size
            if mime is None or used + size > limit * 1_000_000:
                left.append(path)
                continue
            data = file.read_bytes()
        except OSError:
            left.append(path)
            continue
        used += size
        blocks.append({"type": kind, "data": base64.b64encode(data).decode("ascii"), "mimeType": mime})
    return blocks, left


def _seen(path: str, side: int, folder: Path) -> str:
    """A picture as a JPEG no larger than `side`: what a vision model reads, at a tenth of a PNG's bytes."""
    try:
        from PIL import Image

        with Image.open(path) as opened:
            if max(opened.size) <= side and Path(path).stat().st_size < 400_000 and Path(path).suffix.lower() in IMAGE_TYPES:
                return path
            shown = opened.convert("RGB")
        shown.thumbnail((side, side), Image.LANCZOS)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{Path(path).stem}-{hashlib.sha256(path.encode('utf-8')).hexdigest()[:8]}.jpg"
        shown.save(target, quality=92)
        return str(target)
    except Exception:  # noqa: BLE001 - the original is still an answer
        return path


def tool_look(a: dict) -> dict:
    """Pictures as image content, so the model that called sees them instead of a path."""
    target = a.get("target")
    targets = [str(item) for item in target] if isinstance(target, list) else [str(target)] if target else []
    argv = ["look", *targets, "--json"] + ([] if targets else ["--last"])
    for key in ("views", "animations", "engine", "size", "frames", "reference", "reference_view"):
        if a.get(key):
            argv += [f"--{key.replace('_', '-')}", str(a[key])]
    result = _with_project(a, argv, timeout=3600)
    data = result.get("data")
    if not result.get("ok") or not isinstance(data, dict):
        return result
    folder, _ = _project_dir(a)
    chosen = [*data.get("pictures", []), *([] if a.get("previews") is False else data.get("previews", []))]
    side = int(a.get("size") or 1568)
    unsent: list[str] = []
    if a.get("images") is not False:
        import tempfile

        shrunk = Path(tempfile.gettempdir()) / "assetforge-look" / "sent"
        sent, left = _media([_seen(item["path"], side, shrunk) for item in chosen], IMAGE_TYPES, "image",
                            _megabytes(a))
        result["_content"] = sent
        unsent += left
    if a.get("audio"):
        sounds = [item["file"] for item in data.get("files", []) if item.get("kind") == "audio"]
        sent, left = _media(sounds, AUDIO_TYPES, "audio", _megabytes(a))
        result["_content"] = [*result.get("_content", []), *sent]
        unsent += left
    if unsent:
        result["not_sent"] = {"files": unsent, "why": "past max_mb; look at one target, or raise max_mb"}
    return result


def tool_review(a: dict) -> dict:
    argv = ["review", *([str(a["target"])] if a.get("target") else ["--last"] if a.get("verdict") else []), "--json"]
    for key in ("verdict", "by", "note"):
        if a.get(key):
            argv.append(f"--{key}={a[key]}")  # one word, so a note may start with a dash
    checks = a.get("checks") or []
    for check in [checks] if isinstance(checks, str) else checks:
        argv += ["--check", str(check)]
    return _with_project(a, argv, timeout=600)


def tool_cancel(a: dict) -> dict:
    job_id = str(a.get("id") or "").strip()
    if not job_id:
        return {"ok": False, "error": "id is required (the job to stop)"}
    return _with_project(a, ["cancel", job_id, "--json"], timeout=180)


def tool_validate(a: dict) -> dict:
    asset = str(a.get("asset") or "").strip()
    if not asset:
        return {"ok": False, "error": "asset is required (an asset id, or a loose .glb path)"}
    argv = ["validate", asset, "--json"]
    if a.get("expect_genus") is not None:
        argv += ["--expect-genus", str(a["expect_genus"])]
    if a.get("reference"):
        argv += ["--reference", str(a["reference"])]
    if a.get("front") is not None:
        argv.append(f"--front={a['front']}")
    if a.get("flat") is not None:
        argv.append("--flat" if a["flat"] else "--no-flat")
    return _with_project(a, argv, timeout=1800)


def tool_export(a: dict) -> dict:
    asset = str(a.get("asset") or "").strip()
    target = str(a.get("target") or "").strip()
    if not asset or not target:
        return {"ok": False, "error": "asset and target are required (assetforge_brief lists the targets)"}
    argv = ["export", asset, "--target", target, "--json"]
    if a.get("dry_run"):
        argv.append("--dry-run")
    if a.get("namespace"):
        argv += ["--namespace", str(a["namespace"])]
    return _with_project(a, argv, timeout=600)


def tool_engines(a: dict) -> dict:
    engine = str(a.get("engine") or "").strip().lower()
    argv = ["engines", "--json"]
    if engine:
        argv += ["--engine", engine]
    if a.get("print_config"):
        argv.append("--print-config")
    return _with_project(a, argv, timeout=120)


def _engine_check_limits(args: list[str], timeout: float | None) -> tuple[list[str], float]:
    """engine-check starts its engine twice and has to end by itself: one that is killed leaves its project behind and
    cannot say NOT_TESTED. So the call lasts as long as both starts may, or each start gets its share of `timeout`."""
    from .adapters import ENGINE_TIMEOUTS

    options = argparse.ArgumentParser(add_help=False)
    options.add_argument("--engine", choices=tuple(ENGINE_TIMEOUTS), default="godot")
    options.add_argument("--timeout", type=float)
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            asked = options.parse_known_args(args)[0]
    except SystemExit:
        return args, timeout or 900  # the command itself says what is wrong
    each = asked.timeout or ENGINE_TIMEOUTS[asked.engine]
    if timeout:
        each = min(each, (timeout - min(60, timeout / 4)) / 2)
    return [*args, "--timeout", f"{each:g}"], timeout or 2 * each + 60


def tool_run(a: dict) -> dict:
    args = a.get("args")
    if isinstance(args, str):
        args = [args]
    if not isinstance(args, list) or not args:
        return {"ok": False, "error": 'args must be a non-empty list of CLI arguments, e.g. run(args=["doctor"])'}
    args = [str(x) for x in args]
    timeout = max(5.0, float(a["timeout_s"])) if a.get("timeout_s") else None
    if "engine-check" in args:
        args, timeout = _engine_check_limits(args, timeout)
    return _with_project(a, args, timeout=timeout or 900)


def _annotations(read_only: bool, destructive: bool = False) -> dict:
    return {"readOnlyHint": read_only, "destructiveHint": destructive, "openWorldHint": False}


PROJECT_PROP = {"project": {"type": "string",
                            "description": "Project folder (with assetforge.json). Default: ASSETFORGE_PROJECT, else the server folder."}}

TOOLS = {
    "plan": (tool_plan, {
        "title": "Plan a task",
        "description": "Route a plain-language request through AssetForge: the recipes and commands that fit, ranked. Call this first for a new task.",
        "inputSchema": {"type": "object", "properties": {
            "request": {"type": "string", "description": "What you want to make or fix, in plain words"}, **PROJECT_PROP},
            "required": ["request"]},
        "annotations": _annotations(True)}),
    "brief": (tool_brief, {
        "title": "Cold-start brief",
        "description": "One small document: tool state, which providers are ready, every recipe in one line (ready or what it needs), commands, targets, exit codes and the next step. Call this first in a new session.",
        "inputSchema": {"type": "object", "properties": {**PROJECT_PROP}},
        "annotations": _annotations(True)}),
    "capabilities": (tool_capabilities, {
        "title": "List commands",
        "description": "List AssetForge commands (compact, from brief). With command=\"<name>\", that command's options. full=true returns the complete generated listing (large).",
        "inputSchema": {"type": "object", "properties": {
            "command": {"type": "string"}, "full": {"type": "boolean"}, **PROJECT_PROP}},
        "annotations": _annotations(True)}),
    "doctor": (tool_doctor, {
        "title": "Health check",
        "description": "Health report: toolchain, payload, project and every provider, each failure with its fix. Run after installing or moving a tool.",
        "inputSchema": {"type": "object", "properties": {**PROJECT_PROP}},
        "annotations": _annotations(True)}),
    "probe": (tool_probe, {
        "title": "Inspect a file",
        "description": "Inspect a file or folder (no project needed) and name the recipes that fit it, with structural findings.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "File or folder to inspect"}, **PROJECT_PROP},
            "required": ["path"]},
        "annotations": _annotations(True)}),
    "recipe": (tool_recipe, {
        "title": "Find or read a recipe",
        "description": "No arguments: every recipe in one line. id: one recipe's full contract (inputs, params, steps). search: filter by words (every word must match).",
        "inputSchema": {"type": "object", "properties": {
            "id": {"type": "string"}, "search": {"type": "string"}, **PROJECT_PROP}},
        "annotations": _annotations(True)}),
    "run_recipe": (tool_run_recipe, {
        "title": "Run a recipe",
        "description": "Start a recipe as a background job in the project and wait up to wait_s (default 20) for it. Returns the compact job view; poll assetforge_job afterwards. A named project folder that is not a project yet is initialised first.",
        "inputSchema": {"type": "object", "properties": {
            "recipe": {"type": "string", "description": "Recipe id, e.g. mesh-gameready"},
            "inputs": {"type": ["string", "object"], "description": "A path for the main input, or {name: path} for named inputs (relative to project)"},
            "params": {"type": "object", "description": "Parameter overrides, e.g. {\"tris\": 20000}"},
            "asset": {"type": "string", "description": "Asset name override"},
            "wait_s": {"type": "number", "description": "Seconds to wait for completion before returning (default 20; stay under your host's own tool timeout)"},
            **PROJECT_PROP},
            "required": ["recipe"]},
        "annotations": _annotations(False)}),
    "job": (tool_job, {
        "title": "Job status",
        "description": "A job's compact view: status, current step, steps, error, outputs. id omitted means the latest job. wait_s polls up to that long; tail adds run-log lines.",
        "inputSchema": {"type": "object", "properties": {
            "id": {"type": "string"}, "wait_s": {"type": "number"}, "tail": {"type": "integer"}, **PROJECT_PROP}},
        "annotations": _annotations(True)}),
    "look": (tool_look, {
        "title": "Look at a result",
        "description": "See a result: returns pictures as images. target is an asset id, a job id, a file path or a list of them (omitted: the newest job's asset). Models come as rendered views from every side, a wireframe and a strip per animation; sounds as waveform and spectrogram (audio=true adds the sound itself for hosts that can hear); clips as timed frames. Look before you call a result good, then record it with assetforge_review.",
        "inputSchema": {"type": "object", "properties": {
            "target": {"type": ["string", "array"], "items": {"type": "string"}, "description": "Asset id, job id, file path, or a list"},
            "views": {"type": "string", "description": "Model views (default round,wire: ten sides and the triangles), e.g. front,back-left,closeup or 60:-15 (azimuth:elevation)"},
            "reference": {"type": "string", "description": "The picture a model was made after; laid beside the side it shows"},
            "reference_view": {"type": "string", "description": "The side the reference shows (default front)"},
            "animations": {"type": "string", "description": "all (default), none, or clip names"},
            "frames": {"type": "integer", "description": "Moments per animation or clip"},
            "size": {"type": "integer", "description": "Longest side of a sheet in pixels (default 1568)"},
            "engine": {"type": "string", "enum": ["auto", "eevee", "cycles"]},
            "images": {"type": "boolean", "description": "false: paths only"},
            "previews": {"type": "boolean", "description": "false: leave out the sheets the recipe itself rendered"},
            "audio": {"type": "boolean", "description": "true: also return sounds as audio content"},
            "max_mb": {"type": "number", "description": "Most megabytes of pictures or sound in one answer (default 12)"},
            **PROJECT_PROP}},
        "annotations": _annotations(False)}),
    "review": (tool_review, {
        "title": "Record a judgement",
        "description": "Without a verdict: what still needs a look or a listen. With verdict, by and note: answer those checks after you looked. The answer keeps your name, your note and the hashes of the files you judged, and lapses when they change. warnings names sides or files no look drew. fail blocks export. It cannot overrule a measured check.",
        "inputSchema": {"type": "object", "properties": {
            "target": {"type": "string", "description": "Asset id or job id"},
            "verdict": {"type": "string", "enum": ["pass", "fail"]},
            "by": {"type": "string", "description": "Who judged: your model name, or the person"},
            "note": {"type": "string", "description": "What you saw or heard"},
            "checks": {"type": "array", "items": {"type": "string"}, "description": "Only these check ids (any NOT_TESTED check)"},
            **PROJECT_PROP}},
        "annotations": _annotations(False)}),
    "blender_script": (tool_blender_script, {
        "title": "Run your own Blender Python",
        "description": "Run bpy code you write in headless Blender as a tracked job, for anything no recipe covers. Globals: AF.out (working directory), AF.source (the opened model), AF.params (args), AF.inputs, AF.role(file, role), AF.primary(file), AF.report. Helpers import by name (afblender, meshkit, claykit, bakekit, sdf_field). The scene is exported as GLB when the code wrote none. An error returns the traceback. This is code execution with the user's rights.",
        "inputSchema": {"type": "object", "properties": {
            "code": {"type": "string", "description": "Python source"},
            "path": {"type": "string", "description": "A script file instead of code"},
            "args": {"type": "object", "description": "Values for AF.params"},
            "model": {"type": "string", "description": "A model to open first (.blend, .glb, .fbx, .obj, .stl, .ply)"},
            "reference": {"type": "string", "description": "Another file, at AF.inputs['reference']"},
            "asset": {"type": "string", "description": "Asset name"},
            "export": {"type": "string", "enum": ["auto", "glb", "none"]},
            "startup": {"type": "string", "enum": ["factory", "user"], "description": "user: with the user's own add-ons"},
            "gpu": {"type": "boolean", "description": "Queue on the GPU lock (Cycles render or bake)"},
            "timeout": {"type": "integer", "description": "Seconds (default 3600)"},
            "wait_s": {"type": "number", "description": "Seconds to wait before returning (default 20)"},
            **PROJECT_PROP}},
        "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": True}}),
    "cancel": (tool_cancel, {
        "title": "Cancel a job",
        "description": "Stop a running job and everything it started (Blender, ffmpeg). Already-finished jobs report their state instead of erroring.",
        "inputSchema": {"type": "object", "properties": {
            "id": {"type": "string", "description": "The job id"}, **PROJECT_PROP},
            "required": ["id"]},
        "annotations": _annotations(False, destructive=True)}),
    "validate": (tool_validate, {
        "title": "Validate an asset",
        "description": "Run every check on a project asset (or a loose .glb by path): structural GLB checks, every side measured (MESH-SIDES, with eyeproof), budgets, fidelity. open_looks lists what nobody has judged yet. Exit 5 in the result means checks failed.",
        "inputSchema": {"type": "object", "properties": {
            "asset": {"type": "string"}, "expect_genus": {"type": "integer"},
            "reference": {"type": "string", "description": "The picture the model was made after"},
            "front": {"type": "number", "description": "Degrees the model is turned away from +Z"},
            "flat": {"type": "boolean", "description": "true: meant to have no depth (a card, a decal)"}, **PROJECT_PROP},
            "required": ["asset"]},
        "annotations": _annotations(True)}),
    "export": (tool_export, {
        "title": "Export an asset",
        "description": "Package a validated asset for an engine target (see brief's targets). Refuses an asset whose validation failed.",
        "inputSchema": {"type": "object", "properties": {
            "asset": {"type": "string"}, "target": {"type": "string"},
            "dry_run": {"type": "boolean"}, "namespace": {"type": "string"}, **PROJECT_PROP},
            "required": ["asset", "target"]},
        "annotations": _annotations(False)}),
    "engines": (tool_engines, {
        "title": "Game engines and their MCP routes",
        "description": "Installed game engines (Unreal 5.9, Unity 6, Godot 4) with version, path, and the live-MCP route for each (built-in Unreal MCP at http://127.0.0.1:8000/mcp, Unity's own `unity mcp`, godot-mcp). Read-only: nothing is registered or started. print_config=true returns registration snippets for Claude, Codex, Antigravity, Hermes, Grok, Kimi and generic JSON.",
        "inputSchema": {"type": "object", "properties": {
            "engine": {"type": "string", "enum": ["unreal", "unity", "godot"]},
            "print_config": {"type": "boolean"}, **PROJECT_PROP}},
        "annotations": _annotations(True)}),
    "run": (tool_run, {
        "title": "Run a CLI command",
        "description": "Run any AssetForge CLI command with an argument list (no shell). Returns exit_code and parsed JSON output. Commands that write, deploy or download do so; check plan/brief first. For recipes prefer run_recipe (it detaches and polls).",
        "inputSchema": {"type": "object", "properties": {
            "args": {"type": "array", "items": {"type": "string"}, "description": "CLI arguments, e.g. [\"doctor\"] or [\"init\", \".\"]"},
            "timeout_s": {"type": "number", "description": "Default 900; for engine-check as long as its two engine starts may take (Unity: an hour)"},
            **PROJECT_PROP},
            "required": ["args"]},
        "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": True}}),
}


def _server_info() -> dict:
    return {"name": T, "title": "AssetForge", "version": _version()}


def _capabilities() -> dict:
    return {"tools": {"listChanged": False}}


def handle(msg: dict) -> dict | None:
    mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
    if mid is None:
        return None  # notification: nothing to answer (a cancelled call just runs out)
    meta = params.get("_meta") or {}
    modern = meta.get("protocolVersion") == MODERN
    if meta.get("protocolVersion") and meta["protocolVersion"] not in SUPPORTED:
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32022, "message": f"unsupported protocol version {meta['protocolVersion']!r}"}}

    def done(result: dict) -> dict:
        if modern:
            result = {"resultType": "complete", **result}
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    if method == "server/discover":
        if not modern:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}
        return done({"supportedVersions": list(SUPPORTED), "capabilities": _capabilities(),
                     "serverInfo": _server_info(), "instructions": INSTRUCTIONS})
    if method == "initialize":
        want = params.get("protocolVersion")
        result = {"protocolVersion": want if want in SUPPORTED else LEGACY[0],
                  "capabilities": _capabilities(), "serverInfo": _server_info(),
                  "instructions": INSTRUCTIONS}
        return done(result)
    if method == "ping":
        return done({})
    if method == "tools/list":
        return done({"tools": [{"name": f"{T}_{k}", **spec} for k, (_, spec) in TOOLS.items()]})
    if method == "tools/call":
        name = str(params.get("name", ""))
        key = name[len(T) + 1:] if name.startswith(T + "_") else name
        if key not in TOOLS:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool {name!r}"}}
        try:
            out = TOOLS[key][0](params.get("arguments") or {})
        except Exception as exc:  # noqa: BLE001 - report, never kill the server
            print(f"[assetforge mcp] {key} raised {type(exc).__name__}: {exc}", file=sys.stderr)
            out = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        media = out.pop("_content", [])
        return done({"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}, *media],
                     "structuredContent": out, "isError": not out.get("ok", False)})
    if method in ("resources/list", "prompts/list"):
        return done({method.split("/")[0]: []})
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"method not found: {method}"}}


def serve() -> int:
    """Read newline-delimited JSON-RPC from stdin, answer on stdout. Requests
    run on a thread pool so a long tool call cannot delay a ping; replies are
    written under a lock as they finish (JSON-RPC ids carry the pairing)."""
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    lock = threading.Lock()
    pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="assetforge-mcp")
    futures = []

    def emit(reply: dict) -> None:
        with lock:
            stdout.write(json.dumps(reply, ensure_ascii=False).encode("utf-8") + b"\n")
            stdout.flush()

    def dispatch(msg: dict) -> None:
        try:
            reply = handle(msg)
        except Exception as exc:  # noqa: BLE001 - one bad message must not stop the server
            print(f"[assetforge mcp] {type(exc).__name__}: {exc}", file=sys.stderr)
            reply = {"jsonrpc": "2.0", "id": msg.get("id"),
                     "error": {"code": -32603, "message": f"internal error: {exc}"}}
        if reply:
            emit(reply)

    for raw in stdin:
        if not raw.strip():
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            emit({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
            continue
        batch = msg if isinstance(msg, list) else [msg]
        for item in batch:
            if isinstance(item, dict):
                futures.append(pool.submit(dispatch, item))
    # EOF: a client that asked and hung up still gets its answers.
    for future in futures:
        try:
            future.result()
        except Exception:  # noqa: BLE001 - dispatch already reported it
            pass
    pool.shutdown(wait=True)
    return 0


def check() -> int:
    idx = run_cli(["brief", "--json"], cwd=_root(), timeout=180)
    commands = ((idx.get("data") or {}).get("commands") or {})
    res = {"ok": bool(commands), "forge": T, "version": _version(), "bridge": SERVER_VERSION,
           "tools": [f"{T}_{k}" for k in TOOLS], "commands": len(commands)}
    print(json.dumps(res, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    if "--check" in sys.argv[1:]:
        sys.exit(check())
    if "--version" in sys.argv[1:]:
        print(SERVER_VERSION)
        sys.exit(0)
    sys.exit(serve())
