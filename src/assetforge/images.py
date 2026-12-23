"""Image operations on top of Pillow.

Pillow is optional: inspection and conversion raise a clear error when it is
missing, and `doctor` reports the provider as unavailable. No custom codec is
implemented here.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .util import sha256_file, write_json

FORMATS = {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "webp": "WEBP", "tga": "TGA"}
# Largest side `convert_image` writes: a typo such as width=100000 must not
# allocate gigabytes.
MAX_SIDE = 16384  # the largest 2D texture side Direct3D 11/12 and Vulkan desktop hardware takes; an engine may take less
MAX_OUTPUT_SIDE = MAX_SIDE


class ImageError(RuntimeError):
    pass


def available() -> bool:
    try:
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


def _pillow():
    try:
        from PIL import Image
    except ImportError as exc:
        raise ImageError("Pillow is not installed; run `pip install Pillow` or the installer with -WithImages") from exc
    if Image.MAX_IMAGE_PIXELS:  # Pillow's own guard stops at 13k x 13k; the side limits here are the ones that count
        Image.MAX_IMAGE_PIXELS = max(Image.MAX_IMAGE_PIXELS, MAX_SIDE * MAX_SIDE)
    return Image


EXIF_ORIENTATION = 0x0112
SIXTEEN_BIT = {"I;16": 1, "I;16L": 1, "I;16B": 0, "I;16N": 1 if sys.byteorder == "little" else 0}


def open_image(path: Path, raw: bool = False):
    """Open and decode an image for processing: turned upright by its EXIF orientation, and 16-bit or float
    grayscale scaled to 8-bit "L" (Pillow's own convert clips those, so 32768 of 65535 became 255). `raw` returns
    the file as stored, for reporting what the file is (`inspect_image`)."""
    Image = _pillow()
    try:
        image = Image.open(path)
        image.load()
    except Exception as exc:  # Pillow raises several unrelated exception types
        raise ImageError(f"cannot read image {path}: {exc}") from exc
    if raw:
        return image
    _upright(image)
    return to_8bit(image)


def _orientation(image) -> int:
    try:
        return int(image.getexif().get(EXIF_ORIENTATION, 1) or 1)
    except Exception:  # a damaged EXIF block must not make the picture unreadable
        return 1


def _upright(image) -> None:
    """Apply the EXIF orientation in place. Only when the tag asks for a turn: an ordinary picture keeps its
    identity (format, frames) and costs no copy."""
    if _orientation(image) not in (2, 3, 4, 5, 6, 7, 8):
        return
    from PIL import ImageOps

    ImageOps.exif_transpose(image, in_place=True)


def to_8bit(image):
    """16-bit, 32-bit integer and float grayscale as 8-bit "L", scaled rather than clipped; other modes as they
    are. 16-bit keeps its high byte (v >> 8, the usual 16-to-8 mapping), read straight from the raw bytes so no
    version-dependent Pillow conversion is involved. Mode "I" is how older Pillow opened a 16-bit PNG, so values
    inside 0..65535 are taken as 16-bit; anything outside is stretched min..max. Float "F" (EXR/TIFF heightmaps):
    data already inside 0..1 maps 0..1 to 0..255, so tiles of one terrain keep the same levels; data outside 0..1 is
    in some other unit (metres, for one) and is stretched min..max, since a fixed mapping would clip it flat."""
    mode = image.mode
    if mode in SIXTEEN_BIT:
        Image = _pillow()
        return Image.frombytes("L", image.size, image.tobytes()[SIXTEEN_BIT[mode]::2])
    if mode not in ("I", "F"):
        return image
    low, high = image.getextrema()
    if mode == "I" and 0 <= low and high <= 65535:
        low, high = 0, 65535
    elif mode == "F" and 0.0 <= low and high <= 1.0:
        low, high = 0.0, 1.0
    scale = 255.0 / (high - low) if high > low else 0.0
    # Pillow's F -> L truncates; the +0.5 makes it round.
    return image.convert("F").point(lambda v: v * scale - low * scale + 0.5).convert("L")


def has_alpha(image) -> bool:
    """True when the picture carries transparency in any form: an alpha band, or a tRNS / transparency entry
    (a palette PNG with tRNS has no "A" band, so a getbands() test misses it)."""
    probe = getattr(image, "has_transparency_data", None)  # Pillow 10.1+ (a property)
    if probe is not None:
        return bool(probe() if callable(probe) else probe)
    return image.mode in ("RGBA", "RGBa", "LA", "La", "PA") or "transparency" in image.info


def flat_pixels(image) -> list:
    """Every pixel as one flat list. Pillow 12 renamed the call; both work."""
    reader = getattr(image, "get_flattened_data", None) or image.getdata
    return list(reader())


def save_image(image, target: Path, fmt: str = "PNG", **options) -> Path:
    """Write through a sibling temp file and replace the target only after a
    successful save, so a failed write never leaves half a file."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".part")
    if fmt == "PNG":
        options.setdefault("optimize", True)
    try:
        image.save(temp, format=fmt, **options)
        temp.replace(target)
    except Exception as exc:
        if temp.exists():
            temp.unlink()
        raise ImageError(f"cannot write {target}: {exc}") from exc
    return target


def inspect_image(path: Path) -> dict:
    path = Path(path)
    image = open_image(path, raw=True)  # what the file is: its own mode, depth and orientation
    alpha = has_alpha(image)
    return {
        "path": str(path),
        "bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "format": image.format,
        "mode": image.mode,
        "width": image.width,
        "height": image.height,
        "aspect_ratio": round(image.width / image.height, 4) if image.height else None,
        "has_alpha": bool(alpha),
        "frames": int(getattr(image, "n_frames", 1)),
        "dpi": list(image.info.get("dpi", [])) if image.info.get("dpi") else None,
        "icc_profile": bool(image.info.get("icc_profile")),
    }


# Modes every `convert_image` writer takes (or converts itself) and LANCZOS can resample. Anything else
# (CMYK, YCbCr, LAB, HSV, PA, La, RGBa, RGBX) failed at save: "cannot write mode CMYK as PNG".
_WRITABLE_MODES = ("1", "L", "LA", "I", "P", "RGB", "RGBA")


def _convertible(image, resize: bool):
    """`image` in a mode the writers accept. A palette or 1-bit picture that is about to be resized becomes
    RGB(A)/L first: Pillow resamples those modes with NEAREST whatever filter is asked for, so a 4-colour checker
    shrank to one colour. A palette picture that is only re-encoded keeps its palette."""
    mode = image.mode
    if mode in ("P", "PA") and (resize or mode == "PA"):
        return image.convert("RGBA" if mode == "PA" or "transparency" in image.info else "RGB")
    if mode == "1" and resize:
        return image.convert("L")
    if mode not in _WRITABLE_MODES:
        return image.convert("RGBA" if mode.endswith(("A", "a")) else "RGB")  # "LAB" has no alpha
    return image


def convert_image(
    source: Path,
    target: Path,
    fmt: str | None = None,
    width: int = 0,
    height: int = 0,
    quality: int = 90,
) -> dict:
    """Resize and re-encode into `target`. Writes via a sibling temp file and
    replaces the target only after a successful save."""
    source, target = Path(source), Path(target)
    fmt = (fmt or target.suffix.lstrip(".") or "png").lower()
    if fmt not in FORMATS:
        raise ImageError(f"unsupported output format {fmt!r}")
    width, height, quality = int(width or 0), int(height or 0), int(quality)
    if width < 0 or height < 0:
        raise ImageError("width and height must be 0 (keep) or more")
    if not 1 <= quality <= 100:
        raise ImageError("quality must be between 1 and 100")
    image = open_image(source)
    warnings = []
    image = _convertible(image, resize=bool(width or height))
    if width or height:
        from PIL import Image

        new_size = (width if width else max(1, round(image.width * (height / image.height))),
                    height if height else max(1, round(image.height * (width / image.width))))
        if max(new_size) > MAX_OUTPUT_SIDE:
            raise ImageError(f"{new_size[0]}x{new_size[1]} is above the {MAX_OUTPUT_SIDE}px side limit")
        image = image.resize(new_size, Image.Resampling.LANCZOS)
    if FORMATS[fmt] == "JPEG":
        if image.mode in ("RGBA", "LA", "P"):
            from PIL import Image

            rgba = image.convert("RGBA")
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.split()[-1])
            image = background
            warnings.append("alpha flattened onto white for JPEG")
        elif image.mode != "RGB":
            image = image.convert("RGB")
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".part")
    save_kwargs = {}
    if FORMATS[fmt] in ("JPEG", "WEBP"):
        save_kwargs["quality"] = int(quality)
    if FORMATS[fmt] == "PNG":
        save_kwargs["optimize"] = True
    if FORMATS[fmt] == "TGA":
        if image.mode not in ("RGB", "RGBA", "L"):
            image = image.convert("RGBA" if image.mode in ("LA", "PA", "P") and (image.mode != "P" or "transparency" in image.info) else "RGB")
        save_kwargs["compression"] = "tga_rle"
    try:
        image.save(temp, format=FORMATS[fmt], **save_kwargs)
        temp.replace(target)
    except Exception as exc:
        if temp.exists():
            temp.unlink()
        raise ImageError(f"cannot write {target}: {exc}") from exc
    result = inspect_image(target)
    result["warnings"] = warnings
    result["source"] = str(source)
    return result


