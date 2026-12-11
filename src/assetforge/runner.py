"""Job runner: maps recipe steps to real operations and records evidence.

The runner writes one job folder per non-dry run. A step failure stops the
pipeline, marks the job FAILED and leaves the asset folder for inspection.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
from pathlib import Path

from . import (adapters, audio, comfybackend, gameready, gimp, gpuwatch, images, lattice, motion, official, providers,
               renderqa, sprites, texture)
from .glb import GlbError, compare_glb, inspect_glb, repair_unit_vectors, validate_glb
from .recipes import RecipeError, asset_name
from .store import Asset, Job, Project, StoreError
from .util import human_bytes, now_iso, read_json, sha256_file, slugify, write_json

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


def _image_inspect(ctx: Context) -> dict:
    source = ctx.image_input()
    info = images.inspect_image(source)
    ctx.outputs["image"] = source
    ctx.outputs["image_info"] = info
    warnings = []
    if info["width"] < 64 or info["height"] < 64:
        warnings.append("small image")
    if info["has_alpha"]:
        warnings.append("alpha present")
    status = "WARNING" if warnings else "PASS"
    return {"status": status, "detail": f"{info['format']} {info['width']}x{info['height']} {info['mode']}" + (f" ({', '.join(warnings)})" if warnings else "")}


def _image_convert(ctx: Context) -> dict:
    source = ctx.outputs.get("image") or ctx.image_input()
    fmt = ctx.params.get("format") or "png"
    suffix = ".jpg" if fmt in ("jpg", "jpeg") else f".{fmt}"
    target = ctx.asset.path("outputs", f"{Path(source).stem}{suffix}")
    width, height = int(ctx.params.get("width") or 0), int(ctx.params.get("height") or 0)
    if fmt == "dds":
        # Pillow sizes the picture; ImageMagick writes the DDS and its mipmaps.
        magick = _provider(ctx, "imagemagick")
        staged = ctx.asset.path("work", f"{Path(source).stem}.png")
        prepared = images.convert_image(source, staged, fmt="png", width=width, height=height)
        compression = str(ctx.params.get("dds_compression") or "auto")
        if compression == "auto":
            compression = "dxt5" if prepared["has_alpha"] else "dxt1"
        try:
            adapters.magick_dds(magick, staged, target, compression=compression, mipmaps=bool(ctx.params.get("mipmaps", True)))
        finally:
            staged.unlink(missing_ok=True)
        result = {"format": f"DDS {compression}", "width": prepared["width"], "height": prepared["height"],
                  "bytes": target.stat().st_size, "warnings": list(prepared["warnings"])}
        if compression == "dxt1" and prepared["has_alpha"]:
            result["warnings"].append("dxt1 keeps no smooth alpha; use dxt5 for a picture with transparency")
    else:
        result = images.convert_image(source, target, fmt=fmt, width=width, height=height,
                                      quality=int(ctx.params.get("quality") or 90))
    ctx.outputs["image"] = target
    ctx.artifact(target, "image", "converted")
    ctx.asset.set_primary("image", target)
    detail = f"{result['format']} {result['width']}x{result['height']} {human_bytes(result['bytes'])}"
    if result["warnings"]:
        detail += f"; {'; '.join(result['warnings'])}"
    return {"status": "PASS", "detail": detail}


def _image_thumbnail(ctx: Context) -> dict:
    source = ctx.outputs.get("image") or ctx.image_input()
    target = ctx.asset.path("previews", f"{Path(source).stem}-thumb.png")
    result = images.thumbnail(source, target, size=int(ctx.params.get("thumbnail") or 256))
    ctx.artifact(target, "preview", "thumbnail")
    return {"status": "PASS", "detail": f"{result['width']}x{result['height']}"}


def _image_pack_orm(ctx: Context) -> dict:
    paths = [ctx.input(name) for name in ("occlusion", "roughness", "metallic")]
    target = ctx.asset.path("outputs", f"{ctx.asset.id}-orm.png")
    result = images.pack_orm(*paths, target, resize=bool(ctx.params.get("resize") or False))
    ctx.outputs["image"] = target
    ctx.artifact(target, "texture", "orm")
    ctx.asset.set_primary("image", target)
    detail = f"ORM {result['width']}x{result['height']} {human_bytes(result['bytes'])}"
    if result["warnings"]:
        detail += f"; {'; '.join(result['warnings'])}"
    return {"status": "WARNING" if result["warnings"] else "PASS", "detail": detail}


def _image_atlas(ctx: Context) -> dict:
    source = ctx.input("source")
    if not source.is_dir():
        raise RunFailed(f"atlas input is not a directory: {source}")
    files = sorted(
        path for path in source.iterdir()
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
    )
    if not files:
        raise RunFailed(f"atlas input has no images: {source}")
    if len(files) > images.ATLAS_MAX_FRAMES:
        raise RunFailed(
            f"atlas accepts at most {images.ATLAS_MAX_FRAMES} images, got {len(files)}; "
            "split the folder into smaller batches"
        )
    copied = []
    provenance = ctx.job.data.setdefault("sources", {}).setdefault("source_frames", [])
    try:
        for path in files:
            record = ctx.asset.add_input(path, "image", save=False)
            copied.append(ctx.project.root / record["path"])
            provenance.append({
                "name": path.name,
                "original": str(path.resolve()),
                "sha256": record["sha256"],
                "input": record["path"],
            })
    finally:
        # One manifest write for the batch; a crash mid-loop still records what was copied.
        ctx.asset.save()
    ctx.job.save()
    target = ctx.asset.path("outputs", "atlas.png")
    metadata = ctx.asset.path("outputs", "atlas.json")
    result = images.make_atlas(
        copied,
        target,
        metadata,
        columns=int(ctx.params.get("columns", 4)),
        padding=int(ctx.params.get("padding", 2)),
    )
    ctx.outputs["image"] = target
    ctx.artifact(target, "texture", "atlas")
    ctx.artifact(metadata, "data", "atlas-metadata")
    ctx.asset.set_primary("image", target)
    return {"status": "PASS", "detail": f"{len(files)} frames, {result['width']}x{result['height']}"}


def _glb_inspect(ctx: Context) -> dict:
    source = ctx.mesh()
    ctx.outputs["source_mesh"] = source
    ctx.artifact(source, "mesh", "converted" if "convert" in ctx.outputs else "source")
    if ctx.asset.primary("mesh") is None:
        ctx.asset.set_primary("mesh", source)
    try:
        stats = inspect_glb(source)
    except GlbError as exc:
        # A file that cannot be read as a GLB is a validation result, not a crash.
        ctx.validation.append({"id": "GLB-001", "status": "FAIL", "artifact": source.name, "detail": str(exc)})
        return {"status": "FAIL", "detail": str(exc)}
    ctx.outputs["stats"] = stats
    ctx.report(f"{source.stem}-inspect.json", stats)
    return {
        "status": "PASS",
        "detail": f"{stats['triangles']} tris, {stats['vertices']} verts, {stats['materials']} materials, {stats['bytes']} bytes",
    }


def _genus_param(params: dict) -> int | None:
    raw = str(params.get("expect_genus") if params.get("expect_genus") is not None else "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise RunFailed(f"expect_genus must be a whole number of handles (0 solid, 1 ring), got {raw!r}") from exc
    if not 0 <= value <= 10_000:
        raise RunFailed(f"expect_genus must be 0 or more, got {value}")
    return value


def _glb_validate(ctx: Context) -> dict:
    source = ctx.mesh()
    report = validate_glb(source, _genus_param(ctx.params))
    if official.available(ctx.project):
        report["checks"] = [
            official.check(ctx.project, source) if check["id"] == "GLB-014" else check
            for check in report["checks"]
        ]
        summary = {status: 0 for status in ("PASS", "WARNING", "FAIL", "NOT_TESTED")}
        for item in report["checks"]:
            summary[item["status"]] += 1
        report["summary"] = summary
        report["status"] = "FAIL" if summary["FAIL"] else ("WARNING" if summary["WARNING"] else "PASS")
    ctx.report(f"{source.stem}-validation.json", report)
    for check in report["checks"]:
        ctx.validation.append({"artifact": source.name, **check})
    detail = ", ".join(f"{key}={value}" for key, value in report["summary"].items())
    failing = [check for check in report["checks"] if check["status"] == "FAIL"]
    if failing:
        detail += "; " + "; ".join(f"{check['id']}: {check['detail']}" for check in failing[:3])
    return {"status": report["status"], "detail": detail}


def _glb_optimize(ctx: Context) -> dict:
    provider = _provider(ctx, "gltf-transform")
    source = ctx.mesh()
    target = ctx.asset.path("outputs", f"{source.stem}-optimized.glb")
    command = list(provider.get("command") or [provider["path"]]) + [
        "optimize",
        str(source),
        str(target),
        "--compress",
        "false",
        "--flatten",
        "false",
        "--instance",
        "false",
        "--join",
        "false",
        "--palette",
        "false",
        "--simplify",
        "false",
        "--texture-compress",
        "false",
        "--prune",
        "true",
        "--prune-solid-textures",
        "false",
        "--weld",
        "true",
    ]
    from .util import run

    result = run(command, timeout=float(ctx.params.get("timeout") or 300), cwd=ctx.project.root)
    ctx.job.log("gltf-transform: " + " ".join(command))
    if result.get("timed_out"):
        raise RunFailed("gltf-transform timed out")
    if result["returncode"] != 0:
        raise RunFailed(f"gltf-transform exited {result['returncode']}: {(result['stderr'] or result['stdout'])[-800:]}")
    stats = inspect_glb(target)
    ctx.outputs["mesh"] = target
    ctx.outputs["optimized_stats"] = stats
    ctx.artifact(target, "mesh", "optimized")
    ctx.asset.set_primary("mesh", target)
    return {"status": "PASS", "detail": f"{stats['triangles']} tris, {stats['bytes']} bytes"}


def _glb_compare(ctx: Context) -> dict:
    source = Path(ctx.outputs.get("source_mesh") or ctx.mesh())
    optimized = ctx.outputs.get("mesh")
    if not optimized or Path(optimized) == source:
        raise RunFailed("glb.compare needs an optimized mesh")
    report = compare_glb(source, optimized)
    ctx.report(f"{source.stem}-comparison.json", report)
    delta = report["delta"]
    return {
        "status": "PASS",
        "detail": f"bytes {delta['bytes']:+d}, triangles {delta['triangles']:+d}, vertices {delta['vertices']:+d}",
    }


def _blender_gameready(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    source = ctx.mesh()
    ctx.outputs.setdefault("source_mesh", source)
    budget_name = str(ctx.params.get("budget") or "game")
    try:
        target_tris, texture_cap, hard_cap = gameready.resolve_budget(
            budget_name,
            int(ctx.params.get("tris") or 0),
            int(ctx.params.get("texture") or 0),
        )
    except ValueError as exc:
        raise RunFailed(str(exc)) from exc
    target = ctx.asset.path("outputs", f"{source.stem}-gameready.glb")
    result = adapters.blender_gameready(
        provider,
        source,
        target,
        target_tris,
        texture_cap,
        timeout=float(ctx.params.get("timeout") or 900),
        animations=bool(ctx.params.get("animations", True)),
    )
    # Blender writes a zero tangent where the collapse left a triangle with no
    # UV area; glTF needs unit vectors and the official validator insists.
    repaired = repair_unit_vectors(target)
    stats = inspect_glb(target)
    before = int((ctx.outputs.get("stats") or {}).get("triangles") or 0)
    try:
        gameready.reject_over_cap(stats["triangles"], hard_cap, budget_name)
    except ValueError as exc:
        target.unlink(missing_ok=True)
        raise ValidationFailed(f"{exc} Source had {before}.") from exc
    ctx.outputs["mesh"] = target
    report = result.get("report") or {}
    report["triangle_cap"] = hard_cap
    report["triangles"] = stats["triangles"]
    report["repaired"] = repaired
    ctx.outputs["gameready"] = report
    ctx.artifact(target, "mesh", "gameready")
    ctx.asset.set_primary("mesh", target)
    shrunk = [
        item for item in (report.get("textures") or [])
        if item.get("before") != item.get("after")
    ]
    dropped = int((ctx.outputs.get("stats") or {}).get("animations") or 0) - stats["animations"]
    detail = (
        f"{stats['triangles']} tris (cap {hard_cap}, asked {target_tris}); "
        f"texture cap {texture_cap}; {len(shrunk)} texture(s) resized"
    )
    if repaired["normals"] or repaired["tangents"]:
        detail += f"; {repaired['tangents']} tangent(s) and {repaired['normals']} normal(s) that were not unit length rewritten"
    morphs = report.get("morphs") or []
    if morphs:
        detail += "; shape keys kept: " + ", ".join(
            f"{item['object']} {len(item['keys'])}" + (" (rebuilt on the collapsed mesh)" if item.get("transferred") else "")
            for item in morphs[:6])
    if dropped > 0:
        why = "animations=false" if not ctx.params.get("animations", True) else "the exporter wrote fewer clips"
        return {"status": "WARNING", "detail": detail + f"; {dropped} animation(s) were NOT carried over ({why})"}
    return {"status": "PASS", "detail": detail}


def _blender_convert(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    name = (ctx.recipe.get("input") or {}).get("name") or "source"
    original = ctx.inputs.get(name) or next(iter(ctx.inputs.values()), None)
    if original is None or not Path(original).is_file():
        raise RunFailed("mesh-convert needs one mesh file as --input")
    original = Path(original)
    if original.suffix.lower() not in adapters.CONVERTIBLE:
        raise RunFailed(f"{original.suffix or 'this file'} is not a convertible mesh format; supported: {', '.join(adapters.CONVERTIBLE)}")
    target = ctx.asset.path("outputs", f"{original.stem}.glb")
    # Read the source where it lies: an .obj needs its .mtl, a .gltf its .bin
    # and textures. The project keeps a copy of the main file as provenance.
    result = adapters.blender_convert(
        provider, original, target,
        animations=bool(ctx.params.get("animations", True)),
        timeout=float(ctx.params.get("timeout") or 900),
    )
    report = result.get("report") or {}
    ctx.outputs["mesh"] = target
    ctx.outputs["convert"] = report
    ctx.report(f"{original.stem}-convert.json", {"source_format": original.suffix.lower(), **report})
    return {
        "status": "PASS",
        "detail": (f"{original.suffix.lower()} -> glb via {report.get('importer', 'Blender')}; "
                   f"{report.get('meshes', '?')} mesh(es), {report.get('armatures', 0)} armature(s), {report.get('actions', 0)} action(s)"),
    }


def _blender_sample(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    target = ctx.asset.path("outputs", "blender-sample.glb")
    adapters.blender_build(provider, target, timeout=float(ctx.params.get("timeout") or 240))
    stats = inspect_glb(target)
    ctx.outputs["mesh"] = target
    ctx.artifact(target, "mesh", "blender-sample")
    ctx.asset.set_primary("mesh", target)
    return {"status": "PASS", "detail": f"Blender {provider.get('version')}; {stats['triangles']} tris"}


def _blender_skills(ctx: Context) -> tuple[dict, dict, Path]:
    skills = _provider(ctx, "blender-skills")
    blender = _provider(ctx, "blender")
    skills_dir = Path((skills.get("details") or {}).get("skills_dir") or "")
    if not skills_dir.is_dir():
        raise RunFailed(f"blender-skills catalog is missing: {skills_dir}")
    return skills, blender, skills_dir


def _blender_blend(ctx: Context) -> Path:
    blend = ctx.outputs.get("blend")
    if blend is None:
        blend = ctx.input("blend")
    blend = Path(blend)
    if not blend.is_file():
        raise RunFailed(f"Blender source file is missing: {blend}")
    return blend


def _blender_skills_build(ctx: Context) -> dict:
    skills, blender, _ = _blender_skills(ctx)
    script = Path(__file__).resolve().parent / "data" / "blender" / "procedural_crate.py"
    target = ctx.asset.path("outputs", "blender-asset.blend")
    data, _ = adapters.blender_skills_exec(
        skills, blender, script, ["--out", str(target)],
        timeout=float(ctx.params.get("timeout") or 300), cwd=ctx.project.root,
    )
    if not target.is_file() or target.stat().st_size < 1000:
        raise RunFailed("blender-skills build reported success but wrote no .blend")
    ctx.outputs["blend"] = target
    ctx.artifact(target, "source", "blend")
    return {"status": "PASS", "detail": f"{data.get('polygons', 0)} polygons; {target.name}"}


def _drop_save_backup(blend: Path) -> None:
    """Saving over an existing .blend makes Blender write `<name>.blend1`.
    That copy is the pre-step file, already kept as its own artifact, so it is
    removed instead of left unrecorded in the asset."""
    backup = blend.with_name(blend.name + "1")
    if backup.is_file():
        backup.unlink()


def _blender_skills_material(ctx: Context) -> dict:
    skills, blender, skills_dir = _blender_skills(ctx)
    built = _blender_blend(ctx)
    # Keep the build stage immutable: material edits get their own .blend so the
    # recorded hash for the build artifact never goes stale.
    blend = ctx.asset.path("outputs", "blender-asset-material.blend")
    shutil.copy2(built, blend)
    script = skills_dir / "blender-pbr-materials" / "scripts" / "build_pbr_material.py"
    preset = str(ctx.params.get("preset") or "wood")
    data, _ = adapters.blender_skills_exec(
        skills, blender, script,
        ["--name", "M_BlenderAsset", "--preset", preset, "--objects", "SM_Crate", "--save", str(blend)],
        blend=blend, timeout=float(ctx.params.get("timeout") or 300), cwd=ctx.project.root,
    )
    _drop_save_backup(blend)
    assigned = data.get("assigned") or []
    if "SM_Crate" not in assigned:
        raise RunFailed(f"blender-skills did not assign the material: {data}")
    ctx.outputs["blend"] = blend
    ctx.artifact(blend, "source", "blend-material")
    ctx.report("blender-material.json", data)
    return {"status": "PASS", "detail": f"{data.get('material')} preset={preset}"}


def _blender_qa_gate(data: dict, warning_note: str) -> tuple[bool, str]:
    """A QA pass is not a clean pass while warnings are unacknowledged."""
    objects = data.get("objects") or {}
    triangles = sum(int(item.get("tris") or 0) for item in objects.values() if isinstance(item, dict))
    errors = data.get("errors") or []
    warnings = data.get("warnings") or []
    accepted = bool(warnings and warning_note)
    passed = bool(data.get("pass")) and not errors and (not warnings or accepted)
    detail = f"{triangles} tris; ground_z={data.get('ground_z')}; {len(errors)} error(s), {len(warnings)} warning(s)"
    if warnings and not accepted:
        detail += "; warnings need a fix or --set warning_note=<reason>"
    return passed, detail


def _blender_visual_review(visual_review: str, approval_note: str) -> tuple[str, str]:
    if visual_review not in ("pending", "approved"):
        raise RunFailed("visual_review must be pending or approved")
    if visual_review == "approved":
        if not approval_note:
            raise RunFailed("visual_review=approved requires approval_note describing the inspection")
        return "PASS", f"visual review approved: {approval_note}"
    return "NOT_TESTED", "review sheets generated; visual inspection pending"


def _qa_objects(recipe: dict, params: dict) -> list[str]:
    """Objects the QA gate checks. `blender-pipeline` builds SM_Crate and has no
    `object` parameter; a recipe that declares one (blender-qa) checks the
    named objects, or every mesh when it is left empty."""
    if "object" not in (recipe.get("params") or {}):
        return ["SM_Crate"]
    return str(params.get("object") or "").split()


def _blender_skills_qa(ctx: Context) -> dict:
    skills, blender, skills_dir = _blender_skills(ctx)
    blend = _blender_blend(ctx)
    objects = _qa_objects(ctx.recipe, ctx.params)
    selection = ["--objects", *objects] if objects else []
    warning_note = str(ctx.params.get("warning_note") or "").strip()
    visual_review = str(ctx.params.get("visual_review") or "pending")
    approval_note = str(ctx.params.get("approval_note") or "").strip()
    visual_status, visual_detail = _blender_visual_review(visual_review, approval_note)

    qa_script = skills_dir / "blender-asset-qa" / "scripts" / "qa_check.py"
    profile = str(ctx.params.get("profile") or "game")
    if profile not in ("game", "render", "print", "roblox"):
        raise RunFailed(f"profile must be game, render, print or roblox, got {profile!r}")
    # qa_check skips its overlap checks above --max-tris and still passes; a print shell is often
    # over the 300k default, so print runs with no cap (AssetForge's print checks follow).
    args = ["--profile", profile, *(["--max-tris", "100000000"] if profile == "print" else []), *selection]
    data, _ = adapters.blender_skills_exec(
        skills, blender, qa_script, args, blend=blend,
        timeout=float(ctx.params.get("timeout") or 300), cwd=ctx.project.root,
    )
    qa_report = ctx.report("blender-qa.json", data)
    passed, detail = _blender_qa_gate(data, warning_note)
    errors = data.get("errors") or []
    warnings = data.get("warnings") or []
    warnings_accepted = bool(warnings and warning_note)
    triangles = sum(int(item.get("tris") or 0) for item in (data.get("objects") or {}).values() if isinstance(item, dict))
    ctx.validation.append({
        "artifact": blend.name,
        "id": "BLENDER-QA",
        "status": "PASS" if passed else "FAIL",
        "detail": detail,
    })

    reviews = []
    review_script = skills_dir / "blender-asset-qa" / "scripts" / "review_shots.py"
    for mode in ("random", "wire"):
        target = ctx.asset.path("previews", f"blender-qa-{mode}.png")
        adapters.blender_skills_exec(
            skills, blender, review_script,
            ["--out", str(target), "--mode", mode, "--res", "512", *selection],
            blend=blend, timeout=float(ctx.params.get("timeout") or 300), cwd=ctx.project.root,
        )
        if not target.is_file() or target.stat().st_size < 1000:
            raise RunFailed(f"blender-asset-qa wrote no {mode} review sheet")
        ctx.artifact(target, "preview", f"blender-qa-{mode}")
        reviews.append({"mode": mode, "path": ctx.asset.relative(target)})

    ctx.validation.append({
        "artifact": blend.name,
        "id": "BLENDER-QA-RENDER",
        "status": "PASS",
        "detail": "random and wire review sheets generated; rendering is not visual approval",
    })
    ctx.validation.append({
        "artifact": blend.name,
        "id": "BLENDER-QA-VISUAL",
        "status": visual_status,
        "detail": visual_detail,
    })

    details = skills.get("details") or {}
    ctx.asset.manifest.setdefault("provenance", {})["blender_skills"] = {
        "version": skills.get("version"),
        "revision": details.get("revision"),
        "skills": details.get("skills"),
        "qa": {
            "pass": passed,
            "triangles": triangles,
            "ground_z": data.get("ground_z"),
            "errors": errors,
            "warnings": warnings,
            "warnings_accepted": warnings_accepted,
            "warning_note": warning_note if warnings else "",
            "report": qa_report.name,
        },
        "visual_review": {
            "status": visual_review,
            "note": approval_note if visual_review == "approved" else "",
            "recorded": now_iso() if visual_review == "approved" else None,
        },
        "reviews": reviews,
    }
    ctx.asset.save()
    if errors and profile == "print" and "blender.print_qa" in (ctx.recipe.get("steps") or []):
        # Let the print checks run and name the real cause (upstream calls a sealed void "normals pointing
        # inward"); BLENDER-QA stays FAIL and the print step fails the job afterwards.
        ctx.outputs["qa_failed"] = f"blender-asset-qa gate failed: {errors[0]}"
        return {"status": "WARNING", "detail": ctx.outputs["qa_failed"] + "; AssetForge print checks follow"}
    if errors:
        raise ValidationFailed(f"blender-asset-qa gate failed: {errors[0]}")
    if warnings and not warnings_accepted:
        raise ValidationFailed(
            f"blender-asset-qa reported {len(warnings)} warning(s); fix them or "
            "pass --set warning_note=<reason for accepting>"
        )
    if not passed:
        raise ValidationFailed("blender-asset-qa reported failure without error or warning details")
    return {
        "status": "PASS",
        "detail": f"{triangles} tris; QA {len(warnings)} warning(s); 2 review sheets; visual {visual_review}",
    }



def _param_float(ctx: Context, name: str, default: str) -> float:
    raw = ctx.params.get(name, default)
    try:
        return float(str(raw).strip())
    except ValueError as exc:
        raise RunFailed(f"{name} must be a number, got {raw!r}") from exc


def _res_margin_args(ctx: Context) -> list[str]:
    res = int(ctx.params.get("res") or 2048)
    margin = int(ctx.params.get("margin_px") or 8)
    if not 64 <= res <= 8192:
        raise RunFailed("res must be between 64 and 8192")
    if not 0 <= margin <= 256:
        raise RunFailed("margin_px must be between 0 and 256")
    return ["--res", str(res), "--margin-px", str(margin)]


def _blender_skills_run(ctx: Context) -> dict:
    skills, blender, skills_dir = _blender_skills(ctx)
    blend = _blender_blend(ctx)
    recipe_id = str(ctx.recipe.get("id") or "")
    operation = str(ctx.params.get("operation") or "").strip()
    # Keep the runner surface explicit: each whitelisted operation maps to one
    # upstream script and only its documented arguments.
    operations = {
        "blender-optimize": {
            "mesh-stats": ("blender-game-optimization", "mesh_stats.py", False),
            "make-lods": ("blender-game-optimization", "make_lods.py", True),
        },
        "blender-retopo-uv": {
            "auto-retopo": ("blender-retopology-uv", "auto_retopo.py", True),
            "uv-pack": ("blender-retopology-uv", "uv_pack.py", True),
            "texel-density": ("blender-retopology-uv", "texel_density.py", bool(str(ctx.params.get("target") or "").strip())),
        },
    }
    mapping = operations.get(recipe_id, {}).get(operation)
    if mapping is None:
        raise RunFailed(f"unsupported blender-skills operation for {recipe_id}: {operation}")
    skill, script_name, mutating = mapping
    script = skills_dir / skill / "scripts" / script_name
    args = []
    for item in str(ctx.params.get("objects") or "").split():
        args.append(item)
    if args:
        args = ["--objects", *args]
    if operation == "mesh-stats" and ctx.params.get("budget"):
        args += ["--budget", str(ctx.params["budget"])]
    result_blend = ctx.asset.path("outputs", f"blender-{operation}.blend") if mutating else None
    if operation == "make-lods":
        ratios = str(ctx.params.get("ratios") or "0.5 0.25").split()
        try:
            ratio_values = [float(item) for item in ratios]
        except ValueError as exc:
            raise RunFailed("ratios must be space-separated numbers between 0 and 1") from exc
        if not ratio_values or any(not 0.0 < item < 1.0 for item in ratio_values):
            raise RunFailed("ratios must be space-separated numbers between 0 and 1")
        args += ["--ratios", *(str(item) for item in ratio_values)]
        if ctx.params.get("symmetry"):
            args.append("--symmetry")
        if ctx.params.get("cleanup"):
            args.append("--cleanup")
        if ctx.params.get("rename"):
            args.append("--rename")
        if ctx.params.get("collection"):
            args += ["--collection", str(ctx.params["collection"])]
    elif operation == "auto-retopo":
        method = (str(ctx.params.get("method") or "").strip() or "decimate")
        if method not in {"quadriflow", "decimate", "planar"}:
            raise RunFailed("method must be one of quadriflow, decimate, planar")
        args += ["--method", method]
        tris = _param_float(ctx, "tris", "10000")
        if tris < 1:
            raise RunFailed("tris must be at least 1")
        args += ["--tris", str(int(tris))]
        if str(ctx.params.get("voxel") or "").strip():
            voxel = _param_float(ctx, "voxel", "0")
            if voxel < 0:
                raise RunFailed("voxel must be zero or positive")
            args += ["--voxel", str(voxel)]
        if ctx.params.get("symmetry"):
            args.append("--symmetry")
    elif operation == "uv-pack":
        method = (str(ctx.params.get("method") or "").strip() or "smart")
        if method not in {"smart", "seams", "min_stretch"}:
            raise RunFailed("method must be one of smart, seams, min_stretch")
        args += ["--method", method]
        args += ["--angle", str(_param_float(ctx, "angle", "66"))]
        if str(ctx.params.get("seams_from_sharp") or "").strip():
            args += ["--seams-from-sharp", str(_param_float(ctx, "seams_from_sharp", "60"))]
        args += _res_margin_args(ctx)
        if ctx.params.get("lightmap"):
            args.append("--lightmap")
        args += ["--shape", str(ctx.params.get("shape") or "AABB")]
    elif operation == "texel-density":
        args += _res_margin_args(ctx)
        if str(ctx.params.get("target") or "").strip():
            target = _param_float(ctx, "target", "512")
            if target <= 0:
                raise RunFailed("target must be at least 1 px/m")
            args += ["--set", str(target)]
    if result_blend is not None:
        args += ["--save", str(result_blend)]
    data, _ = adapters.blender_skills_exec(
        skills, blender, script, args, blend=blend,
        timeout=float(ctx.params.get("timeout") or 300), cwd=ctx.project.root,
    )
    report = ctx.report(f"blender-{operation}.json", data)
    if data.get("ok") is not True:
        raise RunFailed(f"blender-skills {operation} reported failure: {data}")
    ctx.validation.append({
        "artifact": result_blend.name if result_blend else blend.name,
        "id": "BLENDER-SKILL",
        "status": "PASS",
        "detail": f"{recipe_id} {operation}",
    })
    if result_blend is not None:
        _drop_save_backup(result_blend)
        if not result_blend.is_file() or result_blend.stat().st_size < 1000:
            raise RunFailed(f"blender-skills {operation} wrote no output .blend")
        ctx.outputs["blend"] = result_blend
        ctx.artifact(result_blend, "source", f"blender-{operation}")
    return {"status": "PASS", "detail": f"{operation}; report {report.name}"}


def _blender_skills_export(ctx: Context) -> dict:
    skills, blender, skills_dir = _blender_skills(ctx)
    blend = _blender_blend(ctx)
    target = ctx.asset.path("outputs", "blender-asset.glb")
    script = skills_dir / "blender-export-pipelines" / "scripts" / "export_asset.py"
    data, _ = adapters.blender_skills_exec(
        skills, blender, script,
        ["--preset", "gltf", "--objects", "SM_Crate", "--out", str(target)],
        blend=blend, timeout=float(ctx.params.get("timeout") or 300), cwd=ctx.project.root,
    )
    if not target.is_file() or target.stat().st_size < 100:
        raise RunFailed(f"blender-skills export wrote no GLB: {data}")
    stats = inspect_glb(target)
    ctx.outputs["mesh"] = target
    ctx.artifact(target, "mesh", "deliverable")
    ctx.asset.set_primary("mesh", target)
    return {"status": "PASS", "detail": f"{stats['triangles']} tris; {human_bytes(target.stat().st_size)}"}



def _comfykit_check(ctx: Context) -> dict:
    provider = _provider(ctx, "comfy-forge")
    details = provider.get("details") or {}
    return {"status": "PASS", "detail": f"comfy-forge {provider.get('version') or 'unknown'}; {details.get('presets', 0)} presets"}


def _comfykit_generate(ctx: Context) -> dict:
    provider = _provider(ctx, "comfy-forge")
    root = Path(provider["path"])
    out_dir = ctx.asset.path("outputs", "generated").resolve()
    try:
        out_dir.relative_to(ctx.project.root.resolve())
    except ValueError as exc:
        raise RunFailed("refusing to write comfy-forge output outside the project") from exc
    out_dir.mkdir(parents=True, exist_ok=True)
    params = dict(ctx.params)
    if int(params.get("seed", -1)) < 0:
        # Pick the seed here, so the run can be repeated from its record.
        params["seed"] = secrets.randbelow(2 ** 31 - 1)
        ctx.params["seed"] = params["seed"]
    try:
        with comfybackend.swarm(root, str(params.get("backend") or "auto"), ctx.asset.path("work", "swarmui.log")) as (port, how):
            ctx.job.log(f"comfy-forge images: {how}")
            result = adapters.comfykit_generate(root, params, out_dir, timeout=float(params.get("timeout") or 900), port=port,
                                                init_image=ctx.copied.get("init"))
    except comfybackend.BackendError as exc:
        raise ProviderMissing(str(exc)) from exc
    files = adapters.comfykit_images(out_dir)
    if not files:
        raise RunFailed("comfy-forge reported success but produced no images in the assigned output folder")
    files = _rename_generated(files, str(params.get("name") or "").strip() or str(params.get("prompt") or ""))
    role = ctx.role("comfykit.generate", "image")
    for path in files:
        ctx.artifact(path, role, "generated")
    ctx.set_pictures(files)
    ctx.report("image-generation.json", {
        "backend": how, "prompt": result.get("prompt"), "preset": params.get("preset"), "model": params.get("model") or None,
        "seed": params["seed"], "width": int(params.get("width") or 1024), "height": int(params.get("height") or 1024),
        "steps": int(params.get("steps") or 0) or None, "cfg": str(params.get("cfg") or "") or None,
        "negative": str(params.get("negative") or "") or None, "init_image": ctx.copied["init"].name if "init" in ctx.copied else None,
        "creativity": str(params.get("creativity") or "") or None, "lora": str(params.get("lora") or "") or None,
        "transparent": bool(params.get("transparent") or False), "seamless": bool(result.get("seamless")),
        "files": [path.name for path in files],
    })
    ctx.validation.append({"artifact": files[0].name, "id": "GEN-VISUAL", "status": "NOT_TESTED",
                           "detail": "the picture was generated, not looked at; open it before using it"})
    return {"status": "PASS", "detail": f"{len(files)} image(s), seed {params['seed']}, through {how}"}


def _comfykit_edit(ctx: Context) -> dict:
    """Instruction-guided image-to-image edit through comfy-forge.

    The source picture is the init image at its native size (width/height
    0 in the recipe keeps it); creativity is the img2img strength. Works
    with any preset/model the installed comfy-forge has — with a modern
    edit model installed in SwarmUI (Qwen-Image-Edit, FLUX Kontext) pass
    it as model= and the same path becomes instruction editing; today's
    shipped presets give a prompt-guided img2img restyle. Honest naming:
    the check id says EDIT-VISUAL, not whatever the backend claims.
    """
    provider = _provider(ctx, "comfy-forge")
    root = Path(provider["path"])
    source = ctx.copied.get("image") or ctx.copied.get("init") or ctx.image_input()
    try:
        info = images.inspect_image(source)
    except images.ImageError as exc:
        raise RunFailed(str(exc)) from exc
    out_dir = ctx.asset.path("outputs", "generated").resolve()
    try:
        out_dir.relative_to(ctx.project.root.resolve())
    except ValueError as exc:
        raise RunFailed("refusing to write comfy-forge output outside the project") from exc
    out_dir.mkdir(parents=True, exist_ok=True)
    params = dict(ctx.params)
    if not int(params.get("width") or 0):
        params["width"] = info["width"]
    if not int(params.get("height") or 0):
        params["height"] = info["height"]
    if not str(params.get("creativity") or "").strip():
        params["creativity"] = "0.45"
    if int(params.get("seed", -1)) < 0:
        params["seed"] = secrets.randbelow(2 ** 31 - 1)
        ctx.params["seed"] = params["seed"]
    mask_path, mask_report, mask_image, outside_shape, protect_image = _edit_mask(ctx, params, source, info)
    try:
        with comfybackend.swarm(root, str(params.get("backend") or "auto"), ctx.asset.path("work", "swarmui.log")) as (port, how):
            ctx.job.log(f"comfy-forge edit: {how}")
            result = adapters.comfykit_generate(root, params, out_dir, timeout=float(params.get("timeout") or 900), port=port,
                                                init_image=source, mask_image=mask_path)
    except comfybackend.BackendError as exc:
        raise ProviderMissing(str(exc)) from exc
    files = adapters.comfykit_images(out_dir)
    if not files:
        raise RunFailed("comfy-forge reported success but produced no edited image in the assigned output folder")
    files = _rename_generated(files, str(params.get("name") or "edited"))
    measured = None
    if mask_image is not None:
        measured = _edit_paste_and_measure(ctx, params, source, files, mask_image, outside_shape, protect_image)
    role = ctx.role("comfykit.edit", "image")
    for path in files:
        ctx.artifact(path, role, "edited")
    ctx.set_pictures(files)
    compare = ctx.asset.path("previews", f"{_base(source)}-edit-compare.png")
    lattice.compare_pair(source, files[0], compare)
    ctx.artifact(compare, "preview", "edit comparison")
    ctx.report("image-edit.json", {
        "backend": how, "prompt": result.get("prompt"), "preset": params.get("preset") or None,
        "model": params.get("model") or None, "seed": params["seed"],
        "width": int(params["width"]), "height": int(params["height"]),
        "creativity": str(params.get("creativity") or "") or None,
        "negative": str(params.get("negative") or "") or None,
        "source": source.name, "source_size": [info["width"], info["height"]],
        "mask": mask_report,
        "mask_paste": bool(params.get("mask_paste", True)) if mask_image is not None else None,
        "differences": measured,
        "files": [path.name for path in files],
    })
    if measured is not None:
        ctx.validation.extend(_edit_checks(files[0].name, measured, bool(params.get("mask_paste", True))))
    ctx.validation.append({"artifact": files[0].name, "id": "IMAGE-EDIT", "status": "PASS",
                           "detail": f"edited through {how} (creativity {params.get('creativity')}, "
                                     f"{params.get('preset') or 'preset default'}{', model ' + str(params.get('model')) if params.get('model') else ''})"})
    visual_status, visual_detail = _blender_visual_review(
        str(params.get("visual_review") or "pending"), str(params.get("approval_note") or ""))
    ctx.validation.append({"artifact": compare.name, "id": "EDIT-VISUAL",
                           "status": visual_status, "detail": visual_detail})
    return {"status": "PASS", "detail": f"{len(files)} edited image(s), seed {params['seed']}, through {how}"}


def _edit_mask(ctx: Context, params: dict, source: Path, info: dict):
    """The inpaint mask image-edit sends: (path or None, report label,
    effective mask image or None, hard outside shape, protect image).

    A `mask=` input wins over `mask_region`; a region mask is built from the
    lattice bands at the source size with `mask_falloff`, `mask_center` and
    `mask_feather`, feathered inward by default (`mask_edge=inside`) so
    nothing outside the region is half-repainted. A `protect=` picture
    (white = keep) is taken out of whichever mask is used."""
    from PIL import Image

    mask_path = ctx.copied.get("mask")
    protect_path = ctx.copied.get("protect")
    region = lattice.canonical(params.get("mask_region"))
    if mask_path is None and not region and protect_path is None:
        return None, None, None, None, None
    try:
        clean = lattice.validate_mask_params(params)
    except lattice.LatticeError as exc:
        raise RunFailed(str(exc)) from exc
    size = (info["width"], info["height"])
    if mask_path is not None:
        mask = Image.open(mask_path).convert("L")
        if mask.size != size:
            mask = mask.resize(size, Image.Resampling.BILINEAR)
        outside_shape = mask
        label = mask_path.name
    elif region:
        hard = lattice.region_mask(size[0], size[1], region, clean["falloff"], clean["center"], feather=0)
        default_feather = max(6.0, min(size) * 0.018)
        feather = default_feather if clean["feather"] is None else clean["feather"]
        if clean["edge"] == "inside":
            mask = lattice.inward_feather(hard, feather)
        else:
            mask = lattice.region_mask(size[0], size[1], region, clean["falloff"], clean["center"], feather=feather)
        outside_shape = hard if clean["edge"] == "inside" else mask
        label = f"region:{region}"
    else:
        # protect alone: edit everywhere except the protected pixels.
        mask = Image.new("L", size, 255)
        outside_shape = mask
        label = "whole picture"
    protect = None
    if protect_path is not None:
        protect = Image.open(protect_path).convert("L")
        label += f" minus protect:{protect_path.name}"
    effective = lattice.effective_mask(mask, protect)
    path = ctx.asset.path("work", f"{_base(source)}-edit-mask.png")
    path.parent.mkdir(parents=True, exist_ok=True)
    effective.save(path)
    ctx.artifact(path, "source", f"edit mask ({label})")
    return path, label, effective, outside_shape, protect


def _edit_paste_and_measure(ctx: Context, params: dict, source: Path, files: list[Path],
                            mask, outside_shape, protect) -> dict:
    """Measure the backend's own result against the source, then (unless
    mask_paste=false) blend it back through the mask so untouched pixels are
    the source's, and measure the delivered picture too."""
    raw = lattice.masked_differences(source, files[0], mask, protect, outside=outside_shape)
    if bool(params.get("mask_paste", True)):
        for path in files:
            kept = ctx.asset.path("work", f"{path.stem}-raw{path.suffix}")
            kept.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, kept)
            ctx.artifact(kept, "intermediate", "backend output before paste-back")
            lattice.paste_masked(source, kept, mask, path)
    final = lattice.masked_differences(source, files[0], mask, protect, outside=outside_shape)
    return {"raw": raw, "final": final, "tolerance": lattice.EDIT_TOLERANCE}


