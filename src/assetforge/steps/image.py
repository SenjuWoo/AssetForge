"""Picture steps: inspect, convert, ORM packing, atlases, tiling, PBR maps, cut-outs, finishing, pixel art, slicing, 2D lattice, GIMP.

Moved out of runner.py unchanged; runner.HANDLERS maps step names to these functions.
"""

from __future__ import annotations

from pathlib import Path

from .. import adapters, gimp, images, lattice, sprites, texture
from ..util import human_bytes, write_json
from .base import _base, _param_float, _provider, _unit_param, _worst, Context, IMAGE_SUFFIXES, load_size, RunFailed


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
