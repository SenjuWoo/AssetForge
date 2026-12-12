"""Shared pieces of every step: the run context, the step errors, parameter readers and GPU helpers.

Moved out of runner.py unchanged; runner.HANDLERS maps step names to these functions.
"""

from __future__ import annotations

from pathlib import Path

from .. import audio, gpuwatch, images, lattice, providers
from ..store import Asset, Job, Project
from ..util import now_iso, write_json


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tga", ".dds"}
MESH_SUFFIXES = {".glb"}


# Steps that turn one picture into another. A step followed by one of these
# writes an intermediate, not the deliverable.
IMAGE_WORK = {"image.convert", "image.tileable", "image.pbr", "image.cutout", "image.finish", "image.pixelate",
              "image.slice", "image.lattice", "comfykit.edit", "gimp.cutout", "gimp.text"}
# Longest first: "-gimp-cutout" must go before "-cutout" would leave "x-gimp".
STEP_SUFFIXES = ("-gimp-cutout", "-gimp-text", "-basecolor", "-finished", "-tileable", "-cutout", "-pixel", "-lattice")


def _base(path: Path) -> str:
    """A picture's name without the suffixes earlier steps added."""
    stem = Path(path).stem
    changed = True
    while changed:
        changed = False
        for suffix in STEP_SUFFIXES:
            if stem.endswith(suffix) and len(stem) > len(suffix):
                stem, changed = stem[: -len(suffix)], True
    return stem


def _worst(statuses) -> str:
    found = set(statuses)
    return "FAIL" if "FAIL" in found else "WARNING" if "WARNING" in found else "PASS"


class RunFailed(RuntimeError):
    pass


class ProviderMissing(RunFailed):
    pass


class ValidationFailed(RunFailed):
    """A run stopped because what it made failed a check or a budget (exit 5),
    not because a tool or input broke (exit 6)."""


def _provider(ctx, provider_id: str) -> dict:
    item = providers.get(provider_id, ctx.project)
    if not item.get("available"):
        raise ProviderMissing(f"{provider_id} is unavailable: {item.get('reason') or 'not installed'}")
    return item


def _mark_failed(asset: Asset, checks: list[dict] | None = None) -> None:
    try:
        asset.manifest["status"] = "FAILED"
        if checks:
            # Keep what the run measured before it stopped: `validate` carries
            # run-only evidence forward and reports why the asset failed.
            asset.manifest["validation"] = list(checks)
        asset.save()
    except Exception:
        # A failed status write must not hide the original job failure.
        pass


class Context:
    def __init__(self, project: Project, asset: Asset, job: Job, recipe: dict, inputs: dict[str, Path], params: dict, copied: dict[str, Path] | None = None):
        self.project = project
        self.asset = asset
        self.job = job
        self.recipe = recipe
        self.inputs = inputs
        self.copied = copied if copied is not None else {}
        self.params = params
        self.outputs: dict = {}
        self.validation: list[dict] = []

    def input(self, name: str = "") -> Path:
        """Return a project-owned copy for files. Directories (an import
        source) stay external because there is nothing to copy into the asset."""
        if name:
            if name in self.copied:
                return self.copied[name]
            if name in self.inputs and self.inputs[name].is_dir():
                return self.inputs[name]
            raise RunFailed(f"input {name!r} has no project-owned copy")
        for key in ("image", "mesh", "source"):
            if key in self.copied:
                return self.copied[key]
            if key in self.inputs and self.inputs[key].is_dir():
                return self.inputs[key]
        if self.copied:
            return next(iter(self.copied.values()))
        raise RunFailed("recipe needs a project-owned input file but none was supplied")

    def image_input(self) -> Path:
        for path in self.copied.values():
            if path.suffix.lower() in IMAGE_SUFFIXES:
                return path
        raise RunFailed("recipe needs an image input")

    def mesh(self) -> Path:
        if "mesh" in self.outputs:
            return Path(self.outputs["mesh"])
        for path in self.copied.values():
            if path.suffix.lower() in MESH_SUFFIXES:
                return path
        raise RunFailed("recipe needs a .glb input")

    def artifact(self, path: Path, role: str, label: str = "", save: bool = True) -> None:
        self.asset.add_artifact(path, role, label or None, save=save)

    def role(self, step: str, final: str) -> str:
        """The role of what `step` writes: `final` when it is the last step
        that works on the picture, `intermediate` when a later one takes it
        further. Only final pictures are exported."""
        steps = self.recipe.get("steps") or []
        later = steps[steps.index(step) + 1:] if step in steps else []
        return "intermediate" if any(name in IMAGE_WORK for name in later) else final

    def pictures(self) -> list[Path]:
        """What an image step works on: the pictures an earlier step made,
        else the image input."""
        made = self.outputs.get("images")
        if made:
            return [Path(item) for item in made]
        if self.outputs.get("image"):
            return [Path(self.outputs["image"])]
        return [self.image_input()]

    def set_pictures(self, paths: list[Path], primary: bool = True) -> None:
        self.outputs["images"] = list(paths)
        self.outputs["image"] = paths[0]
        if primary:
            self.asset.set_primary("image", paths[0])

    def report(self, name: str, data: dict) -> Path:
        path = self.asset.path("outputs", name)
        write_json(path, data)
        self.artifact(path, "report", name)
        return path



