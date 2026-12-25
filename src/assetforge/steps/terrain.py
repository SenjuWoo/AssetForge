"""terrain-generate: a heightfield from Godot's FastNoiseLite (or a supplied heightmap),
finished in numpy (presets, thermal erosion, slope, splat, previews) and written for
Unreal, Unity, Godot (Terrain3D) or any engine (generic)."""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from .. import adapters, terrain
from ..adapters import AdapterError
from .base import Context, ProviderMissing, RunFailed, _num_param, _provider, _worst

FALSE = ("0", "false", "no", "off")


def _text(params: dict, key: str) -> str:
    value = params.get(key)
    return "" if value is None else str(value).strip()


def _int_param(params: dict, key: str, default: int, low: int, high: int) -> int:
    raw = _text(params, key) or str(default)
    try:
        value = int(float(raw))
    except ValueError:
        raise RunFailed(f"{key} must be a whole number, got {raw!r}") from None
    if float(raw) != value or not low <= value <= high:
        raise RunFailed(f"{key} must be a whole number from {low} to {high}, got {raw}")
    return value


def _optional_metres(params: dict, key: str, default: float | None, high: float) -> float | None:
    raw = _text(params, key).lower()
    if raw in ("off", "none"):
        return None
    if not raw:
        return default
    return _num_param(params, key, 0.0, 0.0, high)


def _given(params: dict, key: str) -> bool:
    """A number parameter left at its recipe default ("", "0") counts as not given."""
    raw = _text(params, key)
    try:
        return bool(raw) and float(raw) != 0.0
    except ValueError:
        return bool(raw)


def settings(params: dict, image_size: int | None = None) -> dict:
    """Every parameter checked and resolved (preset defaults filled in). Raises RunFailed;
    the runner turns that into exit 2 before a job exists (see runner._check_params).

    image_size: the side of a supplied heightmap. It replaces `size`, its legality becomes
    the TERRAIN-SIZE check instead of an error, and erosion defaults to none."""
    target = _text(params, "target") or "generic"
    if target not in terrain.TARGETS:
        raise RunFailed(f"target must be one of {', '.join(terrain.TARGETS)}")
    preset = _text(params, "preset") or "mountains"
    if preset not in terrain.PRESETS:
        raise RunFailed(f"preset must be one of {', '.join(terrain.PRESETS)}")
    spec = terrain.PRESETS[preset]
    size = _int_param(params, "size", 0, 0, 65_536) or terrain.DEFAULT_SIZE[target]
    region_size = _int_param(params, "region_size", 256, 64, 2048)
    if image_size is not None:
        if image_size < 2:
            raise RunFailed("a heightmap needs at least 2 x 2 samples")
        size = image_size
    else:
        try:
            terrain.check_size(target, size, region_size)
        except terrain.TerrainError as exc:
            raise RunFailed(str(exc)) from None
    size_m = _num_param(params, "size_m", 0.0, 0.0, 1_000_000.0) or float(size - 1)
    height_m = _num_param(params, "height_m", 0.0, 0.0, 100_000.0) or round(spec["height"] * size_m, 3)
    exponent = _num_param(params, "exponent", 0.0, 0.0, 100.0) or spec["exponent"]
    erosion_raw = _text(params, "erosion")
    erosion = (_int_param(params, "erosion", 0, 0, 1_000_000) if erosion_raw
               else 0 if image_size is not None else int(round(spec["erosion"] * size / 1009)))
    snow = _optional_metres(params, "snow_height", spec["snow"] * height_m if spec["snow"] else None, 100_000.0)
    sand = _optional_metres(params, "sand_height", spec["sand"] * height_m if spec["sand"] else None, 100_000.0)
    custom = {}
    for key, table in (("noise", terrain.NOISES), ("fractal", terrain.FRACTALS)):
        if _text(params, key):
            if _text(params, key) not in table:
                raise RunFailed(f"{key} must be one of {', '.join(table)}")
            custom[key] = _text(params, key)
    for key, low, high in (("frequency", 0.0, 1e6), ("lacunarity", 1.0, 100.0), ("gain", 0.0, 1.0), ("warp", 0.0, 1e6)):
        if _text(params, key):
            custom[key] = _num_param(params, key, 0.0, low, high)
    if _text(params, "octaves"):
        custom["octaves"] = _int_param(params, "octaves", 5, 1, 32)
    if custom and preset != "custom":
        raise RunFailed(f"{', '.join(sorted(custom))} shape the noise of preset custom only; "
                        "add --set preset=custom, or drop them")
    folder = _text(params, "godot_folder") or "terrain"
    if not folder.replace("_", "").replace("-", "").isalnum():
        raise RunFailed("godot_folder must be letters, digits, - and _ (it becomes res://<godot_folder>)")
    seed = _int_param(params, "seed", 1, -2_147_483_648, 2_147_483_647)
    name = _text(params, "name") or f"terrain-{preset}-{seed}"
    if not name.replace("-", "").replace("_", "").isalnum():
        raise RunFailed("name must be letters, digits, - and _")
    return {
        "target": target, "preset": preset, "size": size, "region_size": region_size,
        "size_m": size_m, "height_m": height_m, "cell_m": size_m / (size - 1), "exponent": exponent,
        "erosion": erosion, "seed": seed, "name": name,
        "feature_scale": _num_param(params, "feature_scale", 1.0, 0.0001, 10_000.0),
        "slope_rock": _num_param(params, "slope_rock", 35.0, 0.0, 90.0), "snow_height": snow,
        "sand_height": sand, "custom": custom, "raw_size": _int_param(params, "raw_size", 0, 0, 65_536),
        "preview": _text(params, "preview").lower() not in FALSE, "godot_folder": folder,
        "timeout": _num_param(params, "timeout", 300.0, 10.0, 86_400.0),
    }


