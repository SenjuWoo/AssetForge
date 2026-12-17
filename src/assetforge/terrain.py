"""Terrain heightfields for `terrain-generate`: per-engine size rules, presets, erosion,
statistics, splat weights, previews, the Terrain3D control map and 16-bit writers.

numpy does the per-pixel maths (Install.ps1 -WithImages). The PNG writer is stdlib (zlib)
only, so a 16-bit greyscale PNG never depends on Pillow's mode handling. Godot's
FastNoiseLite samples the noise (data/godot/terrain_generate.gd); everything after the
samples is here, so it is unit-testable without an engine.

Orientation everywhere: array row r is world +Z (r = 0 at the minimum Z edge, the top of
every picture), column c is world +X.
"""

from __future__ import annotations

import hashlib
import struct
import zlib
from pathlib import Path

# Legal heightmap sizes (pixels a side) per target.
UNREAL_SIZES = (127, 253, 505, 1009, 2017, 4033, 8129)
UNITY_SIZES = (33, 65, 129, 257, 513, 1025, 2049, 4097)
TARGETS = ("generic", "unreal", "unity", "godot")
DEFAULT_SIZE = {"generic": 1024, "unreal": 1009, "unity": 1025, "godot": 1024}
GODOT_REGION_SIZES = (64, 128, 256, 512, 1024, 2048)
GODOT_MAX_REGIONS = 32
GENERIC_SIZES = (64, 8192)
LAYERS = ("grass", "rock", "snow", "sand")
# Preview colours per splat layer (grass is tinted by height in the preview).
LAYER_COLOURS = {"grass": (0.36, 0.52, 0.24), "rock": (0.46, 0.43, 0.40),
                 "snow": (0.95, 0.96, 0.98), "sand": (0.82, 0.74, 0.52)}

FRACTALS = {"none": 0, "fbm": 1, "ridged": 2, "ping_pong": 3}
NOISES = {"simplex": 0, "simplex_smooth": 1, "cellular": 2, "perlin": 3, "value_cubic": 4, "value": 5}

# Presets: noise layers whose frequencies are cycles across the map and whose warp is a
# share of the map width, so a preset reads the same at any size_m. `height` is the relief
# as a share of size_m, `erosion` thermal-erosion passes at 1009 px (scaled with size),
# `snow` / `sand` the snow line and shore line as shares of the relief.
PRESETS = {
    "mountains": {"height": 0.175, "erosion": 60, "snow": 0.5, "sand": None, "exponent": 1.5,
                  "layers": {"base": {"cycles": 1.5, "octaves": 4, "warp": 0.1},
                             "ridge": {"cycles": 3.0, "fractal": "ridged", "octaves": 6,
                                       "weighted_strength": 0.6, "warp": 0.06}}},
    "hills": {"height": 0.045, "erosion": 20, "snow": None, "sand": None, "exponent": 1.3,
              "layers": {"base": {"cycles": 1.6, "octaves": 4, "warp": 0.1},
                         "hill": {"cycles": 4.5, "octaves": 4, "gain": 0.45, "warp": 0.04}}},
    "plains": {"height": 0.01, "erosion": 0, "snow": None, "sand": None, "exponent": 1.0,
               "layers": {"base": {"cycles": 1.2, "octaves": 4, "warp": 0.1},
                          "hill": {"cycles": 3.5, "octaves": 3, "gain": 0.45, "warp": 0.04}}},
    "islands": {"height": 0.045, "erosion": 20, "snow": None, "sand": 0.04, "exponent": 1.3,
                "layers": {"base": {"cycles": 2.0, "octaves": 5, "warp": 0.08},
                           "hill": {"cycles": 5.0, "octaves": 4, "gain": 0.45, "warp": 0.04}}},
    "custom": {"height": 0.05, "erosion": 0, "snow": None, "sand": None, "exponent": 1.0,
               "layers": {"base": {"cycles": 2.0, "octaves": 5}}},
}


class TerrainError(ValueError):
    pass


def numpy():
    """numpy, or a TerrainError naming the install route."""
    try:
        import numpy as np
    except ImportError:
        raise TerrainError("terrain-generate needs numpy (Install.ps1 -WithImages, or pip install numpy)") from None
    return np


# --- sizes -------------------------------------------------------------------

