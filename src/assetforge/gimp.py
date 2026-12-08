"""Delegation to the gimp-mcp plug-in running inside GIMP 3.

The plug-in opens a local TCP port (default 9877) and speaks one JSON request
per connection: ``{"type": "<command>", "params": {...}}``, answered by one
JSON object. This module is the client plus the two edit sequences AssetForge
uses; provider detection lives in `providers.py` and the recipe steps in
`runner.py`.

Nothing here installs, launches or configures GIMP. A closed GIMP is reported
with the command that starts the server, never worked around.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import socket
import subprocess
import time
from pathlib import Path

from . import proc as procs
from .util import child_env
from .util import read_json

HOST = "127.0.0.1"
DEFAULT_PORT = 9877
DEFAULT_TIMEOUT = 300.0
START_TIMEOUT = 120.0
PLUGIN_RELATIVE = Path("plug-ins") / "gimp-mcp-plugin" / "gimp-mcp-plugin.py"


class GimpError(RuntimeError):
    """GIMP could not be reached, or refused the command."""


def _valid_port(value) -> int | None:
    try:
        port = int(value)
    except (TypeError, ValueError):
        return None
    return port if 1 <= port <= 65535 else None


def config_dirs() -> list[Path]:
    """GIMP's per-user config folders for every 3.x version, newest first.

    GIMP names the folder after its major.minor version, so an upgrade moves
    the plug-ins folder; detection must look at all of them, not one guess.
    """
    bases: list[Path] = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        bases.append(Path(appdata) / "GIMP")
    bases.append(Path.home() / ".config" / "GIMP")
    bases.append(Path.home() / "Library" / "Application Support" / "GIMP")
    bases.append(Path.home() / ".var" / "app" / "org.gimp.GIMP" / "config" / "GIMP")
    found: list[Path] = []
    for base in bases:
        if not base.is_dir():
            continue
        try:
            children = [child for child in base.iterdir() if child.is_dir() and re.fullmatch(r"3\.\d+", child.name)]
        except OSError:
            continue
        found.extend(children)
    return sorted(found, key=lambda path: tuple(int(part) for part in path.name.split(".")), reverse=True)


def config_dir() -> Path | None:
    """The folder GIMP uses: the newest one that has the plug-in, else newest."""
    folders = config_dirs()
    for folder in folders:
        if (folder / PLUGIN_RELATIVE).is_file():
            return folder
    return folders[0] if folders else None


def plugin_installed(folder: Path | None = None) -> bool:
    folder = folder if folder is not None else config_dir()
    return bool(folder and (folder / PLUGIN_RELATIVE).is_file())


PLUGIN_VERSION_RE = re.compile(r'^PLUGIN_VERSION\s*=\s*["\']([^"\']+)["\']', re.M)


def plugin_version(folder: Path | None = None) -> str | None:
    """The installed plug-in's own PLUGIN_VERSION constant, or None when the file
    is absent or predates the constant. Read as text; never imported."""
    folder = folder if folder is not None else config_dir()
    if not folder:
        return None
    try:
        match = PLUGIN_VERSION_RE.search((folder / PLUGIN_RELATIVE).read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    return match.group(1) if match else None


def configured_port(folder: Path | None = None) -> int:
    """The port the plug-in will listen on: GIMP_MCP_PORT, then gimp-mcp.json."""
    port = _valid_port(os.environ.get("GIMP_MCP_PORT"))
    if port:
        return port
    folder = folder if folder is not None else config_dir()
    if folder is not None:
        try:
            stored = read_json(folder / "gimp-mcp.json")
        except (OSError, ValueError):
            stored = None
        if isinstance(stored, dict):
            port = _valid_port(stored.get("port"))
            if port:
                return port
    return DEFAULT_PORT


def server_running(port: int | None = None, timeout: float = 0.5) -> bool:
    """Whether something accepts connections on the plug-in's port."""
    try:
        with socket.create_connection((HOST, int(port or configured_port())), timeout=timeout):
            return True
    except OSError:
        return False


def console_exe(gimp_exe: Path | str | None) -> Path | None:
    """`gimp-console-<version>.exe` beside the GUI binary: the same GIMP with no
    window, no splash and no dialogs. None when there is no console build."""
    if not gimp_exe:
        return None
    path = Path(gimp_exe)
    if "console" in path.name.lower():
        return path if path.is_file() else None
    for name in (path.name.replace("gimp-3.", "gimp-console-3.").replace("gimp.exe", "gimp-console.exe"),
                 "gimp-console.exe", "gimp-console"):
        candidate = path.with_name(name)
        if candidate != path and candidate.is_file():
            return candidate
    return None