def _edit_checks(artifact: str, measured: dict, pasted: bool) -> list[dict]:
    """EDIT-OUTSIDE / EDIT-PROTECT on the delivered picture, with the
    backend's own drift (before paste-back) in the detail."""
    tol = measured["tolerance"]
    raw, final = measured["raw"], measured["final"]
    checks = []

    def fmt(value):
        return "n/a" if value is None else f"{value:g}"

    if final.get("outside") is not None:
        status = "PASS" if final["outside"] <= tol else "WARNING"
        detail = (f"mean change outside the mask {fmt(final['outside'])} (tolerance {tol:g}); backend output "
                  f"before {'paste-back' if pasted else 'delivery'} {fmt(raw.get('outside'))}, "
                  f"feather {fmt(raw.get('feather'))}, inside {fmt(raw.get('inside'))}")
        if status != "PASS":
            detail += "; pixels the mask excluded changed: keep mask_paste=true or tighten the mask"
        checks.append({"artifact": artifact, "id": "EDIT-OUTSIDE", "status": status, "detail": detail})
    if final.get("protected") is not None:
        status = "PASS" if final["protected"] <= tol else "WARNING"
        checks.append({"artifact": artifact, "id": "EDIT-PROTECT", "status": status,
                       "detail": f"mean change on protected pixels {fmt(final['protected'])} (tolerance {tol:g}); "
                                 f"backend repainted them by {fmt(raw.get('protected'))} before "
                                 f"{'paste-back' if pasted else 'delivery'}"})
    return checks


