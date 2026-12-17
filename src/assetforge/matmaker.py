"""Material Maker (RodZill4/material-maker): procedural PBR graphs (.ptex) to engine texture maps.

AssetForge only detects and calls Material Maker by argument list:

    material_maker.exe --export-material --target "<export name>" -o <dir> <file.ptex>

Measured facts (Material Maker 1.8, Windows, 2026-12-17):
- the command-line export crashes before writing anything (access violation right after
  "Output dir:", every rendering driver, with or without --headless) because it compiles its
  first compute shader before the renderer's thread has created its RenderingDevice
  (upstream issue #1506). An autoload added through `override.cfg` beside the executable that
  waits for that device fixes it: 3 of 3 targets exported in about 5 s each.
- `--target` takes the material node's export names ("Blender", "Godot/Godot 4 ORM",
  "Unreal/Unreal Engine 5", ...); the short engine names in the upstream manual match none.
- maps are always 2048 px (`--size` is read but unused upstream); a window opens for the run,
  since Material Maker renders on the GPU.

`setup()` downloads the pinned release (SHA-256 checked) into AssetForge's own `.tools` folder
and places the workaround there. An install somewhere else is never written to: detection
names the two files it needs instead.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

VERSION = "1.8"
ZIP_NAME = "material_maker_1_8_windows.zip"
ZIP_URL = f"https://github.com/RodZill4/material-maker/releases/download/{VERSION}/{ZIP_NAME}"
ZIP_SHA256 = "4dc604a09b8f2143f429aaba42e0829a83137c4e8b0d91b79d610c542c5ee9ff"
ZIP_BYTES = 109622143
EXE_NAME = "material_maker.exe"
VARIABLE = "MATERIAL_MAKER_EXE"
WAIT_SCRIPT = "mm_wait_device.gd"
UPSTREAM_ISSUE = "https://github.com/RodZill4/material-maker/issues/1506"

# recipe target -> Material Maker export name (from nodes/material.mmg, 1.8)
TARGETS = {
    "godot": "Godot/Godot 4 Standard",
    "godot-orm": "Godot/Godot 4 ORM",
    "unity": "Unity/3D",
    "unity-urp": "Unity/URP",
    "unity-hdrp": "Unity/HDRP",
    "unreal": "Unreal/Unreal Engine 5",
    "unreal4": "Unreal/Unreal Engine 4",
    "blender": "Blender",
    "gltf": "GLTF/Plane",
}
EXPORT_SIZE = 2048


class MaterialMakerError(RuntimeError):
    pass


def tools_dir() -> Path:
    return Path(__file__).resolve().parents[2] / ".tools"


def install_dir(root: Path | None = None) -> Path:
    return (root or tools_dir()) / f"material-maker-{VERSION}"


def candidates(root: Path | None = None) -> list[Path]:
    """Places material_maker.exe may be, most explicit first. Nothing is run."""
    found: list[Path] = []
    explicit = os.environ.get(VARIABLE)
    if explicit:
        found.append(Path(os.path.expandvars(explicit)))
    base = root or tools_dir()
    for hit in sorted(base.glob(f"material-maker-*/*/{EXE_NAME}"), reverse=True):
        found.append(hit)
    for env in ("ProgramFiles", "LOCALAPPDATA"):
        value = os.environ.get(env)
        if value:
            found += sorted(Path(value).glob(f"*aterial*aker*/{EXE_NAME}"), reverse=True)
            found += sorted(Path(value).glob(f"*aterial*aker*/*/{EXE_NAME}"), reverse=True)
    unique: list[Path] = []
    for item in found:
        if item not in unique:
            unique.append(item)
    return unique


def version_of(exe: Path) -> str | None:
    """The release from the folder name the official zip extracts to (material_maker_1_8_windows)."""
    for part in (exe.parent.name, exe.parent.parent.name):
        match = re.search(r"material[_-]maker[_-](\d+)[_.](\d+)(?:[_.](\d+))?", part, re.I)
        if match:
            return ".".join(item for item in match.groups() if item)
    return None


def wait_script_text() -> str:
    return (Path(__file__).resolve().parent / "data" / "material_maker" / WAIT_SCRIPT).read_text(encoding="utf-8")


def override_text(exe: Path) -> str:
    script = (exe.parent / WAIT_SCRIPT).resolve().as_posix()
    return f'[autoload]\n\nmm_wait_device="*{script}"\n'


def workaround_present(exe: Path) -> bool:
    override = exe.parent / "override.cfg"
    script = exe.parent / WAIT_SCRIPT
    try:
        return script.is_file() and override_text(exe).strip() in override.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def owned(exe: Path, root: Path | None = None) -> bool:
    """True when the install sits in AssetForge's own .tools folder (AssetForge may write there)."""
    try:
        exe.resolve().relative_to((root or tools_dir()).resolve())
        return True
    except ValueError:
        return False