# The job object and the tree stop are shared with util.run and comfybackend;
# these names stay because callers and tests use them.
_KillOnClose = procs.KillOnClose


def _stop(child: subprocess.Popen) -> None:
    """End a GIMP that AssetForge started, with its plug-in processes. Every
    image it opened was closed unsaved first, so there is nothing to save."""
    procs.stop_tree(child, wait=15.0, kill_timeout=30.0)


@contextlib.contextmanager
def session(gimp_exe: Path | str | None = None, log=None):
    """Make sure the plug-in's server is reachable for the duration of a job.

    A GIMP the user has open with the server started is used as it is and left
    open. Otherwise AssetForge starts GIMP's console build headless (no window,
    no dialogs to answer), asks the plug-in to start its server non-interactively,
    and ends that GIMP when the job is over, failed or not. Set
    ASSETFORGE_GIMP_AUTOSTART=0 to require a GIMP you started yourself.
    """
    port = configured_port()
    if server_running(port):
        yield {"started": False, "port": port}
        return
    if os.environ.get("ASSETFORGE_GIMP_AUTOSTART", "1").strip().lower() in ("0", "false", "no", "off"):
        yield {"started": False, "port": port}
        return
    console = console_exe(gimp_exe)
    if console is None:
        raise GimpError(
            f"GIMP's MCP server is not running on {HOST}:{port} and no gimp-console build was found "
            f"beside {gimp_exe or 'GIMP'} to start it headless. Open GIMP and use Tools > MCP > "
            "Start MCP Server, or set GIMP_EXE to a GIMP 3.2 install that has gimp-console.")
    # The Start procedure blocks inside the plug-in while it serves, which keeps
    # this GIMP alive; with autostart on, the plug-in is already serving and
    # the batch call only reports that and returns.
    argv = [str(console), "--no-interface", "--new-instance", "--no-splash",
            "--batch-interpreter=plug-in-script-fu-eval",
            "--batch", "(plug-in-mcp-server RUN-NONINTERACTIVE)"]
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    # In the job before it runs (GIMP starts its plug-in processes at once),
    # and without the caller's PYTHONPATH/PYTHONHOME: GIMP's bundled Python
    # honours them and the MCP plug-in then dies on a foreign package.
    proc, job = procs.popen_in_job(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, creationflags=flags,
                                   env=child_env(isolate_python=True))
    try:
        limit = float(os.environ.get("GIMP_MCP_START_TIMEOUT") or START_TIMEOUT)
        deadline = time.monotonic() + limit
        while not server_running(port):
            if proc.poll() is not None:
                raise GimpError(f"headless GIMP ({console.name}) exited with code {proc.returncode} "
                                f"before its MCP server listened on {HOST}:{port}")
            if time.monotonic() > deadline:
                raise GimpError(f"headless GIMP ({console.name}) did not start its MCP server on "
                                f"{HOST}:{port} within {limit:g}s (GIMP_MCP_START_TIMEOUT)")
            time.sleep(0.5)
        if log:
            log(f"started headless GIMP ({console.name}, pid {proc.pid}) for this job")
        yield {"started": True, "port": port, "pid": proc.pid}
    finally:
        try:
            _stop(proc)
        finally:
            job.close()


SERVER_SCRIPT = "gimp_mcp_server.py"


def mcp_server_command(root: Path | str | None = None) -> list[str]:
    """How to run gimp-mcp's own MCP server: a checkout given by --root or
    GIMP_MCP_ROOT (`uv run --directory ROOT gimp_mcp_server.py`), else the
    published package at the installed plug-in's version, because the server
    and the plug-in must run the same version."""
    import shutil

    uv = shutil.which("uv")
    if not uv:
        raise GimpError("uv is not on PATH; gimp-mcp's server runs through uv (install uv, or run the "
                        "server yourself with `uvx gimp-mcp-plugin`)")
    root = root or os.environ.get("GIMP_MCP_ROOT")
    if root:
        folder = Path(root)
        if not (folder / SERVER_SCRIPT).is_file():
            raise GimpError(f"{folder} has no {SERVER_SCRIPT}; point --root or GIMP_MCP_ROOT at a gimp-mcp checkout")
        return [uv, "run", "--quiet", "--directory", str(folder), SERVER_SCRIPT]
    version = plugin_version()
    return [uv, "tool", "run", "--quiet", f"gimp-mcp-plugin@{version or 'latest'}"]