def thumbnail(source: Path, target: Path, size: int = 256) -> dict:
    source, target = Path(source), Path(target)
    image = open_image(source)
    from PIL import Image

    image = image.convert("RGBA") if image.mode in ("RGBA", "LA", "P") else image.convert("RGB")
    image.thumbnail((int(size), int(size)), Image.Resampling.LANCZOS)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".part")
    try:
        image.save(temp, format="PNG", optimize=True)
        temp.replace(target)
    except Exception as exc:
        if temp.exists():
            temp.unlink()
        raise ImageError(f"cannot write thumbnail {target}: {exc}") from exc
    return inspect_image(target)


def pack_orm(occlusion: Path, roughness: Path, metallic: Path, target: Path, resize: bool = False) -> dict:
    """Pack three grayscale maps into an RGB occlusion/roughness/metallic
    texture. R=occlusion, G=roughness, B=metallic. Mismatched sizes are an
    error unless the caller explicitly opts into resizing."""
    from PIL import Image

    base = open_image(occlusion)
    size = base.size
    channels = []
    sources = []
    warnings = []
    for role, path in (("occlusion", occlusion), ("roughness", roughness), ("metallic", metallic)):
        image = open_image(path)
        if image.size != size:
            if not resize:
                raise ImageError(
                    f"{role} is {image.width}x{image.height} but occlusion is {size[0]}x{size[1]}; "
                    "pass --set resize=true to resize explicitly"
                )
            warnings.append(f"{role} was {image.width}x{image.height}, resized to {size[0]}x{size[1]}")
            image = image.resize(size, Image.Resampling.LANCZOS)
        channels.append(image.convert("L"))
        sources.append({"role": role, "name": Path(path).name})
    merged = Image.merge("RGB", tuple(channels))
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".part")
    try:
        merged.save(temp, format="PNG", optimize=True)
        temp.replace(target)
    except Exception as exc:
        if temp.exists():
            temp.unlink()
        raise ImageError(f"cannot write ORM texture {target}: {exc}") from exc
    result = inspect_image(target)
    result.update({
        "channels": {"r": "occlusion", "g": "roughness", "b": "metallic"},
        "sources": sources,
        "warnings": warnings,
    })
    return result