def _supplied(ctx: Context, cfg: dict):
    """uint16 heights from --input heightmap= (16-bit PNG, any picture Pillow reads, or RAW)."""
    path = Path(ctx.copied["heightmap"])
    try:
        if path.suffix.lower() in (".raw", ".r16"):
            heights = terrain.read_raw16(path, cfg["raw_size"] or None)
        else:
            heights = terrain.read_heightmap_png(path)
    except terrain.TerrainError as exc:
        raise RunFailed(str(exc)) from None
    except OSError as exc:
        raise RunFailed(f"cannot read {path.name}: {exc}") from None
    if heights.ndim != 2 or heights.shape[0] != heights.shape[1]:
        raise RunFailed(f"{path.name} is {heights.shape[1]} x {heights.shape[0]}; a heightmap must be square")
    return heights


def _write_outputs(ctx: Context, cfg: dict, name: str, unit, u16, splat) -> dict:
    """The per-target files; returns {label: path}."""
    np = terrain.numpy()
    out = ctx.asset.path("outputs")
    out.mkdir(parents=True, exist_ok=True)
    files = {"heightmap 16-bit PNG": terrain.write_png(out / f"{name}-height.png", u16, bit_depth=16),
             "heightmap 16-bit RAW": terrain.write_raw16(out / f"{name}-height.raw", u16),
             "splat RGBA (grass, rock, snow, sand)": terrain.write_png(out / f"{name}-splat.png", splat),
             "normal map": terrain.write_png(out / f"{name}-normal.png",
                                             terrain.normal_map(unit, cfg["height_m"], cfg["cell_m"]))}
    if cfg["target"] == "unreal":
        for index, layer in enumerate(terrain.LAYERS):
            files[f"Unreal weightmap {layer}"] = terrain.write_png(out / f"{name}-weight-{layer}.png",
                                                                   np.ascontiguousarray(splat[..., index]))
    if cfg["target"] == "unity":
        splat_raw = out / f"{name}-splat.raw"
        splat_raw.write_bytes(np.ascontiguousarray(splat).tobytes())
        files["splat RAW (4 bytes a sample)"] = splat_raw
        editor = out / "Editor"
        editor.mkdir(exist_ok=True)
        script = editor / f"AssetForgeTerrain_{''.join(ch if ch.isalnum() else '_' for ch in name)}.cs"
        script.write_text(terrain.unity_importer(name, cfg["size"], cfg["size_m"], cfg["height_m"]), encoding="utf-8")
        files["Unity editor importer"] = script
    return files