def legal_sizes(target: str) -> str:
    if target == "unreal":
        return ", ".join(map(str, UNREAL_SIZES))
    if target == "unity":
        return ", ".join(map(str, UNITY_SIZES))
    if target == "godot":
        return f"a multiple of region_size ({', '.join(map(str, GODOT_REGION_SIZES))}), at most {GODOT_MAX_REGIONS} regions a side"
    return f"{GENERIC_SIZES[0]}-{GENERIC_SIZES[1]}"


def check_size(target: str, size: int, region_size: int = 256) -> None:
    if target not in TARGETS:
        raise TerrainError(f"target must be one of {', '.join(TARGETS)}")
    if target == "unreal" and size not in UNREAL_SIZES:
        raise TerrainError(f"size {size} is not an Unreal Landscape size ({legal_sizes(target)})")
    if target == "unity" and size not in UNITY_SIZES:
        raise TerrainError(f"size {size} is not a Unity heightmap resolution ({legal_sizes(target)})")
    if target == "godot":
        if region_size not in GODOT_REGION_SIZES:
            raise TerrainError(f"region_size must be one of {', '.join(map(str, GODOT_REGION_SIZES))}")
        if size % region_size or not 1 <= size // region_size <= GODOT_MAX_REGIONS:
            raise TerrainError(f"size {size} must be a multiple of region_size {region_size}, at most "
                               f"{GODOT_MAX_REGIONS} regions a side")
    if target == "generic" and not GENERIC_SIZES[0] <= size <= GENERIC_SIZES[1]:
        raise TerrainError(f"size must be {legal_sizes(target)} for target generic")