def _checkout_version(root: Path) -> str | None:
    try:
        match = re.search(r'^version\s*=\s*"([^"]+)"', (root / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    except OSError:
        return None
    return match.group(1) if match else None


def serve_mcp(root: Path | str | None = None, gimp_exe: Path | str | None = None, log=None) -> int:
    """Run gimp-mcp's MCP server on this process's stdin/stdout, with a GIMP
    behind it: the open one when its server answers, else a headless GIMP that
    lives exactly as long as this process. Nothing but the server writes to
    stdout, which is the MCP channel."""
    import sys

    log = log or (lambda message: print(f"[assetforge gimp-mcp] {message}", file=sys.stderr, flush=True))
    argv = mcp_server_command(root)
    root = root or os.environ.get("GIMP_MCP_ROOT")
    if root:
        server, plugin = _checkout_version(Path(root)), plugin_version()
        if server and plugin and server != plugin:
            log(f"gimp-mcp server {server} and the installed GIMP plug-in {plugin} differ; run "
                f"`uv run --directory \"{root}\" {SERVER_SCRIPT} install-plugin` so they match")
    job = None
    try:
        with session(gimp_exe, log=log) as info:
            if not info["started"]:
                log(f"using the GIMP that is already serving on {HOST}:{info['port']}")
            server, job = procs.popen_in_job(argv, env=child_env(isolate_python=True))
            try:
                return server.wait()
            except KeyboardInterrupt:
                server.terminate()
                return server.wait()
    except GimpError as exc:
        # Still serve: gimp-mcp's own tools then report GIMP as unreachable,
        # which the agent sees, instead of a server that never starts.
        log(f"{exc}; starting the gimp-mcp server without a headless GIMP")
        server, job = procs.popen_in_job(argv, env=child_env(isolate_python=True))
        return server.wait()
    finally:
        if job is not None:
            job.close()


MAX_REPLY_BYTES = 64 << 20


def _ends_like_json(buf: bytearray) -> bool:
    """Whether the last non-blank byte can close a JSON document."""
    index = len(buf) - 1
    while index >= 0 and buf[index] in b" \t\r\n":
        index -= 1
    return index >= 0 and buf[index] in b"}]\"el0123456789"


class Client:
    """One connection per command, as the plug-in's auto-disconnect expects."""

    def __init__(self, port: int | None = None, timeout: float | None = None):
        self.port = int(port or configured_port())
        self.timeout = float(timeout or os.environ.get("GIMP_MCP_TIMEOUT") or DEFAULT_TIMEOUT)

    def _exchange(self, payload: dict):
        connected = False
        try:
            with socket.create_connection((HOST, self.port), timeout=min(self.timeout, 15.0)) as sock:
                connected = True
                sock.settimeout(self.timeout)
                sock.sendall(json.dumps(payload).encode("utf-8") + b"\n")
                buf = bytearray()
                while True:
                    chunk = sock.recv(65536)
                    if not chunk:
                        break
                    buf += chunk
                    if len(buf) > MAX_REPLY_BYTES:
                        raise GimpError(f"GIMP's MCP server sent more than {MAX_REPLY_BYTES >> 20} MiB "
                                        f"for one {payload.get('type')!r} reply; refusing to read further")
                    # A reply is one JSON object. Parsing after every chunk is
                    # quadratic on a large reply, so parse only when the data
                    # so far ends the way a JSON document ends.
                    if not _ends_like_json(buf):
                        continue
                    try:
                        json.loads(buf.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError):
                        continue
                    break
        except TimeoutError as exc:
            if not connected:
                raise GimpError(f"GIMP's MCP server on {HOST}:{self.port} did not accept the connection in time "
                                f"({exc}); is GIMP busy or hung?") from exc
            # GIMP is up and still working: say so, not "open GIMP".
            raise GimpError(f"GIMP's MCP server on {HOST}:{self.port} did not finish its {payload.get('type')!r} "
                            f"reply within {self.timeout:g}s; raise GIMP_MCP_TIMEOUT for a long job") from exc
        except OSError as exc:
            raise GimpError(
                f"GIMP's MCP server is not reachable on {HOST}:{self.port} ({exc}). "
                "Open GIMP and use Tools > MCP > Start MCP Server, or tick 'Start MCP server "
                "when GIMP launches' in Tools > MCP > MCP Server Settings."
            ) from exc
        text = buf.decode("utf-8", "replace").strip()
        try:
            reply = json.loads(text)
        except ValueError:
            raise GimpError(f"GIMP's MCP server replied with something that is not JSON: {text[:200]!r}") from None
        if not isinstance(reply, dict):
            raise GimpError(f"GIMP's MCP server replied with {type(reply).__name__}, expected an object")
        if reply.get("status") != "success":
            raise GimpError(str(reply.get("error") or "GIMP reported an error without a message"))
        return reply.get("results")

    def call(self, command: str, params: dict | None = None):
        return self._exchange({"type": command, "params": params or {}})

    def check(self) -> dict:
        results = self.call("check_server")
        return results if isinstance(results, dict) else {"running": True, "port": self.port}

    def open_image(self, path: Path) -> dict:
        results = self.call("open_image", {"file_path": str(Path(path).resolve())})
        if not isinstance(results, dict) or not results.get("image_id"):
            raise GimpError(f"GIMP opened {Path(path).name} but returned no image id")
        return results

    def index_of(self, image_id: int) -> int:
        images = (self.call("list_images") or {}).get("images") or []
        for item in images:
            if item.get("image_id") == image_id:
                return int(item["index"])
        raise GimpError(f"the image GIMP just opened (id {image_id}) is not in its image list")

    def export_image(self, index: int, path: Path, flatten: bool = False) -> dict:
        results = self.call("export_image", {
            "image_index": int(index),
            "file_path": str(Path(path).resolve()),
            "format": "png",
            "flatten": bool(flatten),
        })
        return results if isinstance(results, dict) else {}

    def close_image(self, index: int) -> None:
        self.call("close_image", {"image_index": int(index), "save_first": False})


def _cutout_script(index: int, threshold: int, grow: int, feather: int) -> str:
    """PyGObject run inside GIMP: contiguous-select the border colour, grow,
    feather, clear. The point set is bg_remove.py's (safe edge zones only)."""
    return f"""from gi.repository import Gimp
import traceback as _tb
try:
    image = Gimp.get_images()[{int(index)}]
    layer = image.get_layers()[0]
    if not layer.has_alpha():
        layer.add_alpha()
    pdb = Gimp.get_pdb()
    Gimp.context_set_sample_threshold_int({int(threshold)})
    proc = pdb.lookup_procedure('gimp-image-select-contiguous-color')
    if proc is None:
        raise RuntimeError('gimp-image-select-contiguous-color is not available')
    w, h = image.get_width(), image.get_height()
    xmax, ymax = w - 3, h - 3
    top_xs = [int(w * f) for f in (0.10, 0.20, 0.29, 0.39, 0.49, 0.59, 0.68, 0.78, 0.88, 0.98)]
    side_ys = [int(h * f) for f in (0.10, 0.20, 0.29, 0.39, 0.49, 0.59, 0.68, 0.78)]
    right_ys = [int(h * f) for f in (0.10, 0.20, 0.29, 0.39, 0.49, 0.68)]
    bot_xs = [int(w * f) for f in (0.20, 0.78)]
    points = ([(x, 3) for x in top_xs] + [(3, y) for y in side_ys] +
              [(xmax, y) for y in right_ys] +
              [(3, ymax), *[(x, ymax) for x in bot_xs], (xmax, ymax)])
    for i, (bx, by) in enumerate(points):
        op = Gimp.ChannelOps.REPLACE if i == 0 else Gimp.ChannelOps.ADD
        cfg = proc.create_config()
        cfg.set_property('image', image)
        cfg.set_property('operation', op)
        cfg.set_property('drawable', layer)
        cfg.set_property('x', float(bx))
        cfg.set_property('y', float(by))
        proc.run(cfg)
    if {int(grow)} > 0:
        gp = pdb.lookup_procedure('gimp-selection-grow')
        if gp:
            c = gp.create_config()
            c.set_property('image', image)
            c.set_property('steps', {int(grow)})
            gp.run(c)
    if {int(feather)} > 0:
        fp = pdb.lookup_procedure('gimp-selection-feather')
        if fp:
            c = fp.create_config()
            c.set_property('image', image)
            c.set_property('radius', float({int(feather)}))
            fp.run(c)
    Gimp.Drawable.edit_clear(layer)
    np = pdb.lookup_procedure('gimp-selection-none')
    if np:
        c = np.create_config()
        c.set_property('image', image)
        np.run(c)
    Gimp.displays_flush()
    print('GIMP_CUTOUT_OK')
except Exception as _e:
    print('GIMP_CUTOUT_ERROR: ' + str(_e))
    print(_tb.format_exc())
"""


@contextlib.contextmanager
def _open_for_job(client: Client, source: Path):
    """Open `source` in GIMP for one edit and always close it again, unsaved.

    GIMP lists the newest image first, so an image the user opens mid-job
    shifts every index. The body gets a function that re-resolves this
    image's index from its id right before each indexed call; the close does
    the same, so AssetForge can never close the user's (unsaved) image. A
    failing close never hides the error that ended the edit."""
    opened = client.open_image(source)
    image_id = opened["image_id"]

    def index() -> int:
        try:
            return client.index_of(image_id)
        except GimpError:
            raise GimpError(f"the image AssetForge opened in GIMP (id {image_id}) is no longer open; "
                            "it was closed outside this job") from None

    failed = True
    try:
        yield opened, index
        failed = False
    finally:
        try:
            client.close_image(index())
        except GimpError:
            if not failed:
                raise


def cutout(source: Path, target: Path, threshold: int = 15, grow: int = 2, feather: int = 1) -> dict:
    """Remove a flat background in GIMP and export a PNG with alpha.

    Opens the picture, selects the border colour contiguously, grows and
    feathers the selection, clears it, exports at the source size and closes
    the image again. The image is closed even when the export fails.
    """
    client = Client()
    client.check()
    with _open_for_job(client, source) as (opened, index):
        script = _cutout_script(index(), threshold, grow, feather)
        results = client.call("call_api", {"args": ["pyGObject-console", [script]]})
        output = "\n".join(str(item) for item in (results or []))
        if "GIMP_CUTOUT_OK" not in output:
            detail = output.strip() or "GIMP printed nothing"
            raise GimpError(f"GIMP could not cut {Path(source).name} out: {detail[-800:]}")
        exported = client.export_image(index(), target, flatten=False)
    if not Path(target).is_file() or Path(target).stat().st_size < 20:
        raise GimpError(f"GIMP reported success but wrote no PNG at {target}")
    return {
        "image_id": opened.get("image_id"),
        "width": opened.get("width"),
        "height": opened.get("height"),
        "file_size_bytes": exported.get("file_size_bytes") or Path(target).stat().st_size,
    }


def text(source: Path, target: Path, text: str, color: str = "#ffffff", size: int = 48,
         x: int = 0, y: int = 0, font: str = "", shadow: bool = False) -> dict:
    """Add a text layer in GIMP, optionally with a drop shadow, and export a PNG."""
    if not str(text or "").strip():
        raise GimpError("gimp-text needs text=; the layer would be empty")
    client = Client()
    client.check()
    with _open_for_job(client, source) as (opened, index):
        params = {
            "image_index": index(),
            "text": str(text),
            "x": int(x),
            "y": int(y),
            "size": int(size),
            "color": str(color),
        }
        if str(font or "").strip():
            params["font"] = str(font)
        added = client.call("add_text", params) or {}
        layer_name = added.get("layer_name")
        if not layer_name:
            raise GimpError("GIMP added no text layer")
        if shadow:
            client.call("apply_drop_shadow", {"image_index": index(), "layer_name": layer_name})
        exported = client.export_image(index(), target, flatten=False)
    if not Path(target).is_file() or Path(target).stat().st_size < 20:
        raise GimpError(f"GIMP reported success but wrote no PNG at {target}")
    return {
        "image_id": opened.get("image_id"),
        "width": opened.get("width"),
        "height": opened.get("height"),
        "layer_name": layer_name,
        "text_width": added.get("text_width"),
        "text_height": added.get("text_height"),
        "file_size_bytes": exported.get("file_size_bytes") or Path(target).stat().st_size,
    }


def alpha_empty_fraction(path: Path) -> float:
    """Fraction of pixels with zero alpha. Raises ImageError via images.py callers."""
    from PIL import Image

    with Image.open(path) as image:
        if "A" not in image.getbands():
            return 0.0
        alpha = image.getchannel("A")
        total = alpha.width * alpha.height
        return (alpha.histogram()[0] / total) if total else 0.0
