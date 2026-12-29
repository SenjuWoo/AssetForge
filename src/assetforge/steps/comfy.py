"""comfy-forge steps: image generation, masked image editing, import, image-to-3D and any ComfyUI workflow.

Moved out of runner.py unchanged; runner.HANDLERS maps step names to these functions.
"""

from __future__ import annotations

import json
import secrets
import shutil

from pathlib import Path

from .. import adapters, comfybackend, images, lattice
from ..recipes import RecipeError
from ..util import slugify, write_text
from .base import _base, _provider, Context, IMAGE_SUFFIXES, ProviderMissing, RunFailed
from .blender_skills import _blender_visual_review
from .script import BY_SUFFIX, record_files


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


IMG2IMG_PRESET = "Anima - Author Daily (Euler + SGM)"


def _comfykit_edit(ctx: Context) -> dict:
    """A picture changed by prompt through comfy-forge.

    instruct: comfy-forge's -Edit, which picks the installed instruction-edit
    model and keeps the picture's shape at that model's size. img2img: the
    source is the init image at its native size and creativity the strength.
    The check id says EDIT-VISUAL, not whatever the backend claims.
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
    mode = str(params.get("mode") or "auto")
    asked = [key for key in ("preset", "model", "creativity") if str(params.get(key) or "").strip()]
    masked = "mask" in ctx.copied or bool(str(params.get("mask_region") or "").strip())
    if mode == "instruct" and (masked or str(params.get("creativity") or "").strip()):
        raise RunFailed("mode=instruct takes no mask and no creativity: the instruction says what changes; use mode=img2img for those")
    instruct = mode == "instruct" or (mode == "auto" and not asked and not masked)

    def as_img2img() -> None:
        params["width"] = int(params.get("width") or 0) or info["width"]
        params["height"] = int(params.get("height") or 0) or info["height"]
        params["creativity"] = str(params.get("creativity") or "").strip() or "0.45"
        params["preset"] = str(params.get("preset") or "").strip() or IMG2IMG_PRESET

    if not instruct:
        as_img2img()
    if int(params.get("seed", -1)) < 0:
        params["seed"] = secrets.randbelow(2 ** 31 - 1)
        ctx.params["seed"] = params["seed"]
    mask_path, mask_report, mask_image, outside_shape, protect_image = _edit_mask(ctx, params, source, info)
    try:
        with comfybackend.swarm(root, str(params.get("backend") or "auto"), ctx.asset.path("work", "swarmui.log")) as (port, how):
            ctx.job.log(f"comfy-forge edit: {how}")
            wait = float(params.get("timeout") or 900)
            try:
                result = adapters.comfykit_generate(root, params, out_dir, timeout=wait, port=port,
                                                    **({"edit_image": source} if instruct else {"init_image": source, "mask_image": mask_path}))
            except adapters.AdapterError as exc:
                if not instruct or mode == "instruct" or not any(text in str(exc) for text in ("no instruction-edit model", "has no -Edit")):
                    raise
                ctx.job.log(f"no instruction edit here ({exc}); using img2img")
                instruct = False
                as_img2img()
                result = adapters.comfykit_generate(root, params, out_dir, timeout=wait, port=port, init_image=source, mask_image=mask_path)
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
        "mode": "instruct" if instruct else "img2img",
        "width": int(params["width"]) or None, "height": int(params["height"]) or None,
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
                           "detail": f"edited through {how} ({'by instruction' if instruct else 'img2img, creativity ' + str(params.get('creativity'))}, "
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
    limit = max(1, int(ctx.params.get("limit") or 1))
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
    try:
        variant = adapters.check_variant(root, "model3d", ctx.params.get("variant"))
    except adapters.AdapterError as exc:
        raise RunFailed(str(exc)) from exc
    try:
        with comfybackend.backend(root, str(ctx.params.get("backend") or "auto"), ctx.asset.path("work", "comfyui.log"),
                                  explicit=str(ctx.params.get("url") or "")) as (url, how):
            ctx.job.log(f"comfy-forge model3d: {how}")
            result = adapters.comfy_model3d(root, url, image, work, variant=variant, name=_base(image), seed=seed,
                                            timeout=float(ctx.params.get("timeout") or 3600))
    except comfybackend.BackendError as exc:
        raise ProviderMissing(str(exc)) from exc
    model = Path(result["model"])
    variant = str(result.get("variant") or variant or "default variant")
    ctx.outputs["mesh"] = model
    ctx.report("model3d-generation.json", {
        "backend": how, "variant": variant, "seed": seed, "image": image.name, "model": model.name,
        "triangles": result.get("triangles"), "files": [Path(str(item)).name for item in result.get("files") or []],
    })
    ctx.validation.append({"artifact": model.name, "id": "GEN-VISUAL", "status": "NOT_TESTED",
                           "detail": "the model was generated from one picture, not looked at; the sides the picture does not show are guessed"})
    return {"status": "PASS", "detail": f"{model.name} ({result.get('triangles') or '?'} triangles, {variant}) through {how}"}


def workflow_params(params: dict) -> dict:
    """The `set` object of `comfy-workflow`, checked before a job exists."""
    raw = str(params.get("set") or "").strip() or "{}"
    try:
        found = json.loads(raw)
    except ValueError as exc:
        raise RecipeError(f'set must be a JSON object, e.g. {{"duration": 5, "KSampler.steps": 30}}: {exc}') from None
    if not isinstance(found, dict) or any("=" in key or isinstance(value, (dict, list)) for key, value in found.items()):
        raise RecipeError('set must be a flat JSON object of input names and values, e.g. {"duration": 5, "KSampler.steps": 30}')
    if int(params.get("count", 1)) < 1:
        raise RecipeError("count must be 1 or more")
    return found


def _comfyforge_workflow(ctx: Context) -> dict:
    """Any workflow the installed ComfyUI can run, recorded like every other asset."""
    sets = workflow_params(ctx.params)
    provider = _provider(ctx, "comfy-forge")
    root = Path(provider["path"])
    if not (root / "TOOLS" / "workflow.py").is_file():
        raise ProviderMissing(f"comfy-forge {provider.get('version') or ''} has no TOOLS/workflow.py; update comfy-forge to 0.20.0 or later")
    workflow = str(ctx.copied.get("graph") or ctx.params.get("workflow") or "").strip()
    if not workflow:
        raise RunFailed("name a workflow (--set workflow=NAME) or pass its file (--input graph=FILE.json)")
    out = ctx.asset.path("outputs", "workflow").resolve()
    if not out.is_relative_to(ctx.project.root.resolve()):
        raise RunFailed("refusing to write comfy-forge output outside the project")
    media = [ctx.copied[name] for name in ("media", "media2", "media3", "media4") if name in ctx.copied]
    try:
        with comfybackend.backend(root, str(ctx.params.get("backend") or "auto"), ctx.asset.path("work", "comfyui.log"),
                                  explicit=str(ctx.params.get("url") or "")) as (url, how):
            ctx.job.log(f"comfy-forge workflow: {how}")
            result = adapters.comfy_workflow(
                root, url, workflow, out, prompt=str(ctx.params.get("prompt") or ""), inputs=media, sets=sets,
                seed=str(ctx.params.get("seed") or ""), count=int(ctx.params.get("count") or 1),
                name=slugify(ctx.asset.manifest["name"]), timeout=float(ctx.params.get("timeout") or 3600))
    except comfybackend.BackendError as exc:
        raise ProviderMissing(str(exc)) from exc
    files = [path.relative_to(out).as_posix() for path in (Path(item).resolve() for item in result["files"])]
    if result.get("texts"):
        write_text(out / "texts.txt", "\n\n".join(str(item) for item in result["texts"]) + "\n")
        files.append("texts.txt")
    given = {"texts.txt": "data"}
    label = str(result.get("workflow") or workflow)
    if files == ["texts.txt"]:
        ctx.artifact(out / "texts.txt", "data", "texts.txt")
        checks, primary = [], "texts.txt"
    else:
        checks, primary = record_files(ctx, out, files, given, "", f"workflow {label} saved no picture, model, sound or video "
                                                                   f"AssetForge knows: {', '.join(files) or 'no file'}")
    ctx.report("workflow.json", {"workflow": label, "backend": how, "comfy_forge": provider.get("version"), "set": sets,
                                 "prompt": ctx.params.get("prompt") or None, "seeds": result.get("seeds"),
                                 "files": files, "texts": result.get("texts"), "warnings": result.get("warnings")})
    sound = [name for name in files if BY_SUFFIX.get(Path(name).suffix.lower()) == "audio"]
    if len(sound) < len([name for name in files if name != "texts.txt"]):
        ctx.validation.append({"artifact": primary or files[0], "id": "GEN-VISUAL", "status": "NOT_TESTED",
                               "detail": "generated and not looked at: `assetforge look`, then `assetforge review`"})
    if sound:
        ctx.validation.append({"artifact": sound[0], "id": "AUDIO-LISTEN", "status": "NOT_TESTED",
                               "detail": "generated and not listened to: `assetforge look`, then `assetforge review`"})
    status = "FAIL" if "FAIL" in checks else "WARNING" if "WARNING" in checks or result.get("warnings") else "PASS"
    return {"status": status, "detail": f"{label}: {len(files)} file(s) through {how}"
                                        + (f"; {'; '.join(map(str, result['warnings']))[:300]}" if result.get("warnings") else "")
                                        + ("; a GLB fails its structural checks" if "FAIL" in checks else "")}