def godot_origin(size: int, region_size: int, spacing: float) -> list[float]:
    """World X/Z of pixel (0, 0) so the terrain sits centred on Terrain3D's region grid."""
    half = (size // region_size) // 2 * region_size * spacing
    return [-half, -half]


# --- presets -----------------------------------------------------------------

def noise_layers(preset: str, *, seed: int, size_m: float, feature_scale: float = 1.0,
                 custom: dict | None = None) -> list[dict]:
    """FastNoiseLite settings per layer for terrain_generate.gd (frequencies in 1/m, warp in m).

    `custom` (preset custom only) may set noise, fractal, frequency (1/m; 0 = cycles),
    octaves, lacunarity, gain, warp (m)."""
    if preset not in PRESETS:
        raise TerrainError(f"preset must be one of {', '.join(PRESETS)}")
    layers = []
    for index, (name, spec) in enumerate(PRESETS[preset]["layers"].items()):
        warp_m = float(spec.get("warp", 0.0)) * size_m
        if preset == "custom" and custom:
            spec = {**spec, **{key: value for key, value in custom.items() if value not in (None, "")}}
            if custom.get("warp") not in (None, ""):
                warp_m = float(custom["warp"])
        noise, fractal = str(spec.get("noise", "simplex_smooth")), str(spec.get("fractal", "fbm"))
        if noise not in NOISES:
            raise TerrainError(f"noise must be one of {', '.join(NOISES)}")
        if fractal not in FRACTALS:
            raise TerrainError(f"fractal must be one of {', '.join(FRACTALS)}")
        frequency = float(spec.get("frequency") or 0.0) or float(spec.get("cycles", 2.0)) * feature_scale / size_m
        layers.append({"name": name, "seed": seed + index, "noise_type": NOISES[noise],
                       "frequency": frequency, "fractal_type": FRACTALS[fractal],
                       "octaves": int(spec.get("octaves", 5)), "lacunarity": float(spec.get("lacunarity", 2.0)),
                       "gain": float(spec.get("gain", 0.5)),
                       "weighted_strength": float(spec.get("weighted_strength", 0.0)),
                       "warp": warp_m, "warp_frequency": frequency * 0.8})
    return layers


def smoothstep(edge0: float, edge1: float, x):
    np = numpy()
    t = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def compose(preset: str, layers: dict, exponent: float | None = None):
    """Unit heights 0..1 from the sampled layers (each normalised 0..1 first)."""
    np = numpy()
    spec = PRESETS[preset]
    power = spec["exponent"] if exponent is None else exponent
    planes = {name: normalise(plane)[0] for name, plane in layers.items()}
    if preset == "mountains":
        base = planes["base"]
        mixed = base * 0.45 + planes["ridge"] * smoothstep(0.3, 0.7, base) * 0.75
    elif preset in ("hills", "plains"):
        weight = 0.7 if preset == "hills" else 0.8
        mixed = planes["base"] * weight + planes["hill"] * (1.0 - weight)
    elif preset == "islands":
        size = planes["base"].shape[0]
        yy, xx = np.mgrid[0:size, 0:size] / max(size - 1, 1) * 2.0 - 1.0
        # The coast follows the base noise, so the island is not a disc.
        radius = np.sqrt(xx * xx + yy * yy) + (planes["base"] - 0.5) * 0.55
        fall = smoothstep(0.0, 0.4, 0.92 - radius)
        mixed = np.clip((planes["base"] * 0.7 + planes["hill"] * 0.3) * fall * 1.2 - 0.06, 0.0, None)
    else:
        mixed = planes["base"]
    unit, _, _ = normalise(mixed)
    return (unit ** power).astype(np.float32)


def thermal_erosion(unit, *, height_m: float, cell_m: float, iterations: int, talus_deg: float = 38.0,
                    rate: float = 0.5):
    """Thermal (talus) erosion: material steeper than talus_deg slides to the lower
    4-neighbours, turning noise cliffs into scree slopes. Mass is kept; edges are closed."""
    np = numpy()
    if iterations <= 0:
        return unit
    h = unit.astype(np.float64) * height_m
    limit = np.tan(np.radians(talus_deg)) * cell_m
    offsets = ((-1, 0), (1, 0), (0, -1), (0, 1))
    masks = [_edge_mask(h.shape, dy, dx) for dy, dx in offsets]
    for _ in range(int(iterations)):
        padded = np.pad(h, 1, mode="edge")
        rows, cols = padded.shape
        moves = [np.maximum(h - padded[1 + dy:rows - 1 + dy, 1 + dx:cols - 1 + dx] - limit, 0.0)
                 for dy, dx in offsets]
        total = moves[0] + moves[1] + moves[2] + moves[3]
        out = rate * 0.5 * total                       # never more than half the excess
        share = np.divide(out, total, out=np.zeros_like(out), where=total > 0)
        delta = -out
        for (dy, dx), move, mask in zip(offsets, moves, masks):
            delta += np.roll(move * share, (dy, dx), axis=(0, 1)) * mask
        h += delta
    low, high = float(h.min()), float(h.max())
    return ((h - low) / (high - low)).astype(np.float32) if high > low else np.zeros_like(unit)


def _edge_mask(shape, dy, dx):
    """Zero where np.roll wrapped a row or column round from the far edge."""
    np = numpy()
    mask = np.ones(shape)
    if dy == -1:
        mask[-1, :] = 0
    elif dy == 1:
        mask[0, :] = 0
    if dx == -1:
        mask[:, -1] = 0
    elif dx == 1:
        mask[:, 0] = 0
    return mask


# --- analysis ----------------------------------------------------------------

def normalise(heights):
    """(unit heights 0..1, raw min, raw max). Flat input stays flat (all zeros)."""
    np = numpy()
    low, high = float(np.min(heights)), float(np.max(heights))
    span = high - low
    unit = (heights - low) / span if span > 0 else np.zeros_like(heights)
    return unit.astype(np.float32), low, high


def to_u16(unit):
    np = numpy()
    return np.clip(np.rint(unit * 65535.0), 0, 65535).astype("<u2")


def slope_degrees(unit, height_m: float, cell_m: float):
    """Slope per sample in degrees from central differences (edges one-sided)."""
    np = numpy()
    dz, dx = np.gradient(unit.astype(np.float64) * height_m, cell_m)
    return np.degrees(np.arctan(np.hypot(dx, dz))).astype(np.float32)


def splat_weights(unit, slope, *, height_m: float, slope_rock: float, snow_height: float | None,
                  sand_height: float | None):
    """uint8 weights (grass, rock, snow, sand) that sum to exactly 255 per sample.

    Rock rises from slope_rock - 5 to slope_rock + 5 degrees; snow above snow_height metres
    and sand below sand_height metres fade over 5 % of the relief; grass takes the rest."""
    np = numpy()

    def ramp(value, start, end):
        return np.clip((value - start) / max(end - start, 1e-6), 0.0, 1.0)

    metres = unit * height_m
    fade = max(height_m * 0.05, 1e-3)
    rock = ramp(slope, slope_rock - 5.0, slope_rock + 5.0)
    snow = ramp(metres, snow_height, snow_height + fade) if snow_height is not None else np.zeros_like(unit)
    sand = 1.0 - ramp(metres, sand_height - fade, sand_height) if sand_height is not None else np.zeros_like(unit)
    snow = snow * (1.0 - rock * 0.6)        # snow does not stick to cliffs
    sand = sand * (1.0 - rock)
    total = rock + snow + sand
    scale = np.where(total > 1.0, 1.0 / np.maximum(total, 1e-6), 1.0)
    rock, snow, sand = rock * scale, snow * scale, sand * scale
    grass = np.clip(1.0 - (rock + snow + sand), 0.0, 1.0)
    stack = np.stack([grass, rock, snow, sand], axis=-1) * 255.0
    weights = np.floor(stack).astype(np.int32)
    # The rounding remainder goes to the largest weight, so every sample sums to 255.
    remainder = 255 - weights.sum(axis=-1)
    top = np.argmax(stack, axis=-1)[..., None]
    np.put_along_axis(weights, top, np.take_along_axis(weights, top, -1) + remainder[..., None], -1)
    return weights.astype(np.uint8)


def control_map(splat):
    """Terrain3D control values (uint32): base = the heaviest layer, overlay = the second,
    blend = the overlay's share of the two (bits 32-28 base, 27-23 overlay, 22-15 blend;
    autoshader, hole and navigation bits clear). Layer ids follow LAYERS."""
    np = numpy()
    order = np.argsort(-splat.astype(np.int32), axis=-1, kind="stable")
    base, overlay = order[..., 0].astype(np.uint32), order[..., 1].astype(np.uint32)
    first = np.take_along_axis(splat, order[..., :1], -1)[..., 0].astype(np.float64)
    second = np.take_along_axis(splat, order[..., 1:2], -1)[..., 0].astype(np.float64)
    blend = np.rint(np.divide(second, first + second, out=np.zeros_like(first), where=first + second > 0) * 255.0)
    blend = blend.astype(np.uint32)
    return ((base & 0x1F) << 27) | ((overlay & 0x1F) << 22) | ((blend & 0xFF) << 14)


def decode_control(value: int) -> dict:
    return {"base": (value >> 27) & 0x1F, "overlay": (value >> 22) & 0x1F, "blend": (value >> 14) & 0xFF}


def normal_map(unit, height_m: float, cell_m: float):
    """RGB uint8 normals, picture convention: red = +X, green = -Z (up in the picture), blue = up."""
    np = numpy()
    dz, dx = np.gradient(unit.astype(np.float64) * height_m, cell_m)
    nx, ny, nz = -dx, np.ones_like(dx), -dz
    length = np.sqrt(nx * nx + ny * ny + nz * nz)
    rgb = np.stack([nx / length, -nz / length, ny / length], axis=-1)
    return np.clip(np.rint((rgb * 0.5 + 0.5) * 255.0), 0, 255).astype(np.uint8)


def hillshade(unit, height_m: float, cell_m: float, splat=None):
    """RGB uint8 top view: light from the upper left at 45 degrees, tinted by the splat
    layers, grass shading from lush low ground to dry high ground."""
    np = numpy()
    dz, dx = np.gradient(unit.astype(np.float64) * height_m, cell_m)
    light = np.array([-1.0, 1.0, -1.0]) / np.sqrt(3.0)
    nx, ny, nz = -dx, np.ones_like(dx), -dz
    length = np.sqrt(nx * nx + ny * ny + nz * nz)
    shade = 0.25 + 0.75 * np.clip((nx * light[0] + ny * light[1] + nz * light[2]) / length, 0.0, 1.0)
    level = unit.astype(np.float64)[..., None]
    if splat is None:
        colour = np.stack([shade, shade, shade], axis=-1) * (0.75 + 0.5 * level)
    else:
        weights = splat.astype(np.float64) / 255.0
        grass = np.array([0.22, 0.42, 0.16]) * (1.0 - level) + np.array([0.55, 0.56, 0.30]) * level
        others = np.array([LAYER_COLOURS[name] for name in LAYERS[1:]])
        colour = (weights[..., :1] * grass + weights[..., 1:] @ others) * shade[..., None]
    return np.clip(np.rint(colour * 255.0), 0, 255).astype(np.uint8)


def stats(unit, slope, *, height_m: float) -> dict:
    np = numpy()
    flat = unit.ravel()
    return {
        "finite": bool(np.isfinite(unit).all()),
        "height_m": round(float(height_m), 3),
        "mean_m": round(float(flat.mean() * height_m), 3),
        "used_range": round(float(flat.max() - flat.min()), 6),
        "distinct_u16": int(np.unique(to_u16(unit)).size),
        "slope_mean": round(float(slope.mean()), 2),
        "slope_p95": round(float(np.percentile(slope, 95)), 2),
        "slope_over_45_pct": round(float((slope > 45.0).mean() * 100.0), 2),
    }


def coverage(splat) -> dict:
    """Share (percent) of samples where each layer is the heaviest."""
    np = numpy()
    top = np.argmax(splat, axis=-1)
    return {name: round(float((top == index).mean() * 100.0), 2) for index, name in enumerate(LAYERS)}


def height_hash(u16) -> str:
    return hashlib.sha256(u16.astype("<u2").tobytes()).hexdigest()


def verdict(*, target: str, size: int, region_size: int, info: dict, splat_sums_ok: bool, layer_cover: dict,
            seed: int | None, digest: str) -> list[dict]:
    """TERRAIN-SIZE, -FINITE, -RANGE, -SLOPE, -SPLAT and -SEED checks."""
    checks = []
    try:
        check_size(target, size, region_size)
        checks.append({"id": "TERRAIN-SIZE", "status": "PASS", "detail": f"{size} x {size} is legal for {target}"})
    except TerrainError as exc:
        checks.append({"id": "TERRAIN-SIZE", "status": "FAIL", "detail": str(exc)})
    checks.append({"id": "TERRAIN-FINITE", "status": "PASS" if info["finite"] else "FAIL",
                   "detail": "every height is a finite number" if info["finite"] else "NaN or infinite heights"})
    used = info["used_range"]
    status = "FAIL" if used <= 0 or info["distinct_u16"] < 2 else "WARNING" if used < 0.25 else "PASS"
    checks.append({"id": "TERRAIN-RANGE", "status": status,
                   "detail": f"{used * 100:.1f}% of the 16-bit range used, {info['distinct_u16']} distinct heights"
                             + (" (flat)" if status == "FAIL" else " (under 25%: stair-steps show on low relief)"
                                if status == "WARNING" else "")})
    checks.append({"id": "TERRAIN-SLOPE", "status": "PASS",
                   "detail": f"mean {info['slope_mean']} deg, p95 {info['slope_p95']} deg, "
                             f"{info['slope_over_45_pct']}% over 45 deg"})
    layers = ", ".join(f"{name} {share}%" for name, share in layer_cover.items())
    checks.append({"id": "TERRAIN-SPLAT", "status": "PASS" if splat_sums_ok else "FAIL",
                   "detail": ("weights sum to 255 everywhere; " if splat_sums_ok else "weights do not sum to 255; ")
                             + layers})
    checks.append({"id": "TERRAIN-SEED", "status": "PASS",
                   "detail": (f"seed {seed}; " if seed is not None else "heights from the supplied heightmap; ")
                             + f"SHA-256 of the 16-bit heights {digest}"})
    return checks


# --- writers and readers -----------------------------------------------------

def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def write_png(path: Path, pixels, *, bit_depth: int = 8) -> Path:
    """Write a greyscale (H x W), RGB (H x W x 3) or RGBA (H x W x 4) array as PNG.
    bit_depth 16 takes greyscale uint16 and stores it big-endian, as PNG requires."""
    np = numpy()
    array = np.asarray(pixels)
    channels = 1 if array.ndim == 2 else array.shape[2]
    if channels not in (1, 3, 4):
        raise TerrainError("PNG output takes 1, 3 or 4 channels")
    height, width = array.shape[:2]
    if bit_depth == 16:
        if channels != 1:
            raise TerrainError("16-bit PNG output is greyscale only")
        rows = np.ascontiguousarray(array.astype(">u2")).view(np.uint8).reshape(height, width * 2)
    else:
        rows = array.astype(np.uint8).reshape(height, width * channels)
    raw = np.zeros((height, rows.shape[1] + 1), dtype=np.uint8)   # filter type 0 per row
    raw[:, 1:] = rows
    header = struct.pack(">IIBBBBB", width, height, bit_depth, {1: 0, 3: 2, 4: 6}[channels], 0, 0, 0)
    path = Path(path)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", header)
                     + _png_chunk(b"IDAT", zlib.compress(raw.tobytes(), 6)) + _png_chunk(b"IEND", b""))
    return path