ATLAS_MAX_SIDE = MAX_SIDE


def memory_budget() -> int:
    """Bytes of decoded pixels one sheet may hold at once: ASSETFORGE_IMAGE_MEMORY_GB, default 6."""
    try:
        value = float(os.environ.get("ASSETFORGE_IMAGE_MEMORY_GB", "") or 6)
    except ValueError:
        value = 6.0
    return int(max(value, 0.001) * 1024 ** 3)


def _header_size(path: Path) -> tuple[int, int]:
    """Width and height, upright, from the file header without decoding the pixels."""
    Image = _pillow()
    try:
        with Image.open(path) as image:
            width, height = image.size
            # A PNG's eXIf chunk may sit after the pixels, and Pillow decodes the whole file to look for it; such a
            # file is measured as stored here and checked again once decoded.
            turned = (image.format != "PNG" or "exif" in image.info) and _orientation(image) in (5, 6, 7, 8)
    except Exception as exc:  # Pillow raises several unrelated exception types
        raise ImageError(f"cannot read image {path}: {exc}") from exc
    return (height, width) if turned else (width, height)


def _atlas_layout(sizes: list[tuple[int, int]], columns: int, padding: int) -> tuple[int, int, int, int, int, int]:
    """Cell, grid and canvas size for `sizes`, or ImageError when a limit is passed."""
    cell_w = max(size[0] for size in sizes)
    cell_h = max(size[1] for size in sizes)
    # 0 columns: as near a square sheet as whole cells allow.
    cols = min(columns or max(1, round((len(sizes) * (cell_h + padding) / (cell_w + padding)) ** 0.5)), len(sizes))
    rows = (len(sizes) + cols - 1) // cols
    width = padding + cols * (cell_w + padding)
    height = padding + rows * (cell_h + padding)
    if width > ATLAS_MAX_SIDE or height > ATLAS_MAX_SIDE:
        raise ImageError(
            f"atlas would be {width}x{height}, above the {ATLAS_MAX_SIDE}px side limit; "
            "set columns=0 for a near-square sheet, or reduce frame size or padding"
        )
    need = width * height * 4 + sum(w * h * 4 for w, h in sizes)
    if need > memory_budget():
        raise ImageError(f"atlas needs {need / 1024 ** 3:.1f} GB of pixels, above the memory budget; raise "
                         "ASSETFORGE_IMAGE_MEMORY_GB, split the folder or reduce frame size")
    return cell_w, cell_h, cols, rows, width, height