def _rename_generated(files: list[Path], wanted: str) -> list[Path]:
    """Give generated pictures names a game can use. SwarmUI names a file
    after the whole prompt and model, with spaces and commas; every map made
    from it would inherit that. A sidecar comfy-forge wrote follows its picture."""
    stem = "-".join(slugify(wanted, fallback="image").split("-")[:5])[:48].strip("-") or "image"
    renamed = []
    for index, path in enumerate(files):
        target = path.with_name(f"{stem}{'' if index == 0 else f'-{index + 1}'}{path.suffix.lower()}")
        if target != path:
            path.replace(target)
            sidecar = path.with_name(path.name + ".json")
            if sidecar.is_file():
                sidecar.replace(target.with_name(target.name + ".json"))
        renamed.append(target)
    return renamed


def _comfykit_import(ctx: Context) -> dict:
    _provider(ctx, "comfy-forge")
    source_dir = Path(ctx.input("source"))
    if not source_dir.is_dir():
        raise RunFailed(f"not a directory: {source_dir}")
    files = sorted(
        (item for item in source_dir.iterdir() if item.suffix.lower() in IMAGE_SUFFIXES),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    limit = max(1, min(int(ctx.params.get("limit") or 1), 24))
    if not files:
        raise RunFailed(f"no images in {source_dir}")
    imported = []
    try:
        for path in files[:limit]:
            record = ctx.asset.add_input(path, "image", save=False)
            imported.append(record)
            ctx.artifact(Path(ctx.project.root) / record["path"], "image", "imported", save=False)
    finally:
        ctx.asset.save()
    ctx.outputs["images"] = [Path(ctx.project.root) / item["path"] for item in imported]
    ctx.outputs["image"] = ctx.outputs["images"][0]
    ctx.asset.set_primary("image", ctx.outputs["image"])
    return {"status": "PASS", "detail": f"imported {len(imported)} image(s) from comfy-forge output"}


def _img2threejs_probe(ctx: Context) -> dict:
    provider = _provider(ctx, "img2threejs")
    source = ctx.image_input()
    target = ctx.asset.path("outputs", "img2threejs-probe.json")
    data = adapters.img2threejs_probe(Path(provider["path"]), source, target)
    ctx.artifact(target, "report", "img2threejs-probe")
    suitability = data.get("technicalSuitability") or "unknown"
    status = "PASS" if suitability in ("suitable", "good") else "WARNING"
    return {"status": status, "detail": f"technicalSuitability={suitability}; {len(data.get('warnings') or [])} warning(s)"}


def _img2threejs_codegen(ctx: Context) -> dict:
    provider = _provider(ctx, "img2threejs")
    spec = ctx.input("spec")
    target = ctx.asset.path("outputs", f"{Path(spec).stem}.ts")
    report = ctx.asset.path("work", "img2threejs-blocked.json")
    adapters.img2threejs_codegen(Path(provider["path"]), spec, target, timeout=float(ctx.params.get("timeout") or 120),
                                 pass_id=str(ctx.params.get("pass") or "").strip(), blocked_report=report)
    ctx.artifact(target, "source", "threejs-factory")
    return {"status": "PASS", "detail": f"generated {human_bytes(target.stat().st_size)} of TypeScript"}


# A teardown sim is a small code folder; these caps stop a mistaken input such
# as a whole drive or a node_modules tree from being copied into the project.
TEARDOWN_MAX_FILES = 2000
TEARDOWN_MAX_BYTES = 512 * 1024 * 1024
TEARDOWN_SKIP = {"node_modules", "teardown-out", "__pycache__"}
STILLS = re.compile(r"^(?:\d+(?:\.\d+)?(?:,\d+(?:\.\d+)?){0,23}|every:\d+(?:\.\d+)?)$")
SIZE = re.compile(r"^(\d{2,4})x(\d{2,4})$")
ENTRY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _teardown_entry(ctx: Context, source: Path) -> str:
    """Which folder holds the page's main.js. Upstream's own layout keeps the
    page in `<machine>-live` and imports `../<machine>-shared`, so the whole
    input is copied and the entry is one folder inside it."""
    entry = str(ctx.params.get("entry") or "").strip()
    if entry:
        if not ENTRY.match(entry):
            raise RunFailed("entry must be the name of one folder directly inside the input")
        if not (source / entry / "main.js").is_file():
            raise RunFailed(f"no main.js in {source / entry}")
        return entry
    if (source / "main.js").is_file():
        return ""
    found = sorted(child.name for child in source.iterdir() if child.is_dir() and (child / "main.js").is_file())
    if len(found) == 1:
        return found[0]
    if not found:
        raise RunFailed(f"a teardown sim is a folder with main.js; none in {source} or its folders")
    raise RunFailed(f"{source} holds several sims ({', '.join(found)}); choose one with --set entry=NAME")


def _teardown_copy_sim(ctx: Context, source: Path) -> Path:
    """Copy the sim folder into the asset with its layout intact, so relative
    imports and bundled .glb files still resolve. Links are refused."""
    target = ctx.asset.path("inputs", source.name)
    files: list[Path] = []
    total = 0
    for folder, dirs, names in os.walk(source, followlinks=False):
        here = Path(folder)
        dirs[:] = sorted(name for name in dirs if name not in TEARDOWN_SKIP and not name.startswith("."))
        for name in dirs:
            if (here / name).is_symlink():
                raise RunFailed(f"teardown sim contains a link, which is not copied: {here / name}")
        for name in sorted(names):
            path = here / name
            if path.is_symlink():
                raise RunFailed(f"teardown sim contains a link, which is not copied: {path}")
            files.append(path)
            total += path.stat().st_size
            if len(files) > TEARDOWN_MAX_FILES or total > TEARDOWN_MAX_BYTES:
                raise RunFailed(
                    f"teardown sim is larger than {TEARDOWN_MAX_FILES} files or {human_bytes(TEARDOWN_MAX_BYTES)}; "
                    "pass the folder that holds main.js"
                )
    inputs = ctx.asset.manifest.setdefault("inputs", [])
    for path in files:
        relative = path.relative_to(source)
        copy = target / relative
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, copy)
        inputs.append({
            "path": ctx.asset.relative(copy),
            "name": f"{source.name}/{relative.as_posix()}",
            "kind": "teardown-sim",
            "bytes": copy.stat().st_size,
            "sha256": sha256_file(copy),
        })
    ctx.asset.save()
    ctx.job.data.setdefault("sources", {})["teardown_sim"] = {
        "original": str(source.resolve()),
        "files": len(files),
        "bytes": total,
        "input": ctx.asset.relative(target),
    }
    return target


def _teardown_build(ctx: Context) -> dict:
    provider = _provider(ctx, "teardown")
    node = _provider(ctx, "node")
    source = ctx.input("source")
    if not source.is_dir():
        raise RunFailed(f"teardown input is not a folder: {source}")
    entry = _teardown_entry(ctx, source)
    copied = _teardown_copy_sim(ctx, source)
    sim = copied / entry if entry else copied
    out = ctx.asset.path("outputs", "teardown")
    try:
        page, _ = adapters.teardown_build(
            Path(node["path"]), Path(provider["path"]), sim, out, timeout=float(ctx.params.get("timeout") or 300)
        )
    except adapters.AdapterError as exc:
        raise RunFailed(str(exc)) from exc
    # The page and anything the build placed beside it (external models,
    # decoders listed in <name>.assets.json) are the deliverable.
    try:
        for path in sorted((out / "dist").rglob("*")):
            if path.is_file():
                ctx.artifact(path, "page" if path == page else "page-asset", path.name, save=False)
    finally:
        ctx.asset.save()
    ctx.asset.set_primary("page", page)
    ctx.outputs.update({"page": page, "teardown_out": out, "teardown_name": sim.name})
    ctx.validation.append({
        "artifact": page.name, "id": "TEARDOWN-BUILD", "status": "PASS",
        "detail": f"{human_bytes(page.stat().st_size)} single-file page from {sim.name}/main.js",
    })
    ctx.validation.append({
        "artifact": page.name, "id": "TEARDOWN-RENDER", "status": "NOT_TESTED",
        "detail": "bundled, not opened in a browser; teardown-film renders it",
    })
    return {"status": "PASS", "detail": f"{page.name} {human_bytes(page.stat().st_size)}"}


def _teardown_capture_args(ctx: Context) -> tuple[list[str], str]:
    args: list[str] = []
    size = str(ctx.params.get("size") or "1080x1350").strip()
    match = SIZE.match(size)
    if not match or not all(16 <= int(value) <= 3840 for value in match.groups()):
        raise RunFailed("size must be WIDTHxHEIGHT with each side 16-3840 CSS px")
    args += ["--size", size]
    fps = int(ctx.params.get("fps") or 30)
    if not 1 <= fps <= 120:
        raise RunFailed("fps must be 1-120")
    args += ["--fps", str(fps)]
    end = str(ctx.params.get("to") or "").strip()
    if end:
        try:
            seconds = float(end)
        except ValueError as exc:
            raise RunFailed("to must be a number of seconds") from exc
        if not 0 < seconds <= 600:
            raise RunFailed("to must be more than 0 and at most 600 seconds")
        args += ["--to", end]
    stills = str(ctx.params.get("stills") or "").strip()
    if stills:
        if not STILLS.match(stills):
            raise RunFailed("stills must be a comma list of seconds (at most 24) or every:<step>")
        args += ["--stills", stills, "--cols", str(min(4, max(1, stills.count(",") + 1)))]
    return args, ("png" if stills else "mp4")


def _teardown_capture(ctx: Context) -> dict:
    provider = _provider(ctx, "teardown")
    node = _provider(ctx, "node")
    args, kind = _teardown_capture_args(ctx)
    ffmpeg = _provider(ctx, "ffmpeg")["path"] if kind == "mp4" else None
    page = ctx.outputs.get("page")
    if not page:
        raise RunFailed("teardown.capture needs teardown.build first")
    name = ctx.outputs["teardown_name"]
    target = ctx.asset.path("outputs", f"{name}-sheet.png" if kind == "png" else f"{name}.mp4")
    try:
        result = adapters.teardown_capture(
            Path(node["path"]), Path(provider["path"]), name, ctx.outputs["teardown_out"], target, args,
            ffmpeg=ffmpeg, timeout=float(ctx.params.get("timeout") or 1800),
        )
    except adapters.AdapterError as exc:
        raise RunFailed(str(exc)) from exc
    gpu = next((line.strip() for line in result["stdout"].splitlines() if line.startswith("gpu:")), "")
    role = "preview" if kind == "png" else "video"
    ctx.artifact(target, role, target.name)
    # A review sheet comes with its full-size frames in `<sheet>-frames/`.
    frames = target.with_name(target.stem + "-frames")
    if kind == "png" and frames.is_dir():
        try:
            for frame in sorted(frames.glob("*.png")):
                ctx.artifact(frame, "preview-frame", f"{frames.name}/{frame.name}", save=False)
        finally:
            ctx.asset.save()
    ctx.asset.set_primary(role, target)
    ctx.validation = [item for item in ctx.validation if item["id"] != "TEARDOWN-RENDER"]
    ctx.validation.append({
        "artifact": target.name, "id": "TEARDOWN-RENDER", "status": "PASS",
        "detail": f"rendered in headless Chromium to {target.name} ({human_bytes(target.stat().st_size)})"
                  + (f"; {gpu}" if gpu else ""),
    })
    ctx.validation.append({
        "artifact": target.name, "id": "TEARDOWN-VISUAL", "status": "NOT_TESTED",
        "detail": "frames were rendered, not reviewed; open the file before calling it finished",
    })
    return {"status": "PASS", "detail": f"{target.name} {human_bytes(target.stat().st_size)}"}


# --------------------------------------------------------------------- audio
# CLAP cosine between the prompt and the sound. Calibrated 2026-11-13 on six
# MOSS takes: their own prompts scored 0.29-0.49, four unrelated prompts at
# most 0.26 and mostly under 0.18; see docs/AUDIO.md.
CLAP_PASS = 0.30
CLAP_WARN = 0.20


def _audio_runtime(ctx: Context, engine: str) -> str:
    runtime = audio.ENGINE_RUNTIME[engine]
    _provider(ctx, f"audio-{runtime}")
    return runtime


def _audio_work(ctx: Context, name: str) -> Path:
    work = ctx.asset.path("work", name).resolve()
    try:
        work.relative_to(ctx.project.root.resolve())
    except ValueError as exc:
        raise RunFailed("refusing to write audio work outside the project") from exc
    return work


# Seconds of worker time allowed per take when the timeout is left at its
# default. MOSS made 117 takes in about 30 minutes (15 s each); model loading
# and the checks come on top.
SECONDS_PER_TAKE = 120


def _worker_timeout(ctx: Context, takes_total: int) -> float:
    """The worker runs the whole batch in one process. A timeout the caller
    set is kept; the recipe default grows with the batch, so a long prompt
    list is not killed at the hour mark after most of it was made."""
    given = float(ctx.params.get("timeout") or 3600)
    default = float((ctx.recipe.get("params", {}).get("timeout") or {}).get("default") or 3600)
    return max(given, float(SECONDS_PER_TAKE * takes_total)) if given == default else given


def _audio_lines(ctx: Context, input_name: str, text_param: str) -> list[dict]:
    path = ctx.copied.get(input_name)
    try:
        return audio.load_lines(path, str(ctx.params.get(text_param) or ""), str(ctx.params.get("name") or ""))
    except (audio.AudioError, ValueError) as exc:
        raise RunFailed(str(exc)) from exc


def _repeats(heard) -> bool:
    """Whisper's tell for a take with no speech in it (a drone, a hum, a loop):
    one short phrase heard over and over ('Thank you. Thank you. Thank you.')."""
    words = re.findall(r"[a-z']+", str(heard or "").lower())
    for size in (1, 2, 3):
        for start in range(0, max(0, len(words) - size * 3) + 1):
            phrase = words[start:start + size]
            if phrase and all(words[start + size * k:start + size * (k + 1)] == phrase for k in range(1, 3)):
                return True
    return False


def _asr_check(name: str, similarity, heard) -> dict:
    if similarity is None:
        return {"artifact": name, "id": "AUDIO-ASR", "status": "NOT_TESTED", "detail": "nonverbal line: no words to compare"}
    status = "PASS" if similarity >= 0.85 else "WARNING" if similarity >= 0.6 else "FAIL"
    detail = f"Whisper heard {heard!r} ({similarity:.0%} word match)"
    if status != "PASS" and _repeats(heard):
        detail += "; a phrase repeated like this usually means the take holds no speech (a drone or a loop)"
    return {"artifact": name, "id": "AUDIO-ASR", "status": status, "detail": detail}


def _clap_check(name: str, score: float, takes: int, what: str = "prompt match") -> dict:
    status = "PASS" if score >= CLAP_PASS else "WARNING" if score >= CLAP_WARN else "FAIL"
    return {"artifact": name, "id": "AUDIO-CLAP", "status": status,
            "detail": f"CLAP {what} {score:.2f} (pass >= {CLAP_PASS}, best of {takes})"}


def _take_rank(take: dict) -> tuple:
    return (take.get("usable", True), take.get("score") if take.get("score") is not None else -1.0)


def _alternates(item: dict, best: str, check=None) -> list[dict]:
    """The other takes of one item, best first, for audio.finish to use when
    the chosen take cannot be finished (silent after trimming, or FFmpeg
    refuses it). Each carries its own score and evidence."""
    out = []
    for take in sorted((t for t in item.get("takes") or [] if t.get("path") and t["path"] != best), key=_take_rank, reverse=True):
        entry = {"path": take["path"], "seed": take.get("seed"), "score": take.get("score")}
        entry.update(check(take) if check else {})
        out.append(entry)
    return out