def read_heightmap_png(path: Path):
    """A heightmap picture as uint16: a 16-bit greyscale PNG read exactly (stdlib), anything
    else through Pillow (8-bit pictures are widened, x 257)."""
    np = numpy()
    data = Path(path).read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return _read_pillow(path)
    offset, idat, header = 8, [], None
    while offset + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[offset:offset + 8])
        body = data[offset + 8:offset + 8 + length]
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        offset += 12 + length
    if header is None:
        raise TerrainError(f"{Path(path).name} has no PNG header")
    width, height, depth, colour, _, _, interlace = header
    if depth != 16 or colour != 0 or interlace:
        return _read_pillow(path)
    raw = np.frombuffer(zlib.decompress(b"".join(idat)), dtype=np.uint8).reshape(height, width * 2 + 1)
    if raw[:, 0].any():                       # filtered rows: let Pillow undo the filters
        return _read_pillow(path)
    return raw[:, 1:].copy().view(">u2").reshape(height, width).astype(np.uint16)


def _read_pillow(path: Path):
    np = numpy()
    try:
        from PIL import Image
    except ImportError:
        raise TerrainError(f"{Path(path).name} needs Pillow to read (Install.ps1 -WithImages); "
                           "a 16-bit greyscale PNG or a RAW does not") from None
    with Image.open(path) as image:
        if image.mode in ("I;16", "I;16B", "I;16L", "I"):
            return np.asarray(image, dtype=np.int64).clip(0, 65535).astype(np.uint16)
        return (np.asarray(image.convert("L"), dtype=np.uint16) * 257).astype(np.uint16)


