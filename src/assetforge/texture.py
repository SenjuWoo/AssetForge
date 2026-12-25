"""Texture work on top of Pillow: seamless tiling and a PBR map set from one
colour map.

Everything here is deterministic image arithmetic. `ImageChops.offset` wraps
around the edges, so a derivative or a blur taken through it is already
correct for a texture that tiles. The maps a colour picture yields (height,
normal, roughness, occlusion) are estimates, not measurements, and the
callers record them as such.
"""

from __future__ import annotations

import math
import re
import statistics
import struct
import zlib
from pathlib import Path

from .images import MAX_SIDE, ImageError, _pillow, _upright, flat_pixels, has_alpha, inspect_image, open_image, save_image
from .util import write_json

# Seam ratio: how much the wrap-around edge differs from one pixel to the
# next, against the busiest ordinary columns or rows of the same picture.
SEAM_PASS = 1.3
SEAM_WARN = 2.0
# Below this mean step (of 255) a picture is flat; the floor keeps a flat
# picture from dividing by nothing.
SEAM_FLOOR = 0.5


def _math():
    from PIL import ImageMath

    if not hasattr(ImageMath, "lambda_eval"):
        raise ImageError("Pillow 10.3 or later is needed for texture maps; run `pip install -U Pillow`")
    return ImageMath


def _check_size(image, what: str = "texture") -> None:
    if image.width < 4 or image.height < 4:
        raise ImageError(f"{what} is {image.width}x{image.height}; at least 4x4 is needed")
    if image.width > MAX_SIDE or image.height > MAX_SIDE:
        raise ImageError(f"{what} is {image.width}x{image.height}; the limit is {MAX_SIDE}px a side")


def _line_means(image, axis: str) -> list[float]:
    """Mean of every column (axis 'x') or row (axis 'y') of an L image."""
    from PIL import Image

    size = (image.width, 1) if axis == "x" else (1, image.height)
    return flat_pixels(image.convert("F").resize(size, Image.Resampling.BOX))


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    return ordered[min(len(ordered) - 1, int(fraction * (len(ordered) - 1) + 0.5))]


def seam_report(source) -> dict:
    """Measure both wrap-around seams of an image (a path or an open image).

    A ratio near 1 means the edge that meets itself when the texture repeats
    is no rougher than the inside of the picture."""
    from PIL import ImageChops

    image = source if hasattr(source, "convert") else open_image(Path(source))
    _check_size(image)
    gray = image.convert("L")
    result = {}
    for axis, shift in (("x", (1, 0)), ("y", (0, 1))):
        # After a one-pixel wrap shift, line 0 of the difference is the seam.
        steps = _line_means(ImageChops.difference(gray, ImageChops.offset(gray, *shift)), axis)
        seam, inside = steps[0], steps[1:]
        usual = max(_percentile(inside, 0.95), SEAM_FLOOR)
        result[axis] = {"seam": round(seam, 3), "inside_p95": round(usual, 3), "ratio": round(seam / usual, 3)}
    worst = max(result["x"]["ratio"], result["y"]["ratio"])
    status = "PASS" if worst <= SEAM_PASS else "WARNING" if worst <= SEAM_WARN else "FAIL"
    return {"x": result["x"], "y": result["y"], "worst_ratio": worst, "status": status,
            "detail": f"seam/inside step ratio x {result['x']['ratio']}, y {result['y']['ratio']} (pass <= {SEAM_PASS})"}


def _ramp(band: int, length: int):
    """An upright mask running 0 at its left edge to 255 at its right, with
    a smooth start and end."""
    from PIL import Image

    values = []
    for index in range(band):
        t = index / max(1, band - 1)
        values.append(int(round(255 * t * t * (3 - 2 * t))))
    strip = Image.new("L", (band, 1))
    strip.putdata(values)
    return strip.resize((band, length), Image.Resampling.NEAREST)


