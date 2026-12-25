"""material.export: a Material Maker graph (.ptex) to engine PBR maps through Material Maker's own exporter."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from .. import matmaker
from .base import (
    Context,
    RunFailed,
    _contact_sheet,
    _gpu_render_turn,
    _gpu_tenants,
    _provider,
    _worst,
)

PICTURES = {".png", ".jpg", ".jpeg", ".tga", ".bmp", ".webp"}
MAPS = {".png", ".jpg", ".jpeg", ".tga", ".bmp", ".webp", ".exr"}
# Map kinds by the suffix Material Maker writes (<graph>_<kind>.<ext>).
KIND_WORDS = ("albedo", "basecolor", "base_color", "color", "normal", "orm", "rough", "roughness", "metal", "metallic",
              "occlusion", "ao", "height", "heightmap", "displace", "emission", "opacity", "sss")


def _kind(path: Path, stem: str) -> str:
    rest = path.stem[len(stem):].lstrip("_-") if path.stem.startswith(stem) else path.stem
    return rest.lower() or path.suffix.lstrip(".")


def _map_check(path: Path, kind: str) -> dict:
    """Decode one exported picture: square, power of two, not one flat colour; a normal map points outwards."""
    from PIL import Image, ImageStat

    with Image.open(path) as image:
        image.load()
        width, height = image.size
        rgb = image.convert("RGB")
        stat = ImageStat.Stat(rgb)
    problems = []
    if width != height or width & (width - 1):
        problems.append(f"{width}x{height} is not a square power of two")
    spread = max(stat.stddev)
    flat_ok = kind in ("metal", "metallic", "emission", "opacity", "sss", "orm", "occlusion", "ao")
    if spread < 0.5 and not flat_ok:
        problems.append("one flat colour")
    if "normal" in kind:
        blue = stat.mean[2] / 255
        if blue < 0.6:
            problems.append(f"mean blue {blue:.2f} is low for a tangent-space normal map")
    detail = f"{width}x{height}, colour spread {spread:.1f}"
    return {"status": "FAIL" if problems else "PASS", "detail": detail + ("; " + "; ".join(problems) if problems else ""),
            "size": width}


def _thumbnails(paths: list[Path], folder: Path, edge: int = 512) -> list[Path]:
    from PIL import Image

    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for path in paths:
        target = folder / path.name
        with Image.open(path) as image:
            image.load()
            copy = image.convert("RGBA") if image.mode not in ("RGB", "RGBA", "L") else image.copy()
        copy.thumbnail((edge, edge), Image.LANCZOS)
        copy.save(target)
        out.append(target)
    return out


def _resize(path: Path, size: int) -> None:
    from PIL import Image

    with Image.open(path) as image:
        image.load()
        if image.size[0] == size:
            return
        resized = image.resize((size, size), Image.Resampling.LANCZOS)
    resized.save(path)


def _graph(ctx: Context, exe: Path) -> Path:
    """The .ptex to export: the --input, else a named example that ships with Material Maker."""
    example = str(ctx.params.get("example") or "").strip()
    supplied = [path for path in ctx.copied.values() if path.is_file()]
    if supplied:
        source = supplied[0]
        if source.suffix.lower() != ".ptex":
            raise RunFailed(f"texture-procedural reads a Material Maker graph (.ptex), got {source.name}")
        return source
    examples = exe.parent / "examples"
    names = sorted(path.stem for path in examples.glob("*.ptex"))
    if not example:
        raise RunFailed("texture-procedural needs --input graph=<file.ptex> or --set example=<name>; examples: "
                        + ", ".join(names))
    if not re.fullmatch(r"[A-Za-z0-9_\-]+", example) or example not in names:
        raise RunFailed(f"example {example!r} is not one of Material Maker's examples: {', '.join(names)}")
    copy = ctx.asset.path("outputs", f"{example}.ptex")
    copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(examples / f"{example}.ptex", copy)
    ctx.artifact(copy, "source", "Material Maker example graph")
    return copy


def _material_export(ctx: Context) -> dict:
    provider = _provider(ctx, "material-maker")
    exe = Path(provider["path"])
    target_key = str(ctx.params.get("target") or "godot")
    if target_key not in matmaker.TARGETS:
        raise RunFailed(f"target must be one of {', '.join(matmaker.TARGETS)}")
    graph = _graph(ctx, exe)
    try:
        info = matmaker.graph_info(graph)
    except matmaker.MaterialMakerError as exc:
        raise RunFailed(str(exc)) from exc
    target = matmaker.TARGETS[target_key]
    offered = matmaker.install_targets(exe, info["material_type"])
    if offered and target not in offered:
        raise RunFailed(f"this graph's {info['material_type']} node does not export to {target!r}; it offers: "
                        + ", ".join(offered))
    size = int(ctx.params.get("size") or matmaker.EXPORT_SIZE)
    if size not in (256, 512, 1024, 2048):
        raise RunFailed("size must be 256, 512, 1024 or 2048 (Material Maker always renders 2048)")
    out_dir = ctx.asset.path("outputs", f"{graph.stem}-{target_key}")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    try:
        with _gpu_render_turn(True):
            result = matmaker.export(exe, graph, target, out_dir, timeout=float(ctx.params.get("timeout") or 300))
    except matmaker.MaterialMakerError as exc:
        raise RunFailed(str(exc)) from exc
    finally:
        _gpu_tenants(ctx)
    files = result["files"]
    maps = [path for path in files if path.suffix.lower() in MAPS]
    if not maps:
        tail = result["log"].strip().splitlines()[-4:]
        raise RunFailed(f"Material Maker wrote no texture (exit {result['returncode']}): " + " | ".join(tail))
    export_status = "PASS" if result["returncode"] == 0 else "WARNING"
    ctx.validation.append({"artifact": graph.name, "id": "MM-EXPORT", "status": export_status,
                           "detail": f"Material Maker {provider.get('version') or '?'} exported {len(files)} file(s) for "
                                     f"{target!r} (exit {result['returncode']}"
                                     + ("; it crashed on exit after writing, upstream issue 1373" if export_status != "PASS" else "")
                                     + ")"})
    statuses = [export_status]
    pictures = []
    for path in files:
        if path.suffix.lower() in MAPS:
            kind = _kind(path, graph.stem)
            if path.suffix.lower() in PICTURES:
                if size != matmaker.EXPORT_SIZE:
                    _resize(path, size)
                check = _map_check(path, kind)
                ctx.validation.append({"artifact": path.name, "id": "TEX-MAP", "status": check["status"],
                                       "detail": f"{kind}: {check['detail']}"})
                statuses.append(check["status"])
                pictures.append(path)
            record = ctx.asset.add_artifact(path, "texture", kind, save=False)
            if "normal" in kind:  # Material Maker's Unreal exports invert green, all others keep it up
                record["normal_convention"] = "directx" if target_key.startswith("unreal") else "opengl"
            ctx.asset.save()
        else:
            ctx.artifact(path, "data", f"{target_key} material ({path.suffix.lstrip('.')})")
    if pictures:
        # The sheet is for looking at, so it is built from 512 px copies: four 2048 maps side by side
        # made an 8222 px picture that costs a viewer (person or model) far more than it shows.
        thumbs = _thumbnails(pictures[:6], ctx.asset.path("previews", "maps-512"))
        sheet = _contact_sheet(ctx, thumbs, ctx.asset.path("previews", f"{graph.stem}-{target_key}-maps.png"),
                               f"{graph.stem} for {target}: " + ", ".join(_kind(p, graph.stem) for p in pictures[:6]))
        shutil.rmtree(ctx.asset.path("previews", "maps-512"), ignore_errors=True)
        ctx.set_pictures(pictures)
        ctx.validation.append({"artifact": (sheet or pictures[0]).name, "id": "TEX-VISUAL", "status": "NOT_TESTED",
                               "detail": "the maps decode and are not flat; look at the material on a surface in the engine"})
    exr = [path for path in files if path.suffix.lower() == ".exr"]
    if exr and size != matmaker.EXPORT_SIZE:
        ctx.validation.append({"artifact": exr[0].name, "id": "TEX-SIZE", "status": "WARNING",
                               "detail": f"{len(exr)} EXR map(s) stay at {matmaker.EXPORT_SIZE} px; only PNG maps were resized to {size}"})
        statuses.append("WARNING")
    ctx.outputs["material_maker"] = {"target": target, "files": [path.name for path in files],
                                     "material_type": info["material_type"]}
    status = _worst(statuses)
    return {"status": status, "detail": f"{len(maps)} map(s) for {target} from {graph.name}"}