def _record_takes(ctx: Context, result: dict, work: Path) -> None:
    try:
        for item in result.get("items", []):
            for take in item.get("takes", []):
                path = Path(take["path"])
                if path.is_file():
                    ctx.artifact(path, "audio-take", f"takes/{path.name}", save=False)
        for audition in result.get("auditions") or []:
            path = Path(audition["path"])
            if path.is_file():
                ctx.artifact(path, "audio-take", f"takes/{path.name}", save=False)
        reference = result.get("reference_audio")
        if reference and Path(reference).is_file() and Path(reference).resolve().is_relative_to(work):
            ctx.artifact(Path(reference), "audio-reference", "reference voice", save=False)
    finally:
        ctx.asset.save()
    ctx.report("audio-generation.json", {k: v for k, v in result.items() if k != "traceback"})


def _audio_voice(ctx: Context) -> dict:
    engine = str(ctx.params.get("engine") or "qwen3-tts")
    if engine not in audio.SPEECH_ENGINES:
        raise RunFailed(f"engine must be one of {', '.join(audio.SPEECH_ENGINES)}")
    runtime = _audio_runtime(ctx, engine)
    lines = _audio_lines(ctx, "lines", "text")
    reference = ctx.copied.get("reference")
    ref_text = str(ctx.params.get("ref_text") or "").strip()
    if reference is not None and engine == "kokoro":
        raise RunFailed("kokoro speaks with preset voices; use engine=qwen3-tts or dia to clone a reference")
    if reference is not None and not ref_text:
        raise RunFailed("set ref_text to the exact words spoken in the reference recording")
    if engine == "qwen3-tts" and reference is None and not str(ctx.params.get("voice") or "").strip():
        raise RunFailed('describe the voice with --set voice="..." (Qwen3-TTS designs it), or pass --input reference=<wav> with ref_text')
    check = bool(ctx.params.get("check", True))
    work = _audio_work(ctx, "voice")
    takes = int(ctx.params.get("takes") or 0) or (1 if engine == "kokoro" else 3)
    request = {
        "job": "speech", "engine": engine, "out_dir": str(work), "items": lines,
        "voice": str(ctx.params.get("voice") or ("af_heart" if engine == "kokoro" else "")),
        "language": str(ctx.params.get("language") or "English"),
        "reference_text": str(ctx.params.get("reference_text") or ""),
        "ref_audio": str(reference) if reference is not None else "", "ref_text": ref_text,
        "takes": takes, "seed": int(ctx.params.get("seed") or 0), "speed": str(ctx.params.get("speed") or "1.0"),
        "asr": check and runtime == "speech",
    }
    try:
        result = audio.run_worker(runtime, request, work, timeout=_worker_timeout(ctx, len(lines) * takes))
        if check and runtime != "speech" and providers.get("audio-speech", ctx.project).get("available"):
            # Kokoro has its own runtime; Whisper lives in the speech runtime.
            heard = audio.run_worker("speech", {"job": "transcribe", "engine": "asr", "language": request["language"],
                                                "items": [{"name": i["name"], "text": i["text"], "path": i["best"]} for i in result["items"]]},
                                     work / "asr", timeout=1800)
            by_name = {i["name"]: i for i in heard["items"]}
            for item in result["items"]:
                item.update({k: by_name[item["name"]][k] for k in ("asr_text", "asr_similarity")})
            result["asr"] = True
    except audio.AudioError as exc:
        raise RunFailed(str(exc)) from exc
    _record_takes(ctx, result, work)
    _worker_warnings(ctx, result)
    items = []
    for item in result["items"]:
        entry = {"name": item["name"], "source": Path(item["best"]), "text": item["text"], "kind": "speech",
                 "seed": item["seed"], "score": item["score"]}
        asr = result.get("asr")
        if asr:
            entry["asr"] = _asr_check(item["name"], item.get("asr_similarity"), item.get("asr_text"))
        # Kokoro is transcribed afterwards from its best take only, so its other takes carry no ASR evidence.
        entry["alternates"] = _alternates(item, item["best"], lambda t, n=item["name"], asr=asr: (
            {"asr": _asr_check(n, t.get("asr_similarity"), t.get("asr_text"))} if asr and "asr_text" in t else {}))
        items.append(entry)
    ctx.outputs["audio_items"] = items
    ctx.outputs["audio_kind"] = "speech"
    if not result.get("asr"):
        ctx.validation.append({"artifact": None, "id": "AUDIO-ASR", "status": "NOT_TESTED",
                               "detail": "transcript check off or the speech runtime is missing"
                                         + (f": {result.get('asr_error')}" if result.get("asr_error") else "")})
    ref = result.get("reference") or {}
    detail = f"{len(items)} line(s) with {engine}, {takes} take(s) each"
    if ref.get("designed"):
        detail += f"; voice designed from the description (reference seed {ref.get('seed')})"
    return {"status": "PASS", "detail": detail}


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


def _worker_warnings(ctx: Context, result: dict) -> None:
    for note in result.get("warnings") or []:
        ctx.validation.append({"artifact": None, "id": "AUDIO-VRAM", "status": "WARNING", "detail": str(note)})


def _audio_sfx(ctx: Context) -> dict:
    runtime = _audio_runtime(ctx, "moss-sfx")
    lines = _audio_lines(ctx, "prompts", "prompt")
    work = _audio_work(ctx, "sfx")
    takes = int(ctx.params.get("takes") or 3)
    request = {
        "job": "sfx", "engine": "moss-sfx", "out_dir": str(work), "items": lines, "takes": takes,
        "seed": int(ctx.params.get("seed") or 0), "seconds": str(ctx.params.get("seconds") or "3"),
        "steps": int(ctx.params.get("steps") or 100), "cfg": str(ctx.params.get("cfg") or "4.0"),
        "clap": bool(ctx.params.get("check", True)),
    }
    try:
        result = audio.run_worker(runtime, request, work, timeout=_worker_timeout(ctx, len(lines) * takes))
    except audio.AudioError as exc:
        raise RunFailed(str(exc)) from exc
    _record_takes(ctx, result, work)
    _worker_warnings(ctx, result)
    items = []
    for item in result["items"]:
        entry = {"name": item["name"], "source": Path(item["best"]), "text": item["text"], "kind": "sfx",
                 "seed": item["seed"], "score": item["score"]}
        if item.get("clap") is not None:
            entry["clap"] = _clap_check(item["name"], item["clap"], takes)
        entry["alternates"] = _alternates(item, item["best"], lambda t, n=item["name"]: (
            {"clap": _clap_check(n, t["clap"], takes)} if t.get("clap") is not None else {}))
        items.append(entry)
    ctx.outputs["audio_items"] = items
    ctx.outputs["audio_kind"] = "sfx"
    if not result.get("clap"):
        ctx.validation.append({"artifact": None, "id": "AUDIO-CLAP", "status": "NOT_TESTED",
                               "detail": "prompt match off" + (f": {result.get('clap_error')}" if result.get("clap_error") else "")})
    return {"status": "PASS", "detail": f"{len(items)} sound(s), {takes} take(s) each, {request['seconds']} s, {request['steps']} steps"}


def _motion_generate(ctx: Context) -> dict:
    prompt = str(ctx.params.get("prompt") or "")
    model = str(ctx.params.get("model") or motion.DEFAULT_MODEL)
    try:
        duration, samples = motion.check_args(prompt, ctx.params.get("duration", "5.0"),
                                              ctx.params.get("samples", 1), model,
                                              str(ctx.params.get("text_encoder_device") or "cpu"))
    except motion.MotionError as exc:
        raise RunFailed(str(exc)) from exc
    work = ctx.asset.path("work", "motion").resolve()
    try:
        work.relative_to(ctx.project.root.resolve())
    except ValueError as exc:
        raise RunFailed("refusing to write motion work outside the project") from exc
    try:
        result = motion.generate(prompt, duration=duration, samples=samples,
                                 seed=ctx.params.get("seed", 0), model=model,
                                 text_encoder_device=str(ctx.params.get("text_encoder_device") or "cpu"),
                                 out_dir=work, stem="motion",
                                 timeout=int(ctx.params.get("timeout") or 3600))
    except motion.MotionError as exc:
        raise RunFailed(str(exc)) from exc
    for path in result["files"]:
        role = "motion-bvh" if path.suffix.lower() == ".bvh" else "motion-npz"
        ctx.artifact(path, role, path.name, save=False)
    ctx.asset.save()
    ctx.report("motion-generation.json", {k: result[k] for k in ("prompt", "duration", "samples", "seed", "model", "text_encoder_device")}
               | {"files": [p.name for p in result["files"]], "argv": result["argv"]})
    detail = (f"generated {len(result['files'])} file(s) with {model} from {prompt.strip()!r} "
              f"({duration} s, {samples} sample(s), seed {result['seed'] or 'random'}); "
              "SOMA-77 skeleton — put it on your character with motion-retarget before engine use")
    ctx.validation.append({"artifact": None, "id": "MOTION-001", "status": "PASS", "detail": detail})
    return {"status": "PASS", "detail": detail}


def _report_items(report: Path) -> list[dict]:
    """Items from an AssetForge generation report (audio-generation.json or
    music-generation.json), so a failed or changed finish runs again from the
    takes already made instead of generating them again."""
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RunFailed(f"{report.name} is not readable JSON: {exc}") from exc
    music = isinstance(data, dict) and bool(data.get("best")) and isinstance(data.get("takes"), list)
    if music:
        best_take = next((t for t in data["takes"] if isinstance(t, dict) and t.get("path") == data["best"]), {})
        data = {"items": [{"name": "music", "text": data.get("tags", ""), "best": data["best"], "takes": data["takes"],
                           "seed": best_take.get("seed"), "score": best_take.get("clap"), "clap": best_take.get("clap")}]}
    raw = data.get("items") if isinstance(data, dict) else None
    if not isinstance(raw, list) or not raw or not all(isinstance(i, dict) and i.get("best") and i.get("name") for i in raw):
        raise RunFailed(f"{report.name} is not an AssetForge generation report (audio-generation.json or music-generation.json)")
    items = []
    for item in raw:
        best = str(item["best"])
        name = audio._item_name(str(item["name"]))
        takes = len(item.get("takes") or []) or 1
        # Carry the evidence the generation recorded for each take.
        def evidence(take: dict, name=name, takes=takes) -> dict:
            if "asr_text" in take:
                return {"asr": _asr_check(name, take.get("asr_similarity"), take.get("asr_text"))}
            if take.get("clap") is not None:
                return {"clap": _clap_check(name, float(take["clap"]), takes)}
            return {}
        kind = "music" if music else "speech" if "asr_text" in item else "sfx" if "clap" in item else "source"
        entry = {"name": name, "source": Path(best), "text": item.get("text"), "kind": kind,
                 "seed": item.get("seed"), "score": item.get("score"), "alternates": _alternates(item, best, evidence), **evidence(item)}
        found = [t for t in entry["alternates"] if Path(t["path"]).is_file()]
        if not Path(best).is_file():
            if not found:
                raise RunFailed(f"{entry['name']}: none of its takes exist any more ({Path(best).name} and {len(entry['alternates'])} other(s))")
            entry.pop("asr", None)
            entry.pop("clap", None)
            entry.update({k: v for k, v in found[0].items() if k != "path"}, source=Path(found[0]["path"]))
            found = found[1:]
        entry["alternates"] = found
        items.append(entry)
    return items


def _audio_source(ctx: Context) -> dict:
    source = ctx.input("source")
    if source.is_file() and source.suffix.lower() == ".json":
        items = _report_items(source)
        if len({i["name"] for i in items}) != len(items):
            raise RunFailed("two items in the report share a name; the outputs would collide")
        ctx.outputs["audio_items"] = items
        ctx.outputs["audio_kind"] = "source"
        return {"status": "PASS", "detail": f"{len(items)} item(s) from the takes listed in {source.name}"}
    if source.is_dir():
        files = sorted(p for p in source.iterdir() if p.is_file() and p.suffix.lower() in audio.AUDIO_SUFFIXES)
        if not files:
            raise RunFailed(f"no audio files ({', '.join(sorted(audio.AUDIO_SUFFIXES))}) directly in {source}")
        if len(files) > 200:
            raise RunFailed("at most 200 audio files per run")
        copies = []
        try:
            for path in files:
                record = ctx.asset.add_input(path, "audio", save=False)
                copies.append(ctx.project.root / record["path"])
        finally:
            ctx.asset.save()
    else:
        if source.suffix.lower() not in audio.AUDIO_SUFFIXES:
            raise RunFailed(f"{source.name} is not an audio file AssetForge finishes")
        copies = [source]
    names = [audio._item_name(p.stem) for p in copies]
    if len(set(names)) != len(names):
        raise RunFailed("two input files share a name; rename one so the outputs do not collide")
    ctx.outputs["audio_items"] = [{"name": name, "source": p, "kind": "source"} for name, p in zip(names, copies)]
    ctx.outputs["audio_kind"] = "source"
    return {"status": "PASS", "detail": f"{len(copies)} audio file(s)"}


def _audio_finish(ctx: Context) -> dict:
    items = ctx.outputs.get("audio_items")
    if not items:
        raise RunFailed("audio.finish needs audio.voice, audio.sfx or audio.source first")
    ffmpeg = _provider(ctx, "ffmpeg")["path"]
    fmt = str(ctx.params.get("format") or "ogg")
    loudness = str(ctx.params.get("loudness") or "peak").strip()
    if loudness != "peak":
        try:
            float(loudness)
        except ValueError as exc:
            raise RunFailed("loudness must be a LUFS number such as -18, or peak") from exc
    try:
        true_peak = float(ctx.params.get("true_peak") or "-1")
    except ValueError as exc:
        raise RunFailed("true_peak must be a number of dBTP such as -1") from exc
    sample_rate = int(ctx.params.get("sample_rate") or 44100)
    channels = int(ctx.params.get("channels") or 1)
    if sample_rate not in (22050, 24000, 32000, 44100, 48000) or channels not in (1, 2):
        raise RunFailed("sample_rate must be 22050, 24000, 32000, 44100 or 48000 and channels 1 or 2")
    trim = bool(ctx.params.get("trim", True))
    work = _audio_work(ctx, "finish")
    summary, failed, first, lost = [], 0, None, []
    asr_checked = asr_failed = 0
    for item in items:
        target = ctx.asset.path("outputs", f"{item['name']}.{fmt}")
        # One take that cannot be finished must not cost the batch: try the
        # item's other takes in score order, and when none works record the
        # item as failed and go on with the rest.
        chosen = {"path": str(item["source"]), "seed": item.get("seed"), "score": item.get("score"),
                  **{k: item[k] for k in ("asr", "clap") if item.get(k)}}
        used, errors = None, []
        for take in [chosen, *(item.get("alternates") or [])]:
            source = Path(take["path"])
            try:
                applied = audio.finish(ffmpeg, source, target, fmt=fmt, loudness=loudness, true_peak=true_peak,
                                       sample_rate=sample_rate, channels=channels, trim=trim,
                                       highpass=int(ctx.params.get("highpass") or 0), work=work,
                                       loop_bar=float(item.get("loop_bar") or 0.0))
                found, info = audio.checks(ffmpeg, target, loudness=loudness, true_peak=true_peak, sample_rate=sample_rate, channels=channels)
                used = take
                break
            except audio.AudioError as exc:
                errors.append(f"{source.name}: {exc}")
                target.unlink(missing_ok=True)
        if used is None:
            lost.append(item["name"])
            ctx.validation.append({"artifact": item["name"], "id": "AUDIO-FINISH", "status": "FAIL",
                                   "detail": f"no take could be finished: {'; '.join(errors)}"})
            summary.append({"name": item["name"], "file": None, "kind": item.get("kind"), "text": item.get("text"), "error": "; ".join(errors)})
            continue
        if used is not chosen:
            found.append({"artifact": target.name, "id": "AUDIO-TAKE", "status": "WARNING",
                          "detail": f"used {Path(used['path']).name} (score {used.get('score')}) because a better-scored take could not be finished: {'; '.join(errors)}"})
        for extra, check_id in (("asr", "AUDIO-ASR"), ("clap", "AUDIO-CLAP")):
            if used.get(extra):
                found.append(dict(used[extra], artifact=target.name))
            elif chosen.get(extra):
                # Kokoro's transcript covers its best take only; never pass that evidence on to another take.
                found.append({"artifact": target.name, "id": check_id, "status": "NOT_TESTED",
                              "detail": f"{Path(used['path']).name} was not checked; only the take that could not be finished was"})
        if item.get("lyrics"):
            found.append(dict(item["lyrics"], artifact=target.name))
        if applied.get("loop"):
            loop = applied["loop"]
            trimmed = loop["source_bars"] - (loop["last_bar"] - loop["first_bar"] + 1)
            quiet = loop["quiet_inside"]
            found.append({"artifact": target.name, "id": "AUDIO-LOOP", "status": "WARNING" if quiet else "PASS",
                          "detail": f"{loop['bars']} bars of {loop['bar_seconds']} s ({loop['seconds']} s) from bars {loop['first_bar'] + 1}-{loop['last_bar'] + 1}"
                                    f" of {loop['source_bars']}, last bar crossfaded into the first"
                                    + (f"; {trimmed} quiet intro/outro bar(s) left out" if trimmed else "")
                                    + (f"; bars {', '.join(str(b + 1) for b in quiet)} inside the loop are quiet" if quiet else "")})
        elif item.get("requested_seconds") and info.get("seconds"):
            # ACE-Step can end a song early and pad the rest with silence,
            # which trimming removes; a game cue may need the full length.
            asked, got = float(item["requested_seconds"]), float(info["seconds"])
            found.append({"artifact": target.name, "id": "AUDIO-LENGTH", "status": "PASS" if got >= 0.9 * asked else "WARNING",
                          "detail": f"{got:.1f} s of {asked:g} s asked" + ("" if got >= 0.9 * asked else
                                    "; the take ended early and the trailing silence was trimmed (another seed, or trim=false to keep the silence)")})
        ctx.validation.extend(found)
        failed += sum(1 for check in found if check["status"] == "FAIL")
        transcript = [check["status"] for check in found if check["id"] == "AUDIO-ASR" and check["status"] != "NOT_TESTED"]
        if transcript:
            asr_checked += 1
            asr_failed += transcript[-1] == "FAIL"
        ctx.artifact(target, "audio", item["name"])
        first = first or target
        summary.append({"name": item["name"], "file": target.name, "kind": item.get("kind"), "text": item.get("text"),
                        "source": Path(used["path"]).name, "seed": used.get("seed"), "score": used.get("score"), "seconds": info.get("seconds"), "lufs": info.get("lufs"),
                        "true_peak": info.get("true_peak"), "gain_db": applied["gain_db"], "mode": applied["mode"],
                        "checks": {check["id"]: check["status"] for check in found},
                        "usable": not any(check["status"] == "FAIL" for check in found)})
    shutil.rmtree(work, ignore_errors=True)
    if first is None:
        raise RunFailed("no sound could be finished: " + "; ".join(f"{s['name']}: {s['error']}" for s in summary))
    ctx.asset.set_primary("audio", first)
    ctx.outputs["audio"] = first
    ctx.report("audio.json", {"format": fmt, "loudness": loudness, "true_peak": true_peak, "sample_rate": sample_rate,
                              "channels": channels, "items": summary})
    ctx.validation.append({"artifact": first.name, "id": "AUDIO-LISTEN", "status": "NOT_TESTED",
                           "detail": "checks measure levels, format and transcript or prompt match; nobody listened to the sound"})
    failed += len(lost)
    status = "WARNING" if failed else "PASS"
    made = len(summary) - len(lost)
    if asr_checked and asr_failed == asr_checked:
        # Every line failed its transcript: the files exist but none says its
        # line, so the job must not report success (a drone batch from Dia did).
        return {"status": "FAIL", "detail": f"every one of {asr_checked} line(s) failed its transcript check (AUDIO-ASR), "
                                            "so no file says its line; the files are kept for inspection. Try more takes, "
                                            "another seed, or engine=qwen3-tts with a voice description"}
    return {"status": status, "detail": f"{made} {fmt} file(s)" + (f"; not finished: {', '.join(lost)}" if lost else "")
            + (f"; {failed} failed check(s), see validation" if failed else "")}