def import_notes(cfg: dict, name: str, files: dict, extra: dict) -> str:
    """IMPORT.md: what to do with the files in the chosen engine, with the numbers."""
    size, size_m, height_m = cfg["size"], cfg["size_m"], cfg["height_m"]
    layers = ", ".join(f"{index} {layer}" for index, layer in enumerate(terrain.LAYERS))
    lines = [f"# {name}: terrain for {cfg['target']}", "",
             f"{size} x {size} samples over {size_m:g} x {size_m:g} m ({cfg['cell_m']:.4g} m a sample), "
             f"heights 0-{height_m:g} m (16-bit: 0 = 0 m, 65535 = {height_m:g} m). Preset {cfg['preset']}, "
             f"seed {cfg['seed']}. Splat layers in order: {layers}.", "",
             "Rows run along +Z (the first row is the -Z edge, the top of every picture); columns along +X.", ""]
    target = cfg["target"]
    if target == "unreal":
        scale = terrain.unreal_scale(size, size_m, height_m)
        lines += ["## Unreal Engine (Landscape)", "",
                  "1. Landscape mode > Manage > Import from File: pick `" + f"{name}-height.png" + "` (16-bit).",
                  f"2. Scale X {scale['x']}, Y {scale['y']}, Z {scale['z']} (the Landscape's scale values; X/Y 100 = 1 m a quad, Z makes the 16-bit range span "
                  f"{height_m:g} m). Unreal puts 16-bit 32768 at the actor's Z, so set Location Z to "
                  f"{height_m * 50:g} cm for the lowest point to sit at 0.",
                  "3. Add one Landscape layer per weightmap (`" + f"{name}-weight-<layer>.png" + "`, 8-bit, "
                  "same resolution) in the material's layer blend and import each into its layer.",
                  "", "Which image corner Unreal places at the landscape's minimum X/Y is not stated in Epic's docs: "
                  "check the first import against the preview picture (TERRAIN-ENGINE is NOT_TESTED).", ""]
    elif target == "unity":
        lines += ["## Unity 6 (Terrain)", "",
                  f"1. Copy this folder to `Assets/AssetForge/{name}/` (the `Editor` subfolder with it).",
                  f"2. Run Tools > AssetForge > Import {name}. The script reads `{name}-height.raw` and "
                  f"`{name}-splat.raw`, sets {size} px, {size_m:g} x {height_m:g} x {size_m:g} m and four "
                  "flat-colour Terrain Layers; replace their textures with real ones.",
                  "", "The script places each RAW row itself (row = +Z), so it does not depend on Import Raw's "
                  "row order. It was compiled against Unity's own assemblies, not run in the editor "
                  "(TERRAIN-ENGINE is NOT_TESTED).", ""]
    elif target == "godot":
        folder = cfg["godot_folder"]
        lines += ["## Godot 4 (Terrain3D)", "",
                  f"1. Install Terrain3D {extra.get('terrain3d_version') or '1.1.0'} in the project "
                  "(`addons/terrain_3d`) and enable it.",
                  f"2. Copy the `{folder}` folder to the project root, so its scene is `res://{folder}/terrain.tscn`.",
                  f"3. Instance `res://{folder}/terrain.tscn`. Region size {cfg['region_size']}, vertex spacing "
                  f"{cfg['cell_m']:.6g} m, centred on the origin; the control map uses texture ids {layers}: "
                  "add four textures to the Terrain3D assets in that order.",
                  "", "AssetForge loaded this scene in a second Godot run and read heights and control ids back "
                  "(TERRAIN-T3D).", ""]
    else:
        lines += ["## Any engine", "", f"`{name}-height.png` (16-bit greyscale) or `{name}-height.raw` "
                  "(16-bit little-endian) with the numbers above; `" + f"{name}-splat.png` RGBA = grass, rock, "
                  "snow, sand weights summing to 255.", ""]
    lines += ["## Files", ""] + [f"- `{Path(path).name}`: {label}" for label, path in files.items()] + [""]
    return "\n".join(lines)