def _param_float(ctx: Context, name: str, default: str) -> float:
    raw = ctx.params.get(name, default)
    try:
        return float(str(raw).strip())
    except ValueError as exc:
        raise RunFailed(f"{name} must be a number, got {raw!r}") from exc


def _gpu_tenants(ctx: Context) -> None:
    """The GPU-TENANTS check, once per job, from the reading the GPU lock took (gpuwatch)."""
    noted = gpuwatch.take()
    if noted is None or any(item.get("id") == "GPU-TENANTS" for item in ctx.validation):
        return
    ctx.validation.append({"artifact": None, "id": "GPU-TENANTS", "status": noted["status"], "detail": noted["detail"]})
    snap = noted.get("snapshot")
    if snap is not None:
        ctx.asset.manifest.setdefault("provenance", {})["gpu"] = {
            key: snap.get(key) for key in ("util", "used_mib", "total_mib", "free_mib", "tenants")}


# ----------------------------------------------------------- textures, sprites
def _unit_param(ctx: Context, name: str, default: str) -> float:
    value = _param_float(ctx, name, default)
    if not 0.0 <= value <= 1.0:
        raise RunFailed(f"{name} must be between 0 and 1")
    return value


def load_size(path: Path) -> tuple[int, int]:
    info = images.inspect_image(path)
    return info["width"], info["height"]


def _num_param(params: dict, key: str, default: float, low: float, high: float) -> float:
    """A float parameter given as text (recipe params are strings for decimals), range-checked."""
    raw = str(params.get(key) if params.get(key) not in (None, "") else default).strip()
    try:
        value = float(raw)
    except ValueError:
        raise RunFailed(f"{key} must be a number, got {raw!r}") from None
    if not low <= value <= high:
        raise RunFailed(f"{key} must be from {low:g} to {high:g}, got {raw}")
    return value


def _views_param(params: dict, default: str, allowed: tuple[str, ...]) -> list[str]:
    views = [item.strip() for item in str(params.get("views") or default).split(",") if item.strip()]
    unknown = [item for item in views if item not in allowed]
    if unknown or not views:
        raise RunFailed(f"views must be a comma list of {', '.join(allowed)}; got {', '.join(unknown) or 'none'}")
    return views


def _contact_sheet(ctx: Context, paths: list[Path], target: Path, label: str) -> Path | None:
    """One row of pictures with a label (the comparison grid writer), or None without Pillow."""
    if not paths:
        return None
    try:
        lattice.compare_grid([paths], target, labels=[label])
    except ImportError:
        return None
    ctx.artifact(target, "preview", target.stem)
    return target


def _render_cwd() -> Path:
    """Working folder for Blender runs that render with Cycles. The NVIDIA driver starts helper processes
    (nvngx_update) that inherit it and outlive Blender by seconds, holding the folder open; every path
    these scripts take is absolute, so they run from the temp folder instead of the project."""
    import tempfile

    return Path(tempfile.gettempdir())


def _gpu_render_turn(enabled: bool):
    """The AssetForge GPU lock around a Cycles render, so it queues behind the image, audio and 3D jobs
    instead of sharing the card with them (the lock also records other programs on the GPU)."""
    import contextlib

    return audio.gpu_lock() if enabled else contextlib.nullcontext()


def _asset_record(ctx: Context) -> dict:
    ctx.asset.manifest["provenance"]["versions"] = providers.tool_versions(ctx.project)
    ctx.asset.manifest["provenance"]["seed"] = ctx.params.get("seed")
    ctx.asset.manifest["source"] = {"recipe": ctx.recipe["id"], "params": ctx.params, "finished": now_iso()}
    if ctx.validation:
        ctx.asset.set_validation(ctx.validation)
    ctx.asset.save()
    return {"status": "PASS", "detail": f"{len(ctx.asset.manifest.get('artifacts', []))} artifact(s)"}
