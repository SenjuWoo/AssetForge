"""Tools AssetForge runs from a pinned Git commit instead of a release archive.

Some projects publish no release, or fixed a fault after their last one. `fetch()` takes
exactly the pinned commit (a Git commit id is the hash of its content, so a changed file
cannot pass as it), into a staging folder that is moved into place when it is complete.

    assetforge tool-setup godot-mcp      built with npm from its lock file, no install scripts
    assetforge motion-setup motionbricks (motionbricks.py)
    assetforge audio-setup music-edit    (acestep.py)
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .util import now_iso, run

MARKER = "assetforge-checkout.json"


class CheckoutError(RuntimeError):
    pass


@dataclass(frozen=True)
class Checkout:
    id: str
    title: str
    version: str
    url: str
    commit: str
    marker: str  # the file that proves the build
    licence: str
    megabytes: float
    used_by: tuple[str, ...]

    @property
    def folder(self) -> str:
        return f"{self.id}-{self.commit[:12]}"


# npm still serves godot-mcp 0.1.1, whose add_node loads any script path a caller names and so runs it;
# the pinned commit accepts built-in class names only.
GODOT_MCP = Checkout(
    "godot-mcp", "godot-mcp (live Godot control for any MCP host)", "0.1.1+1209744",
    "https://github.com/Coding-Solo/godot-mcp.git", "1209744fad78f3998f98c7394fd0f6ef50da5281",
    "build/index.js", "MIT", 8.0, ("engines",))

TOOLS = {GODOT_MCP.id: GODOT_MCP}


def tools_dir() -> Path:
    from . import pins

    return pins.tools_dir()


def remove_tree(folder: Path) -> None:
    """Delete a folder AssetForge made; Git marks its object files read-only, which stops a plain delete on Windows."""
    def writable(func, path, _info):
        os.chmod(path, stat.S_IWRITE)
        func(path)

    if folder.exists():
        shutil.rmtree(folder, onerror=writable)


def tail(result: dict, lines: int = 15) -> str:
    text = (result.get("stderr") or "").strip() or (result.get("stdout") or "").strip() or result.get("error") or ""
    if result.get("timed_out"):
        text += "\n(timed out)"
    return "\n".join(text.strip().splitlines()[-lines:])


def step(label: str, argv: list, log, cwd: Path | None = None, env: dict | None = None, timeout: float = 3600) -> dict:
    log(label)
    result = run([str(part) for part in argv], timeout=timeout, cwd=cwd, env=env, isolate_python=True)
    if result["returncode"] != 0:
        raise CheckoutError(f"{label} failed: {tail(result)}")
    return result


def fetch(url: str, commit: str, folder: Path, log=print, lfs: tuple[str, ...] = ()) -> None:
    """The pinned commit of `url` into the empty `folder`; `lfs` names the large files to fetch with it."""
    git = shutil.which("git")
    if not git:
        raise CheckoutError("git is not on PATH; install Git (https://git-scm.com) and run this again")
    # No prompt can be answered here, and a user's own Git filters must not fetch every large file.
    env = {"GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}
    folder.mkdir(parents=True, exist_ok=True)
    step(f"fetching {url} at {commit[:12]}", [git, "init", "-q", folder], log, env=env)
    base = [git, "-C", folder, "-c", "core.longpaths=true", "-c", "core.autocrlf=false", "-c", "advice.detachedHead=false"]
    for argv in (["config", "core.longpaths", "true"], ["config", "core.autocrlf", "false"], ["remote", "add", "origin", url],
                 ["fetch", "-q", "--depth", "1", "origin", commit], ["checkout", "-q", "FETCH_HEAD"]):
        step(f"git {argv[0]}", [*base, *argv], lambda _text: None, env=env)
    head = (run([git, "-C", str(folder), "rev-parse", "HEAD"]).get("stdout") or "").strip()
    if head != commit:
        raise CheckoutError(f"{url} gave commit {head or 'nothing'}, not the pinned {commit}")
    if lfs:
        step("checking git-lfs", [git, "lfs", "version"], lambda _text: None, env=env)
        step("fetching its large files", [*base, "lfs", "pull", "--include", ",".join(lfs), "--exclude", ""], log, env=env)


def venv_python(folder: Path) -> Path:
    return folder / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def is_pointer(path: Path) -> bool:
    """A Git LFS pointer: a few lines of text where a large file should be."""
    with open(path, "rb") as handle:
        return handle.read(40).startswith(b"version https://git-lfs")


def proved(folder: Path, checkout: Checkout) -> bool:
    """A setup finished here at the pinned commit, and its environment is still there."""
    return (read_marker(folder) or {}).get("commit") == checkout.commit and venv_python(folder).is_file()


@contextlib.contextmanager
def one_setup(lock: Path, log=print, wait: float = 6 * 3600):
    """One setup of a tool at a time: a second one waits, then finds the work done. The lock goes with its process."""
    from . import audio

    lock.parent.mkdir(parents=True, exist_ok=True)
    told, deadline = False, time.monotonic() + wait
    with open(lock, "a+b") as handle:
        while True:
            try:
                audio._lock_handle(handle)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise CheckoutError(f"another setup still holds {lock} after {wait:g} s") from None
                if not told:
                    log("waiting for another setup of the same tool to finish")
                    told = True
                time.sleep(min(1.0, max(0.05, deadline - time.monotonic())))
        try:
            yield
        finally:
            audio._unlock_handle(handle)


def card_full(problem) -> bool:
    """The model did not start because the graphics card had no room, which says nothing about the install."""
    return re.search(r"out of memory|outofmemory|not enough (?:gpu )?memory|cannot allocate", str(problem), re.I) is not None


def place(checkout: Checkout, home: Path, log, lfs: tuple[str, ...] = ()) -> Path:
    """The pinned commit in `home/<id>-<commit>`; a folder that already holds its files is kept."""
    from .jobs import pid_alive

    folder = home / checkout.folder
    if all((folder / name).is_file() and not is_pointer(folder / name) for name in (checkout.marker, *lfs)):
        return folder
    for left in home.glob("fetching-*"):  # another setup may be fetching here right now
        owner = left.name.rsplit("-", 1)[-1]
        if owner.isdigit() and int(owner) != os.getpid() and not pid_alive(int(owner)):
            remove_tree(left)
    build = home / f"fetching-{os.getpid()}"
    remove_tree(build)
    try:
        fetch(checkout.url, checkout.commit, build, log, lfs=lfs)
        remove_tree(build / ".git")  # Git LFS keeps a second copy of every large file in it
        remove_tree(folder)
        shutil.move(str(build), str(folder))
    finally:
        remove_tree(build)
    return folder


def uv_sync(folder: Path, log, size: str) -> None:
    """Build the project's own locked environment in `folder/.venv`.

    The proof of an earlier setup is set aside meanwhile: an environment left half built must not count as ready, and
    one that matches its lock again is as good as it was."""
    from . import audio

    uv = audio.uv_path()
    if not uv:
        raise CheckoutError("uv is not on PATH; install uv (https://docs.astral.sh/uv/) and run this again")
    # The machine's own uv settings must not choose the Python: both locks have wheels up to 3.12.
    env = {**audio.uv_environment(uv), "UV_PYTHON_DOWNLOADS": "automatic", "VIRTUAL_ENV": None, "UV_PROJECT_ENVIRONMENT": None}
    earlier = read_marker(folder)
    (folder / MARKER).unlink(missing_ok=True)
    step(f"installing its locked packages ({size})", [uv, "sync", "--locked", "--no-dev", "--python", "3.12"], log, cwd=folder, env=env)
    if earlier:
        (folder / MARKER).write_text(json.dumps(earlier, indent=1), encoding="utf-8")


def write_marker(folder: Path, checkout: Checkout, **facts) -> None:
    data = {"id": checkout.id, "version": checkout.version, "commit": checkout.commit, "installed": now_iso(), **facts}
    (folder / MARKER).write_text(json.dumps(data, indent=1), encoding="utf-8")


def read_marker(folder: Path) -> dict | None:
    try:
        data = json.loads((folder / MARKER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def installed(tool: str, root: Path | None = None) -> Path | None:
    """The built file of a finished install at the pinned commit, or None."""
    checkout = TOOLS[tool]
    folder = (root or tools_dir()) / checkout.folder
    marker = read_marker(folder)
    path = folder / checkout.marker
    return path if marker and marker.get("commit") == checkout.commit and path.is_file() else None


def install(tool: str, root: Path | None = None, log=print) -> dict:
    """Fetch and build a Node tool at its pinned commit into `.tools/<id>-<commit>`; a finished install is kept."""
    checkout = TOOLS[tool]
    root = root or tools_dir()
    target = root / checkout.folder
    found = installed(tool, root)
    result = {"id": checkout.id, "version": checkout.version, "commit": checkout.commit, "folder": str(target)}
    if found:
        return {**result, "installed": False, "path": str(found)}
    npm = shutil.which("npm")
    if not npm:
        raise CheckoutError("npm is not on PATH; install Node.js 18 or newer and run this again")
    with one_setup(root / f"{checkout.id}.lock", log):
        found = installed(tool, root)
        if found:
            return {**result, "installed": False, "path": str(found)}
        _build(checkout, npm, root, target, log)
    return {**result, "installed": True, "path": str(target / checkout.marker)}


def _build(checkout: Checkout, npm: str, root: Path, target: Path, log) -> None:
    work = Path(tempfile.mkdtemp(prefix=f"{checkout.id}-", dir=root))
    try:
        staging = work / "checkout"
        fetch(checkout.url, checkout.commit, staging, log)
        # The lock file fixes every package by hash; no package gets to run its install script.
        step("installing its locked packages", [npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"], log, cwd=staging)
        step("building", [npm, "run", "build"], log, cwd=staging)
        step("dropping build-only packages", [npm, "prune", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund"], log, cwd=staging)
        if not (staging / checkout.marker).is_file():
            raise CheckoutError(f"{checkout.id} built, but wrote no {checkout.marker}")
        remove_tree(staging / ".git")
        write_marker(staging, checkout)
        remove_tree(target)
        shutil.move(str(staging), str(target))
    finally:
        remove_tree(work)


def listing(root: Path | None = None) -> list[dict]:
    rows = []
    for checkout in TOOLS.values():
        path = installed(checkout.id, root)
        rows.append({"id": checkout.id, "version": checkout.version, "installed": path is not None,
                     "path": str(path) if path else None, "megabytes": checkout.megabytes, "licence": checkout.licence,
                     "recipes": list(checkout.used_by), "url": checkout.url, "commit": checkout.commit})
    return rows