def write_raw16(path: Path, u16) -> Path:
    """Little-endian unsigned 16-bit, rows in array order (Unity's 'Windows' byte order)."""
    Path(path).write_bytes(u16.astype("<u2").tobytes())
    return Path(path)


def read_raw16(path: Path, size: int | None = None):
    """A square little-endian 16-bit RAW; the size is taken from the byte count when not given."""
    np = numpy()
    data = Path(path).read_bytes()
    if size is None:
        side = int(round((len(data) / 2) ** 0.5))
        if side * side * 2 != len(data):
            raise TerrainError(f"{Path(path).name} has {len(data)} bytes, not a square 16-bit RAW; set raw_size")
        size = side
    if len(data) != size * size * 2:
        raise TerrainError(f"{Path(path).name} has {len(data)} bytes; a {size} x {size} 16-bit RAW has {size * size * 2}")
    return np.frombuffer(data, dtype="<u2").reshape(size, size).astype(np.uint16)


def unreal_scale(size: int, size_m: float, height_m: float) -> dict:
    """Landscape scale values: X/Y = centimetres per quad (100 = 1 m), Z so the 16-bit range spans height_m
    (Unreal maps the full 16-bit range to 512 x Z-scale centimetres)."""
    xy = round(size_m * 100.0 / (size - 1), 4)
    return {"x": xy, "y": xy, "z": round(height_m * 100.0 / 512.0, 4)}