MUSIC_KEY = re.compile(r"^[A-G](?:#|b)? (?:major|minor)$")


def _clap_scores(ctx: Context, items: list[dict], work: Path) -> dict[str, float] | None:
    """CLAP similarity for files made outside the sfx runtime (music). None
    when the check is off or the runtime is missing."""
    if not bool(ctx.params.get("check", True)) or not providers.get("audio-sfx", ctx.project).get("available"):
        return None
    try:
        result = audio.run_worker("sfx", {"job": "clap", "engine": "clap", "items": items}, work, timeout=1800)
    except audio.AudioError as exc:
        ctx.validation.append({"artifact": None, "id": "AUDIO-CLAP", "status": "NOT_TESTED", "detail": f"prompt match failed to run: {exc}"})
        return {}
    return {item["path"]: item["clap"] for item in result.get("items", [])}


def _comfyforge_music(ctx: Context) -> dict:
    provider = _provider(ctx, "comfy-forge")
    root = Path(provider["path"])
    if not (root / "TOOLS" / "music.py").is_file():
        raise ProviderMissing(f"comfy-forge {provider.get('version') or ''} has no TOOLS/music.py; update comfy-forge to 0.8.0 or later")
    tags = str(ctx.params.get("tags") or "").strip()
    if not tags:
        raise RunFailed('describe the music with --set "tags=genre, mood, instruments, production"')
    lyrics_file = ctx.copied.get("lyrics")
    lyrics = str(ctx.params.get("lyrics") or "").strip()
    instrumental = bool(ctx.params.get("instrumental")) or (not lyrics and lyrics_file is None)
    try:
        seconds = float(ctx.params.get("seconds") or 60)
    except ValueError as exc:
        raise RunFailed("seconds must be a number") from exc
    if not 1 <= seconds <= 600:
        raise RunFailed("seconds must be 1-600")
    bpm = int(ctx.params.get("bpm") or 120)
    if not 30 <= bpm <= 300:
        raise RunFailed("bpm must be 30-300")
    key = str(ctx.params.get("key") or "C major").strip()
    if not MUSIC_KEY.match(key):
        raise RunFailed("key must read like 'C major', 'F# minor' or 'Bb major'")
    takes = max(1, min(int(ctx.params.get("takes") or 2), 8))
    name = audio._item_name(str(ctx.params.get("name") or "track"))
    work = _audio_work(ctx, "music")
    args = ["--tags", tags, "--duration", f"{seconds:g}", "--bpm", str(bpm), "--key", key,
            "--time-signature", str(ctx.params.get("time_signature") or "4"),
            "--language", str(ctx.params.get("language") or "en"),
            "--variant", str(ctx.params.get("variant") or "aio"), "--format", "flac"]
    if instrumental:
        args.append("--instrumental")
    elif lyrics_file is not None:
        args += ["--lyrics-file", str(lyrics_file)]
    else:
        args += ["--lyrics", lyrics]
    for param, flag in (("steps", "--steps"), ("cfg", "--cfg")):
        if str(ctx.params.get(param) or "").strip():
            args += [flag, str(ctx.params[param])]
    base_seed = int(ctx.params.get("seed") or 0)
    timeout = float(ctx.params.get("timeout") or 1800)
    takes_made: list[dict] = []
    try:
        with comfybackend.backend(root, str(ctx.params.get("backend") or "auto"), work / "comfyui.log",
                                  explicit=str(ctx.params.get("url") or "")) as (url, how):
            for k in range(takes):
                seed = base_seed + 17 * k + 1
                out = work / f"take{k + 1}"
                result = adapters.comfy_music(root, url, args + ["--seed", str(seed)], out, timeout=timeout)
                for path in result["files"]:
                    takes_made.append({"seed": seed, "path": str(path), "variant": result.get("variant")})
    except comfybackend.BackendError as exc:
        raise ProviderMissing(str(exc)) from exc
    except adapters.AdapterError as exc:
        raise RunFailed(str(exc)) from exc
    if not takes_made:
        raise RunFailed("comfy-forge reported success but wrote no audio")
    scores = _clap_scores(ctx, [{"name": name, "text": tags, "path": take["path"]} for take in takes_made], work / "clap")
    ffmpeg = providers.get("ffmpeg", ctx.project).get("path")
    for take in takes_made:
        take["clap"] = (scores or {}).get(take["path"])
        # Where the music stops: ACE-Step sometimes ends early and pads with silence.
        take["music_seconds"] = None
        if ffmpeg:
            try:
                level = audio.measure(ffmpeg, Path(take["path"]))
                tail = [start for start, end in level["silence"] if end is None or end >= seconds - 0.05]
                take["music_seconds"] = round(min(tail), 2) if tail else seconds
            except audio.AudioError:
                pass
        ctx.artifact(Path(take["path"]), "audio-take", f"takes/{Path(take['path']).parent.name}-{Path(take['path']).name}", save=False)
    ctx.asset.save()

    def rank(take: dict) -> tuple:
        full = take["music_seconds"] is None or take["music_seconds"] >= 0.9 * seconds
        return (full, take["clap"] if take["clap"] is not None else -1.0)

    # A take that fills the asked length wins over one that stops early; CLAP decides among equals.
    best = max(takes_made, key=rank)
    entry = {"name": name, "source": Path(best["path"]), "text": tags, "kind": "music", "seed": best["seed"], "score": best["clap"],
             "requested_seconds": seconds}
    if bool(ctx.params.get("loop")):
        beats = int(str(ctx.params.get("time_signature") or "4"))
        entry["loop_bar"] = beats * 60.0 / bpm
    if best["clap"] is not None:
        entry["clap"] = _clap_check(name, best["clap"], len(takes_made), "match to the tags")
    elif scores is None:
        ctx.validation.append({"artifact": None, "id": "AUDIO-CLAP", "status": "NOT_TESTED",
                               "detail": "tag match off, or the sfx runtime (CLAP) is not installed"})
    entry["alternates"] = [
        dict({"path": t["path"], "seed": t["seed"], "score": t["clap"]},
             **({"clap": _clap_check(name, t["clap"], len(takes_made), "match to the tags")} if t["clap"] is not None else {}))
        for t in sorted((t for t in takes_made if t is not best), key=rank, reverse=True)]
    if not instrumental:
        entry["lyrics"] = {"artifact": name, "id": "AUDIO-LYRICS", "status": "NOT_TESTED",
                           "detail": "sung words are not checked; speech recognition is unreliable on singing"}
    ctx.report("music-generation.json", {"backend": how, "tags": tags, "instrumental": instrumental, "seconds": seconds,
                                          "bpm": bpm, "key": key, "takes": takes_made, "best": best["path"]})
    ctx.outputs["audio_items"] = [entry]
    ctx.outputs["audio_kind"] = "music"
    return {"status": "PASS", "detail": f"{len(takes_made)} take(s) of {seconds:g} s through {how}"}


# ----------------------------------------------------------- textures, sprites
def _unit_param(ctx: Context, name: str, default: str) -> float:
    value = _param_float(ctx, name, default)
    if not 0.0 <= value <= 1.0:
        raise RunFailed(f"{name} must be between 0 and 1")
    return value


def _image_tileable(ctx: Context) -> dict:
    blend = _param_float(ctx, "blend", "0.15")
    role = ctx.role("image.tileable", "texture")
    made, statuses, ratios = [], [], []
    for source in ctx.pictures():
        target = ctx.asset.path("outputs", f"{_base(source)}-tileable.png")
        before = texture.seam_report(source)
        if before["status"] == "PASS":
            # It repeats already (a tiling render, or a texture made to tile):
            # folding it again would only soften it.
            images.convert_image(source, target, fmt="png")
            info = {"seam_before": before, "seam_after": texture.seam_report(target)}
        else:
            info = texture.make_tileable(source, target, blend=blend)
        ctx.artifact(target, role, "tileable")
        preview = ctx.asset.path("previews", f"{_base(source)}-tiled.png")
        texture.tile_preview(target, preview)
        ctx.artifact(preview, "preview", "tiled 2x2")
        after = info["seam_after"]
        ctx.validation.append({"artifact": target.name, "id": "TEX-SEAM", "status": after["status"],
                               "detail": f"{after['detail']}; the source measured {info['seam_before']['worst_ratio']}"})
        statuses.append(after["status"])
        ratios.append(f"{info['seam_before']['worst_ratio']} -> {after['worst_ratio']}")
        made.append(target)
    ctx.set_pictures(made)
    ctx.validation.append({"artifact": made[0].name, "id": "TEX-VISUAL", "status": "NOT_TESTED",
                           "detail": "the seam is measured, the repeat was not looked at; open the tiled preview"})
    return {"status": _worst(statuses), "detail": f"{len(made)} texture(s); seam ratio {', '.join(ratios)}"}


def _image_pbr(ctx: Context) -> dict:
    mode = str(ctx.params.get("tileable") or "auto")
    options = {
        "strength": _param_float(ctx, "strength", "2.0"),
        "convention": str(ctx.params.get("convention") or "opengl"),
        "roughness": _unit_param(ctx, "roughness", "0.7"),
        "roughness_variation": _unit_param(ctx, "roughness_variation", "0.3"),
        "metallic": _unit_param(ctx, "metallic", "0"),
        "ao_strength": _param_float(ctx, "ao_strength", "1.0"),
        "height_invert": bool(ctx.params.get("height_invert") or False),
        "height_blur": _param_float(ctx, "height_blur", "1.0"),
    }
    bases, statuses, wrapped = [], [], 0
    for source in ctx.pictures():
        name = _base(source)
        seam = texture.seam_report(source)
        wrap = mode == "true" or (mode == "auto" and seam["status"] == "PASS")
        wrapped += wrap
        base = ctx.asset.path("outputs", f"{name}-basecolor.png")
        images.convert_image(source, base, fmt="png")
        result = texture.make_pbr_set(base, ctx.asset.path("outputs"), name=name, tileable=wrap, **options)
        ctx.artifact(base, "texture", "base_color")
        for kind, path in result["files"].items():
            ctx.artifact(path, "texture", kind)
        ctx.artifact(result["material"], "data", "material")
        check = result["normal_check"]
        ctx.validation.append({"artifact": result["files"]["normal"].name, "id": "TEX-NORMAL", **check})
        statuses.append(check["status"])
        if wrap:
            status = "PASS" if seam["status"] == "PASS" else "WARNING"
            ctx.validation.append({"artifact": base.name, "id": "TEX-SEAM", "status": status,
                                   "detail": seam["detail"] + ("" if status == "PASS" else
                                             "; the maps wrap but the colour map does not tile, run texture-tileable first")})
            statuses.append(status)
        else:
            ctx.validation.append({"artifact": base.name, "id": "TEX-SEAM", "status": "NOT_TESTED",
                                   "detail": f"maps made for a picture that does not repeat ({seam['detail']})"})
        bases.append(base)
    ctx.set_pictures(bases)
    ctx.validation.append({"artifact": bases[0].name, "id": "TEX-DERIVED", "status": "NOT_TESTED",
                           "detail": "height, normal, roughness and occlusion are estimated from the colour map, not measured; look at them on a surface"})
    return {"status": _worst(statuses),
            "detail": f"{len(bases)} material(s): base colour, normal ({options['convention']}), height, roughness, occlusion, metallic, ORM; "
                      f"{wrapped} wrap at the edges"}


def _image_cutout(ctx: Context) -> dict:
    role = ctx.role("image.cutout", "image")
    made, statuses, anchors = [], [], {}
    for source in ctx.pictures():
        name = _base(source)
        target = ctx.asset.path("outputs", f"{name}-cutout.png")
        info = sprites.cutout(
            source, target, key=str(ctx.params.get("key") or "auto"), tolerance=int(ctx.params.get("tolerance", 24)),
            feather=int(ctx.params.get("feather", 1)), mode=str(ctx.params.get("mode") or "flood"),
            trim=bool(ctx.params.get("trim", True)), padding=int(ctx.params.get("padding", 2)),
        )
        ctx.artifact(target, role, "sprite")
        sidecar = ctx.asset.path("outputs", f"{name}-cutout.json")
        write_json(sidecar, {"schema": 1, "image": target.name, "size": [info["width"], info["height"]], "anchor": info["anchor"],
                             "source_size": info["source_size"], "offset": info["offset"], "background": info["background"]})
        ctx.artifact(sidecar, "data" if role == "image" else "intermediate", "sprite-metadata")
        anchors[str(target)] = info["anchor"]
        status = "WARNING" if info["warnings"] else "PASS"
        what = f"background {info['background']} removed" if info["keyed"] else "already transparent, trimmed only"
        ctx.validation.append({"artifact": target.name, "id": "CUT-BACKGROUND", "status": status,
                               "detail": f"{what}; {info['removed_fraction']:.0%} of the picture is empty"
                                         + (f"; {'; '.join(info['warnings'])}" if info["warnings"] else "")})
        statuses.append(status)
        made.append(target)
    ctx.set_pictures(made)
    ctx.outputs["anchors"] = anchors
    ctx.validation.append({"artifact": made[0].name, "id": "CUT-VISUAL", "status": "NOT_TESTED",
                           "detail": "the edge was not looked at; check for a rim or a missing part"})
    first = load_size(made[0])
    return {"status": _worst(statuses), "detail": f"{len(made)} sprite(s); first {first[0]}x{first[1]}"}


def _image_finish(ctx: Context) -> dict:
    role = ctx.role("image.finish", "image")
    made, changes = [], []
    try:
        radius, amount = (float(v) for v in str(ctx.params.get("sharpen") or "1.1:0.32").split(":", 1))
    except ValueError as exc:
        raise RunFailed("sharpen must be RADIUS:AMOUNT, such as 1.1:0.32 (0:0 turns it off)") from exc
    curve = str(ctx.params.get("curve") or "gentle-s")
    for source in ctx.pictures():
        target = ctx.asset.path("outputs", f"{_base(source)}-finished.png")
        info = images.finish(source, target, radius=radius, amount=amount, curve=curve)
        ctx.artifact(target, role, "finished picture")
        changes.append(info["mean_change"])
        made.append(target)
    ctx.set_pictures(made)
    ctx.validation.append({"artifact": made[0].name, "id": "FINISH-VISUAL", "status": "NOT_TESTED",
                           "detail": "nobody compared it with the source; a finishing pass unifies, it does not repair a bad region"})
    return {"status": "PASS", "detail": f"{len(made)} picture(s): unsharp {radius:g} px x {amount:g}, curve {curve}; "
                                        f"mean change {', '.join(f'{c:.1f}' for c in changes)} of 255"}


def load_size(path: Path) -> tuple[int, int]:
    info = images.inspect_image(path)
    return info["width"], info["height"]


def _gimp_cutout(ctx: Context) -> dict:
    item = _provider(ctx, "gimp")
    with gimp.session(item.get("path")):
        return _gimp_cutout_run(ctx)


def _gimp_cutout_run(ctx: Context) -> dict:
    role = ctx.role("gimp.cutout", "image")
    made, statuses = [], []
    for source in ctx.pictures():
        target = ctx.asset.path("outputs", f"{_base(source)}-gimp-cutout.png")
        gimp.cutout(
            source, target,
            threshold=int(ctx.params.get("threshold") or 15),
            grow=int(ctx.params.get("grow") or 0),
            feather=int(ctx.params.get("feather") or 0),
        )
        empty = gimp.alpha_empty_fraction(target)
        ctx.artifact(target, role, "cutout")
        status = "WARNING" if empty >= 0.98 else "PASS"
        ctx.validation.append({"artifact": target.name, "id": "GIMP-CUT", "status": status,
                               "detail": f"background cleared from the border inwards in GIMP; "
                                         f"{empty:.0%} of the picture is transparent"})
        statuses.append(status)
        made.append(target)
    ctx.set_pictures(made)
    ctx.validation.append({"artifact": made[0].name, "id": "GIMP-CUT-VISUAL", "status": "NOT_TESTED",
                           "detail": "the edge was not looked at; check for a rim or a missing part"})
    first = load_size(made[0])
    return {"status": _worst(statuses),
            "detail": f"{len(made)} picture(s) cut out through GIMP; first {first[0]}x{first[1]}"}


def _gimp_text(ctx: Context) -> dict:
    item = _provider(ctx, "gimp")
    with gimp.session(item.get("path")):
        return _gimp_text_run(ctx)


def _gimp_text_run(ctx: Context) -> dict:
    role = ctx.role("gimp.text", "image")
    made, statuses = [], []
    for source in ctx.pictures():
        target = ctx.asset.path("outputs", f"{_base(source)}-gimp-text.png")
        info = gimp.text(
            source, target,
            text=str(ctx.params.get("text") or ""),
            color=str(ctx.params.get("color") or "#ffffff"),
            size=int(ctx.params.get("size") or 48),
            x=int(ctx.params.get("x") or 0),
            y=int(ctx.params.get("y") or 0),
            font=str(ctx.params.get("font") or ""),
            shadow=bool(ctx.params.get("shadow") or False),
        )
        ctx.artifact(target, role, "text overlay")
        ctx.validation.append({"artifact": target.name, "id": "GIMP-TEXT", "status": "PASS",
                               "detail": f"text layer {info.get('layer_name')!r} "
                                         f"({info.get('text_width')}x{info.get('text_height')} px) "
                                         f"at {ctx.params.get('x')},{ctx.params.get('y')}"})
        statuses.append("PASS")
        made.append(target)
    ctx.set_pictures(made)
    ctx.validation.append({"artifact": made[0].name, "id": "GIMP-TEXT-VISUAL", "status": "NOT_TESTED",
                           "detail": "the text was not looked at; check the font, size and position"})
    return {"status": _worst(statuses), "detail": f"{len(made)} picture(s) with text added through GIMP"}


def _image_pixelate(ctx: Context) -> dict:
    palette_file = ctx.copied.get("palette")
    palette = str(palette_file) if palette_file is not None else str(ctx.params.get("palette") or "").strip()
    scale = int(ctx.params.get("preview_scale", 8))
    anchors = ctx.outputs.get("anchors") or {}
    made, used = [], []
    for source in ctx.pictures():
        name = _base(source)
        target = ctx.asset.path("outputs", f"{name}-pixel.png")
        preview = ctx.asset.path("previews", f"{name}-pixel-x{scale}.png")
        info = sprites.pixelate(source, target, size=int(ctx.params.get("size", 64)), palette=palette,
                                colors=int(ctx.params.get("colors", 16)), dither=bool(ctx.params.get("dither") or False),
                                preview=preview, preview_scale=scale)
        ctx.artifact(target, "image", "pixel-art")
        ctx.artifact(preview, "preview", f"pixel art x{scale}")
        record = {"schema": 1, "image": target.name, "size": [info["width"], info["height"]], "palette": info["palette"],
                  "colors_used": info["colors_used"], "scale": info["scale"]}
        if str(source) in anchors:
            record["anchor"] = [round(value * info["scale"]) for value in anchors[str(source)]]
        sidecar = ctx.asset.path("outputs", f"{name}-pixel.json")
        write_json(sidecar, record)
        ctx.artifact(sidecar, "data", "sprite-metadata")
        ctx.validation.append({"artifact": target.name, "id": "PIX-PALETTE", "status": "PASS",
                               "detail": f"{info['colors_used']} of {info['palette_size']} colours ({info['palette']}); {info['width']}x{info['height']}, alpha on or off"})
        used.append(info["colors_used"])
        made.append(target)
    ctx.set_pictures(made)
    ctx.validation.append({"artifact": made[0].name, "id": "PIX-VISUAL", "status": "NOT_TESTED",
                           "detail": "the pixel art was not looked at; open the enlarged preview"})
    first = load_size(made[0])
    return {"status": "PASS", "detail": f"{len(made)} sprite(s); first {first[0]}x{first[1]}, {used[0]} colour(s)"}