def _terrain3d(ctx: Context, cfg: dict, name: str, unit, splat, work: Path) -> tuple[dict, dict]:
    """Region files + scene for Terrain3D, reloaded in a second Godot process."""
    np = terrain.numpy()
    godot = _provider(ctx, "godot")
    addon = _provider(ctx, "terrain3d")
    size, region, spacing = cfg["size"], cfg["region_size"], cfg["cell_m"]
    heights_path = work / "heights.f32"
    (unit.astype(np.float64) * cfg["height_m"]).astype("<f4").tofile(heights_path)
    control = terrain.control_map(splat)
    control_path = work / "control.u32"
    control.astype("<u4").tofile(control_path)
    origin = terrain.godot_origin(size, region, spacing)
    probes = [[2, 3], [size // 2, size // 3], [size - 3, size - 5], [size // 5, size * 4 // 5],
              [size // 2 - 1, size // 2]]
    out_folder = ctx.asset.path("outputs", cfg["godot_folder"])
    try:
        result = adapters.terrain3d_build(
            godot, Path(addon["path"]), heights_path, control_path, out_folder, size=size, region_size=region,
            spacing=spacing, origin=origin, probes=probes,
            scene_text=terrain.terrain3d_scene(cfg["godot_folder"], region, spacing),
            folder=cfg["godot_folder"], timeout=cfg["timeout"])
    except AdapterError as exc:
        raise RunFailed(str(exc)) from exc
    tolerance = max(cfg["height_m"] / 65535.0 * 2, 1e-3)
    expected = []
    bad = []
    for (col, row), got_write, got_load in zip(probes, result["written"].get("probes", []),
                                               result["loaded"].get("probes", [])):
        want_h = float(unit[row, col]) * cfg["height_m"]
        want = terrain.decode_control(int(control[row, col]))
        expected.append({"at": [col, row], "height": round(want_h, 4), **want})
        for stage, got in (("import", got_write), ("reload", got_load)):
            height = got.get("height")
            if height is None or abs(float(height) - want_h) > tolerance or int(got.get("base", -1)) != want["base"]:
                bad.append(f"{stage} ({col},{row}): height {height} want {want_h:.3f}, id {got.get('base')} "
                           f"want {want['base']}")
    regions = int(result["loaded"].get("regions") or 0)
    want_regions = (size // region) ** 2
    if regions != want_regions:
        bad.append(f"{regions} region(s) reloaded, {want_regions} expected")
    if len(result["written"].get("probes", [])) != len(probes) or len(result["loaded"].get("probes", [])) != len(probes):
        bad.append("a Godot run returned fewer probe readings than were asked for")
    if result["load_errors"]:
        bad.append(f"the scene load printed {len(result['load_errors'])} ERROR line(s): {result['load_errors'][0]}")
    encoded = result["written"].get("encoded") or []
    mine = [[(i & 31) << 27, (i & 31) << 22, ((i * 60) & 255) << 14] for i in range(4)]
    if encoded and encoded != mine:
        bad.append("Terrain3DUtil's control bits differ from AssetForge's encoding")
    check = {"id": "TERRAIN-T3D", "status": "FAIL" if bad else "PASS",
             "detail": (f"Terrain3D {addon.get('version')} on Godot {result['written'].get('godot')}: "
                        f"{regions} region(s) of {region} px; 5 probe heights within {tolerance:.4g} m and "
                        "control ids match after import and after a reload of the scene in a second process")
             if not bad else "; ".join(bad[:4])}
    report = {"terrain3d_version": addon.get("version"), "godot": result["written"].get("godot"),
              "regions": regions, "region_size": region, "vertex_spacing": spacing, "origin": origin,
              "probes_expected": expected, "probes_import": result["written"].get("probes"),
              "probes_reload": result["loaded"].get("probes"), "import_ms": result["written"].get("import_ms"),
              "engine_errors": result["engine_errors"]}
    for path in sorted(out_folder.rglob("*")):
        if path.is_file():
            ctx.artifact(path, "terrain" if path.suffix == ".res" else "scene",
                         f"Terrain3D {path.relative_to(out_folder).as_posix()}", save=False)
    return check, report


def _terrain_generate(ctx: Context) -> dict:
    started = time.time()
    try:
        cfg = settings(ctx.params)
        np = terrain.numpy()
    except terrain.TerrainError as exc:
        raise RunFailed(str(exc)) from None
    name = cfg["name"]
    work = ctx.asset.path("work", "terrain")
    work.mkdir(parents=True, exist_ok=True)
    sampled = None
    seed: int | None = cfg["seed"]
    if "heightmap" in ctx.copied:
        u16_in = _supplied(ctx, cfg)
        cfg = settings(ctx.params, image_size=int(u16_in.shape[0]))
        unit = u16_in.astype(np.float32) / 65535.0
        if cfg["erosion"]:
            unit = terrain.thermal_erosion(unit, height_m=cfg["height_m"], cell_m=cfg["cell_m"],
                                           iterations=cfg["erosion"])
        seed = None
    else:
        try:
            godot = _provider(ctx, "godot")
        except ProviderMissing as exc:
            raise ProviderMissing(f"{exc}; terrain-generate samples its noise in Godot (or pass "
                                  "--input heightmap=FILE)") from None
        try:
            layers = terrain.noise_layers(cfg["preset"], seed=cfg["seed"], size_m=cfg["size_m"],
                                          feature_scale=cfg["feature_scale"], custom=cfg["custom"])
        except terrain.TerrainError as exc:
            raise RunFailed(str(exc)) from None
        try:
            sampled = adapters.godot_terrain_sample(godot, cfg["size"], cfg["cell_m"], layers, work,
                                                    timeout=cfg["timeout"])
        except AdapterError as exc:
            raise RunFailed(str(exc)) from exc
        planes = {layer: np.fromfile(path, dtype="<f4").reshape(cfg["size"], cfg["size"])
                  for layer, path in sampled["files"].items()}
        if not all(np.isfinite(plane).all() for plane in planes.values()):
            raise RunFailed("Godot returned non-finite noise samples")
        unit = terrain.compose(cfg["preset"], planes, cfg["exponent"])
        unit = terrain.thermal_erosion(unit, height_m=cfg["height_m"], cell_m=cfg["cell_m"],
                                       iterations=cfg["erosion"])
    slope = terrain.slope_degrees(unit, cfg["height_m"], cfg["cell_m"])
    splat = terrain.splat_weights(unit, slope, height_m=cfg["height_m"], slope_rock=cfg["slope_rock"],
                                  snow_height=cfg["snow_height"], sand_height=cfg["sand_height"])
    u16 = terrain.to_u16(unit)
    info = terrain.stats(unit, slope, height_m=cfg["height_m"])
    cover = terrain.coverage(splat)
    digest = terrain.height_hash(u16)
    checks = terrain.verdict(target=cfg["target"], size=cfg["size"], region_size=cfg["region_size"], info=info,
                             splat_sums_ok=bool((splat.astype(np.int32).sum(axis=-1) == 255).all()),
                             layer_cover=cover, seed=seed, digest=digest)
    files = _write_outputs(ctx, cfg, name, unit, u16, splat)
    if cfg["preview"]:
        files["preview (hillshade, top view)"] = terrain.write_png(
            ctx.asset.path("outputs", f"{name}-preview.png"), terrain.hillshade(unit, cfg["height_m"], cfg["cell_m"], splat))
    extra: dict = {}
    t3d_report = None
    if cfg["target"] == "godot":
        t3d_check, t3d_report = _terrain3d(ctx, cfg, name, unit, splat, work)
        checks.append(t3d_check)
        extra["terrain3d_version"] = t3d_report.get("terrain3d_version")
    elif cfg["target"] in ("unreal", "unity"):
        checks.append({"id": "TERRAIN-ENGINE", "status": "NOT_TESTED",
                       "detail": f"not imported into {'Unreal' if cfg['target'] == 'unreal' else 'Unity'} here; "
                                 "follow IMPORT.md and compare the result with the preview"})
    checks.append({"id": "TERRAIN-VISUAL", "status": "NOT_TESTED",
                   "detail": "open the preview picture and look" if cfg["preview"] else "preview=false: nothing to look at"})
    notes = ctx.asset.path("outputs", "IMPORT.md")
    notes.write_text(import_notes(cfg, name, files, extra), encoding="utf-8")
    for label, path in files.items():
        role = "preview" if label.startswith("preview") else "texture" if label.startswith(("splat", "normal", "Unreal")) \
            else "script" if label.startswith("Unity") else "terrain"
        record = ctx.asset.add_artifact(path, role, label, save=False)
        if label == "normal map":
            record["normal_convention"] = "opengl"
    ctx.artifact(notes, "report", "IMPORT.md", save=False)
    report = {"settings": {key: value for key, value in cfg.items() if key != "timeout"}, "name": name,
              "stats": info, "coverage": cover, "sha256_u16": digest,
              "unreal_scale": terrain.unreal_scale(cfg["size"], cfg["size_m"], cfg["height_m"])
              if cfg["target"] == "unreal" else None,
              "sampling": {key: value for key, value in (sampled or {}).items() if key not in ("files", "_returncode")},
              "terrain3d": t3d_report, "seconds": round(time.time() - started, 2)}
    ctx.report("terrain.json", json.loads(json.dumps(report, default=str)))
    ctx.asset.set_primary("terrain", Path(files["heightmap 16-bit PNG"]))
    shutil.rmtree(work, ignore_errors=True)
    ctx.outputs["terrain"] = report
    for check in checks:
        ctx.validation.append({"artifact": f"{name}-height.png", **check})
    failed = sorted({check["id"] for check in checks if check["status"] == "FAIL"})
    return {"status": _worst(check["status"] for check in checks),
            "detail": f"{cfg['size']} px {cfg['target']} terrain ({cfg['preset']}, {cfg['size_m']:g} m, relief "
                      f"{cfg['height_m']:g} m), slope p95 {info['slope_p95']} deg"
                      + (f"; FAIL: {', '.join(failed)} (see the validation list)" if failed else "")}