def make_atlas(sources: list[Path], target: Path, metadata: Path, columns: int = 4, padding: int = 2) -> dict:
    """Pack images into a fixed grid and write frame metadata. Cell size is the
    largest source image; frames record their original dimensions. Rejects
    excessive frame counts and dimensions before allocating the canvas."""
    from PIL import Image

    paths = [Path(item) for item in sources]
    if not paths:
        raise ImageError("atlas needs at least one image")
    if not isinstance(columns, int) or columns < 0:
        raise ImageError("atlas columns must be a positive integer, or 0 for a near-square sheet")
    if not isinstance(padding, int) or padding < 0:
        raise ImageError("atlas padding must be zero or greater")
    # The limits are checked on sizes read from the file headers before any frame is decoded (256 4K frames were
    # ~16 GB in memory before the refusal), then once more on the decoded, upright frames.
    _atlas_layout([_header_size(path) for path in paths], columns, padding)
    images = [open_image(path) for path in paths]
    cell_w, cell_h, cols, rows, width, height = _atlas_layout([image.size for image in images], columns, padding)
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    frames = []
    for index, (path, image) in enumerate(zip(paths, images)):
        x = padding + (index % cols) * (cell_w + padding)
        y = padding + (index // cols) * (cell_h + padding)
        canvas.alpha_composite(image.convert("RGBA"), (x, y))
        frames.append({"name": path.name, "x": x, "y": y, "w": image.width, "h": image.height})
    target, metadata = Path(target), Path(metadata)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".part")
    try:
        canvas.save(temp, format="PNG", optimize=True)
        temp.replace(target)
    except Exception as exc:
        if temp.exists():
            temp.unlink()
        raise ImageError(f"cannot write atlas {target}: {exc}") from exc
    write_json(metadata, {
        "schema": 1,
        "image": target.name,
        "width": width,
        "height": height,
        "cell": [cell_w, cell_h],
        "columns": cols,
        "rows": rows,
        "padding": padding,
        "frames": frames,
    })
    result = inspect_image(target)
    result["frame_count"] = len(frames)
    result["metadata"] = metadata.name
    return result


def make_sheet(rows: list[list[Path | None]], target: Path, padding: int = 0) -> dict:
    """Lay frames out as given: one list per row, None for an empty cell.
    Every cell has the size of the largest frame. Returns the sheet size and
    each frame's rectangle in row order."""
    from PIL import Image

    if not isinstance(padding, int) or padding < 0:
        raise ImageError("sheet padding must be zero or greater")
    paths = [path for row in rows for path in row if path is not None]
    if not paths:
        raise ImageError("a sheet needs at least one frame")
    opened = {path: open_image(path).convert("RGBA") for path in paths}
    cell_w = max(image.width for image in opened.values())
    cell_h = max(image.height for image in opened.values())
    columns = max(len(row) for row in rows)
    width = padding + columns * (cell_w + padding)
    height = padding + len(rows) * (cell_h + padding)
    if width > ATLAS_MAX_SIDE or height > ATLAS_MAX_SIDE:
        raise ImageError(
            f"the sheet would be {width}x{height}, above the {ATLAS_MAX_SIDE}px side limit; "
            "use a smaller frame size, fewer frames or fewer facings"
        )
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    frames = []
    for row_index, row in enumerate(rows):
        for column, path in enumerate(row):
            if path is None:
                continue
            x = padding + column * (cell_w + padding)
            y = padding + row_index * (cell_h + padding)
            canvas.alpha_composite(opened[path], (x, y))
            frames.append({"name": Path(path).name, "x": x, "y": y, "w": opened[path].width, "h": opened[path].height,
                           "row": row_index, "column": column})
    save_image(canvas, Path(target))
    return {"width": width, "height": height, "cell": [cell_w, cell_h], "columns": columns, "rows": len(rows),
            "padding": padding, "frames": frames}