def place_workaround(exe: Path) -> None:
    (exe.parent / WAIT_SCRIPT).write_text(wait_script_text(), encoding="utf-8", newline="\n")
    (exe.parent / "override.cfg").write_text(override_text(exe), encoding="utf-8", newline="\n")


def state(root: Path | None = None) -> dict:
    """Provider entry for `material-maker`. Never starts Material Maker (it opens a window)."""
    explicit = os.environ.get(VARIABLE)
    exe = None
    reason = ""
    for candidate in candidates(root):
        if candidate.is_file():
            exe = candidate
            break
        if explicit and Path(os.path.expandvars(explicit)) == candidate:
            reason = f"{VARIABLE} points at {candidate}: no such file"
            break
    entry = {
        "id": "material-maker",
        "title": "Material Maker (procedural PBR materials)",
        "kind": "gui-cli",
        "available": False,
        "version": None,
        "path": None,
        "reason": "",
        "capabilities": ["texture.procedural", "material.export"],
        "use": "texture-procedural: a .ptex node graph (43 examples ship with it) to engine PBR maps "
               "(albedo, normal, ORM or roughness/metal/occlusion, height) for Godot, Unity, Unreal, Blender or glTF",
        "details": {"pinned": VERSION, "variable": VARIABLE, "setup": "assetforge material-maker-setup",
                    "workaround": UPSTREAM_ISSUE},
    }
    if exe is None:
        entry["reason"] = reason or (f"Material Maker is not installed; `assetforge material-maker-setup` installs the "
                                     f"pinned {VERSION} (about {ZIP_BYTES // 1_000_000} MB, SHA-256 checked) into .tools, "
                                     f"or set {VARIABLE}")
        return entry
    entry["path"] = str(exe)
    entry["version"] = version_of(exe)
    entry["details"]["examples"] = str(exe.parent / "examples")
    if workaround_present(exe) or owned(exe, root):
        # An owned install without the files gets them on its first run.
        entry["available"] = True
        entry["details"]["workaround_placed"] = workaround_present(exe)
        return entry
    entry["reason"] = (f"{exe} has no command-line export fix: Material Maker's --export-material crashes before "
                       f"writing anything ({UPSTREAM_ISSUE}). Put {WAIT_SCRIPT} (assetforge/data/material_maker) and an "
                       f"override.cfg with `[autoload]` / `mm_wait_device=\"*<that folder>/{WAIT_SCRIPT}\"` beside it, "
                       f"or run `assetforge material-maker-setup` for AssetForge's own copy")
    return entry


