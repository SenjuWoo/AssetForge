"""Pinned tool archives AssetForge installs into its own `.tools` folder.

One table: id, version, official URL, byte size, SHA-256 (from the GitHub release's own asset
digest), the folder it unpacks to, and a marker file that proves the install. `install()`
downloads (or takes a local `--archive`), checks the hash before anything is unpacked, refuses
zip entries outside the target, unpacks into a staging folder and moves it into place.
Nothing is installed machine-wide and nothing outside `.tools` is written.

    assetforge tool-setup <id> [--archive ZIP] [--list]
"""

from __future__ import annotations

import hashlib
import shutil
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path


class PinError(RuntimeError):
    pass


@dataclass(frozen=True)
class Pin:
    id: str
    title: str
    version: str
    url: str
    bytes: int
    sha256: str
    marker: str  # glob under the install folder that proves the install
    licence: str
    recipes: tuple[str, ...]

    @property
    def folder(self) -> str:
        return f"{self.id}-{self.version}"

    @property
    def archive_name(self) -> str:
        return self.url.rsplit("/", 1)[-1]


PINS: dict[str, Pin] = {
    "material-maker": Pin(
        "material-maker", "Material Maker (procedural PBR materials)", "1.8",
        "https://github.com/RodZill4/material-maker/releases/download/1.8/material_maker_1_8_windows.zip",
        109622143, "4dc604a09b8f2143f429aaba42e0829a83137c4e8b0d91b79d610c542c5ee9ff",
        "*/material_maker.exe", "MIT", ("texture-procedural",)),
    "gltfpack": Pin(
        "gltfpack", "gltfpack (meshoptimizer: meshopt + KTX2/WebP web GLBs)", "1.3",
        "https://github.com/zeux/meshoptimizer/releases/download/v1.3/gltfpack-windows.zip",
        1482895, "f6e9c09d66af23da3da71b86f0652d2413e81c734e0aecd1cd3d0e6e6e8645c0",
        "gltfpack.exe", "MIT", ("glb-web",)),
    "terrain3d": Pin(
        "terrain3d", "Terrain3D (Godot 4 terrain addon)", "1.1.0",
        "https://github.com/TokisanGames/Terrain3D/releases/download/v1.1.0-stable/Terrain3D_v1.1.0-stable.zip",
        45665295, "51b78bc758f5759cbc8eaaab14e5cf4e8661717e265fdd760f5abf945f15b243",
        "addons/terrain_3d/plugin.cfg", "MIT", ("terrain-generate",)),
}


def tools_dir() -> Path:
    return Path(__file__).resolve().parents[2] / ".tools"


def get(pin_id: str) -> Pin:
    try:
        return PINS[pin_id]
    except KeyError:
        from . import checkouts

        raise PinError(f"unknown tool {pin_id!r}; pinned tools: {', '.join(sorted({*PINS, *checkouts.TOOLS}))}") from None


def install_dir(pin_id: str, root: Path | None = None) -> Path:
    return (root or tools_dir()) / get(pin_id).folder


def installed(pin_id: str, root: Path | None = None) -> Path | None:
    """The marker file of an existing install, or None."""
    hits = sorted(install_dir(pin_id, root).glob(get(pin_id).marker))
    return hits[0] if hits else None


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _check(pin: Pin, archive: Path) -> str:
    if not archive.is_file():
        raise PinError(f"no such archive: {archive}")
    digest = sha256(archive)
    if digest != pin.sha256:
        raise PinError(f"{archive.name} SHA-256 {digest} does not match the pinned {pin.sha256} ({pin.id} {pin.version})")
    return digest


def install(pin_id: str, root: Path | None = None, archive: Path | None = None, log=print) -> dict:
    """Install a pinned archive into `.tools/<id>-<version>`; an existing install is kept.

    A given `archive` is hash-checked even when the tool is already installed."""
    pin = get(pin_id)
    target = install_dir(pin_id, root)
    existing = installed(pin_id, root)
    if existing:
        if archive is not None:
            _check(pin, Path(archive))
            log(f"{pin.id} {pin.version} is already installed at {target}; the archive matches and is not needed")
        return {"id": pin.id, "installed": False, "version": pin.version, "folder": str(target), "path": str(existing)}
    work = Path(tempfile.mkdtemp(prefix=f"assetforge-{pin.id}-"))
    try:
        zip_path = Path(archive) if archive else work / pin.archive_name
        if archive is None:
            log(f"downloading {pin.url} ({pin.bytes / 1e6:.1f} MB)")
            with urllib.request.urlopen(pin.url, timeout=120) as response, open(zip_path, "wb") as handle:
                shutil.copyfileobj(response, handle, 1 << 20)
        digest = _check(pin, zip_path)
        staging = work / "extract"
        staging.mkdir()
        with zipfile.ZipFile(zip_path) as bundle:
            for member in bundle.namelist():
                try:
                    (staging / member).resolve().relative_to(staging.resolve())
                except ValueError:
                    raise PinError(f"refusing an archive entry outside the target: {member}") from None
            bundle.extractall(staging)
        if not sorted(staging.glob(pin.marker)):
            raise PinError(f"{pin.archive_name} holds no {pin.marker}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.rmtree(target)
        shutil.move(str(staging), str(target))
        marker = installed(pin_id, root)
        return {"id": pin.id, "installed": True, "version": pin.version, "folder": str(target),
                "path": str(marker), "sha256": digest}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def listing(root: Path | None = None) -> list[dict]:
    rows = []
    for pin in PINS.values():
        marker = installed(pin.id, root)
        rows.append({"id": pin.id, "version": pin.version, "installed": marker is not None,
                     "path": str(marker) if marker else None, "megabytes": round(pin.bytes / 1e6, 1),
                     "licence": pin.licence, "recipes": list(pin.recipes), "url": pin.url})
    return rows