def compare_images(first: Path, second: Path) -> dict:
    first_path, second_path = Path(first), Path(second)
    a = open_image(first_path).convert("RGBA")
    b = open_image(second_path).convert("RGBA")
    if a.size != b.size:
        from PIL import Image

        b = b.resize(a.size, Image.Resampling.LANCZOS)
    from PIL import ImageChops, ImageStat

    diff = ImageChops.difference(a, b)
    stat = ImageStat.Stat(diff)
    mean_abs = sum(stat.mean) / len(stat.mean)
    extrema = diff.getextrema()
    changed = 0
    pixels = a.width * a.height
    if pixels:
        gray = diff.convert("L")
        histogram = gray.histogram()
        changed = sum(histogram[1:])
    return {
        "first": str(first_path),
        "second": str(second_path),
        "width": a.width,
        "height": a.height,
        "mean_abs_diff": round(mean_abs, 4),
        "max_abs_diff": max(item[1] for item in extrema),
        "changed_pixel_fraction": round(changed / pixels, 6) if pixels else None,
        "identical": mean_abs == 0,
    }



# A gentle S-curve: lifts the upper mids a little and lowers the lower mids, as a GIMP curves pass would.
CURVES = {
    "none": None,
    "gentle-s": [(0.0, 0.0), (0.25, 0.235), (0.75, 0.765), (1.0, 1.0)],
    "s": [(0.0, 0.0), (0.25, 0.21), (0.75, 0.79), (1.0, 1.0)],
}


def curve_lut(points: list[tuple[float, float]]) -> list[int]:
    """A 256-entry table through `points` with a monotone cubic (Fritsch-Carlson), so the curve never overshoots."""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    n = len(points)
    slopes = [(ys[i + 1] - ys[i]) / (xs[i + 1] - xs[i]) for i in range(n - 1)]
    tangents = [slopes[0]] + [0.0 if slopes[i - 1] * slopes[i] <= 0 else (slopes[i - 1] + slopes[i]) / 2
                              for i in range(1, n - 1)] + [slopes[-1]]
    for i, slope in enumerate(slopes):
        if slope == 0:
            tangents[i] = tangents[i + 1] = 0.0
            continue
        a, b = tangents[i] / slope, tangents[i + 1] / slope
        if a * a + b * b > 9:
            t = 3 / (a * a + b * b) ** 0.5
            tangents[i], tangents[i + 1] = t * a * slope, t * b * slope
    table = []
    for value in range(256):
        x = value / 255
        i = max(0, min(n - 2, next((k for k in range(n - 1) if x <= xs[k + 1]), n - 2)))
        h = xs[i + 1] - xs[i]
        t = (x - xs[i]) / h
        y = ((2 * t ** 3 - 3 * t ** 2 + 1) * ys[i] + (t ** 3 - 2 * t ** 2 + t) * h * tangents[i]
             + (-2 * t ** 3 + 3 * t ** 2) * ys[i + 1] + (t ** 3 - t ** 2) * h * tangents[i + 1])
        table.append(max(0, min(255, round(y * 255))))
    return table


def finish(source: Path, target: Path, radius: float = 1.1, amount: float = 0.32, curve: str = "gentle-s") -> dict:
    """One shared finishing pass so pixels from different hands (painted, generated, repaired) read as one
    picture: an unsharp mask (Gaussian radius in pixels, amount as a fraction) and a tone curve on the colour
    channels. Alpha is kept. Returns the size and how much the picture changed."""
    from PIL import ImageChops, ImageFilter, ImageStat

    if curve not in CURVES:
        raise ImageError(f"curve must be one of {', '.join(CURVES)}")
    image = open_image(source)
    if has_alpha(image):
        # A palette PNG with tRNS has no "A" band until converted; its transparency would be lost otherwise.
        image = image.convert("RGBA")
    alpha = image.getchannel("A") if "A" in image.getbands() else None
    rgb = image.convert("RGB")
    out = rgb
    if radius > 0 and amount > 0:
        out = out.filter(ImageFilter.UnsharpMask(radius=radius, percent=int(round(amount * 100)), threshold=0))
    if CURVES[curve]:
        out = out.point(curve_lut(CURVES[curve]) * 3)
    change = sum(ImageStat.Stat(ImageChops.difference(rgb, out)).mean) / 3
    if alpha is not None:
        out = out.convert("RGBA")
        out.putalpha(alpha)
    save_image(out, target)
    return {"width": out.width, "height": out.height, "mean_change": round(change, 3), "alpha": alpha is not None}
