"""Look at a file or folder before any project exists and say what to do with it.

`probe` is the routing step: it reads the source, reports the facts that decide
a pipeline (format, size, triangle count, rig, texture sizes) and names the
recipes that fit. It writes nothing and needs no project.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import assetspec, audio, exporters, images, providers, sprites, texture
from .adapters import CONVERTIBLE, IMPORTER_CAVEATS
from .glb import GlbError, inspect_glb, validate_glb
from .util import human_bytes

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tga", ".dds"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}
MOTION_SUFFIXES = {".bvh"}
CHANNEL_WORDS = {
    "occlusion": ("ao", "occlusion", "ambientocclusion"),
    "roughness": ("rough", "roughness"),
    "metallic": ("metal", "metallic", "metalness"),
}
MAX_LISTED = 40
MAX_WALK = 5000


def classify(path: Path) -> str:
    if path.is_dir():
        return "directory"
    suffix = path.suffix.lower()
    if suffix == ".glb":
        return "glb"
    if suffix in CONVERTIBLE:
        return "mesh"
    if suffix in IMAGE_SUFFIXES:
        return "image"
    if suffix in audio.AUDIO_SUFFIXES:
        return "audio"
    if suffix in VIDEO_SUFFIXES:
        return "video"
    if suffix in MOTION_SUFFIXES:
        return "motion"
    if suffix == ".json" and _sculpt_document(path) is not None:
        return "sculpt"
    if suffix == ".md" and assetspec.read(path):
        return "asset-list"
    return "unknown"


def _sculpt_document(path: Path) -> dict | None:
    """An sdf-sculpt document: a JSON object with a `root` node (read only when small)."""
    try:
        if path.stat().st_size > 2_000_000:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("root"), dict) else None


def _count_nodes(node) -> int:
    if isinstance(node, dict):
        return sum(1 + _count_nodes(value) for value in node.values() if isinstance(value, (dict, list)))
    if isinstance(node, list):
        return sum(_count_nodes(item) for item in node)
    return 0


def _probe_sculpt(path: Path) -> dict:
    data = _sculpt_document(path) or {}
    hollow = data.get("hollow") if isinstance(data.get("hollow"), dict) else None
    facts = {"bytes": path.stat().st_size, "format": ".json", "name": data.get("name"),
             "voxel": data.get("voxel", 0.002), "nodes": _count_nodes(data.get("root")),
             "hollow": hollow}
    findings = []
    if hollow is not None and "open_below" not in hollow:
        findings.append({"status": "WARNING", "detail": "hollow with no open_below: the cavity is sealed, which a "
                                                        "printer cannot drain (PRINT-VOIDS will fail)"})
    recommend = [
        _step("sdf-sculpt", "an SDF sculpt document: preview it at 4 mm voxels first (seconds)",
              f"assetforge run sdf-sculpt --input {_quote(path)} --set voxel=0.004"),
        _step("sdf-sculpt", "then the final mesh at the document's voxel, with STL, GLB and clay previews",
              f"assetforge run sdf-sculpt --input {_quote(path)}"),
    ]
    return {"facts": facts, "findings": findings, "recommend": recommend}


def _channel(name: str) -> str | None:
    words = set(re.split(r"[^a-z0-9]+", name.lower()))
    for channel, keys in CHANNEL_WORDS.items():
        if words & set(keys):
            return channel
    return None


def _quote(path: Path) -> str:
    return f'"{path}"'


def _step(recipe: str, reason: str, command: str) -> dict:
    return {"recipe": recipe, "reason": reason, "command": command}


def _budget_fit(stats: dict, project=None) -> list[dict]:
    """How the mesh sits against every export profile's budgets, the project's own included."""
    fits = []
    for name, profile in sorted(exporters.profiles(project).items()):
        budgets = profile.get("budgets") or {}
        over = []
        for key, value in (("triangles", stats["triangles"]), ("vertices", stats["vertices"]),
                           ("textures", stats["images"]), ("texture_size", stats["max_texture_size"]),
                           ("mesh_triangles", stats["max_mesh_triangles"])):
            limit = budgets.get(key)
            if limit and value > limit:
                over.append(f"{key} {value} > {limit}")
        fits.append({"target": name, "fits": not over, "over": over})
    return fits


# A GLB at least this wide and deep (metres) and flatter than wide is treated as a level.
LEVEL_SPAN = 8.0


def _probe_glb(path: Path, project=None) -> dict:
    try:
        stats = inspect_glb(path)
    except (GlbError, OSError) as exc:
        return {"facts": {}, "findings": [{"status": "FAIL", "detail": str(exc)}], "recommend": []}
    report = validate_glb(path)
    findings = [
        {"id": item["id"], "status": item["status"], "detail": item["detail"]}
        for item in report["checks"]
        if item["status"] in ("FAIL", "WARNING")
    ]
    fits = _budget_fit(stats, project)
    facts = {
        "bytes": stats["bytes"],
        "triangles": stats["triangles"],
        "vertices": stats["vertices"],
        "meshes": stats["meshes"],
        "materials": stats["materials"],
        "textures": stats["images"],
        "max_texture_size": stats["max_texture_size"],
        "uv_sets": stats["uv_sets"],
        "skins": stats["skins"],
        "max_joints": stats["rig"]["max_joints"],
        "animations": stats["animations"],
        "animation_seconds": stats["rig"]["animation_seconds"],
        "bbox_size": (stats["bbox"] or {}).get("size"),
        "scene_size": (stats.get("scene_bbox") or {}).get("size"),
        "validation": report["status"],
        "budget_fit": fits,
    }
    recommend = []
    over = [f"{item['target']} ({', '.join(item['over'])})" for item in fits if item["over"]]
    if over:
        recommend.append(_step("mesh-gameready", f"over the published limit of {'; '.join(over)}; other engines set none, "
                                                 "there use --set tris=<your budget> or leave it",
                               f"assetforge run mesh-gameready --input {_quote(path)}"))
    recommend.append(_step("glb-optimize", "weld and prune without changing the look or the triangle count",
                           f"assetforge run glb-optimize --input {_quote(path)}"))
    recommend.append(_step("glb-web", "for a web page: meshopt geometry and KTX2 textures, usually several times smaller (engines keep the glb-optimize output)",
                           f"assetforge run glb-web --input {_quote(path)}"))
    recommend.append(_step("glb-inspect", "record the file as an asset with a validation report",
                           f"assetforge run glb-inspect --input {_quote(path)}"))
    if stats["skins"]:
        recommend.append(_step("motion-retarget", "a rigged character: put a BVH clip on it (motion-generate makes one from words)",
                               f"assetforge run motion-retarget --input target={_quote(path)} --input bvh=<clip.bvh>"))
        recommend.append(_step("mesh-jiggle", "a rigged character: baked secondary motion (jiggle bones) for chest, hair or skirt",
                               f"assetforge run mesh-jiggle --input {_quote(path)} --set regions=chest"))
        recommend.append(_step("mesh-lattice", "a rigged character: reshape a body region with a lattice cage",
                               f"assetforge run mesh-lattice --input {_quote(path)} --set region=hourglass"))
    size = (stats.get("scene_bbox") or stats["bbox"] or {}).get("size") or []
    if len(size) == 3 and not stats["skins"] and min(size[0], size[2]) >= LEVEL_SPAN and size[1] < max(size[0], size[2]):
        recommend.append(_step("navmesh-check", f"level-sized ({size[0]:.0f} x {size[2]:.0f} m): bake a navmesh in Godot and check it "
                                                "is connected (add --set spawns=x,y,z;...)",
                               f"assetforge run navmesh-check --input {_quote(path)}"))
    moving = f", {stats['animations']} animation(s) included" if stats["animations"] else ""
    recommend.append(_step("sprite-render", f"for a 2D game: render it as sprites in 8 facings at the game's camera angle{moving}",
                           f"assetforge run sprite-render --input {_quote(path)}"))
    recommend.append(_step("blender-clay-sheet", "judge the form: clay renders from several views on one sheet (add --input reference=<picture>)",
                           f"assetforge run blender-clay-sheet --input {_quote(path)}"))
    return {"facts": facts, "findings": findings, "recommend": recommend}


def _probe_mesh(path: Path) -> dict:
    siblings = sorted(
        item.name for item in path.parent.iterdir()
        if item.is_file() and item != path and (item.stem == path.stem or item.suffix.lower() in IMAGE_SUFFIXES | {".mtl", ".bin"})
    )[:MAX_LISTED]
    facts = {"bytes": path.stat().st_size, "format": path.suffix.lower(), "beside_it": siblings}
    reason = f"{path.suffix.lower()} is read through Blender; convert to GLB first, then probe the GLB"
    findings = []
    caveat = IMPORTER_CAVEATS.get(path.suffix.lower())
    if caveat:
        reason += f" (caveat: {caveat})"
        findings.append({"status": "WARNING", "detail": caveat})
    recommend = [_step("mesh-convert", reason, f"assetforge run mesh-convert --input {_quote(path)}")]
    if path.suffix.lower() in (".stl", ".obj", ".ply", ".blend"):
        recommend.append(_step("print-qa", "for 3D printing: watertight, sealed voids, inverted parts, islands and wall holes, no triangle cap",
                               f"assetforge run print-qa --input {_quote(path)}"))
    if path.suffix.lower() == ".blend":
        recommend.append(_step("blender-flatten", "procedural materials export as white: give them flat values for a GLB (the .blend is not saved)",
                               f"assetforge run blender-flatten --input {_quote(path)}"))
        recommend.append(_step("blender-clay-sheet", "judge the form: clay renders from several views on one sheet",
                               f"assetforge run blender-clay-sheet --input {_quote(path)}"))
        recommend.append(_step("mesh-lattice",
                               "a Blender scene: reshape a rigged character with a lattice cage (region=hips|thighs|chest|waist|belly|glutes|hourglass), cage stays live in the saved copy",
                               f"assetforge run mesh-lattice --input {_quote(path)} --set region=hourglass"))
        recommend.append(_step("mesh-jiggle",
                               "a Blender scene: add baked secondary motion (secondary bones + spring keys from the existing animation, no addon at runtime)",
                               f"assetforge run mesh-jiggle --input {_quote(path)} --set regions=chest"))
        recommend.append(_step("motion-retarget",
                               "a rigged Blender character: put a BVH clip on it and export an animated GLB",
                               f"assetforge run motion-retarget --input target={_quote(path)} --input bvh=<clip.bvh>"))
    return {"facts": facts, "findings": findings, "recommend": recommend}


def _probe_image(path: Path) -> dict:
    try:
        info = images.inspect_image(path)
    except images.ImageError as exc:
        return {"facts": {"bytes": path.stat().st_size}, "findings": [{"status": "FAIL", "detail": str(exc)}], "recommend": []}
    facts = {key: info[key] for key in ("bytes", "format", "mode", "width", "height", "has_alpha", "frames")}
    findings = []
    power_of_two = all(value and value & (value - 1) == 0 for value in (info["width"], info["height"]))
    facts["power_of_two"] = power_of_two
    if not power_of_two:
        findings.append({"status": "WARNING", "detail": f"{info['width']}x{info['height']} is not a power of two; some engines resample or refuse mipmaps"})
    heightmap = _heightmap(path, info)
    if heightmap:
        facts["looks_like"] = heightmap
        return {"facts": facts, "findings": findings, "recommend": [_step(
            "terrain-generate", f"{heightmap}: finish it as a terrain (splat, normal map, preview, engine files)",
            f"assetforge run terrain-generate --input heightmap={_quote(path)} --set target=unreal|unity|godot|generic")]}
    channel = _channel(path.stem)
    recommend = [_step("image-prep", "resize, re-encode (png, jpeg, webp, tga, dds) and write a thumbnail",
                       f"assetforge run image-prep --input {_quote(path)}")]
    if channel:
        facts["looks_like"] = channel
        recommend.append(_step("texture-pack", f"the name reads as a {channel} map; pack it with the other two into one ORM texture",
                               "assetforge run texture-pack --input occlusion=<ao> --input roughness=<rough> --input metallic=<metal>"))
        return {"facts": facts, "findings": findings, "recommend": recommend}
    try:
        recommend += _image_routes(path, info, facts)
    except images.ImageError:
        pass
    if info["height"] > info["width"] or re.search(r"(?:^|[-_ ])(?:portrait|front|face)(?:$|[-_ ])", path.stem, re.I):
        recommend.append(_step("character-generate", "WIP optional route: if this is a front portrait, try the experimental CharBaby character fit",
                               f"assetforge run character-generate --input front={_quote(path)}"))
    recommend.append(_step("image-edit", "rework it by prompt at its own size (comfy-forge, GPU); a mask= limits where it changes",
                           f'assetforge run image-edit --input {_quote(path)} --set "prompt=..."'))
    return {"facts": facts, "findings": findings, "recommend": recommend}


def _heightmap(path: Path, info: dict) -> str:
    """A square greyscale picture that is 16-bit, or named like a heightmap."""
    if info["width"] != info["height"] or info["width"] < 33:
        return ""
    if info["mode"] in ("I;16", "I;16B", "I;16L", "I"):
        return "16-bit greyscale heightmap"
    words = path.stem.lower().replace("-", "_").split("_")
    if info["mode"] == "L" and any(word in ("height", "heightmap", "terrain", "elevation", "dem") for word in words):
        return "8-bit greyscale heightmap (16-bit avoids stair-steps)"
    return ""


def _image_routes(path: Path, info: dict, facts: dict) -> list[dict]:
    """What the picture looks like it is for: a sprite on a plain background,
    a sprite that is already cut out, or a surface texture."""
    if info["width"] < 8 or info["height"] < 8 or max(info["width"], info["height"]) > texture.MAX_SIDE:
        return []
    image = images.open_image(path)
    quoted = _quote(path)
    routes = []
    if sprites._already_cut(image.convert("RGBA")):
        facts["looks_like"] = "sprite (transparent background)"
        routes.append(_step("pixel-art", "a cut-out sprite: scale it down onto a palette for a pixel-art game",
                            f"assetforge run pixel-art --input {quoted} --set size=64 --set palette=pico8"))
        routes.append(_step("sprite-slice", "if it is a sheet of several sprites, cut it into frames",
                            f"assetforge run sprite-slice --input {quoted} --set mode=auto"))
        return routes
    _, share = sprites._border_color(image)
    facts["flat_border"] = round(share, 3)
    if share >= 0.9:
        facts["looks_like"] = "subject on a plain background"
        routes.append(_step("image-cutout", f"{share:.0%} of the border is one colour: make that background transparent and trim to the subject",
                            f"assetforge run image-cutout --input {quoted}"))
        routes.append(_step("comfy-3d", "one object on a plain background: build a game-ready 3D model from it (comfy-forge 0.11.0 or later, GPU)",
                            f"assetforge run comfy-3d --input {quoted}"))
        routes.append(_step("image-lattice", "a subject on a plain background: reshape it (hips, thighs, chest, waist) through a 2D lattice cage with a before/after comparison",
                            f"assetforge run image-lattice --input {quoted}"))
        return routes
    seam = texture.seam_report(image)
    facts["looks_like"] = "surface texture"
    facts["tiles"] = seam["status"]
    facts["seam_ratio"] = seam["worst_ratio"]
    if seam["status"] != "PASS":
        routes.append(_step("texture-tileable", f"it does not repeat cleanly (seam ratio {seam['worst_ratio']}); make it seamless first",
                            f"assetforge run texture-tileable --input {quoted}"))
    routes.append(_step("texture-pbr", "make the material maps (normal, height, roughness, occlusion, ORM) from this colour map",
                        f"assetforge run texture-pbr --input {quoted}"))
    return routes


def _probe_audio(path: Path) -> dict:
    facts: dict = {"bytes": path.stat().st_size}
    findings = []
    ffmpeg = providers.get("ffmpeg").get("path")
    if not ffmpeg:
        findings.append({"status": "WARNING", "detail": "ffmpeg is not available; the file was not decoded"})
    else:
        try:
            checks, info = audio.checks(ffmpeg, path)
        except audio.AudioError as exc:
            return {"facts": facts, "findings": [{"status": "FAIL", "detail": str(exc)}], "recommend": []}
        facts.update({key: info.get(key) for key in ("codec", "sample_rate", "channels", "seconds", "lufs", "true_peak")})
        findings = [{"id": item["id"], "status": item["status"], "detail": item["detail"]} for item in checks if item["status"] in ("FAIL", "WARNING")]
    recommend = [_step("audio-process", "trim edge silence, level and encode (ogg by default)",
                       f"assetforge run audio-process --input {_quote(path)}")]
    if (facts.get("seconds") or 0) >= 8:  # long enough to be music; whoever made it knows better
        recommend += [
            _step("audio-music-edit", "if it is music: close it into a seamless loop",
                  f'assetforge run audio-music-edit --input {_quote(path)} --set task=loop --set "tags=<genre, mood, instruments>"'),
            _step("audio-music-edit", "if it is music: make one stretch anew (seconds); also extend, cover, extract, lego, complete",
                  f'assetforge run audio-music-edit --input {_quote(path)} --set start=<s> --set end=<s> --set "tags=<genre, mood, instruments>"')]
    return {"facts": facts, "findings": findings, "recommend": recommend}


def _probe_asset_list(path: Path) -> dict:
    """A written list of wanted assets: the recipe and params for each one that is still open."""
    items = assetspec.read(path) or []
    wanted = assetspec.open_items(items)
    recommend = []
    for item in wanted:
        way = assetspec.route(item)
        text = next(key for key in ("prompt", "tags", "text") if key in way["set"])
        recommend.append({**_step(way["recipe"], f"{item['id']} {item['name']} ({item['fields'].get('category') or 'no category'})",
                                  f"assetforge run {way['recipe']} --set \"{text}=<set.{text}>\" --set name={way['set']['name']}"),
                          **{key: way[key] for key in ("set", "then") if key in way}})
    return {"facts": {"bytes": path.stat().st_size, "assets": len(items), "open": len(wanted)}, "findings": [], "recommend": recommend}


def _probe_motion(path: Path) -> dict:
    """A BVH clip: joints, frames and frame rate from its text header."""
    facts: dict = {"bytes": path.stat().st_size}
    joints, frames, frame_time, root = [], None, None, None
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                words = line.split()
                if not words:
                    continue
                if words[0] in ("ROOT", "JOINT") and len(words) > 1:
                    joints.append(words[1])
                    root = root or words[1]
                elif words[0] == "Frames:" and len(words) > 1:
                    frames = int(float(words[1]))
                elif words[:2] == ["Frame", "Time:"] and len(words) > 2:
                    frame_time = float(words[2])
                    break
    except (OSError, ValueError) as exc:
        return {"facts": facts, "findings": [{"status": "FAIL", "detail": f"not a readable BVH: {exc}"}], "recommend": []}
    if not joints or frames is None:
        return {"facts": facts, "findings": [{"status": "FAIL", "detail": "no HIERARCHY joints or MOTION frames found"}],
                "recommend": []}
    facts.update({"joints": len(joints), "root": root, "frames": frames})
    if frame_time:
        facts["fps"] = round(1.0 / frame_time, 3)
        facts["seconds"] = round(frames * frame_time, 3)
    if "LeftShin" in joints or "Neck2" in joints:
        facts["looks_like"] = "SOMA skeleton (Kimodo)"
    recommend = [_step("motion-retarget", "put this clip on your rigged character and export an animated GLB",
                       f"assetforge run motion-retarget --input target=<character.blend|.glb> --input bvh={_quote(path)}")]
    if {"Hips", "LeftLeg", "LeftShin"} <= {name.rsplit(":", 1)[-1] for name in joints}:  # MotionBricks reads the SOMA skeleton
        recommend += [
            _step("motion-inbetween", "close it into a seamless loop", f"assetforge run motion-inbetween --input {_quote(path)}"),
            _step("motion-inbetween", "join it to another clip with a generated transition",
                  f"assetforge run motion-inbetween --input {_quote(path)} --input to=<next.bvh>"),
            _step("motion-inbetween", "walk this gait along a path on the ground (metres)",
                  f'assetforge run motion-inbetween --input {_quote(path)} --set "path=0,0 0,3 3,3"')]
    return {"facts": facts, "findings": [], "recommend": recommend}


def _probe_video(path: Path) -> dict:
    quoted = _quote(path)
    recommend = [
        _step("video info", "size, frame rate, duration and codec", f"assetforge video info {quoted} --json"),
        _step("video frames", "evenly spaced frames as PNG, then sprite-atlas packs them",
              f"assetforge video frames {quoted} frames --count 16"),
        _step("video loop", "a seamless loop: the tail crossfades into the head", f"assetforge video loop {quoted} loop.mp4"),
    ]
    return {"facts": {"bytes": path.stat().st_size, "format": path.suffix.lower()}, "findings": [], "recommend": recommend}


def _walk_files(root: Path):
    """Files under root, lazily: a folder's own files (sorted), then each
    subfolder in name order. Linked folders are not followed. The caller stops
    at MAX_WALK, so a huge tree is never listed whole."""
    pending = [Path(root)]
    while pending:
        folder = pending.pop()
        try:
            entries = sorted(os.scandir(folder), key=lambda entry: entry.name)
        except OSError:
            continue
        folders = []
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    folders.append(Path(entry.path))
                elif entry.is_file():
                    yield Path(entry.path)
            except OSError:
                continue
        pending.extend(reversed(folders))  # depth-first, in name order


def _probe_directory(path: Path) -> dict:
    counts: dict[str, int] = {}
    listed: dict[str, list[str]] = {"glb": [], "mesh": [], "image": [], "audio": []}
    channels: dict[str, str] = {}
    total = 0
    truncated = False
    for item in _walk_files(path):
        if total >= MAX_WALK:
            truncated = True
            break
        total += 1
        kind = classify(item)
        counts[kind] = counts.get(kind, 0) + 1
        if kind in listed and len(listed[kind]) < MAX_LISTED:
            listed[kind].append(item.relative_to(path).as_posix())
        if kind == "image":
            channel = _channel(item.stem)
            if channel and channel not in channels:
                channels[channel] = str(item)
    top_images = [item for item in sorted(path.iterdir()) if item.is_file() and classify(item) == "image"]
    facts = {"files": total, "by_kind": counts, "listed": {key: value for key, value in listed.items() if value}}
    findings = []
    if truncated:
        findings.append({"status": "WARNING", "detail": f"stopped after {MAX_WALK} files; counts are a lower bound"})
    recommend = []
    for name in listed["glb"][:5]:
        recommend.append(_step("probe", "look at this GLB", f"assetforge probe {_quote(path / name)}"))
    for name in listed["mesh"][:5]:
        caveat = IMPORTER_CAVEATS.get(Path(name).suffix.lower())
        recommend.append(_step("mesh-convert", "convert to GLB" + (f" (caveat: {caveat})" if caveat else ""),
                               f"assetforge run mesh-convert --input {_quote(path / name)}"))
    if len(channels) == 3:
        args = " ".join(f"--input {key}={_quote(Path(value))}" for key, value in sorted(channels.items()))
        recommend.append(_step("texture-pack", "an occlusion, a roughness and a metallic map are all present",
                               f"assetforge run texture-pack {args}"))
    top_audio = [item for item in sorted(path.iterdir()) if item.is_file() and classify(item) == "audio"]
    if top_audio:
        recommend.append(_step("audio-process", f"{len(top_audio)} audio file(s) sit directly in this folder; finish them all",
                               f"assetforge run audio-process --input {_quote(path)}"))
    if len(top_images) >= 2 and not channels:
        recommend.append(_step("sprite-atlas", f"{len(top_images)} images sit directly in this folder",
                               f"assetforge run sprite-atlas --input {_quote(path)}"))
    return {"facts": facts, "findings": findings, "recommend": recommend}


def probe(path: Path, project=None) -> dict:
    path = Path(path).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(str(path))
    kind = classify(path)
    handler = {"glb": _probe_glb, "mesh": _probe_mesh, "image": _probe_image, "audio": _probe_audio,
               "video": _probe_video, "motion": _probe_motion, "sculpt": _probe_sculpt, "asset-list": _probe_asset_list,
               "directory": _probe_directory}.get(kind)
    if handler is None:
        body = {
            "facts": {"bytes": path.stat().st_size},
            "findings": [{"status": "WARNING", "detail": f"{path.suffix or 'this file'} is not an image, mesh, audio, video, BVH, sculpt-document or asset-spec format AssetForge reads"}],
            "recommend": [],
        }
    else:
        body = handler(path, project) if kind == "glb" else handler(path)
    return {"schema": 1, "path": str(path), "kind": kind, **body}


def render(report: dict) -> str:
    lines = [f"{report['kind']}  {report['path']}"]
    for key, value in report["facts"].items():
        if key == "budget_fit":
            for item in value:
                lines.append(f"  fits {item['target']:<8} {'yes' if item['fits'] else 'no: ' + ', '.join(item['over'])}")
        elif key == "bytes":
            lines.append(f"  size         {human_bytes(value)}")
        elif key == "listed":
            for kind, names in value.items():
                lines.append(f"  {kind:<12} " + ", ".join(names[:8]) + (" ..." if len(names) > 8 else ""))
        else:
            lines.append(f"  {key:<12} {value}")
    for item in report["findings"]:
        lines.append(f"  {item['status']:<8} {item.get('id', ''):<8} {item['detail']}")
    for item in report["recommend"]:
        lines.append(f"next: {item['command']}")
        lines.append(f"      {item['reason']}")
    return "\n".join(lines)
