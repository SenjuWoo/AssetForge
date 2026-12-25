"""Shared helpers: hashing, atomic JSON, slugs and subprocess execution.

Every external command in AssetForge goes through `run()` so arguments stay a
list (never a shell string), output is captured, and a timeout can never hang a
job. Windows .bat/.cmd shims are invoked through cmd.exe explicitly, with every
argument made inert for cmd.exe; an npm shim runs its node script directly.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from . import proc as procs


PROFILE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")  # an export target: a file name on every system


def env_limit(name: str, default: float) -> float:
    """A guard the user can move: a number above 0, or `inf` for none. A value that is neither is refused by name."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        value = 0.0
    if not value > 0:
        raise ValueError(f"{name}={raw!r} is not a number above 0 (inf switches the guard off)")
    return value


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path):
    with open(path, encoding="utf-8-sig") as fh:
        return json.load(fh)


# How long an atomic replace keeps retrying while a reader holds the target.
# One second proved too short on a loaded Windows CI runner: a reader polling
# in a tight loop can deny every attempt inside that window, and an antivirus
# scan can hold a file for seconds. Five seconds with ever longer pauses (about
# 50 tries) still lost to a tight reader on a PC at full load, so the pauses stay
# short. Time alone is not enough either: starved of CPU, a 20 ms pause takes half
# a second, so a write also gets a number of tries. A permanently locked target
# still raises.
REPLACE_RETRY_SECONDS = 5.0
REPLACE_TRIES = 200


def _replace(temp: str, path: Path) -> None:
    """os.replace that survives a reader. On Windows the rename fails with
    PermissionError while any process has the target open (a viewer polling a
    status file, an antivirus scan); such a handle is held for milliseconds,
    so the rename is retried with a short backoff for a few seconds."""
    deadline = time.monotonic() + REPLACE_RETRY_SECONDS
    delay, tries = 0.005, 0
    while True:
        try:
            os.replace(temp, path)
            return
        except PermissionError:
            tries += 1
            if tries >= REPLACE_TRIES and time.monotonic() >= deadline:
                raise
            if tries % 4:
                continue  # a reader lets go for microseconds: catch the gap before pausing
            time.sleep(delay)
            delay = min(delay * 2, 0.02)