def _image_slice(ctx: Context) -> dict:
    source = ctx.pictures()[0]
    frames_dir = ctx.asset.path("outputs", "frames")
    result = sprites.slice_sheet(
        source, frames_dir, mode=str(ctx.params.get("mode") or "grid"),
        columns=int(ctx.params.get("columns") or 0), rows=int(ctx.params.get("rows") or 0),
        cell_width=int(ctx.params.get("cell_width") or 0), cell_height=int(ctx.params.get("cell_height") or 0),
        min_area=int(ctx.params.get("min_area", 16)), keep_empty=bool(ctx.params.get("keep_empty") or False),
    )
    paths = []
    for frame in result["frames"]:
        path = frames_dir / frame["name"]
        ctx.artifact(path, "image", f"frames/{frame['name']}", save=False)
        paths.append(path)
    ctx.asset.save()
    metadata = ctx.asset.path("outputs", "frames.json")
    write_json(metadata, {"schema": 1, "source": source.name, "sheet": result["sheet"], "mode": result["mode"],
                          "columns": result["columns"], "rows": result["rows"], "frames": result["frames"]})
    ctx.artifact(metadata, "data", "frames-metadata")
    ctx.set_pictures(paths)
    sizes = {(frame["w"], frame["h"]) for frame in result["frames"]}
    return {"status": "PASS", "detail": f"{len(paths)} frame(s), {result['mode']}"
                                        + (f", each {next(iter(sizes))[0]}x{next(iter(sizes))[1]}" if len(sizes) == 1 else ", sizes differ")}