def _cut_mask(head, tail):
    """Where an upright band switches from `tail` (0, its left edge) to
    `head` (255, its right edge): along the top-to-bottom path where the two
    differ least, so the switch runs through places that look alike in both.
    The path is found on a reduced copy of the band; that keeps the search
    fast on a large texture and costs nothing visible."""
    from array import array
    from operator import add

    from PIL import Image, ImageChops, ImageFilter

    band, length = head.size
    difference = ImageChops.difference(head.convert("RGB"), tail.convert("RGB")).convert("L")
    factor = max(1, -(-length // 1024))
    small_w, small_h = max(4, band // factor), max(4, length // factor)
    small = difference if factor == 1 else difference.resize((small_w, small_h), Image.Resampling.BOX)
    small_w, small_h = small.size
    data = small.tobytes()
    margin = max(1, small_w // 8)
    wall = 1 << 40
    blocked = [wall] * margin
    open_cells = small_w - 2 * margin
    rows = []
    previous: list = []
    for y in range(small_h):
        cost = list(data[y * small_w + margin:y * small_w + margin + open_cells])
        if y:
            inner = previous[margin:margin + open_cells]
            best = map(min, [wall] + inner[:-1], inner, inner[1:] + [wall])
            cost = list(map(add, cost, best))
        previous = blocked + cost + blocked
        rows.append(array("q", previous))
    x = min(range(small_w), key=previous.__getitem__)
    path = [0] * small_h
    for y in range(small_h - 1, -1, -1):
        path[y] = x
        if y:
            above = rows[y - 1]
            x = min((c for c in (x - 1, x, x + 1) if 0 <= c < small_w), key=above.__getitem__)
    mask = Image.frombytes("L", (small_w, small_h), b"".join(bytes(at) + b"\xff" * (small_w - at) for at in path))
    if mask.size != (band, length):
        mask = mask.resize((band, length), Image.Resampling.BILINEAR)
    mask = mask.filter(ImageFilter.GaussianBlur(max(1.0, band * 0.02)))
    # The band's outer lines must be purely one layer, or the wrap would not match.
    mask.paste(0, (0, 0, 1, length))
    mask.paste(255, (band - 1, 0, band, length))
    return mask


def _fold(image, band: int, vertical: bool):
    """Lay the last `band` lines over the first ones and drop them, so the
    picture's two ends become neighbours that already matched in the source.

    The two layers are joined in two parts. Their broad tones (lighting,
    colour drift) fade into each other across the whole band. Their detail
    switches from one layer to the other along the path where they differ
    least: a plain cross-fade would show both details at once, which reads as
    a ghost on bricks, planks or tiles."""
    from PIL import Image, ImageChops, ImageFilter

    if vertical:
        # Work on the transposed picture so the band is always upright.
        turned = _fold(image.transpose(Image.Transpose.TRANSPOSE), band, vertical=False)
        return turned.transpose(Image.Transpose.TRANSPOSE)
    w, h = image.size
    broad = image.filter(ImageFilter.GaussianBlur(max(2.0, band / 6)))

    def parts(box):
        tones = broad.crop(box)
        return tones, ImageChops.subtract(image.crop(box), tones, 1, 128)

    core = image.crop((0, 0, w - band, h))
    tail_tones, tail_detail = parts((w - band, 0, w, h))
    head_tones, head_detail = parts((0, 0, band, h))
    tones = Image.composite(head_tones, tail_tones, _ramp(band, h))
    detail = Image.composite(head_detail, tail_detail, _cut_mask(head_detail, tail_detail))
    core.paste(ImageChops.add(tones, detail, 1, -128), (0, 0))
    return core


def _wrap_pad(image, pad: int):
    """The image with `pad` pixels of itself repeated around every side."""
    from PIL import Image

    w, h = image.size
    canvas = Image.new(image.mode, (w + 2 * pad, h + 2 * pad))
    for dx in (-w, 0, w):
        for dy in (-h, 0, h):
            canvas.paste(image, (pad + dx, pad + dy))
    return canvas


def _resize_wrap(image, size: tuple[int, int]):
    """Resize a tiling image so the result still tiles: the filter reads the
    repeated neighbours instead of clamping at the edge."""
    from PIL import Image

    if image.size == size:
        return image
    pad = min(16, image.width, image.height)
    w, h = image.size
    return _wrap_pad(image, pad).resize(size, Image.Resampling.LANCZOS, box=(pad, pad, pad + w, pad + h))


def make_tileable(source: Path, target: Path, blend: float = 0.15, keep_size: bool = True) -> dict:
    """Write a copy of `source` that repeats without a visible seam.

    Each axis is folded: the last `blend` of the picture is laid over the
    first and removed (broad tones fade, detail is joined along the line where
    the two differ least); then the result is scaled back to the source size.
    A picture that already tiles is still folded, so check with `seam_report`
    first when that matters."""
    source, target = Path(source), Path(target)
    if not 0.02 <= blend <= 0.5:
        raise ImageError("blend must be between 0.02 and 0.5 of the side")
    image = open_image(source)
    _check_size(image)
    image = image.convert("RGBA" if _has_alpha(image) else "RGB")
    before = seam_report(image)
    w, h = image.size
    band_x = max(2, min(w // 2, round(w * blend)))
    band_y = max(2, min(h // 2, round(h * blend)))
    folded = _fold(_fold(image, band_x, vertical=False), band_y, vertical=True)
    result = _resize_wrap(folded, (w, h)) if keep_size else folded
    save_image(result, target)
    after = seam_report(result)
    info = inspect_image(target)
    info.update({"source": str(source), "blend": blend, "band": [band_x, band_y], "seam_before": before, "seam_after": after})
    return info


def tile_preview(source: Path, target: Path, repeat: int = 2, max_side: int = 1024) -> dict:
    """The texture repeated `repeat` times each way, so a seam shows."""
    from PIL import Image

    image = open_image(Path(source)).convert("RGBA")
    cell = max(1, min(max(image.size), max_side // repeat))
    scale = cell / max(image.size)
    tile = image if scale >= 1 else image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.Resampling.LANCZOS)
    sheet = Image.new("RGBA", (tile.width * repeat, tile.height * repeat))
    for x in range(repeat):
        for y in range(repeat):
            sheet.paste(tile, (x * tile.width, y * tile.height))
    save_image(sheet, Path(target))
    return inspect_image(Path(target))


_has_alpha = has_alpha  # one shared test, in images.py


def _edge_pad(image):
    """One pixel of the nearest edge repeated around the image, for maps of
    a picture that does not tile."""
    from PIL import Image

    w, h = image.size
    canvas = Image.new(image.mode, (w + 2, h + 2))
    canvas.paste(image, (1, 1))
    canvas.paste(image.crop((0, 0, 1, h)), (0, 1))
    canvas.paste(image.crop((w - 1, 0, w, h)), (w + 1, 1))
    canvas.paste(canvas.crop((0, 1, w + 2, 2)), (0, 0))
    canvas.paste(canvas.crop((0, h, w + 2, h + 1)), (0, h + 1))
    return canvas


def _blur(image, radius: float, wrap: bool):
    from PIL import ImageFilter

    if radius <= 0:
        return image
    if not wrap:
        return image.filter(ImageFilter.GaussianBlur(radius))
    pad = min(int(math.ceil(radius * 3)), image.width, image.height)
    w, h = image.size
    return _wrap_pad(image, pad).filter(ImageFilter.GaussianBlur(radius)).crop((pad, pad, pad + w, pad + h))


def height_from_color(image, invert: bool = False, blur: float = 1.0, wrap: bool = True):
    """A height estimate: the picture's brightness, stretched to the full
    range. Bright reads as raised unless `invert` is set."""
    from PIL import ImageOps

    gray = ImageOps.autocontrast(image.convert("L"), cutoff=1)
    if invert:
        gray = ImageOps.invert(gray)
    return _blur(gray, blur, wrap)


def normal_from_height(height, strength: float = 2.0, convention: str = "opengl", wrap: bool = True):
    """A tangent-space normal map from a height map (Sobel slopes).

    `opengl` puts +Y up in green, which glTF, Godot, Blender and Unity read;
    `directx` flips green for Unreal and the Bethesda engines."""
    from PIL import Image, ImageChops

    if convention not in ("opengl", "directx"):
        raise ImageError("normal convention must be opengl or directx")
    math_lib = _math()
    base = height.convert("L")
    work = base if wrap else _edge_pad(base)
    field = math_lib.lambda_eval(lambda a: a["float"](a["h"]) / 255.0, h=work)

    def at(dx: int, dy: int):
        # The value of the neighbour (dx, dy) seen from each pixel.
        return ImageChops.offset(field, -dx, -dy)

    slope = float(strength) * 4.0
    green = 1.0 if convention == "opengl" else -1.0
    names = {"r0": at(1, -1), "r1": at(1, 0), "r2": at(1, 1), "l0": at(-1, -1), "l1": at(-1, 0), "l2": at(-1, 1),
             "d0": at(-1, 1), "d1": at(0, 1), "d2": at(1, 1), "u0": at(-1, -1), "u1": at(0, -1), "u2": at(1, -1)}

    def channel(which: str):
        def build(a):
            gx = ((a["r0"] + a["r1"] * 2 + a["r2"]) - (a["l0"] + a["l1"] * 2 + a["l2"])) / 8.0
            gy = ((a["d0"] + a["d1"] * 2 + a["d2"]) - (a["u0"] + a["u1"] * 2 + a["u2"])) / 8.0
            nx, ny = gx * -slope, gy * (slope * green)
            length = (nx * nx + ny * ny + 1.0) ** 0.5
            value = {"x": nx / length, "y": ny / length, "z": 1.0 / length}[which]
            return a["convert"](value * 127.5 + 128.0, "L")
        return math_lib.lambda_eval(build, **names)

    merged = Image.merge("RGB", (channel("x"), channel("y"), channel("z")))
    return merged if wrap else merged.crop((1, 1, 1 + base.width, 1 + base.height))


def occlusion_from_height(height, strength: float = 1.0, wrap: bool = True):
    """Cavity shading: a pixel lower than its surroundings is darkened."""
    math_lib = _math()
    base = height.convert("L")
    around = _blur(base, max(2.0, max(base.size) / 64.0), wrap)
    amount = float(strength) * 4.0
    return math_lib.lambda_eval(
        lambda a: a["convert"](a["max"](255.0 - a["max"](a["float"](a["around"]) - a["float"](a["h"]), 0.0) * amount, 51.0), "L"),
        around=around, h=base)


def roughness_from_height(height, base: float = 0.7, variation: float = 0.3):
    """Roughness around `base`: hollows read rougher, raised parts smoother."""
    math_lib = _math()
    level, spread = float(base) * 255.0, float(variation)
    return math_lib.lambda_eval(
        lambda a: a["convert"](a["min"](a["max"](level + (127.5 - a["float"](a["h"])) * spread, 0.0), 255.0), "L"),
        h=height.convert("L"))


def _unit(value: float, name: str) -> float:
    if not 0.0 <= value <= 1.0:
        raise ImageError(f"{name} must be between 0 and 1")
    return value


def make_pbr_set(source: Path, out_dir: Path, name: str = "", strength: float = 2.0, convention: str = "opengl",
                 roughness: float = 0.7, roughness_variation: float = 0.3, metallic: float = 0.0,
                 ao_strength: float = 1.0, height_invert: bool = False, height_blur: float = 1.0,
                 tileable: bool = True) -> dict:
    """Write a PBR map set beside a colour map: height, normal, roughness,
    occlusion, metallic, the packed ORM texture and `material.json`.

    `tileable` makes the maps wrap at the edges; leave it off for a picture
    that does not repeat."""
    from PIL import Image

    source, out_dir = Path(source), Path(out_dir)
    if not 0.0 < strength < float("inf"):
        raise ImageError("strength must be more than 0")
    if not 0.0 <= height_blur < float("inf"):
        raise ImageError("height_blur must be 0 or more")
    if not 0.0 <= ao_strength < float("inf"):
        raise ImageError("ao_strength must be 0 or more")
    _unit(roughness, "roughness")
    _unit(roughness_variation, "roughness_variation")
    _unit(metallic, "metallic")
    color = open_image(source)
    _check_size(color, "colour map")
    stem = name or source.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    height = height_from_color(color, invert=height_invert, blur=height_blur, wrap=tileable)
    maps = {
        "height": height,
        "normal": normal_from_height(height, strength=strength, convention=convention, wrap=tileable),
        "roughness": roughness_from_height(height, base=roughness, variation=roughness_variation),
        "occlusion": occlusion_from_height(height, strength=ao_strength, wrap=tileable),
        "metallic": Image.new("L", color.size, int(round(metallic * 255))),
    }
    maps["orm"] = Image.merge("RGB", (maps["occlusion"], maps["roughness"], maps["metallic"]))
    files = {}
    for kind, image in maps.items():
        path = out_dir / f"{stem}-{kind}.png"
        save_image(image, path)
        files[kind] = path
    material = {
        "schema": 1,
        "name": stem,
        "size": [color.width, color.height],
        "tileable": bool(tileable),
        "derived_from": "base_color",
        "maps": {"base_color": source.name, **{kind: path.name for kind, path in files.items()}},
        "color_space": {"base_color": "sRGB", "normal": "linear", "height": "linear", "roughness": "linear",
                        "occlusion": "linear", "metallic": "linear", "orm": "linear"},
        "normal_convention": convention,
        "orm_channels": {"r": "occlusion", "g": "roughness", "b": "metallic"},
        "parameters": {"strength": strength, "roughness": roughness, "roughness_variation": roughness_variation,
                       "metallic": metallic, "ao_strength": ao_strength, "height_invert": bool(height_invert),
                       "height_blur": height_blur},
    }
    material_path = out_dir / f"{stem}-material.json"
    write_json(material_path, material)
    return {"files": files, "material": material_path, "width": color.width, "height": color.height,
            "normal_check": normal_check(maps["normal"])}


# A pixel of a tangent-space normal map decodes to a unit vector with z >= 0. These bounds leave room for 8-bit
# rounding and light compression, and still catch a flat grey (length 0), a greyscale picture (r = g = b gives
# length sqrt(3)*|v-128|/127.5, unit only for a narrow band of v) or an inverted map (z < 0).
NORMAL_LENGTH = (0.85, 1.15)
NORMAL_MIN_BLUE = 127          # z = 0 encodes as 128; one code value of slack
NORMAL_BAD_SHARE = 0.02        # share of broken pixels that fails the map


def normal_check(image) -> dict:
    """A tangent-space normal map holds unit vectors that point out of the surface (FAIL when more than
    NORMAL_BAD_SHARE of its pixels do not), and its average is close to straight up (WARNING when it leans).
    The old test, lowest blue >= 128, could never fail: every normalised vector with z >= 0 meets it."""
    from PIL import ImageStat

    rgb = image.convert("RGB")
    stat = ImageStat.Stat(rgb)
    red, green, blue = stat.mean
    low_blue = rgb.split()[2].getextrema()[0]
    lo, hi = NORMAL_LENGTH[0] ** 2, NORMAL_LENGTH[1] ** 2

    def broken(a):
        x, y, z = ((a["float"](a[c]) - 128.0) / 127.5 for c in ("r", "g", "b"))
        length2 = x * x + y * y + z * z
        return a["convert"]((length2 < lo) + (length2 > hi) + (a["float"](a["b"]) < float(NORMAL_MIN_BLUE)), "L")

    r, g, b = rgb.split()
    histogram = _math().lambda_eval(broken, r=r, g=g, b=b).histogram()
    share = 1.0 - histogram[0] / max(rgb.width * rgb.height, 1)
    detail = f"mean RGB {red:.0f},{green:.0f},{blue:.0f}; lowest blue {low_blue}; {share:.1%} pixels not unit/outward"
    if share > NORMAL_BAD_SHARE:
        return {"status": "FAIL", "detail": detail + "; not a tangent-space normal map (flat, greyscale or inverted)"}
    tilt = max(abs(red - 127.5), abs(green - 127.5))
    if tilt > 40:
        return {"status": "WARNING", "detail": detail + "; the map leans, lower the strength"}
    return {"status": "PASS", "detail": detail}


# How a name says "normal map" (rock_normal, rocknormal, rock-nrm-2k, RockNormalGL, normalTexture, T_Rock_N_GL; not
# height_normalized) and which way its green points.
NORMAL_NAME = re.compile(r"(?:(?:normals?|(?:^|[^a-z]|(?-i:(?<=[a-z0-9])(?=N)))(?:nrm|nor))(?:[-_ ]?map)?(?:gl|dx|opengl|directx)?(?=$|[^a-z]|(?-i:(?<=[a-z])(?=[A-Z])))"
                         r"|(?:^|[^a-z])n[-_ ]?(?:gl|dx|opengl|directx)(?=$|[^a-z]))", re.I)
GREEN_NAME = {convention: re.compile(rf"(?:^|[^a-z]|(?:normals?|nrm|nor)(?:map)?)({words})(?=$|[^a-z])", re.I)
              for convention, words in (("opengl", "opengl|gl"), ("directx", "directx|dx"))}


def named_normal(stem: str) -> bool:
    return bool(NORMAL_NAME.search(stem))


def _green_words(name: str, every: bool = False) -> list[tuple[int, int, str]]:
    """Where a name says which way the green points: start, end and convention of each word. A word behind "normal"
    counts before one in front of it (gl_wall_normal_dx is a dx map) unless `every` one is asked for."""
    words = sorted((*found.span(1), convention) for convention, pattern in GREEN_NAME.items() for found in pattern.finditer(name))
    normal = NORMAL_NAME.search(name)
    behind = [word for word in words if normal and word[0] > normal.start()]
    return words if every or not behind else behind


def named_convention(stem: str) -> str:
    """"opengl" or "directx" when the file name says it, else ""."""
    said = {convention for _, _, convention in _green_words(stem)}
    return said.pop() if len(said) == 1 else ""


def other_convention(name: str, made: str) -> str:
    """The name for the same map with its green turned: rock_normal_gl becomes rock_normal_dx, Rock_NormalOpenGL
    Rock_NormalDirectX. A name that does not say `made` comes back as it is."""
    if named_convention(name) != made:
        return name
    pairs = {"opengl": "directx", "gl": "dx"} if made == "opengl" else {"directx": "opengl", "dx": "gl"}
    for start, end, _ in reversed(_green_words(name)):
        old = name[start:end]
        new = pairs[old.lower()]
        new = {"OpenGL": "DirectX", "DirectX": "OpenGL"}.get(old) or (new.upper() if old.isupper() else new.capitalize() if old[0].isupper() else new)
        name = name[:start] + new + name[end:]
    return name


def name_saying(stem: str, convention: str) -> str:
    """A name for the map that says this one direction: rock_normal becomes rock_normal_gl."""
    for start, end, _ in reversed(_green_words(stem, every=True)):
        stem = stem[:start] + stem[end:]
    stem = re.sub(r"([-_ ])[-_ ]+", r"\1", stem).strip("-_ ") or "normal"
    return stem + ("_gl" if convention == "opengl" else "_dx")


def same_but_green(stem: str) -> str:
    """What two names share that differ only in the direction they say: Rock_NormalOpenGL, rock_normal_dx, rock_normal."""
    return re.sub(r"[- ]|(?<=[a-z0-9])(?=[A-Z])", "_", name_saying(stem, "opengl")).lower()


def _straight_up(means, spreads) -> bool:
    """Whether the vectors of a normal map point straight up on average, as far as their spread lets one tell. The one
    blue of a button does not, although each of its pixels could be a leaning vector."""
    return all(abs(mean) <= max(8, 0.6 * spread) and abs(mean) <= 40 for mean, spread in zip(means, spreads))


def _painted_normal(image) -> bool:
    """Whether the painted part of a small picture is a normal map. What lies between the islands of an atlas, clear or
    grey (black, white), is not looked at, and a thin blend along their edges is forgiven."""
    data = image.convert("RGBA").tobytes()
    painted = [(red - 128, green - 128, blue - 128) for red, green, blue, alpha in zip(*[iter(data)] * 4)
               if alpha and max(red, green, blue) - min(red, green, blue) > 8]
    if len(painted) * 400 < len(data):  # less than a hundredth of the pixels
        return False
    lo, hi = ((bound * 127.5) ** 2 for bound in NORMAL_LENGTH)
    unit = sum(z >= NORMAL_MIN_BLUE - 128 and lo <= x * x + y * y + z * z <= hi for x, y, z in painted)
    sides = [[vector[axis] for vector in painted] for axis in (0, 1)]
    return unit >= 0.8 * len(painted) and _straight_up([statistics.fmean(side) for side in sides], [statistics.pstdev(side) for side in sides])


def looks_normal(path: Path, alone: bool = False) -> bool:
    """True when a sample of the pixels holds unit vectors that point outwards, as a normal map does. `alone` is for a
    picture nothing calls a normal map: some pale blues pass that test too, so its vectors must also differ from each
    other and point straight up on average. In a map that is named one, the padding of an atlas does not count."""
    from PIL import Image, ImageStat

    image = open_image(path)
    if image.mode not in ("RGB", "RGBA", "P"):
        return False
    side = 128
    size = (min(image.width, side), min(image.height, side))
    if not alone and _painted_normal(image.resize(size, Image.Resampling.NEAREST)):
        return True
    image = image.convert("RGB").resize(size, Image.Resampling.NEAREST)
    stat = ImageStat.Stat(image)
    lean = [mean - 127.5 for mean in stat.mean[:2]]
    if stat.extrema[2] == (0, 0):  # a BC5 DDS stores red and green only
        return not alone and max(map(abs, lean)) <= 40
    if normal_check(image)["status"] == "FAIL":
        return False
    return max(map(abs, lean)) <= 16 and max(stat.stddev[:2]) >= 1 if alone else _straight_up(lean, stat.stddev)


DEEP = ("RGB;16B", "RGBA;16B")  # how Pillow names 16-bit colour samples of a PNG


def _stored(path: Path):
    """The opened, not yet decoded picture and the layout of its samples in the file, such as "RGB;16B"."""
    image = _pillow().open(path)
    layout = image.tile[0][3] if image.tile else ""
    return image, str(layout if isinstance(layout, str) or not layout else layout[0])


def rewrite_loss(path: Path, as_png: bool = False) -> str:
    """What flip_green, or with `as_png` mask_from_orm, would lose of a picture; "" when nothing."""
    image, layout = _stored(path)
    with image, open(path, "rb") as file:
        if image.format == "DDS" and not as_png:
            return "a DDS would lose its block compression and its mipmaps"
        file.seek(24)  # the bit depth in the header of a PNG
        deep = image.format == "PNG" and file.read(1) == b"\x10"
        return "its 16-bit samples would become 8-bit ones" if deep and layout not in DEEP else ""


def _low_bytes(path: Path):
    """The half of a 16-bit colour PNG that Pillow drops, as a second picture: open_image gives the high byte of each
    sample, and this the low one, which the same decoder returns when told that the bytes are the other way round.
    None for every other picture."""
    image, layout = _stored(path)
    if image.format != "PNG" or layout not in DEEP:
        image.close()
        return None
    codec, box, offset, _ = image.tile[0]
    image.tile = [(codec, box, offset, layout.replace("16B", "16L"))]
    image.load()
    _upright(image)
    return image


def _save_deep(high, low, target: Path) -> Path:
    """Write a 16-bit PNG from the high and the low bytes of its samples, some rows at a time."""
    from PIL import Image, ImageChops

    bands = len(high.getbands())
    step, rows = bands * 2, 256
    packer, parts = zlib.compressobj(6), []

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    for top in range(0, high.height, rows):
        box = (0, top, high.width, min(high.height, top + rows))
        lines = bytearray(high.width * (box[3] - top) * step)
        for index, band in enumerate(band for pair in zip(high.crop(box).split(), low.crop(box).split()) for band in pair):
            lines[index::step] = band.tobytes()
        plain = Image.frombytes("L", (high.width * step, box[3] - top), bytes(lines))
        shifted = Image.new("L", plain.size)
        shifted.paste(plain, (step, 0))
        filtered = Image.new("L", (plain.width + 1, plain.height), 1)  # filter 1: each byte less the one a pixel to its left
        filtered.paste(ImageChops.subtract_modulo(plain, shifted), (1, 0))
        parts.append(packer.compress(filtered.tobytes()))
    parts.append(packer.flush())
    target = Path(target)
    head = struct.pack(">IIBBBBB", *high.size, 16, {3: 2, 4: 6}[bands], 0, 0, 0)
    target.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", head) + b"".join(chunk(b"IDAT", part) for part in parts if part) + chunk(b"IEND", b""))
    return target


def _like_source(image, source: Path, target: Path) -> Path:
    """Save in the format of `source`: lossless where the format can, else at its best quality."""
    fmt = open_image(source, raw=True).format or "PNG"
    options = {"JPEG": {"quality": 97, "subsampling": 0}, "WEBP": {"lossless": True, "exact": True}}.get(fmt, {})
    return save_image(image, target, fmt, **options)


def flip_green(source: Path, target: Path) -> Path:
    """Write `source` with green negated: an OpenGL normal map becomes a DirectX one and the other way round.
    The other channels, alpha included, and the 16 bits of a PNG are kept."""
    from PIL import Image

    def turned(image):
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA" if has_alpha(image) else "RGB")
        bands = list(image.split())
        bands[1] = bands[1].point(lambda value: 255 - value)
        return Image.merge(image.mode, bands)

    image, low = turned(open_image(source)), _low_bytes(source)
    return _like_source(image, source, target) if low is None else _save_deep(image, turned(low), target)


MASK_CHANNELS = {"r": "metallic", "g": "occlusion", "b": "empty", "a": "smoothness"}


def mask_from_orm(source: Path, target: Path) -> Path:
    """The mask Unity's URP and HDRP Lit shaders read, from an ORM texture (occlusion, roughness, metallic):
    metallic in R, occlusion in G, nothing in B (HDRP's detail mask), smoothness = 1 - roughness in A."""
    from PIL import Image

    def packed(image):
        occlusion, roughness, metallic = image.convert("RGB").split()
        return Image.merge("RGBA", (metallic, occlusion, Image.new("L", metallic.size, 0), roughness.point(lambda value: 255 - value)))

    image, low = packed(open_image(source)), _low_bytes(source)
    return save_image(image, target) if low is None else _save_deep(image, packed(low), target)