# --- engine helpers ----------------------------------------------------------

def unity_importer(name: str, size: int, size_m: float, height_m: float) -> str:
    """Editor C# that builds a Unity terrain from <name>-height.raw and <name>-splat.raw.

    Unity's docs do not say which RAW row Import Raw puts at z = 0, so this script places
    every row itself: row r of the files is heights[r, x] (terrain-local +Z)."""
    ident = "".join(ch if ch.isalnum() else "_" for ch in name)
    colours = ",\n        ".join(f"new Color({r:.2f}f, {g:.2f}f, {b:.2f}f)" for r, g, b in LAYER_COLOURS.values())
    layers = ", ".join(f'"{layer}"' for layer in LAYERS)
    return f"""// AssetForge terrain importer for Unity 6, generated for "{name}".
// Copy the output folder to Assets/AssetForge/{name}/ (this script goes in an Editor
// folder under it), then run Tools > AssetForge > Import {name}. Replace the flat colour
// layers with real Terrain Layers afterwards; their order is {", ".join(LAYERS)}.
#if UNITY_EDITOR
using System.IO;
using UnityEditor;
using UnityEngine;

public static class AssetForgeTerrain_{ident}
{{
    const string TerrainName = "{name}";
    const string Folder = "Assets/AssetForge/{name}";
    const int Resolution = {size};
    const float SizeM = {size_m:g}f;
    const float HeightM = {height_m:g}f;
    static readonly string[] LayerNames = {{ {layers} }};
    static readonly Color[] LayerColours = {{
        {colours}
    }};

    [MenuItem("Tools/AssetForge/Import " + TerrainName)]
    public static void Import()
    {{
        string root = Path.Combine(Directory.GetCurrentDirectory(), Folder);
        byte[] raw = File.ReadAllBytes(Path.Combine(root, TerrainName + "-height.raw"));
        if (raw.Length != Resolution * Resolution * 2)
        {{
            Debug.LogError(TerrainName + "-height.raw has " + raw.Length + " bytes; expected " + (Resolution * Resolution * 2));
            return;
        }}
        var heights = new float[Resolution, Resolution];
        for (int z = 0; z < Resolution; z++)
            for (int x = 0; x < Resolution; x++)
            {{
                int i = (z * Resolution + x) * 2;
                heights[z, x] = (raw[i] | (raw[i + 1] << 8)) / 65535f;
            }}

        var data = new TerrainData();
        data.heightmapResolution = Resolution;
        data.size = new Vector3(SizeM, HeightM, SizeM);
        data.SetHeights(0, 0, heights);

        var layers = new TerrainLayer[LayerNames.Length];
        for (int l = 0; l < LayerNames.Length; l++)
        {{
            var texture = new Texture2D(4, 4, TextureFormat.RGBA32, false);
            var pixels = new Color[16];
            for (int p = 0; p < pixels.Length; p++) pixels[p] = LayerColours[l];
            texture.SetPixels(pixels);
            texture.Apply();
            AssetDatabase.CreateAsset(texture, Folder + "/" + TerrainName + "-" + LayerNames[l] + "-colour.asset");
            var layer = new TerrainLayer {{ diffuseTexture = texture, tileSize = new Vector2(10f, 10f) }};
            AssetDatabase.CreateAsset(layer, Folder + "/" + TerrainName + "-" + LayerNames[l] + ".terrainlayer");
            layers[l] = layer;
        }}
        data.terrainLayers = layers;

        byte[] splat = File.ReadAllBytes(Path.Combine(root, TerrainName + "-splat.raw"));
        if (splat.Length != Resolution * Resolution * 4)
        {{
            Debug.LogError(TerrainName + "-splat.raw has " + splat.Length + " bytes; expected " + (Resolution * Resolution * 4));
            return;
        }}
        int alphaRes = Mathf.Clamp(Mathf.ClosestPowerOfTwo(Resolution - 1), 16, 4096);
        data.alphamapResolution = alphaRes;
        var alphas = new float[alphaRes, alphaRes, LayerNames.Length];
        for (int z = 0; z < alphaRes; z++)
            for (int x = 0; x < alphaRes; x++)
            {{
                int sz = Mathf.RoundToInt(z * (Resolution - 1) / (float)(alphaRes - 1));
                int sx = Mathf.RoundToInt(x * (Resolution - 1) / (float)(alphaRes - 1));
                int i = (sz * Resolution + sx) * 4;
                for (int l = 0; l < LayerNames.Length; l++) alphas[z, x, l] = splat[i + l] / 255f;
            }}
        data.SetAlphamaps(0, 0, alphas);

        AssetDatabase.CreateAsset(data, Folder + "/" + TerrainName + ".asset");
        GameObject terrain = Terrain.CreateTerrainGameObject(data);
        terrain.name = TerrainName;
        AssetDatabase.SaveAssets();
        Selection.activeGameObject = terrain;
        Debug.Log("AssetForge: " + TerrainName + " imported (" + Resolution + " px, " + SizeM + " x " + HeightM + " m)");
    }}
}}
#endif
"""


def terrain3d_scene(folder: str, region_size: int, spacing: float) -> str:
    """A Terrain3D scene that loads the region files from res://<folder>/data.

    data_directory is written last on purpose: Terrain3D 1.1.0 loads the regions when it is
    set, and a region_size or vertex_spacing set after that crashes the engine."""
    return ("[gd_scene format=3]\n\n"
            '[node name="Terrain3D" type="Terrain3D"]\n'
            f"region_size = {region_size}\n"
            f"vertex_spacing = {spacing!r}\n"
            f'data_directory = "res://{folder}/data"\n')