def install_targets(exe: Path, material_type: str = "material") -> list[str]:
    """Export names the installed material node offers (nodes/<type>.mmg shader_model.exports)."""
    node = exe.parent / "nodes" / f"{material_type}.mmg"
    try:
        data = json.loads(node.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    exports = (data.get("shader_model") or {}).get("exports") or {}
    return sorted(exports) if isinstance(exports, dict) else []


def graph_info(ptex: Path) -> dict:
    """What a .ptex holds: its material node type and node count. Raises on a file that is not a graph."""
    try:
        data = json.loads(Path(ptex).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise MaterialMakerError(f"{ptex.name} is not a Material Maker graph (.ptex JSON): {exc}") from exc
    nodes = data.get("nodes") if isinstance(data, dict) else None
    if not isinstance(nodes, list):
        raise MaterialMakerError(f"{ptex.name} has no node list; not a Material Maker graph")
    materials = [str(node.get("type")) for node in nodes
                 if isinstance(node, dict) and str(node.get("type") or "").startswith("material")]
    if not materials:
        raise MaterialMakerError(f"{ptex.name} has no material node, so Material Maker has nothing to export")
    return {"material_type": materials[0], "nodes": len(nodes)}


def export(exe: Path, ptex: Path, target: str, out_dir: Path, timeout: float = 300) -> dict:
    """Run one command-line export into an empty out_dir. Returns {returncode, files, log}."""
    from .util import run

    if owned(exe) and not workaround_present(exe):
        place_workaround(exe)
    if not workaround_present(exe):
        raise MaterialMakerError(f"{exe.parent} lacks the command-line export fix ({UPSTREAM_ISSUE})")
    out_dir.mkdir(parents=True, exist_ok=True)
    result = run([str(exe), "--export-material", "--target", target, "-o", str(out_dir), str(ptex)],
                 timeout=timeout, cwd=exe.parent, end_tree=True)
    files = sorted(path for path in out_dir.rglob("*") if path.is_file())
    log = f"{result.get('stdout') or ''}\n{result.get('stderr') or ''}"
    if result.get("timed_out"):
        raise MaterialMakerError(f"Material Maker export timed out after {timeout:g}s ({len(files)} file(s) written)")
    return {"returncode": result.get("returncode"), "files": files, "log": log[-4000:],
            "waited": "mm_wait_device: device" in log}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def setup(root: Path | None = None, archive: Path | None = None, log=print) -> dict:
    """Install the pinned release into .tools/material-maker-<ver> and place the export fix.

    `archive` uses an already downloaded zip (still SHA-256 checked); otherwise it is downloaded
    from the official GitHub release. An existing install is kept and only gets the fix."""
    target = install_dir(root)
    existing = sorted(target.glob(f"*/{EXE_NAME}"))
    if existing:
        if archive is not None:
            if not Path(archive).is_file():
                raise MaterialMakerError(f"no such archive: {archive}")
            digest = _sha256(Path(archive))
            if digest != ZIP_SHA256:
                raise MaterialMakerError(f"{Path(archive).name} SHA-256 {digest} does not match the pinned {ZIP_SHA256}")
            log(f"Material Maker {VERSION} is already installed at {existing[0].parent}; the archive matches and is not needed")
        if not workaround_present(existing[0]):
            place_workaround(existing[0])
        return {"installed": False, "path": str(existing[0]), "version": VERSION, "workaround": True}
    work = Path(tempfile.mkdtemp(prefix="assetforge-mm-"))
    try:
        zip_path = Path(archive) if archive else work / ZIP_NAME
        if archive is None:
            log(f"downloading {ZIP_URL} ({ZIP_BYTES / 1e6:.0f} MB)")
            with urllib.request.urlopen(ZIP_URL, timeout=120) as response, open(zip_path, "wb") as handle:
                shutil.copyfileobj(response, handle, 1 << 20)
        digest = _sha256(zip_path)
        if digest != ZIP_SHA256:
            raise MaterialMakerError(f"{zip_path.name} SHA-256 {digest} does not match the pinned {ZIP_SHA256}")
        staging = work / "extract"
        with zipfile.ZipFile(zip_path) as bundle:
            for member in bundle.namelist():
                try:
                    (staging / member).resolve().relative_to(staging.resolve())
                except ValueError:
                    raise MaterialMakerError(f"refusing an archive entry outside the target: {member}") from None
            bundle.extractall(staging)
        exes = sorted(staging.glob(f"*/{EXE_NAME}"))
        if not exes:
            raise MaterialMakerError(f"{ZIP_NAME} holds no */{EXE_NAME}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staging), str(target))
        exe = sorted(target.glob(f"*/{EXE_NAME}"))[0]
        place_workaround(exe)
        return {"installed": True, "path": str(exe), "version": VERSION, "sha256": digest, "workaround": True}
    finally:
        shutil.rmtree(work, ignore_errors=True)