def _blender_sprites(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    source = ctx.mesh()
    ctx.outputs.setdefault("source_mesh", source)
    size = int(ctx.params.get("size", 128))
    frames_dir = ctx.asset.path("outputs", "frames")
    report = adapters.blender_sprites(
        provider, source, frames_dir, directions=int(ctx.params.get("directions", 8)),
        pitch=_param_float(ctx, "pitch", "30"), yaw=_param_float(ctx, "yaw", "0"), size=size,
        frames=int(ctx.params.get("frames", 8)), animations=str(ctx.params.get("animations") or "all").strip(),
        engine=str(ctx.params.get("engine") or "workbench"), antialias=bool(ctx.params.get("antialias", True)),
        outline=bool(ctx.params.get("outline") or False), pivot=str(ctx.params.get("pivot") or "auto"),
        timeout=float(ctx.params.get("timeout") or 1800),
    )
    empty, clipped = [], []
    for item in report["files"]:
        path = frames_dir / item["file"]
        ctx.artifact(path, "sprite-frame", f"frames/{item['file']}", save=False)
        box = images.open_image(path).convert("RGBA").getchannel("A").getbbox()
        if box is None:
            empty.append(item["file"])
        elif box[0] == 0 or box[1] == 0 or box[2] == size or box[3] == size:
            clipped.append(item["file"])
    ctx.asset.save()
    anchors = {facing["name"]: facing["anchor"] for facing in report["directions"]}
    # A moving model gets a row per animation and facing, frames left to
    # right. A still one has a single frame per facing, so its facings share a row.
    still = all(animation["frames"] == 1 for animation in report["animations"])
    rows, order = [], []
    for animation in report["animations"]:
        strips = []
        for facing in report["directions"]:
            strips.append(sorted((item for item in report["files"] if item["animation"] == animation["name"] and item["direction"] == facing["name"]),
                                 key=lambda item: item["index"]))
        for row in ([[item for strip in strips for item in strip]] if still else strips):
            rows.append([frames_dir / item["file"] for item in row])
            order.extend(row)
    sheet_path = ctx.asset.path("outputs", f"{_base(source)}-sheet.png")
    sheet = images.make_sheet(rows, sheet_path, padding=int(ctx.params.get("padding", 0)))
    frames = [{"name": cell["name"], "animation": item["animation"], "direction": item["direction"], "index": item["index"],
               "x": cell["x"], "y": cell["y"], "w": cell["w"], "h": cell["h"], "anchor": anchors[item["direction"]]}
              for cell, item in zip(sheet["frames"], order)]
    metadata = ctx.asset.path("outputs", f"{_base(source)}-sheet.json")
    write_json(metadata, {
        "schema": 1, "image": sheet_path.name, "width": sheet["width"], "height": sheet["height"],
        "frame_size": [size, size], "padding": sheet["padding"], "pixels_per_unit": report["pixels_per_unit"],
        "pitch": report["pitch"], "engine": report["engine"], "pivot": report.get("pivot"), "directions": report["directions"],
        "animations": [dict(animation, loop=True) for animation in report["animations"]],
        "layout": "one row per animation, facings left to right" if still else "one row per animation and facing, frames left to right",
        "frames": frames,
    })
    ctx.artifact(sheet_path, "texture", "sheet")
    ctx.artifact(metadata, "data", "sprite-metadata")
    ctx.set_pictures([sheet_path])
    ctx.report("sprite-render.json", {key: value for key, value in report.items() if key != "command"})
    name = sheet_path.name
    ctx.validation.append({"artifact": name, "id": "SPRITE-RENDER", "status": "PASS",
                           "detail": f"{len(report['files'])} frame(s) of {size}px rendered by Blender {report['blender']} ({report['engine']}), "
                                     f"{len(report['directions'])} facing(s) at pitch {report['pitch']:g}"})
    ctx.validation.append({"artifact": name, "id": "SPRITE-EMPTY", "status": "FAIL" if empty else "PASS",
                           "detail": f"{len(empty)} frame(s) show nothing: {', '.join(empty[:5])}" if empty else "every frame shows the model"})
    ctx.validation.append({"artifact": name, "id": "SPRITE-CLIP", "status": "WARNING" if clipped else "PASS",
                           "detail": f"{len(clipped)} frame(s) touch the frame edge: {', '.join(clipped[:5])}" if clipped else "no frame touches its edge"})
    notes = report.get("notes") or []
    ctx.validation.append({"artifact": name, "id": "SPRITE-ANIM", "status": "WARNING" if notes else "PASS",
                           "detail": "; ".join(notes) if notes else
                                     ", ".join(f"{a['name']} {a['frames']} frame(s)" for a in report["animations"])})
    ctx.validation.append({"artifact": name, "id": "SPRITE-VISUAL", "status": "NOT_TESTED",
                           "detail": "frames were rendered, not looked at; open the sheet before using it"})
    if empty:
        raise ValidationFailed(f"{len(empty)} rendered frame(s) are empty: {', '.join(empty[:5])}")
    return {"status": "WARNING" if clipped or notes else "PASS",
            "detail": f"{len(report['files'])} frame(s), sheet {sheet['width']}x{sheet['height']}"
                      + (f"; {len(clipped)} touch the edge" if clipped else "") + (f"; {'; '.join(notes)}" if notes else "")}


def _comfyforge_model3d(ctx: Context) -> dict:
    provider = _provider(ctx, "comfy-forge")
    root = Path(provider["path"])
    if not (root / "TOOLS" / "model3d.py").is_file():
        raise ProviderMissing(f"comfy-forge {provider.get('version') or ''} has no TOOLS/model3d.py; update comfy-forge to 0.11.0 or later")
    image = ctx.image_input()
    work = ctx.asset.path("outputs", "model3d").resolve()
    try:
        work.relative_to(ctx.project.root.resolve())
    except ValueError as exc:
        raise RunFailed("refusing to write comfy-forge output outside the project") from exc
    seed = int(ctx.params.get("seed", -1))
    if seed < 0:
        seed = secrets.randbelow(2 ** 31 - 1)
        ctx.params["seed"] = seed
    variant = str(ctx.params.get("variant") or "pixal3d")
    try:
        with comfybackend.backend(root, str(ctx.params.get("backend") or "auto"), ctx.asset.path("work", "comfyui.log"),
                                  explicit=str(ctx.params.get("url") or "")) as (url, how):
            ctx.job.log(f"comfy-forge model3d: {how}")
            result = adapters.comfy_model3d(root, url, image, work, variant=variant, name=_base(image), seed=seed,
                                            timeout=float(ctx.params.get("timeout") or 3600))
    except comfybackend.BackendError as exc:
        raise ProviderMissing(str(exc)) from exc
    model = Path(result["model"])
    ctx.outputs["mesh"] = model
    ctx.report("model3d-generation.json", {
        "backend": how, "variant": variant, "seed": seed, "image": image.name, "model": model.name,
        "triangles": result.get("triangles"), "files": [Path(str(item)).name for item in result.get("files") or []],
    })
    ctx.validation.append({"artifact": model.name, "id": "GEN-VISUAL", "status": "NOT_TESTED",
                           "detail": "the model was generated from one picture, not looked at; the sides the picture does not show are guessed"})
    return {"status": "PASS", "detail": f"{model.name} ({result.get('triangles') or '?'} triangles, {variant}) through {how}"}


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


SCULPT_VIEWS = ("front", "q34", "side", "back", "q34back", "top")
CLAY_VIEWS = SCULPT_VIEWS + ("closeup",)


def _sdf_sculpt_args(params: dict) -> dict:
    return {
        "voxel": _num_param(params, "voxel", 0.0, 0.0, 0.05),
        "scale": _num_param(params, "scale", 1.0, 0.001, 1000.0),
        "decimate": _num_param(params, "decimate_glb", 0.25, 0.01, 1.0),
        "smooth": int(params.get("smooth_iters") if params.get("smooth_iters") is not None else 4),
        "views": _views_param(params, "front,q34,side,back", SCULPT_VIEWS),
        "slices": int(params.get("slices") or 0),
    }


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


def _blender_sdf_sculpt(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    spec = ctx.input("spec") if "spec" in ctx.copied else next(
        (path for path in ctx.copied.values() if path.suffix.lower() == ".json"), None)
    if spec is None:
        raise RunFailed("sdf-sculpt needs the JSON field description as --input")
    try:
        doc = read_json(spec)
    except (OSError, ValueError) as exc:
        raise RunFailed(f"{spec.name} is not readable JSON: {exc}") from exc
    if not isinstance(doc, dict) or "root" not in doc:
        raise RunFailed(f"{spec.name} needs a \"root\" node (see docs/SCULPT.md)")
    clean = _sdf_sculpt_args(ctx.params)
    tier = str(ctx.params.get("tier") or "final").strip().lower()
    if tier not in ("preview", "final"):
        raise RunFailed(f"tier must be preview or final, got {tier!r}")
    if tier == "preview":
        # Iteration tier: twice the voxel (8x fewer cells), cheap renders, no STL. Re-run with
        # tier=final once the preview sheet reads right.
        try:
            doc_voxel = float(doc.get("voxel") or 0.002)
        except (TypeError, ValueError):
            doc_voxel = 0.002
        clean["voxel"] = min((clean["voxel"] or doc_voxel) * 2.0, 0.05)
    base = _base(spec)
    out_blend = ctx.asset.path("outputs", f"{base}.blend")
    out_glb = ctx.asset.path("outputs", f"{base}.glb")
    out_stl = (ctx.asset.path("outputs", f"{base}.stl")
               if ctx.params.get("export_stl", True) and tier == "final" else None)
    previews = bool(ctx.params.get("previews", True))
    preview_dir = ctx.asset.path("previews", f"{base}-sculpt")
    args = [f"--spec={spec}", f"--out-blend={out_blend}", f"--out-glb={out_glb}",
            f"--voxel={clean['voxel']:g}", f"--scale={clean['scale']:g}", f"--smooth-iters={clean['smooth']}",
            f"--keep-largest={1 if ctx.params.get('keep_largest', True) else 0}",
            f"--decimate-glb={clean['decimate']:g}", f"--front={ctx.params.get('front') or '-y'}"]
    if _genus_param(ctx.params) is not None:
        args.append(f"--expect-genus={_genus_param(ctx.params)}")
    if out_stl is not None:
        args.append(f"--out-stl={out_stl}")
    if previews:
        size = int(ctx.params.get('preview_size') or 600)
        samples = int(ctx.params.get('samples') or 32)
        if tier == "preview":
            size, samples = min(size, 400), min(samples, 16)
        args += [f"--preview-dir={preview_dir}", f"--preview-size={size}",
                 f"--samples={samples}", f"--views={','.join(clean['views'])}",
                 f"--slices={clean['slices']}"]
    try:
        with _gpu_render_turn(previews):
            result = adapters.blender_script(provider, "sdf_sculpt.py", "SDFSCULPT ", args,
                                             cwd=_render_cwd() if previews else ctx.project.root,
                                             timeout=float(ctx.params.get("timeout") or 1800), what="mesh the field")
    except audio.AudioError as exc:
        raise RunFailed(str(exc)) from exc
    report = result["report"]
    ctx.report(f"{base}-sculpt.json", report)
    ctx.outputs["blend"] = out_blend
    ctx.artifact(out_blend, "source", "sculpt blend")
    ctx.outputs["mesh"] = out_glb
    ctx.artifact(out_glb, "mesh", "sculpt GLB (decimated)")
    ctx.asset.set_primary("mesh", out_glb)
    if out_stl is not None and out_stl.is_file():
        ctx.artifact(out_stl, "print", "sculpt STL (full resolution)")
    views = []
    for name in report.get("previews") or []:
        path = preview_dir / name
        if path.is_file():
            ctx.artifact(path, "preview", name)
            if name.startswith("sculpt-"):
                views.append(path)
    sheet = _contact_sheet(ctx, views, ctx.asset.path("previews", f"{base}-sculpt-sheet.png"),
                           "CLAY: " + " | ".join(path.stem.removeprefix("sculpt-") for path in views)) if views else None
    if views:
        exposure = renderqa.exposure_check(views, lit_median=renderqa.CLAY_LIT_MEDIAN)
        if exposure is not None:
            ctx.validation.append({"artifact": (sheet or out_blend).name, **exposure})
    for name, info in (report.get("masks") or {}).items():
        ctx.validation.append({"artifact": out_blend.name, "id": "SDF-MASK",
                               "status": "WARNING" if not info.get("covered_share") else "PASS",
                               "detail": f"vertex attribute {name}: {info.get('covered_share', 0) * 100:.1f}% of vertices "
                                         f"inside (falloff {info.get('falloff'):g} m)"
                                         + ("" if info.get("covered_share") else "; the masked node misses the surface")})
    printed = report.get("print") or {}
    for check in printed.get("checks") or []:
        ctx.validation.append({"artifact": out_blend.name, **check})
    for note in report.get("warnings") or []:
        ctx.validation.append({"artifact": out_blend.name, "id": "SDF-WALL", "status": "WARNING", "detail": note})
    visual_status, visual_detail = _blender_visual_review(
        str(ctx.params.get("visual_review") or "pending"), str(ctx.params.get("approval_note") or ""))
    ctx.validation.append({"artifact": (sheet or out_blend).name, "id": "SDF-VISUAL", "status": visual_status,
                           "detail": visual_detail if previews else "previews off; render and look before shipping"})
    field, mesh = report.get("field") or {}, report.get("mesh") or {}
    removed = (report.get("keep_largest") or {}).get("removed") or 0
    detail = (f"{field.get('voxel_mm')} mm voxels over {field.get('grid')} ({field.get('evaluated_share', 0) * 100:.0f}% "
              f"evaluated) -> {mesh.get('faces')} faces (GLB {mesh.get('glb_faces')}); print checks {printed.get('status')}"
              + (f"; {removed} small island(s) removed" if removed else "") + f"; {report.get('seconds')} s"
              + ("; PREVIEW tier (2x voxel, no STL): run tier=final before shipping" if tier == "preview" else ""))
    failed = [check["id"] for check in printed.get("checks") or [] if check["status"] == "FAIL"]
    if failed:
        return {"status": "FAIL", "detail": detail + "; failing: " + ", ".join(failed)}
    return {"status": "WARNING" if printed.get("status") == "WARNING" or report.get("warnings") else "PASS",
            "detail": detail}


def _blender_print_qa(ctx: Context) -> dict:
    profile = str(ctx.params.get("profile") or "print")
    if profile != "print":
        return {"status": "NOT_TESTED", "detail": f"profile {profile}: the 3D-print checks run with profile=print"}
    provider = _provider(ctx, "blender")
    source = ctx.outputs.get("blend")
    if source is None:
        source = next((path for path in ctx.copied.values() if path.is_file()), None)
    if source is None:
        raise RunFailed("print checks need a .blend, .stl, .obj, .ply or .glb as --input")
    source = Path(source)
    args = [f"--objects={ctx.params.get('object') or ctx.params.get('objects') or ''}"]
    if str(ctx.params.get("rim_below") or "").strip():
        args.append(f"--rim-below={_num_param(ctx.params, 'rim_below', 0.0, -100.0, 100.0):g}")
    if str(ctx.params.get("rim_margin") or "").strip():
        args.append(f"--rim-margin={_num_param(ctx.params, 'rim_margin', 0.0, 0.0, 1.0):g}")
    if _genus_param(ctx.params) is not None:
        args.append(f"--expect-genus={_genus_param(ctx.params)}")
    result = adapters.blender_script(provider, "print_qa.py", "PRINTQA ", args, source=source, cwd=ctx.project.root,
                                     timeout=float(ctx.params.get("timeout") or 600), what="check the mesh for printing")
    report = result["report"]
    ctx.report(f"{_base(source)}-print-qa.json", report)
    failing = []
    for item in report.get("objects") or []:
        for check in item.get("checks") or []:
            ctx.validation.append({"artifact": f"{source.name}:{item.get('name')}", **check})
            if check["status"] == "FAIL":
                failing.append(f"{item.get('name')} {check['id']}")
    facts = [f"{item.get('name')}: {item['facts'].get('triangles')} tris, {item['facts'].get('islands')} island(s), "
             f"{item['facts'].get('volume_cm3')} cm3" for item in report.get("objects") or [] if item.get("facts")]
    detail = "; ".join(facts[:4]) or "no mesh facts"
    upstream = ctx.outputs.get("qa_failed")
    if failing or upstream:
        return {"status": "FAIL", "detail": detail + ("; failing: " + ", ".join(failing[:6]) if failing else "")
                + (f"; {upstream}" if upstream else "")}
    return {"status": report.get("status") or "PASS", "detail": detail}


def _blender_clay_sheet(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    source = ctx.input("model") if "model" in ctx.copied else next(
        (path for name, path in ctx.copied.items() if name != "reference" and path.is_file()), None)
    if source is None:
        raise RunFailed("blender-clay-sheet needs a model (.blend, .glb, .stl, .obj, .ply, .fbx) as --input")
    views = _views_param(ctx.params, "front,q34,side,back,closeup", CLAY_VIEWS)
    closeup = _num_param(ctx.params, "closeup", 0.82, 0.05, 0.98)
    out_dir = ctx.asset.path("previews", f"{_base(source)}-clay")
    args = [f"--out-dir={out_dir}", f"--views={','.join(views)}", f"--samples={int(ctx.params.get('samples') or 48)}",
            f"--width={int(ctx.params.get('width') or 600)}", f"--height={int(ctx.params.get('height') or 800)}",
            f"--closeup={closeup:g}", f"--objects={ctx.params.get('objects') or ''}",
            f"--front={ctx.params.get('front') or '-y'}"]
    if ctx.params.get("keep_materials"):
        args.append("--keep-materials")
    try:
        with _gpu_render_turn(True):
            result = adapters.blender_script(provider, "clay_sheet.py", "CLAYSHEET ", args, source=source,
                                             cwd=_render_cwd(), timeout=float(ctx.params.get("timeout") or 1200),
                                             what="render the clay views")
    except audio.AudioError as exc:
        raise RunFailed(str(exc)) from exc
    report = result["report"]
    ctx.report(f"{_base(source)}-clay.json", report)
    pictures = []
    reference = ctx.copied.get("reference")
    if reference is not None and reference.is_file():
        pictures.append(reference)
    for name in report.get("views") or []:
        path = out_dir / name
        if not path.is_file():
            raise RunFailed(f"Blender reported {name} but it is not on disk")
        ctx.artifact(path, "preview", name)
        pictures.append(path)
    labels = (["reference"] if reference is not None else []) + [name.removeprefix("clay-").removesuffix(".png")
                                                                 for name in report.get("views") or []]
    sheet = _contact_sheet(ctx, pictures, ctx.asset.path("previews", f"{_base(source)}-clay-sheet.png"),
                           " | ".join(labels).upper())
    if sheet is not None:
        ctx.asset.set_primary("image", sheet)
    ctx.validation.append({"artifact": (sheet or out_dir).name, "id": "CLAY-RENDER", "status": "PASS",
                           "detail": f"{len(report.get('views') or [])} clay view(s) at {report.get('size')} with "
                                     f"{report.get('samples')} samples on {report.get('render_backend')}"
                                     + ("; reference placed first" if reference is not None else "")})
    visual_status, visual_detail = _blender_visual_review(
        str(ctx.params.get("visual_review") or "pending"), str(ctx.params.get("approval_note") or ""))
    ctx.validation.append({"artifact": (sheet or out_dir).name, "id": "CLAY-VISUAL", "status": visual_status,
                           "detail": visual_detail})
    return {"status": "PASS", "detail": f"{len(report.get('views') or [])} view(s), {report.get('seconds')} s"
                                        + (f"; sheet {sheet.name}" if sheet else "")}


def _blender_flatten(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    source = ctx.outputs.get("blend") or next((path for path in ctx.copied.values() if path.is_file()), None)
    if source is None or Path(source).suffix.lower() != ".blend":
        raise RunFailed("blender-flatten needs a .blend as --input")
    source = Path(source)
    bake = str(ctx.params.get("bake") or "0").strip().lower()
    bake_size = {"0": 0, "off": 0, "false": 0, "": 0, "1k": 1024, "2k": 2048, "4k": 4096}.get(bake)
    if bake_size is None:
        try:
            bake_size = int(bake)
        except ValueError as exc:
            raise RunFailed(f"bake must be 0, 1024, 2048 or 4096, got {bake!r}") from exc
    if bake_size not in (0, 512, 1024, 2048, 4096, 8192):
        raise RunFailed(f"bake must be 0, 512, 1024, 2048, 4096 or 8192, got {bake_size}")
    anim_mode = str(ctx.params.get("anim_mode") or "actions").strip().lower()
    if anim_mode not in ("actions", "scene"):
        raise RunFailed(f"anim_mode must be actions or scene, got {anim_mode!r}")
    out_glb = ctx.asset.path("outputs", f"{_base(source)}-{'baked' if bake_size else 'flat'}.glb")
    decimate = _num_param(ctx.params, "decimate", 0.3, 0.0, 1.0)
    cap = _num_param(ctx.params, "emission_cap", 5.0, 0.0, 1000.0)
    args = [f"--out-glb={out_glb}", f"--decimate={decimate:g}",
            f"--decimate-over={int(ctx.params.get('decimate_over') or 40000)}",
            f"--objects={ctx.params.get('objects') or ''}", f"--emission-cap={cap:g}", f"--anim-mode={anim_mode}"]
    if bake_size:
        args += [f"--bake={bake_size}", f"--bake-tris={int(ctx.params.get('bake_tris') or 0)}",
                 f"--bake-samples={int(_num_param(ctx.params, 'bake_samples', 16, 1, 4096))}",
                 f"--bake-jpeg-quality={int(_num_param(ctx.params, 'bake_jpeg_quality', 92, 0, 100))}"]
    timeout = float(ctx.params.get("timeout") or (3600 if bake_size else 900))
    result = adapters.blender_script(provider, "flatten.py", "FLATTEN ", args, blend=source, cwd=ctx.project.root,
                                     timeout=timeout, what="bake the materials" if bake_size else "flatten the materials")
    report = result["report"]
    ctx.report(f"{_base(source)}-flatten.json", report)
    ctx.outputs["mesh"] = out_glb
    ctx.artifact(out_glb, "mesh", "baked-texture GLB" if bake_size else "flat-material GLB")
    ctx.asset.set_primary("mesh", out_glb)
    loss = report.get("export_loss") or []
    if loss:
        ctx.validation.append({"artifact": out_glb.name, "id": "EXPORT-LOSS", "status": "WARNING",
                               "detail": "the GLB drops: " + "; ".join(f"{item['material']} ({', '.join(item['lost'])})"
                                                                         for item in loss[:8])
                                         + ("" if bake_size else "; bake=2048 keeps procedural looks, normals and coat")})
    if bake_size:
        baked = report.get("bake") or {}
        maps_dir = Path(baked.get("maps_dir") or "")
        for item in baked.get("objects") or []:
            for path in (maps_dir / name for name in (item.get("maps") or {}).values()):
                if path.is_file():
                    ctx.artifact(path, "texture", f"baked map {path.name}")
        parts = [f"{item['object']} {item['hero_triangles']}->{item['triangles']} tris, "
                 f"{len(item.get('maps') or {})} maps ({', '.join(item.get('maps') or {})}) in {item['seconds']:g}s"
                 + (f", {len(item['shape_keys'])} shape key(s)" if item.get("shape_keys") else "")
                 for item in baked.get("objects") or []]
        detail = f"baked at {baked.get('size')}px on {baked.get('device')}: " + "; ".join(parts[:6])
        status = "WARNING" if baked.get("device") == "CPU" else "PASS"
        if status == "WARNING":
            detail += "; no GPU backend found, Cycles baked on the CPU"
        ctx.validation.append({"artifact": out_glb.name, "id": "FLATTEN-001", "status": status, "detail": detail})
        return {"status": status, "detail": detail}
    materials = report.get("materials") or []
    fallback = report.get("viewport_fallback") or []
    missing = report.get("missing_vertex_colors") or []
    capped = [item["material"] for item in materials if (item.get("values") or {}).get("emission_capped")]
    status = "WARNING" if fallback or missing else "PASS"
    detail = f"{len(materials)} material(s) flattened"
    if fallback:
        detail += (f"; {len(fallback)} took the viewport colour because their graph has no constant colour "
                   f"({', '.join(fallback[:6])}): set gl_color on them for an exact value")
    if missing:
        detail += f"; gl_vcol names a colour attribute the mesh lacks: {', '.join(missing[:6])}"
    if capped:
        detail += f"; emission capped at {cap:g} on {', '.join(capped[:6])}"
    if report.get("decimated"):
        detail += "; decimated: " + ", ".join(f"{item['object']} ({item['vertices']} verts x{item['ratio']:g})"
                                              for item in report["decimated"][:6])
    ctx.validation.append({"artifact": out_glb.name, "id": "FLATTEN-001", "status": status, "detail": detail})
    return {"status": status, "detail": detail}


def _blender_lattice(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    source = ctx.outputs.get("blend")
    if source is None:
        try:
            source = ctx.input("source")
        except RunFailed:
            source = next((path for path in ctx.copied.values() if path.is_file()), None)
    if source is None or not Path(source).is_file():
        raise RunFailed("mesh-lattice needs one .blend or .glb as --input")
    source = Path(source)
    try:
        clean = lattice.validate_params(ctx.params, three_dimensional=True)
    except lattice.LatticeError as exc:
        raise RunFailed(str(exc)) from exc
    out_blend = ctx.asset.path("outputs", f"{_base(source)}-lattice.blend")
    export_glb = bool(ctx.params.get("export_glb"))
    out_glb = ctx.asset.path("outputs", f"{_base(source)}-lattice.glb") if export_glb else None
    preview_dir = ctx.asset.path("previews", f"{_base(source)}-lattice")
    result = adapters.blender_lattice(
        provider, source, out_blend, out_glb,
        region=clean["region"], amount=clean["amount"], depth=clean["depth"],
        falloff=clean["falloff"], center=clean["center"], front=clean["front"],
        anchor=clean["anchor"],
        objects=",".join(clean["objects"]), preview_dir=preview_dir,
        preview_size=int(ctx.params.get("preview_size") or 640),
        timeout=float(ctx.params.get("timeout") or 900),
    )
    report = result.get("report") or {}
    ctx.outputs["lattice"] = report
    ctx.outputs["blend"] = out_blend
    ctx.artifact(out_blend, "source", "lattice-reshaped blend")
    if out_glb is not None:
        ctx.outputs["mesh"] = out_glb
        ctx.artifact(out_glb, "mesh", "lattice baked to GLB")
        ctx.asset.set_primary("mesh", out_glb)
    compare = None
    views = {}
    for name in report.get("previews") or []:
        path = preview_dir / name
        if path.is_file():
            ctx.artifact(path, "preview", name)
            views[name] = path
    front_pair = [views[item] for item in ("lattice-front-before.png", "lattice-front-after.png") if item in views]
    tq_pair = [views[item] for item in ("lattice-threequarter-before.png", "lattice-threequarter-after.png") if item in views]
    rows = [pair for pair in (front_pair, tq_pair) if len(pair) == 2]
    if rows:
        compare = ctx.asset.path("previews", f"{_base(source)}-lattice-compare.png")
        lattice.compare_grid(rows, compare, labels=["FRONT: before | after", "THREE-QUARTER: before | after"][:len(rows)])
        ctx.artifact(compare, "preview", "lattice comparison")
    targets = report.get("targets") or []
    failed = report.get("failed") or []
    before_band, after_band = report.get("band_before") or {}, report.get("band_after") or {}
    band_detail = "band not measured"
    status = "PASS"
    if before_band.get("x_rms") and after_band.get("x_rms"):
        change = (after_band["x_rms"] - before_band["x_rms"]) / before_band["x_rms"] * 100
        band_detail = (f"primary band RMS width {before_band['x_rms']:.3f} -> {after_band['x_rms']:.3f} "
                       f"({change:+.1f}%, extent {before_band.get('x')} -> {after_band.get('x')})")
        if abs(change) < 0.5 and clean["amount"] != 0:
            status = "WARNING"
    elif clean["amount"] != 0:
        status = "WARNING"
    if failed:
        status = "WARNING"
    ctx.validation.append({"artifact": out_blend.name, "id": "LATTICE-001", "status": status,
                           "detail": f"lattice cage on {len(targets)} object(s) ({clean['region']}, "
                                     f"amount {clean['amount']:g}%, front {clean['front']}); {band_detail}"
                                     + (f"; {len(failed)} target(s) refused the modifier" if failed else "")})
    visual_status, visual_detail = _blender_visual_review(
        str(ctx.params.get("visual_review") or "pending"), str(ctx.params.get("approval_note") or ""))
    ctx.validation.append({"artifact": (compare or out_blend).name, "id": "LATTICE-VISUAL",
                           "status": visual_status, "detail": visual_detail})
    ctx.report(f"{_base(source)}-lattice.json", report)
    detail = f"{len(targets)} target(s) reshaped ({clean['region']}); {band_detail}"
    if report.get("skipped_count"):
        detail += f"; {report['skipped_count']} object(s) skipped (widgets, hidden or unrigged)"
    if failed:
        detail += f"; {len(failed)} refused"
    return {"status": status, "detail": detail}


def _blender_jiggle(ctx: Context) -> dict:
    provider = _provider(ctx, "blender")
    source = ctx.outputs.get("blend") or ctx.outputs.get("jiggle_blend")
    if source is None:
        try:
            source = ctx.input("source")
        except RunFailed:
            source = next((path for path in ctx.copied.values() if path.is_file()), None)
    if source is None or not Path(source).is_file():
        raise RunFailed("mesh-jiggle needs one .blend or .glb as --input")
    source = Path(source)
    try:
        clean = lattice.validate_jiggle_params(ctx.params)
    except lattice.LatticeError as exc:
        raise RunFailed(str(exc)) from exc
    out_blend = ctx.asset.path("outputs", f"{_base(source)}-jiggle.blend")
    preview_dir = ctx.asset.path("previews", f"{_base(source)}-jiggle")
    result = adapters.blender_jiggle(
        provider, source, out_blend,
        regions=",".join(clean["regions"]), bones=",".join(clean["bones"]),
        stiffness=clean["stiffness"], damping=clean["damping"],
        amplitude=clean["amplitude"], gravity=clean["gravity"],
        frames=clean["frames"], preview_dir=preview_dir,
        preview_size=int(ctx.params.get("preview_size") or 480),
        timeout=float(ctx.params.get("timeout") or 900),
    )
    report = result.get("report") or {}
    ctx.outputs["jiggle"] = report
    ctx.outputs["blend"] = out_blend
    ctx.artifact(out_blend, "source", "jiggle-boned blend")
    views = []
    for name in report.get("previews") or []:
        path = preview_dir / name
        if path.is_file():
            ctx.artifact(path, "preview", name)
            views.append(path)
    compare = None
    if len(views) >= 2:
        compare = ctx.asset.path("previews", f"{_base(source)}-jiggle-strip.png")
        lattice.compare_grid([views], compare, labels=["JIGGLE BAKE: frames across the range"])
        ctx.artifact(compare, "preview", "jiggle motion strip")
    secondaries = report.get("secondaries") or {}
    bakes = report.get("bakes") or []
    keyed = sum(int(bake.get("keyed") or 0) for bake in bakes)
    max_angle = max((float(bake.get("max_angle_deg") or 0) for bake in bakes), default=0.0)
    status = "PASS" if secondaries and keyed else "WARNING"
    ctx.validation.append({"artifact": out_blend.name, "id": "JIGGLE-001", "status": status,
                           "detail": f"{len(secondaries)} secondary bone(s) baked over {keyed} key(s) "
                                     f"(stiffness {clean['stiffness']:g}, damping {clean['damping']:g}, "
                                     f"max applied angle {max_angle:.1f}°); drivers: "
                                     + ", ".join(sorted({spec.get('driver', '?') for spec in secondaries.values()}))})
    visual_status, visual_detail = _blender_visual_review(
        str(ctx.params.get("visual_review") or "pending"), str(ctx.params.get("approval_note") or ""))
    ctx.validation.append({"artifact": (compare or out_blend).name, "id": "JIGGLE-VISUAL",
                           "status": visual_status, "detail": visual_detail})
    ctx.report(f"{_base(source)}-jiggle.json", report)
    return {"status": status,
            "detail": f"{len(secondaries)} jiggle bone(s) baked ({keyed} keys, max {max_angle:.1f}°)"}


def _retarget_frames(value: str) -> tuple[int, int] | None:
    """`start-end` (or `start,end`) frames, or None for the clip's range."""
    text = str(value or "").strip()
    if not text:
        return None
    pieces = [piece.strip() for piece in text.replace(",", "-").split("-") if piece.strip()]
    try:
        start, end = (int(piece) for piece in pieces)
    except ValueError:
        raise RunFailed(f"frames must be START-END, got {text!r}") from None
    if start < 0 or end < start:
        raise RunFailed(f"frames must be START-END with START <= END, got {text!r}")
    return start, end


def _retarget_scale(value) -> float:
    """BVH unit scale: a number from 0.0001 to 1000 (empty is 1.0)."""
    try:
        scale = float(value or 1.0)
    except (TypeError, ValueError):
        raise RunFailed(f"bvh_scale must be a number, got {value!r}") from None
    if not 0.0001 <= scale <= 1000:
        raise RunFailed(f"bvh_scale must be between 0.0001 and 1000, got {scale:g}")
    return scale


def _blender_retarget(ctx: Context) -> dict:
    skills, provider, skills_dir = _blender_skills(ctx)
    try:
        target = ctx.input("target")
    except RunFailed:
        raise RunFailed("motion-retarget needs the rigged character as --input target=PATH "
                        "(.blend, .glb, .gltf, .vrm or .fbx)") from None
    try:
        bvh = ctx.input("bvh")
    except RunFailed:
        bvh = ctx.outputs.get("bvh")
    if bvh is None or not Path(bvh).is_file():
        raise RunFailed("motion-retarget needs a .bvh clip as --input bvh=PATH "
                        "(motion-generate writes one)")
    bvh = Path(bvh)
    frames = _retarget_frames(ctx.params.get("frames"))
    scale = _retarget_scale(ctx.params.get("bvh_scale"))
    name = str(ctx.params.get("name") or "").strip() or _base(bvh)
    bone_map = str(ctx.params.get("map") or "auto").strip() or "auto"
    if bone_map != "auto":
        candidate = Path(bone_map)
        if not candidate.is_file():
            raise RunFailed(f"map must be auto or a JSON bone-map file, got {bone_map!r}")
        bone_map = str(candidate.resolve())
    stem = f"{_base(target)}-{_base(bvh)}"
    out_glb = ctx.asset.path("outputs", f"{stem}.glb")
    out_blend = ctx.asset.path("outputs", f"{stem}.blend")
    preview_dir = ctx.asset.path("previews", f"{stem}-retarget")
    result = adapters.blender_retarget(
        provider, target, bvh, skills_dir, out_glb, out_blend=out_blend, name=name,
        in_place=bool(ctx.params.get("in_place")), bone_map=bone_map, frames=frames,
        armature=str(ctx.params.get("armature") or "").strip(), bvh_scale=scale,
        preview_dir=preview_dir, preview_size=int(ctx.params.get("preview_size") or 360),
        align_rest=bool(ctx.params.get("align_rest", True)),
        timeout=float(ctx.params.get("timeout") or 900),
    )
    report = result.get("report") or {}
    ctx.outputs["retarget"] = report
    ctx.outputs["mesh"] = out_glb
    ctx.outputs["blend"] = out_blend
    ctx.artifact(out_glb, "mesh", "retargeted animated GLB")
    ctx.asset.set_primary("mesh", out_glb)
    if out_blend.is_file():
        ctx.artifact(out_blend, "source", "retargeted blend")
    bone_map_file = out_glb.parent / str(report.get("bone_map") or "")
    if report.get("bone_map") and bone_map_file.is_file():
        ctx.artifact(bone_map_file, "data", "bone map used (pass back as map=)")
    views = []
    for preview in report.get("previews") or []:
        path = preview_dir / preview
        if path.is_file():
            ctx.artifact(path, "preview", preview)
            views.append(path)
    strip = None
    if len(views) >= 2:
        strip = ctx.asset.path("previews", f"{stem}-retarget-strip.png")
        lattice.compare_grid([views], strip, labels=[f"RETARGET {name}: frames across the clip"])
        ctx.artifact(strip, "preview", "retarget motion strip")
    stats = inspect_glb(out_glb)
    mapped = report.get("mapped") or {}
    mapped_count = len(mapped) if isinstance(mapped, (dict, list)) else int(mapped or 0)
    missing = list(report.get("unmapped_key_parts") or [])
    error = report.get("max_error_deg")
    if not stats.get("animations") or not stats.get("skins") or not mapped_count:
        status = "FAIL"
    elif missing or (error is not None and float(error) > 5.0):
        status = "WARNING"
    else:
        status = "PASS"
    span = report.get("frames") or ["?", "?"]
    detail = (f"{mapped_count} of {report.get('target_bones', '?')} target bones driven over frames "
              f"{span[0]}-{span[-1]} at {report.get('fps', '?')} fps; {stats.get('animations')} animation(s), "
              f"{stats.get('skins')} skin(s) in the GLB; worst solver error "
              f"{'?' if error is None else f'{float(error):.2f}'}°")
    if report.get("travel") is not None:
        detail += f"; hips travel {float(report['travel']):.2f} m"
    alignment = report.get("rest_alignment") or {}
    if alignment.get("aligned"):
        detail += (f"; rest aligned on {alignment['aligned']} bone(s) (motion drift "
                   f"{float(alignment.get('pose_drift') or 0) * 1000:.3f} mm)")
    if report.get("limb_repairs"):
        detail += "; limbs mapped by structure: " + "; ".join(report["limb_repairs"])
    if missing:
        detail += "; key body parts with no source bone: " + ", ".join(missing)
    ctx.validation.append({"artifact": out_glb.name, "id": "RETARGET-001", "status": status, "detail": detail})
    visual_status, visual_detail = _blender_visual_review(
        str(ctx.params.get("visual_review") or "pending"), str(ctx.params.get("approval_note") or ""))
    ctx.validation.append({"artifact": (strip or out_glb).name, "id": "RETARGET-VISUAL",
                           "status": visual_status, "detail": visual_detail})
    ctx.report(f"{stem}-retarget.json", {**report, "glb": stats})
    return {"status": status, "detail": f"{name}: {mapped_count} bones retargeted, {report.get('keys', 0)} keys"}


def _image_lattice(ctx: Context) -> dict:
    role = ctx.role("image.lattice", "image")
    try:
        lattice.validate_params(ctx.params, three_dimensional=False)
    except lattice.LatticeError as exc:
        raise RunFailed(str(exc)) from exc
    made, statuses = [], []
    for source in ctx.pictures():
        target = ctx.asset.path("outputs", f"{_base(source)}-lattice.png")
        compare = ctx.asset.path("previews", f"{_base(source)}-lattice-compare.png")
        try:
            info = lattice.reshaped_picture(source, target, ctx.params)
        except lattice.LatticeError as exc:
            raise RunFailed(str(exc)) from exc
        lattice.compare_pair(source, target, compare)
        ctx.artifact(target, role, "lattice-reshaped picture")
        ctx.artifact(compare, "preview", "lattice comparison")
        status, detail = lattice.lattice_2d_verdict(info)
        ctx.validation.append({"artifact": target.name, "id": "LATTICE-2D", "status": status,
                               "detail": f"2D cage warp ({info['region']}); subject extent {detail}"})
        statuses.append(status)
        made.append(target)
    ctx.set_pictures(made)
    ctx.validation.append({"artifact": made[0].name, "id": "LATTICE-VISUAL", "status": "NOT_TESTED",
                           "detail": "the warped picture was not looked at; compare it with the source in the preview"})
    return {"status": _worst(statuses),
            "detail": f"{len(made)} picture(s) reshaped through a 2D lattice cage ({lattice.canonical(ctx.params.get('region') or lattice.DEFAULT_REGION)})"}


def _asset_record(ctx: Context) -> dict:
    ctx.asset.manifest["provenance"]["versions"] = providers.tool_versions(ctx.project)
    ctx.asset.manifest["provenance"]["seed"] = ctx.params.get("seed")
    ctx.asset.manifest["source"] = {"recipe": ctx.recipe["id"], "params": ctx.params, "finished": now_iso()}
    if ctx.validation:
        ctx.asset.set_validation(ctx.validation)
    ctx.asset.save()
    return {"status": "PASS", "detail": f"{len(ctx.asset.manifest.get('artifacts', []))} artifact(s)"}


HANDLERS = {
    "image.inspect": _image_inspect,
    "image.convert": _image_convert,
    "image.thumbnail": _image_thumbnail,
    "image.pack_orm": _image_pack_orm,
    "image.atlas": _image_atlas,
    "image.tileable": _image_tileable,
    "image.pbr": _image_pbr,
    "image.cutout": _image_cutout,
    "image.finish": _image_finish,
    "gimp.cutout": _gimp_cutout,
    "gimp.text": _gimp_text,
    "image.pixelate": _image_pixelate,
    "image.slice": _image_slice,
    "glb.inspect": _glb_inspect,
    "glb.validate": _glb_validate,
    "glb.optimize": _glb_optimize,
    "glb.compare": _glb_compare,
    "blender.sample": _blender_sample,
    "blender.gameready": _blender_gameready,
    "blender.convert": _blender_convert,
    "blender.sprites": _blender_sprites,
    "blender.lattice": _blender_lattice,
    "blender.jiggle": _blender_jiggle,
    "blender.retarget": _blender_retarget,
    "blender.sdf_sculpt": _blender_sdf_sculpt,
    "blender.print_qa": _blender_print_qa,
    "blender.clay_sheet": _blender_clay_sheet,
    "blender.flatten": _blender_flatten,
    "blender.skills.build": _blender_skills_build,
    "blender.skills.material": _blender_skills_material,
    "blender.skills.qa": _blender_skills_qa,
    "blender.skills.export": _blender_skills_export,
    "blender.skills.run": _blender_skills_run,
    "comfykit.detect": _comfykit_check,
    "comfykit.generate": _comfykit_generate,
    "comfykit.edit": _comfykit_edit,
    "comfykit.import": _comfykit_import,
    "img2threejs.probe": _img2threejs_probe,
    "img2threejs.codegen": _img2threejs_codegen,
    "teardown.build": _teardown_build,
    "teardown.capture": _teardown_capture,
    "audio.voice": _audio_voice,
    "audio.sfx": _audio_sfx,
    "audio.source": _audio_source,
    "audio.finish": _audio_finish,
    "comfyforge.music": _comfyforge_music,
    "comfyforge.model3d": _comfyforge_model3d,
    "motion.generate": _motion_generate,
    "image.lattice": _image_lattice,
    "asset.record": _asset_record,
}


# What a declared input kind accepts. `file` stays open: audio-process takes a
# file or a folder of sounds, mesh-convert any format Blender reads, and a
# palette is a text file or a picture.
KIND_SUFFIXES = {
    "image": IMAGE_SUFFIXES | {".tif", ".tiff"},
    "mesh": MESH_SUFFIXES,
}


def _declared_kinds(recipe: dict) -> dict[str, str]:
    kinds = {}
    spec = recipe.get("input") or {}
    if spec.get("kind"):
        kinds[spec.get("name") or "input"] = spec["kind"]
    for name, item in (recipe.get("inputs") or {}).items():
        if item.get("kind"):
            kinds[name] = item["kind"]
    return kinds


def _check_kind(recipe: dict, name: str, path: Path, kind: str) -> None:
    path = Path(path)
    if kind == "directory":
        if not path.is_dir():
            raise RecipeError(f"recipe {recipe['id']} takes a folder as --input {name}=<folder>; {path} is a file")
        return
    if kind in KIND_SUFFIXES:
        accepted = KIND_SUFFIXES[kind]
        if path.is_dir() or path.suffix.lower() not in accepted:
            what = "a folder" if path.is_dir() else (path.suffix.lower() or "a file without an extension")
            hint = " (convert other formats with mesh-convert)" if kind == "mesh" else ""
            raise RecipeError(f"input {name!r} of recipe {recipe['id']} must be {'an' if kind == 'image' else 'a'} {kind} "
                              f"file ({', '.join(sorted(accepted))}); got {what}{hint}")


def _check_inputs(recipe: dict, inputs: dict[str, Path]) -> None:
    spec = recipe.get("input") or {}
    if spec.get("required"):
        name = spec.get("name", "input")
        if name not in inputs:
            raise RecipeError(f"recipe {recipe['id']} requires --input {name}=<path>")
    for name, item in (recipe.get("inputs") or {}).items():
        if item.get("required") and name not in inputs:
            raise RecipeError(f"recipe {recipe['id']} requires --input {name}=<path>")
    kinds = _declared_kinds(recipe)
    for name, path in inputs.items():
        if not Path(path).exists():
            raise RecipeError(f"input {name!r} does not exist: {path}")
        # Only declared names are checked, so direct API callers passing an
        # extra name keep working; the CLI rejects undeclared names itself.
        if name in kinds:
            _check_kind(recipe, name, path, kinds[name])


def _voice_needs(params: dict) -> list[str]:
    runtime = audio.ENGINE_RUNTIME.get(str(params.get("engine") or "qwen3-tts"), "speech")
    # Kokoro's words are checked by Whisper, which lives in the speech runtime;
    # without it the transcript check is NOT_TESTED, so it is optional there.
    return [f"audio-{runtime}"] + (["audio-speech?"] if params.get("check", True) and runtime != "speech" else [])


# What each step calls. A dry run lists these, so a new step must be entered
# here (the tests compare this table with recipes.STEP_NAMES). A trailing "?"
# marks a checker the step uses only when present (the official validator,
# CLAP, Whisper for Kokoro): it is listed, but a real run does not wait for it.
# Every other entry is required: a real run refuses to start without it.
STEP_PROVIDERS = {
    "image.inspect": ["pillow"], "image.thumbnail": ["pillow"],
    "image.convert": lambda params: ["pillow"] + (["imagemagick"] if params.get("format") == "dds" else []),
    "image.pack_orm": ["pillow"], "image.atlas": ["pillow"],
    "image.tileable": ["pillow"], "image.pbr": ["pillow"], "image.cutout": ["pillow"], "image.finish": ["pillow"],
    "image.lattice": ["pillow"],
    "gimp.cutout": ["gimp"], "gimp.text": ["gimp"],
    "image.pixelate": ["pillow"], "image.slice": ["pillow"],
    "glb.inspect": [], "glb.validate": ["gltf-validator?"], "glb.optimize": ["gltf-transform"], "glb.compare": [],
    "blender.sample": ["blender"], "blender.gameready": ["blender"], "blender.convert": ["blender"],
    "blender.sprites": ["blender", "pillow"],
    "blender.lattice": ["blender", "pillow"],
    "blender.jiggle": ["blender", "pillow"],
    "blender.retarget": ["blender", "blender-skills", "pillow"],
    "blender.sdf_sculpt": lambda params: ["blender"] + (["pillow?"] if params.get("previews", True) else []),
    "blender.print_qa": lambda params: ["blender"] if str(params.get("profile") or "print") == "print" else [],
    "blender.clay_sheet": ["blender", "pillow?"],
    "blender.flatten": ["blender"],
    **{f"blender.skills.{name}": ["blender-skills", "blender"] for name in ("build", "material", "qa", "export", "run")},
    "comfykit.detect": ["comfy-forge"], "comfykit.generate": ["comfy-forge"], "comfykit.import": ["comfy-forge"],
    "comfykit.edit": ["comfy-forge"],
    "comfyforge.music": lambda params: ["comfy-forge"] + (["audio-sfx?"] if params.get("check", True) else []),
    "comfyforge.model3d": ["comfy-forge"],
    "motion.generate": ["kimodo"],
    "img2threejs.probe": ["img2threejs"], "img2threejs.codegen": ["img2threejs"],
    "teardown.build": ["teardown", "node"],
    "teardown.capture": lambda params: ["teardown", "node"] + ([] if str(params.get("stills") or "").strip() else ["ffmpeg"]),
    "audio.voice": _voice_needs,
    "audio.sfx": ["audio-sfx"], "audio.source": [], "audio.finish": ["ffmpeg"],
    "asset.record": [],
}


def needs(recipe: dict, params: dict) -> tuple[list[str], list[str]]:
    """(required, optional) provider ids for a recipe with these params."""
    required: list[str] = []
    optional: list[str] = []
    for step in recipe["steps"]:
        entry = STEP_PROVIDERS.get(step, [])
        for item in (entry(params) if callable(entry) else entry):
            name, soft = (item[:-1], True) if item.endswith("?") else (item, False)
            bucket = optional if soft else required
            if name not in bucket:
                bucket.append(name)
    optional = [name for name in optional if name not in required]
    return required, optional


def plan(recipe: dict, inputs: dict[str, Path], params: dict, project: Project | None = None) -> dict:
    providers_now = {item["id"]: item for item in providers.detect(project)}
    required, optional = needs(recipe, params)
    return {
        "recipe": recipe["id"],
        "asset": None,
        "inputs": {name: str(path) for name, path in inputs.items()},
        "params": params,
        "steps": recipe["steps"],
        "providers": {item: providers_now.get(item) for item in sorted(set(required) | set(optional))},
        "optional_providers": sorted(optional),
        "dry_run": True,
    }


def _check_params(recipe: dict, params: dict) -> None:
    """Parameter ranges a step would refuse, refused before an asset or job exists (exit 2)."""
    if "blender.gameready" in recipe.get("steps", []):
        try:
            gameready.resolve_budget(str(params.get("budget") or "game"), int(params.get("tris") or 0),
                                     int(params.get("texture") or 0))
        except ValueError as exc:
            raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
    if "teardown.capture" in recipe.get("steps", []):
        from types import SimpleNamespace

        try:
            _teardown_capture_args(SimpleNamespace(params=params))
        except RunFailed as exc:
            raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
    for step, three_dimensional in (("blender.lattice", True), ("image.lattice", False)):
        if step in recipe.get("steps", []):
            try:
                lattice.validate_params(params, three_dimensional=three_dimensional)
            except lattice.LatticeError as exc:
                raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
    if "blender.jiggle" in recipe.get("steps", []):
        try:
            lattice.validate_jiggle_params(params)
        except lattice.LatticeError as exc:
            raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
    if "blender.retarget" in recipe.get("steps", []):
        # Usage errors (exit 2) before any job or Blender start, like every other parameter.
        try:
            _retarget_frames(params.get("frames"))
            _retarget_scale(params.get("bvh_scale"))
        except RunFailed as exc:
            raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
    for step, check in (("blender.sdf_sculpt", _sdf_sculpt_args),
                        ("blender.clay_sheet", lambda p: (_views_param(p, "front,q34,side,back,closeup", CLAY_VIEWS),
                                                          _num_param(p, "closeup", 0.82, 0.05, 0.98))),
                        ("blender.flatten", lambda p: (_num_param(p, "decimate", 0.3, 0.0, 1.0),
                                                       _num_param(p, "emission_cap", 5.0, 0.0, 1000.0)))):
        if step in recipe.get("steps", []):
            try:
                check(params)
            except RunFailed as exc:
                raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
    if "comfykit.edit" in recipe.get("steps", []):
        try:
            lattice.validate_mask_params(params)
        except lattice.LatticeError as exc:
            raise RecipeError(f"recipe {recipe['id']}: {exc}") from None
        creativity = str(params.get("creativity") or "").strip()
        if creativity:
            try:
                strength = float(creativity)
            except ValueError:
                raise RecipeError(f"recipe {recipe['id']}: creativity must be a number from 0 to 1, "
                                  f"got {creativity!r}") from None
            if not 0.0 <= strength <= 1.0:
                raise RecipeError(f"recipe {recipe['id']}: creativity must be from 0 to 1, got {creativity}")


def _check_providers(recipe: dict, params: dict, project: Project) -> None:
    """Refuse a real run before anything is created when a step's required
    provider is missing, instead of failing after an hour of earlier steps."""
    required, _ = needs(recipe, params)
    missing = []
    for provider_id in required:
        item = providers.get(provider_id, project)
        if not item.get("available"):
            missing.append(f"{provider_id} is unavailable: {item.get('reason') or 'not installed'}")
    if missing:
        raise ProviderMissing(f"recipe {recipe['id']} cannot run: " + "; ".join(missing))


def execute(project: Project, recipe: dict, inputs: dict[str, Path], params: dict, name: str | None = None, dry_run: bool = False):
    # Every step and asset.record see the same provider facts, probed once.
    with providers.snapshot():
        return _execute(project, recipe, inputs, params, name, dry_run)


def _execute(project: Project, recipe: dict, inputs: dict[str, Path], params: dict, name: str | None, dry_run: bool):
    _check_inputs(recipe, inputs)
    _check_params(recipe, params)
    if dry_run:
        return plan(recipe, inputs, params, project), None, None
    _check_providers(recipe, params, project)

    # Name the asset after what went in, so a folder of results is readable.
    # A `name` the caller chose (a voice line, an effect, a track) names the
    # asset; otherwise the first input does, and with neither the recipe does.
    chosen = str(params.get("name") or "").strip()
    if chosen and chosen == str((recipe.get("params", {}).get("name") or {}).get("default") or "") and inputs:
        chosen = ""
    asset = project.create_asset(name or chosen or (asset_name(recipe, inputs) if inputs else recipe["id"]), recipe["id"], params)
    copied: dict[str, Path] = {}
    sources: dict[str, dict] = {}
    for input_name, path in inputs.items():
        kind = "directory" if Path(path).is_dir() else "image" if Path(path).suffix.lower() in IMAGE_SUFFIXES else "mesh" if Path(path).suffix.lower() in MESH_SUFFIXES else "file"
        sources[input_name] = {"original": str(Path(path).resolve()), "kind": kind}
    try:
        job = Job.create(project, recipe["id"], params, asset.id, sources)
    except Exception:
        # The folder was just created by this call; remove it rather than leave
        # an asset with no job.
        shutil.rmtree(asset.folder, ignore_errors=True)
        raise
    ctx = Context(project, asset, job, recipe, inputs, params, copied)
    try:
        for input_name, path in inputs.items():
            if sources[input_name]["kind"] == "directory":
                continue
            record = asset.add_input(path, sources[input_name]["kind"])
            copied[input_name] = project.root / record["path"]
        for step in recipe["steps"]:
            handler = HANDLERS.get(step)
            if handler is None:
                raise RunFailed(f"no handler for {step}")
            gpuwatch.take()
            try:
                result = handler(ctx)
            finally:
                # Recorded on a failed step too: a stall is when it matters most.
                _gpu_tenants(ctx)
            status = result.get("status", "PASS")
            job.step(step, "OK" if status in ("PASS", "WARNING", "NOT_TESTED") else "FAIL", result.get("detail", ""), outcome=status)
            if status == "FAIL":
                # The step ran and what it made failed its checks: exit 5, not 6.
                raise ValidationFailed(f"{step} failed: {result.get('detail', '')}")
        asset.manifest["status"] = "COMPLETE"
        asset.save()
        job.finish("SUCCEEDED")
        return job, asset, ctx
    except (RunFailed, StoreError, RecipeError, images.ImageError, adapters.AdapterError, gimp.GimpError, GlbError, OSError) as exc:
        message = str(exc) or type(exc).__name__
        _mark_failed(asset, ctx.validation)
        job.step("failed", "FAIL", message)
        job.finish("FAILED", message)
        exc.job = job  # the CLI reports the job record with the error
        raise
    except KeyboardInterrupt:
        # The user stopped it. The job ends CANCELLED (the schema's reserved
        # state) instead of RUNNING forever; the asset stays INCOMPLETE.
        job.step("cancelled", "FAIL", "interrupted by the user")
        job.finish("CANCELLED", "interrupted by the user")
        raise
    except Exception as exc:
        # External tools and parsers can raise ordinary exceptions; a job must
        # still finish FAILED with the real type and message instead of hanging
        # in RUNNING.
        message = f"unexpected {type(exc).__name__}: {exc}"
        _mark_failed(asset, ctx.validation)
        job.step("failed", "FAIL", message)
        job.finish("FAILED", message)
        failure = RunFailed(message)
        failure.job = job
        raise failure from exc