def write_json(path: Path, data) -> None:
    """Write JSON via a sibling temp file so a crash never leaves half a file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        _replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def write_text(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        _replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def slugify(text: str, fallback: str = "asset") -> str:
    value = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")
    return value[:48] or fallback


def safe_name(text: str, fallback: str = "asset") -> str:
    """Asset ids become directory names, so keep them to a strict alphabet."""
    value = re.sub(r"[^A-Za-z0-9._-]+", "-", str(text)).strip(".-")
    return value[:72] or fallback


def human_bytes(size: int) -> str:
    value = float(size)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GiB"


# Characters cmd.exe never acts on; an argument made only of these is passed
# bare (paths, flags, numbers), everything else is quoted. `=`, `,` and `;`
# are batch argument delimiters (`--port=8080` reached a .bat as %1=--port,
# %2=8080), so they are quoted too.
_CMD_SAFE = re.compile(r"[A-Za-z0-9_\-.:/\\+@]+")
# An npm-generated .cmd shim ends by running node on one script with %*.
_NPM_SHIM = re.compile(r'"%dp0%\\([^"%]+\.[cm]?js)"\s+%\*')


class ShimArgumentError(ValueError):
    """An argument that cannot pass through cmd.exe unchanged."""


def _cmd_quote(arg: str) -> str:
    """One argument for a `cmd /s /c` line that reaches a batch file intact.

    cmd.exe acts on & | < > ^ ( ) outside double quotes and expands %VAR%
    everywhere. So every argument outside the safe alphabet is quoted; an
    embedded quote is doubled (`""`), which keeps cmd's quote state the same
    on both sides of it, so a following `&` stays inside quotes, and which the
    C runtime reads back as one literal quote; backslashes before a quote are
    doubled as the C runtime expects; and `%` becomes `%%cd:~,%`: a literal
    percent followed by an expansion of an empty substring, which keeps `%VAR%`
    from ever forming. `!` is literal because the line runs with /v:off.
    A line break would end the cmd.exe command and is refused."""
    if any(ch in arg for ch in "\r\n\x00"):
        raise ShimArgumentError(f"argument {arg!r} holds a line break, which a .cmd/.bat script cannot receive")
    if arg and _CMD_SAFE.fullmatch(arg):
        return arg
    out = ['"']
    slashes = 0
    for ch in arg:
        if ch == "\\":
            slashes += 1
            out.append(ch)
            continue
        if ch == '"':
            out.append("\\" * slashes)  # 2n backslashes before a quote
            out.append('""')
        elif ch == "%":
            out.append("%%cd:~,%")
        else:
            out.append(ch)
        slashes = 0
    out.append("\\" * slashes)  # the closing quote must not be escaped
    out.append('"')
    return "".join(out)


def _npm_target(script: Path) -> list[str] | None:
    """[node, script.js] behind an npm-generated .cmd shim, so the program runs
    without cmd.exe re-parsing its arguments. None for any other batch file."""
    try:
        if script.stat().st_size > 4096:
            return None
        text = script.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = _NPM_SHIM.search(text)
    if not match:
        return None
    target = script.parent / match.group(1).replace("/", "\\")
    if not target.is_file():
        return None
    import shutil

    local = script.parent / "node.exe"
    node = str(local) if local.is_file() else shutil.which("node")
    return [node, str(target)] if node else None


def _windows_shim(cmd):
    if sys.platform == "win32" and cmd:
        first = str(cmd[0])
        if first.lower().endswith((".bat", ".cmd")):
            direct = _npm_target(Path(first))
            if direct:
                return direct + [str(part) for part in cmd[1:]]
            comspec = os.environ.get("COMSPEC", "cmd.exe")
            # cmd.exe re-parses its command line. With /s it removes exactly the
            # first and last quote, so the whole line is wrapped in one extra
            # pair. /d skips AutoRun; /v:off keeps a '!' literal.
            line = " ".join(_cmd_quote(str(part)) for part in cmd)
            return _RawCommand([comspec, "/d", "/v:off", "/s", "/c", '"' + line + '"'])
    return [str(part) for part in cmd]


class _RawCommand(list):
    """An argv whose last element is already a finished cmd.exe line."""

    def line(self) -> str:
        return subprocess.list2cmdline(self[:-1]) + " " + self[-1]


def _decode(data) -> str:
    """Child output as text: UTF-8 whatever the console code page, bad bytes
    replaced, line endings normalised to \\n as text mode did."""
    if not data:
        return ""
    if isinstance(data, str):
        text = data
    else:
        text = bytes(data).decode("utf-8", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _collect_after_kill(proc, grace: float = 5.0):
    """What the killed child had written. Bounded: a pipe still held open by a
    process that escaped the kill must not hang the job again."""
    try:
        return proc.communicate(timeout=grace)
    except (subprocess.TimeoutExpired, ValueError, OSError):
        # Windows keeps what its reader threads collected in these lists.
        out = b"".join(getattr(proc, "_stdout_buff", None) or [])
        err = b"".join(getattr(proc, "_stderr_buff", None) or [])
        return out, err


# Variables that make a foreign Python interpreter load AssetForge's (or the
# caller's) packages instead of its own: a runtime venv, GIMP's bundled Python
# or a ComfyUI install then imports a mismatched PIL/torch and dies with an
# error that names the wrong cause. Removed for every child that runs its own
# Python; Blender ignores them unless told otherwise, AssetForge's own
# interpreter children (sys.executable) need them kept.
PYTHON_LEAK_VARS = ("PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE",
                    "PYTHONSAFEPATH", "PYTHONNOUSERSITE", "PYTHONEXECUTABLE",
                    "VIRTUAL_ENV", "CONDA_PREFIX", "__PYVENV_LAUNCHER__")


def child_env(env: dict | None = None, isolate_python: bool = False) -> dict:
    """The environment for a child process: this process's, then `env` on top.

    A value of None in `env` removes that variable (a plain dict merge could
    only add or override). With `isolate_python`, PYTHON_LEAK_VARS are removed
    first, so a child interpreter sees only its own packages."""
    merged = dict(os.environ)
    if isolate_python:
        for name in list(merged):
            if name.upper() in PYTHON_LEAK_VARS:
                del merged[name]
    for name, value in (env or {}).items():
        if value is None:
            for key in [key for key in merged if key.upper() == name.upper()]:
                del merged[key]
        else:
            merged[name] = str(value)
    return merged


def blender_env(env: dict | None = None) -> dict:
    """`env` plus BLENDER_USER_EXTENSIONS pointed at an AssetForge-owned empty folder.

    A Blender started by AssetForge must not touch the user's extensions. Blender 5.3
    runs its extension wheel sync whenever the preferences are reset (factory settings):
    every user extension then counts as disabled and its extracted wheels are deleted
    from the shared site-packages, and a Blender that has one loaded makes the delete
    fail half-way, leaving that extension broken until its next normal start. With the
    extensions folder redirected, the sync only ever sees this empty folder.
    ASSETFORGE_BLENDER_ISOLATE=0 turns it off; an explicit value in `env` wins."""
    merged = dict(env or {})
    if os.environ.get("ASSETFORGE_BLENDER_ISOLATE", "1").strip() == "0" or "BLENDER_USER_EXTENSIONS" in merged:
        return merged
    folder = Path(tempfile.gettempdir()) / "assetforge-blender-user-extensions"
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return merged
    merged["BLENDER_USER_EXTENSIONS"] = str(folder)
    return merged


def is_blender(executable) -> bool:
    # Split on both separators: a Windows path reaches here on POSIX too (configs, tests).
    name = re.split(r"[\\/]", str(executable))[-1].lower()
    return name in ("blender", "blender.exe")


START_FAILED = 0xC0000142  # STATUS_DLL_INIT_FAILED: Windows ended the program before its own code ran
START_RETRY_DELAY = 2.0
START_FAILED_WITHIN = 30.0


def run(cmd, timeout: float = 120, cwd: Path | str | None = None, env: dict | None = None,
        isolate_python: bool = False, end_tree: bool = False) -> dict:
    """_run_once, started a second time when Windows could not start the program (START_FAILED, at once and without a
    word of output): it did nothing yet, and a full PC gives such an error once in a while."""
    started = time.monotonic()
    result = _run_once(cmd, timeout, cwd, env, isolate_python, end_tree)
    if (result["returncode"] != START_FAILED or result["stdout"] or result["stderr"]
            or time.monotonic() - started > START_FAILED_WITHIN):
        return result
    time.sleep(START_RETRY_DELAY)
    result = _run_once(cmd, timeout, cwd, env, isolate_python, end_tree)
    if result["returncode"] == START_FAILED and not result["stderr"]:
        result["stderr"] = result["error"] = (
            f"Windows could not start {Path(str(cmd[0])).name} (0xC0000142, tried twice): the PC is short of memory or "
            "desktop resources, or is shutting down; close programs and run it again")
    return result


def _run_once(cmd, timeout: float = 120, cwd: Path | str | None = None, env: dict | None = None,
              isolate_python: bool = False, end_tree: bool = False) -> dict:
    """Run a command with list arguments. Returns a result dict, never raises on
    a non-zero exit; callers decide what an exit code means.

    `env` is merged over this process's environment; a None value removes a
    variable. `isolate_python` strips PYTHON_LEAK_VARS for a child that runs
    a different Python installation (see child_env).

    The child and everything it starts are ended on timeout: Windows puts it
    in a kill-on-close job object (which also ends it if AssetForge itself is
    killed), POSIX gives it its own process group. Waiting is bounded even when
    a grandchild still holds the output pipes. A child that finishes normally
    may leave a program it started on purpose running, as before, unless
    `end_tree` is set: then what it left (a browser still closing) is ended and
    waited for, so the caller can remove its working folder at once."""
    try:
        argv = _windows_shim(cmd)
    except ShimArgumentError as exc:
        return {"cmd": [str(part) for part in cmd], "returncode": None, "stdout": "", "stderr": "",
                "timed_out": False, "error": str(exc)}
    if cmd and is_blender(cmd[0]):
        env = blender_env(env)
    merged = child_env(env, isolate_python)

    try:
        child, job = procs.popen_in_job(
            # A list would be re-quoted by Python and corrupt the finished line.
            argv.line() if isinstance(argv, _RawCommand) else argv,
            cwd=str(cwd) if cwd else None,
            env=merged,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except (OSError, ValueError) as exc:
        return {
            "cmd": argv,
            "returncode": None,
            "stdout": "",
            "stderr": "",
            "timed_out": False,
            "error": str(exc),
        }
    finished = False
    try:
        try:
            out, err = child.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            procs.kill_tree(child, job)
            out, err = _collect_after_kill(child)
            return {
                "cmd": argv,
                "returncode": None,
                "stdout": _decode(out),
                "stderr": _decode(err),
                "timed_out": True,
                "error": f"timed out after {timeout:g}s",
            }
        finished = True
        return {
            "cmd": argv,
            "returncode": child.returncode,
            "stdout": _decode(out),
            "stderr": _decode(err),
            "timed_out": False,
        }
    except BaseException:
        # Ctrl+C or a crash in AssetForge: do not leave the tree running.
        procs.kill_tree(child, job)
        raise
    finally:
        if finished and end_tree:
            job.end_and_wait()
            job.close()
        elif finished:
            job.release()
        else:
            job.close()


def first_line(text: str) -> str:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def port_open(host: str, port: int, timeout: float = 0.15) -> bool:
    """True when something accepts a TCP connection there. A closed localhost
    port refuses at once on POSIX and costs Windows a short retry, so the
    timeout stays tiny; the answer is a fact about a port, never a tool call."""
    import socket

    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False

