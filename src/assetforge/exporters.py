"""Validation reports and engine export packaging.

Export means: copy the validated mesh, texture or audio deliverables into a target
folder, write a machine-readable record and import notes. Where the profile says
an engine reads something differently (the green of a normal map, a packed mask,
the names of collision meshes), the packaged copy is written that way; the
asset's own files never change. It never claims the asset was imported into an
engine; that check is always NOT_TESTED here.
"""

from __future__ import annotations

import contextlib
import re
import shutil
from pathlib import Path

from . import audio, images, official, providers, review, sides, texture
from .glb import _parse, collision_nodes, inspect_glb, name_collision, rewrite_json, validate_glb
from .store import Asset, Project, StoreError
from .util import PROFILE_ID, now_iso, read_json, sha256_file, write_json, write_text


class ExportError(RuntimeError):
    pass


class ExportBlocked(ExportError):
    """Export refused because validation or a budget failed (exit 5); any
    other ExportError is a usage problem (exit 2)."""


# Which way the green of a tangent-space normal map points, as people and engines name it.
GREEN = {"opengl": "green up (OpenGL, +Y)", "directx": "green down (DirectX, -Y)"}

# How an engine turns the green of a loose texture while it imports it: its name and the setting.
FLIP = {"godot": ("Godot", "**Normal Map Invert Y**", "in the Import dock"), "unity": ("Unity", "**Flip Green Channel**", "in its import settings"),
        "unreal": ("Unreal", "**Flip Green Channel**", "in the texture's details")}

# How a target takes collision meshes: named the way Godot or Unreal reads, or made into colliders by the Unity script.
COLLISION = ("godot", "unreal", "unity")


def profile_dir() -> Path:
    return Path(__file__).resolve().parent / "data" / "profiles"


def _profile(path: Path, folder: Path) -> dict:
    """One project profile. `extends` starts from a built-in one, so a project names only what differs."""
    try:
        own = read_json(path)
    except (OSError, ValueError) as exc:
        raise ExportError(f"export profile {path} is not readable JSON: {exc}") from exc
    if not isinstance(own, dict):
        raise ExportError(f"export profile {path} is not a JSON object")
    base: dict = {}
    if own.get("extends"):
        source = folder / f"{own['extends']}.json"
        if not PROFILE_ID.match(str(own["extends"])) or not source.is_file():
            raise ExportError(f"export profile {path} extends {own['extends']!r}, which is not a built-in profile")
        base = read_json(source)
    merged = {"schema": 1, "format": "glb", "budgets": {}, "notes": "", **base, **own, "id": path.stem}
    merged["title"] = own.get("title") or (f"{path.stem} ({base['title']})" if base else path.stem)
    for key in ("budgets", "audio", "gltf"):
        if isinstance(base.get(key), dict) and isinstance(own.get(key), dict):
            merged[key] = {**base[key], **own[key]}
    wrong = _profile_problem(merged)
    if wrong:
        raise ExportError(f"export profile {path}: {wrong}")
    return merged


def _profile_problem(profile: dict) -> str:
    """What a hand-written profile gets wrong, said before anything is written; "" when it is usable."""
    def limit(value) -> bool:
        return value is None or isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < float("inf")

    if profile["format"] not in ("glb", "ogg"):
        return f'format must be "glb" or "ogg", got {profile["format"]!r}'
    for key in ("title", "notes"):
        if not isinstance(profile[key], str):
            return f"{key} must be text"
    if not isinstance(profile["budgets"], dict) or not all(map(limit, profile["budgets"].values())):
        return 'budgets must be an object of numbers, e.g. {"triangles": 20000}'
    for key, known in (("normal_map", tuple(GREEN)), ("packed_mask", ("unity",)), ("collision", COLLISION)):
        if profile.get(key) is not None and profile[key] not in known:
            return f"{key} must be {' or '.join(known)}, got {profile[key]!r}"
    if not _extension_rules(profile.get("gltf")):
        return ('gltf must be an object with "reads" and "refuses", lists of extension names, and "packages", '
                'e.g. {"KHR_draco_mesh_compression": "com.unity.cloud.draco"}')
    sound = profile.get("audio")
    if sound is None:
        return ""
    if not isinstance(sound, dict):
        return 'audio must be an object, e.g. {"formats": ["ogg"], "max_seconds": 30}'
    formats = sound.get("formats")
    if formats is not None and not (isinstance(formats, list) and formats and all(isinstance(item, str) for item in formats)):
        return 'audio.formats must be a list of names, e.g. ["ogg", "wav"]'
    codecs = sound.get("codecs")
    if codecs is not None and not (isinstance(codecs, dict) and all(isinstance(item, str) for item in codecs.values())):
        return 'audio.codecs must be an object of names, e.g. {"ogg": "vorbis"}'
    bad = [key for key, value in sound.items() if key.startswith("max_") and not limit(value)]
    return f"audio.{bad[0]} must be a number" if bad else ""


def _extension_rules(rules) -> bool:
    if rules is None:
        return True
    if not isinstance(rules, dict):
        return False
    packages = rules.get("packages", {})
    lists = [rules.get("reads", []), rules.get("refuses", []), list(packages.values()) if isinstance(packages, dict) else None]
    return all(isinstance(names, list) and all(isinstance(name, str) for name in names) for names in lists)


def _project_profiles(project: Project | None) -> dict[str, Path]:
    folder = project.root / "profiles" if project is not None else None
    if folder is None or not folder.is_dir():
        return {}
    return {path.stem: path for path in sorted(folder.glob("*.json")) if PROFILE_ID.match(path.stem)}


def profile_ids(project: Project | None = None) -> list[str]:
    """Export targets: the built-in profiles and the project's own profiles/*.json (which win by name)."""
    names = [*(path.stem for path in profile_dir().glob("*.json")), *_project_profiles(project)]
    return sorted({name.lower(): name for name in names}.values())


def load_profile(profile_id: str, project: Project | None = None) -> dict:
    own = _project_profiles(project)
    if profile_id in own:
        return _profile(own[profile_id], profile_dir())
    path = profile_dir() / f"{profile_id}.json"
    if profile_id not in profile_ids(project):
        raise ExportError(f"unknown export profile {profile_id!r}; targets: {', '.join(profile_ids(project))} "
                          "(a project adds its own as profiles/<name>.json; letters, digits, . _ and - in the name)")
    return read_json(path)


def profiles(project: Project | None = None) -> dict[str, dict]:
    """Every readable target; a broken project profile is left out here and explained when it is exported to."""
    found = {}
    for name in profile_ids(project):
        with contextlib.suppress(ExportError):
            found[name] = load_profile(name, project)
    return found


def _primary_mesh(asset: Asset) -> tuple[Path, bool]:
    """Return the declared mesh deliverable. Falls back to a deterministic
    label order only for older manifests without a primary entry."""
    declared = (asset.manifest.get("primary") or {}).get("mesh")
    if declared:
        return asset.resolve_artifact(declared), True
    candidates = [item for item in asset.manifest.get("artifacts", []) if item.get("role") == "mesh"]
    for label in ("optimized", "deliverable", "source"):
        for item in candidates:
            if item.get("label") == label:
                return asset.resolve_artifact(item["path"]), False
    if candidates:
        return asset.resolve_artifact(candidates[0]["path"]), False
    raise ExportError("asset has no GLB artifact to export")


def _image_artifacts(asset: Asset) -> list[dict]:
    """Texture deliverables only. Review sheets and reports are evidence, not
    export textures."""
    return [
        item for item in asset.manifest.get("artifacts", [])
        if item.get("media_type", "").startswith("image/") and item.get("role") in ("texture", "image")
    ]


def _data_artifacts(asset: Asset) -> list[dict]:
    """Files an engine needs beside a picture: frame rectangles, anchors,
    material records. Older manifests kept the atlas record as a report."""
    return [
        item for item in asset.manifest.get("artifacts", [])
        if item.get("role") == "data" or item.get("label") == "atlas-metadata"
    ]


def _data_check(asset: Asset, item: dict, image_names: set[str]) -> dict:
    """A JSON sidecar must be readable, and the picture it names must be one
    of the asset's own. An engine's own material file is copied as it is."""
    try:
        path = asset.resolve_artifact(item["path"])
        if path.suffix.lower() != ".json":
            return {"id": "DATA-001", "status": "PASS", "detail": f"{path.name}: an engine's own file, copied unread"}
        data = read_json(path)
    except (StoreError, OSError, ValueError) as exc:
        return {"id": "DATA-001", "status": "FAIL", "detail": f"not readable JSON: {exc}"}
    if not isinstance(data, dict):
        return {"id": "DATA-001", "status": "FAIL", "detail": "the record is not a JSON object"}
    named = [data.get("image")] if isinstance(data.get("image"), str) else []
    if isinstance(data.get("maps"), dict):
        named += [value for value in data["maps"].values() if isinstance(value, str)]
    missing = sorted(name for name in named if name not in image_names)
    if missing:
        return {"id": "DATA-001", "status": "FAIL", "detail": f"names picture(s) the asset does not hold: {', '.join(missing)}"}
    frames = data.get("frames")
    count = f", {len(frames)} frame(s)" if isinstance(frames, list) else ""
    return {"id": "DATA-001", "status": "PASS", "detail": f"readable record for {', '.join(named) or 'the asset'}{count}"}


def _primary_image(asset: Asset) -> tuple[Path, bool]:
    """Return the declared texture deliverable, falling back to a deterministic
    label order only when no primary image is recorded."""
    declared = (asset.manifest.get("primary") or {}).get("image")
    if declared:
        return asset.resolve_artifact(declared), True
    candidates = _image_artifacts(asset)
    for label in ("orm", "atlas", "deliverable", "source"):
        for item in candidates:
            if item.get("label") == label:
                return asset.resolve_artifact(item["path"]), False
    if candidates:
        return asset.resolve_artifact(candidates[0]["path"]), False
    raise ExportError("asset has no image artifact to export")


def _audio_artifacts(asset: Asset) -> list[dict]:
    """Finished sounds only; takes and reference voices are evidence."""
    return [item for item in asset.manifest.get("artifacts", []) if item.get("role") == "audio"]


def _audio_settings(asset: Asset) -> dict:
    """The loudness target and ceiling the asset was finished to, if recorded."""
    try:
        return read_json(asset.path("outputs", "audio.json"))
    except (OSError, ValueError):
        return {}


def _audio_validation(asset: Asset, items: list[dict]) -> list[dict]:
    ffmpeg = providers.get("ffmpeg", asset.project).get("path")
    settings = _audio_settings(asset)
    checks: list[dict] = []
    for item in items:
        try:
            path = asset.resolve_artifact(item["path"])
        except Exception as exc:
            checks.append({"artifact": item.get("path"), "id": "ASSET-002", "status": "FAIL", "detail": str(exc)})
            continue
        if not ffmpeg:
            checks.append({"artifact": item["path"], "id": "AUDIO-001", "status": "NOT_TESTED", "detail": "ffmpeg is not available to decode it"})
            continue
        try:
            found, _ = audio.checks(ffmpeg, path, loudness=settings.get("loudness"), true_peak=_ceiling(settings))
        except audio.AudioError as exc:
            found = [{"id": "AUDIO-001", "status": "FAIL", "detail": str(exc)}]
        checks.extend({**check, "artifact": item["path"]} for check in found)
    return checks


def _ceiling(settings: dict) -> float:
    """The true-peak ceiling an asset was finished to; 0 dBTP is a real setting."""
    value = settings.get("true_peak")
    return -1.0 if value in (None, "") else float(value)


# Checks `validate` recomputes from the files. Every other recorded check
# (BLENDER-QA*, TEARDOWN-*, AUDIO-ASR/CLAP/LENGTH/LOOP/LYRICS/TEMPO/TONES/LISTEN) can only
# come from the run that made the asset, so it is carried over unchanged.
RECOMPUTED_PREFIXES = ("GLB-", "IMG-", "ASSET-", "PAGE-", "VIDEO-", "DATA-", sides.CHECK)
RECOMPUTED_AUDIO = {f"AUDIO-00{n}" for n in range(1, 7)}


def _run_evidence(asset: Asset) -> list[dict]:
    recorded = asset.manifest.get("validation") or []
    if not isinstance(recorded, list):
        return []
    return [check for check in recorded if isinstance(check, dict)
            and not str(check.get("id", "")).startswith(RECOMPUTED_PREFIXES)
            and check.get("id") not in RECOMPUTED_AUDIO]


EXTERNAL_REFERENCE = re.compile(r"""<(?:script|link|img)\b[^>]*\b(?:src|href)\s*=\s*["']?(?:https?:)?//""", re.I)


def _presentation_check(asset: Asset, item: dict) -> dict:
    """A page must open offline as one file; a video must be a real MP4.
    Neither check says anything about how it looks."""
    try:
        path = asset.resolve_artifact(item["path"])
    except Exception as exc:
        return {"id": "ASSET-002", "status": "FAIL", "detail": str(exc)}
    if item["role"] == "video":
        head = path.read_bytes()[:12]
        if head[4:8] != b"ftyp":
            return {"id": "VIDEO-001", "status": "FAIL", "detail": "not an MP4 container (no ftyp box)"}
        return {"id": "VIDEO-001", "status": "PASS", "detail": f"MP4 container, {path.stat().st_size} bytes; playback not reviewed"}
    text = path.read_text(encoding="utf-8", errors="replace")
    if "<script" not in text.lower():
        return {"id": "PAGE-001", "status": "FAIL", "detail": "page has no script; it is not a built simulator"}
    external = EXTERNAL_REFERENCE.search(text)
    if external:
        return {"id": "PAGE-001", "status": "FAIL", "detail": f"page loads from the network ({external.group(0)[:60]}); it will not open offline"}
    return {"id": "PAGE-001", "status": "PASS", "detail": f"single offline page, {path.stat().st_size} bytes; rendering not reviewed"}


def _is_primary_or_made(asset: Asset, item: dict) -> bool:
    """A mesh validate judges: the declared primary mesh, or any mesh a step
    made. A copied `source` input that a later step repaired or replaced is
    evidence of what went in, not a deliverable."""
    if item.get("label") != "source":
        return True
    declared = (asset.manifest.get("primary") or {}).get("mesh")
    # Without a declared primary, export falls back to the source label, so
    # every mesh is judged as before.
    return declared is None or declared == item.get("path")


def _fingerprint(asset: Asset) -> dict:
    """What a validation record was computed from: the AssetForge version,
    the asset status and every artifact's path and recorded hash."""
    from . import __version__

    return {
        "version": __version__,
        "status": asset.manifest.get("status"),
        "reviews": len(asset.manifest.get("reviews") or []),
        "flat": bool(asset.manifest.get("flat")),
        "artifacts": sorted([str(item.get("path")), str(item.get("sha256"))] for item in asset.manifest.get("artifacts", [])),
    }


def _reusable(asset: Asset) -> dict | None:
    """The saved outputs/validation.json, when nothing it judged has changed:
    same version, same status, same artifacts, and each file on disk still
    has the hash the manifest records. Otherwise None (validate again)."""
    try:
        report = read_json(asset.path("outputs", "validation.json"))
    except (OSError, ValueError):
        return None
    if not isinstance(report, dict) or report.get("fingerprint") != _fingerprint(asset):
        return None
    for item in asset.manifest.get("artifacts", []):
        try:
            if sha256_file(asset.resolve_artifact(item["path"])) != item.get("sha256"):
                return None
        except (StoreError, OSError, KeyError):
            return None
    return report


def _clip_check(asset: Asset, item: dict) -> dict:
    from . import bvh

    try:
        clip = bvh.read(asset.resolve_artifact(item["path"]))
    except (bvh.BvhError, StoreError) as exc:
        return {"artifact": item.get("path"), "id": "MOTION-FILE", "status": "FAIL", "detail": str(exc)}
    return {"artifact": item["path"], "id": "MOTION-FILE", "status": "PASS",
            "detail": f"{len(clip['joints'])} joints, {len(clip['frames'])} frames, {bvh.seconds(clip):.2f} s"}


def _measured_meshes(asset: Asset, meshes: list[dict]) -> set[str]:
    """The meshes whose sides are measured: the primary one, and every one the run that made the asset measured."""
    declared = (asset.manifest.get("primary") or {}).get("mesh")
    names = [item["path"] for item in meshes]
    chosen = {declared} if declared in names else set(names[:1])
    return chosen | {name for name in names if sides.recorded(asset.manifest.get("validation"), name)}


def validate_asset(project: Project, asset: Asset, persist: bool = True, expect_genus: int | None = None,
                   reference: Path | None = None, front: float | None = None, flat: bool | None = None) -> dict:
    """Recompute every structural check of an asset. With persist=False
    (export --dry-run) nothing is written: no validation.json, no manifest.

    `reference` and `front` are for MESH-SIDES: the picture the model was made after, and the degrees it is turned
    away from +Z. `flat` declares the asset a card or a decal (or takes that back) and is remembered."""
    if flat is not None:
        asset.manifest["flat"] = bool(flat)
    flat = bool(asset.manifest.get("flat"))
    checks: list[dict] = []
    status = asset.manifest.get("status")
    if status is not None and status != "COMPLETE":
        checks.append({
            "artifact": None,
            "id": "ASSET-003",
            "status": "FAIL",
            "detail": f"the asset is {status}: the run that made it did not finish; see `assetforge status` for its job",
        })
    all_meshes = [item for item in asset.manifest.get("artifacts", []) if item.get("role") == "mesh" or item.get("path", "").lower().endswith(".glb")]
    meshes = [item for item in all_meshes if _is_primary_or_made(asset, item)]
    image_items = _image_artifacts(asset)
    presentation = [item for item in asset.manifest.get("artifacts", []) if item.get("role") in ("page", "video")]
    sounds = _audio_artifacts(asset)
    clips = [item for item in asset.manifest.get("artifacts", []) if item.get("role") == "motion-bvh"]
    checks.extend(_clip_check(asset, item) for item in clips)
    if not all_meshes and not image_items and not presentation and not sounds and not clips:
        checks.append({
            "artifact": None,
            "id": "ASSET-001",
            "status": "FAIL",
            "detail": "asset has no mesh, image, audio, page or video artifact; source-only artifacts such as Three.js TypeScript remain editable intermediates and are not exported",
        })
    checks.extend(_audio_validation(asset, sounds))
    for item in presentation:
        checks.append({"artifact": item["path"], **_presentation_check(asset, item)})
    for item in all_meshes:
        if item in meshes:
            continue
        checks.append({"artifact": item.get("path"), "id": "ASSET-004", "status": "NOT_TESTED",
                       "detail": "the copied source mesh is not judged; the mesh the recipe made from it is"})
    every_side = _measured_meshes(asset, meshes)
    for item in meshes:
        try:
            path = asset.resolve_artifact(item["path"])
        except Exception as exc:
            checks.append({"artifact": item.get("path"), "id": "ASSET-002", "status": "FAIL", "detail": str(exc)})
            continue
        report = validate_glb(path, expect_genus, flat)
        for check in report["checks"]:
            if check["id"] == "GLB-014":
                check = official.check(project, path)
            checks.append({"artifact": item["path"], **check})
        if item["path"] in every_side:
            row = (sides.not_measured("the file fails its structural checks", path.name) if report["status"] == "FAIL" else
                   sides.of_asset(project, asset, path, item["path"], persist, reference, front))
            checks.append({"artifact": item["path"], **row})

    for item in image_items:
        try:
            path = asset.resolve_artifact(item["path"])
            info = images.inspect_image(path)
            checks.append({
                "artifact": item["path"],
                "id": "IMG-001",
                "status": "PASS",
                "detail": f"{info['format']} {info['width']}x{info['height']} {info['mode']}",
            })
        except Exception as exc:
            checks.append({"artifact": item.get("path"), "id": "IMG-001", "status": "FAIL", "detail": str(exc)})

    image_names = {Path(item["path"]).name for item in image_items}
    for item in _data_artifacts(asset):
        checks.append({"artifact": item.get("path"), **_data_check(asset, item, image_names)})

    checks.extend(_run_evidence(asset))
    checks = review.apply(asset, checks)
    summary = {status: 0 for status in ("PASS", "WARNING", "FAIL", "NOT_TESTED")}
    for item in checks:
        summary[item["status"]] += 1
    overall = "FAIL" if summary["FAIL"] else ("WARNING" if summary["WARNING"] else "PASS")
    report = {"schema": 1, "asset": asset.id, "created": now_iso(), "checks": checks, "summary": summary, "status": overall,
              "open_looks": review.open_ids(checks)}
    if persist:
        # set_validation first: the fingerprint must describe the manifest as saved.
        asset.set_validation(checks)
        report["fingerprint"] = _fingerprint(asset)
        write_json(asset.path("outputs", "validation.json"), report)
    return report


def _documents(asset: Asset) -> dict[Path, dict]:
    """What the JSON files among the data files hold. One whose `maps` name the maps of a material is a material record."""
    paths = [asset.resolve_artifact(item["path"]) for item in _data_artifacts(asset)]
    return {path: read_json(path) for path in paths if path.suffix.lower() == ".json"}


def _kinds(records: dict[Path, dict], name: str) -> list[tuple[Path, str]]:
    """Every (record, kind of map) under which the material records list the file `name`."""
    return [(path, kind) for path, record in records.items() for kind, value in record["maps"].items() if _file(value) == name]


def _file(value) -> str:
    """The file of the asset a value of a record names, by itself or in a folder. An address or a full path is another file."""
    if not isinstance(value, str) or re.match(r"[\\/]|\w+:", value):
        return ""
    return re.split(r"[\\/]", value)[-1]


# What a file or a record may call a map that is not an ORM texture, and a file that is one.
OTHER_MAP = re.compile(r"colou?r|albedo|diffuse|emissi|height|displace|opacity", re.I)
ORM_FILE = re.compile(r"(?:^|[^a-z])orm(?:[-_ .]|\dk?|map|tex(?:ture)?)*$", re.I)  # crate_ORM, crate_orm_2k; not orm-dragon


def _direction(value, kind: str = "") -> str:
    """The convention a `normal_convention` states, which holds one word for every normal map or one for each kind."""
    value = value.get(kind) if isinstance(value, dict) else value
    return value.lower() if isinstance(value, str) and value.lower() in GREEN else ""


def _recorded(record: dict, kind: str) -> str:
    """The direction a material record states for the map of this kind. One word for all does not speak of a kind that
    names its own direction beside others, such as normal_dx beside normal."""
    named, stated = texture.named_convention(kind), record.get("normal_convention")
    if named and not isinstance(stated, dict) and any(other != kind and texture.named_normal(other) for other in record["maps"]):
        return named
    return _direction(stated, kind)


def _recorded_greens(record: dict) -> dict[str, str]:
    """The direction a record states for each of its normal maps, "" where it states none."""
    stated = record.get("normal_convention")
    kinds = [*(stated if isinstance(stated, dict) else ()), *(kind for kind in record["maps"] if texture.named_normal(kind))]
    return {kind: _recorded(record, kind) for kind in kinds}


PICTURE = "its pixels are those of an ordinary picture"


def _normal_maps(asset: Asset, image_items: list[dict], records: dict[Path, dict]) -> dict[Path, dict]:
    """Every loose normal map: `made` is the convention stated for it, "" when nothing says it or the records differ
    (`clash` tells what they say). The material records count first, then the artifact, then the file name. What a
    record or an artifact calls a normal map is one. A mere name has to fit the pixels (button_normal.png is a
    picture; one that also names a direction is a `picture` to report), and a picture nothing calls a normal map is
    a `guess` from its pixels."""
    found = {}
    for item in image_items:
        path, label = asset.resolve_artifact(item["path"]), str(item.get("label") or "")
        kinds, stated = _kinds(records, path.name), _direction(item.get("normal_convention"))
        guess = picture = False
        if not stated and not any(texture.named_normal(kind) for _, kind in kinds):
            guess = not texture.named_normal(path.stem) and not texture.named_normal(label)
            if guess and (kinds or any(rule.search(name) for rule in (OTHER_MAP, ORM_FILE) for name in (path.stem, Path(label).stem))):
                continue  # another map by its record or its name
            if not texture.looks_normal(path, alone=guess):
                picture = not guess and not kinds and bool(texture.named_convention(path.stem))
                if not picture:
                    continue
        said: dict = {}
        for record, kind in kinds:
            for value in (_recorded(records[record], kind), texture.named_convention(kind)):
                if value:
                    said.setdefault(value, record.name)
        clash = " and ".join(f"{name} says {GREEN[value]}" for value, name in said.items()) if len(said) > 1 else ""
        made = "" if clash or picture else next((value for value in (*said, stated, texture.named_convention(path.stem)) if value), "")
        found[path] = {"made": made, "clash": clash, "guess": guess, "picture": picture}
    return found


ORM_NAME = re.compile(r"(^|[^a-z])orm(?=$|[^a-z])", re.I)
ORM_CHANNELS = {"r": "occlusion", "g": "roughness", "b": "metallic"}
ROUGHNESS_NAME = re.compile(r"(^|[^a-z])rough(ness)?(?=$|[^a-z])", re.I)


def _free_name(name: str, taken: set[str]) -> str:
    """`name`, or the first of `name-2`, `name-3` ... that no other file of the package has; `taken` (lower case) learns it."""
    path, number = Path(name), 2
    while name.lower() in taken:
        name, number = f"{path.stem}-{number}{path.suffix}", number + 1
    taken.add(name.lower())
    return name


def _named_in(asset: Asset, name: str) -> str:
    """The data file, copied unread, that points at this texture by its name, such as an engine's own material; else ""."""
    said = re.compile(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", re.I)
    for item in _data_artifacts(asset):
        path = asset.resolve_artifact(item["path"])
        if path.suffix.lower() == ".json":
            continue  # follows a new name by itself
        data = path.read_bytes()
        wide = (data + b"\0", data[1:] + b"\0") if b"\0" in data else ()  # UTF-16 in either byte order, or somewhere in a binary file
        if said.search(data.decode("utf-8", "ignore")) or any(said.search(part.decode("utf-16-le", "ignore")) for part in wide):
            return path.name
    return ""


def _follow(data, old: str, new: str):
    """The JSON data with every value or key that is the old file name, or a path to it, changed to the new one."""
    if isinstance(data, dict):
        return {_follow(key, old, new): _follow(value, old, new) for key, value in data.items()}
    if isinstance(data, list):
        return [_follow(value, old, new) for value in data]
    return data[:-len(old)] + new if _file(data) == old else data


def _rekey(data: dict, keys: dict[str, str]) -> dict:
    """The record with maps under another kind, in each part that lists them by kind."""
    return {part: {keys.get(key, key): value for key, value in rows.items()}
            if part in ("maps", "color_space", "normal_convention") and isinstance(rows, dict) else rows for part, rows in data.items()}


def _orm_maps(asset: Asset, image_items: list[dict], records: dict[Path, dict], taken: set[str]) -> dict[Path, dict]:
    """Every ORM texture (occlusion, roughness, metallic): the `name` of the mask made from it, or `why` none can be."""
    found = {}
    for item in image_items:
        path, label = asset.resolve_artifact(item["path"]), str(item.get("label") or "")
        kinds = _kinds(records, path.name)
        named = ORM_FILE.search(path.stem) or ORM_FILE.search(Path(label).stem)
        if not any(ORM_NAME.search(kind) for _, kind in kinds) and (
                not named or any(OTHER_MAP.search(kind) or texture.named_normal(kind) for _, kind in kinds)):
            continue
        stem = ORM_NAME.sub(r"\1mask", path.stem)
        other = any(records[record].get("orm_channels", ORM_CHANNELS) != ORM_CHANNELS for record, _ in kinds)
        why = "its record gives the channels another order" if other else texture.rewrite_loss(path, as_png=True)
        name = (stem if stem != path.stem else f"{path.stem}-mask") + ".png"
        found[path] = {"name": name if why else _free_name(name, taken), "why": why}
    return found


def _engine_textures(asset: Asset, profile: dict, image_items: list[dict]) -> tuple[list[dict], dict[Path, dict]]:
    """How the target reads loose textures: the checks, and for each file whose packaged copy differs from the
    asset's own its `name`, how to `write` it and what the export record says about it (`facts`)."""
    wanted, checks, copies = profile.get("normal_map"), [], {}
    if not wanted and not profile.get("packed_mask"):
        return checks, copies
    title, documents = profile["title"], _documents(asset)
    records = {path: data for path, data in documents.items() if isinstance(data, dict) and isinstance(data.get("maps"), dict)}
    changed = dict(documents)
    taken = {Path(item["path"]).name.lower() for item in image_items + _data_artifacts(asset)}
    engine = profile.get("extends") or profile["id"]
    # A project's own profile can ask for the other direction than its engine reads.
    own = engine in FLIP and wanted != load_profile(engine).get("normal_map")
    asks = f"the profile {profile['id']} asks for" if own else f"{title} reads"

    def check(path: Path, about: str, status: str, detail: str) -> None:
        checks.append({"artifact": path.name, "id": about, "status": status, "detail": f"{path.name}: {detail}"})

    normals = _normal_maps(asset, image_items, records) if wanted else {}
    # For each record which way its normal maps point in the package, by kind.
    greens = {record: _recorded_greens(records[record]) for path in normals for record, _ in _kinds(records, path.name)}
    for path, found in normals.items():
        made, listed = found["made"], _kinds(records, path.name)
        if not made:
            check(path, "TEXTURE-NORMAL", "WARNING", (
                f"{found['clash']}, so it is copied as it is; {asks} {GREEN[wanted]}. Correct the wrong record and make the asset again"
                if found["clash"] else
                f"named like a normal map, but {PICTURE}, so it is copied as it is. If it is a normal map, list it "
                f"as one in a material.json (maps, normal_convention) and make the asset again; {asks} {GREEN[wanted]}" if found["picture"] else
                ("looks like a normal map, and " if found["guess"] else "") + "nothing records which way its green points, so it is copied as it is; "
                f"{asks} {GREEN[wanted]}. Name the file {texture.name_saying(path.stem, 'opengl')}{path.suffix} (green up) or "
                f"{texture.name_saying(path.stem, 'directx')}{path.suffix} (green down) and "
                "make the asset again: the export then converts it. If bumps look like dents in the engine, it is the other one"
                + (". An ordinary picture needs nothing" if found["guess"] else "")))
            for record, kind in listed:
                greens[record].setdefault(kind, "")
            continue
        name = texture.other_convention(path.stem, made) + path.suffix
        keys = {(record, kind): texture.other_convention(kind, made) for record, kind in listed}
        # An asset that holds the map for both directions, side by side, keeps both; a record has to list both of them.
        twin = "" if made == wanted else next((
            other.name for other, row in normals.items() if row["made"] == wanted and (
                any(new != kind and _file(records[record]["maps"].get(new)) == other.name for (record, kind), new in keys.items())
                or other.parent == path.parent and texture.same_but_green(other.stem) == texture.same_but_green(path.stem)
                and (not listed or {record for record, _ in listed} & {record for record, _ in _kinds(records, other.name)}))), "")
        why, turn = "", "make the asset from an RGB PNG, which the export converts"
        if made != wanted and not twin:
            why = texture.rewrite_loss(path)
            held = "" if why or name == path.name else _named_in(asset, path.name)
            if held:
                why = f"{held} points at it by this name"
                turn = f"write {_free_name(name, set(taken))} in {held} and make the asset again: the export then converts and renames it"
        facts = {"normal_convention": made if why or twin else wanted}
        copies[path] = {"facts": facts}
        fits = f"{GREEN[wanted]}, " + (f"as the profile {profile['id']} asks" if own else f"which {title} reads")
        if made == wanted:
            check(path, "TEXTURE-NORMAL", "PASS", fits)
        elif twin:
            check(path, "TEXTURE-NORMAL", "PASS", f"{GREEN[made]}; copied as it is, because {twin} beside it is the one for {title}")
        elif why:
            if _can_flip(engine, path.name):
                turn = ("if your materials turn the green themselves, " if own else "") + "turn on {1} {2} in {0}, or ".format(*FLIP[engine]).replace("**", "") + turn
            check(path, "TEXTURE-NORMAL", "WARNING", f"{GREEN[made]}, but {asks} {GREEN[wanted]}. It is copied as it is: {why}. {turn[0].upper()}{turn[1:]}")
        else:
            facts["converted_from"] = made
            copies[path]["write"] = texture.flip_green
            told = ""
            if name != path.name:
                copies[path]["name"] = name = _free_name(name, taken)
                told = f", {name},"
                changed = {record: _follow(data, path.name, name) for record, data in changed.items()}
            for (record, kind), new in keys.items():  # a record that lists it as "normal_gl"
                if new in changed[record]["maps"]:
                    keys[record, kind] = kind  # the other name is taken
                else:
                    changed[record] = _rekey(changed[record], {kind: new})
            check(path, "TEXTURE-NORMAL", "PASS", f"{fits}; the packaged copy{told} was turned from {GREEN[made]}")
        for (record, kind), new in keys.items():
            greens[record].pop(kind, None)
            greens[record][new if "write" in copies[path] else kind] = facts["normal_convention"]
    for record, kinds in greens.items():
        said = {kind: green for kind, green in kinds.items() if green}
        if any(_direction(changed[record].get("normal_convention"), kind) != green for kind, green in said.items()):
            # One word for all, or one for each kind when they differ or one is not known.
            changed[record] = {**changed[record], "normal_convention": said if len(set(kinds.values())) > 1 else next(iter(said.values()))}
    if profile.get("packed_mask"):
        packed = _orm_maps(asset, image_items, records, taken)
        rough = [Path(item["path"]) for item in image_items if ROUGHNESS_NAME.search(Path(item["path"]).stem)]
        if rough and not packed:
            check(rough[0], "TEXTURE-MASK", "WARNING", f"{title}'s Lit shaders read smoothness from the alpha of a packed mask, not a roughness map. "
                                                       "Run texture-pack on the occlusion, roughness and metallic maps and export that: it becomes the mask")
        for path, found in packed.items():
            name = found["name"]
            if found["why"]:
                check(path, "TEXTURE-MASK", "WARNING", f"{title}'s Lit shaders do not read ORM, and this one is copied as it is: {found['why']}. "
                                                       "Run texture-pack on its three maps and export that: it becomes the mask")
                continue
            copies[path] = {"name": name, "write": texture.mask_from_orm, "facts": {"channels": texture.MASK_CHANNELS}}
            check(path, "TEXTURE-MASK", "PASS", f"packed as {name} (metallic R, occlusion G, smoothness A), because {title}'s Lit shaders do not read ORM")
            changed = {record: _follow(data, path.name, name) for record, data in changed.items()}
            for record, kind in _kinds(records, path.name):
                data = changed[record]
                if ORM_NAME.search(kind):
                    used = {key for part in ("maps", "color_space") if isinstance(data.get(part), dict) for key in data[part]}
                    data = _rekey(data, {kind: next(new for new in ("mask", *(f"mask_{number}" for number in range(2, 99))) if new not in used)})
                data.pop("orm_channels", None)
                changed[record] = {**data, "mask_channels": texture.MASK_CHANNELS}
    for path, data in changed.items():
        if data != documents[path]:
            copies[path] = {"write": lambda source, target, data=data: write_json(target, data)}
    return checks, copies


def _can_flip(engine: str, name: str) -> bool:
    """Whether the engine has a setting that turns the green of this file. Godot and Unity load a DDS as it is."""
    return engine in FLIP and (engine == "unreal" or not name.lower().endswith(".dds"))


# What the compression extensions a packer can require hold.
PACKED = {"EXT_meshopt_compression": "compressed geometry", "KHR_meshopt_compression": "compressed geometry",
          "KHR_draco_mesh_compression": "compressed geometry", "KHR_mesh_quantization": "quantized geometry",
          "KHR_texture_basisu": "KTX2 textures", "EXT_texture_webp": "WebP textures"}


def _extension_checks(required: list[str], profile: dict) -> list[dict]:
    """Whether the target reads every glTF extension the file cannot be loaded without."""
    rules, title = profile.get("gltf"), profile["title"]
    if not rules or not required:
        return []

    def said(names) -> str:
        return "the file requires " + ", ".join(f"{name} ({PACKED[name]})" if name in PACKED else name for name in names)

    checked = f" (checked on {rules['checked']})" if rules.get("checked") else ""
    packages, reads, refuses = rules.get("packages") or {}, rules.get("reads") or [], rules.get("refuses") or []
    refused = [name for name in required if name in refuses]
    rows = []
    if refused:
        detail = f"{said(refused)}, which {title} cannot read{checked}. Export the model it was packed from; for a glb-web asset that is its input"
        if all("geometry" in PACKED.get(name, "") for name in refused) and not any("textures" in PACKED.get(name, "") for name in required):
            detail += ". Or run mesh-convert on this file, which writes plain geometry, and export that"
        rows.append(("FAIL", detail))
    for name in required:
        if name in packages and name not in refuses:
            rows.append(("WARNING", f"{said([name])}, which {title} reads only with the package {packages[name]} in the project{checked}"))
    unknown = [name for name in required if name not in refuses and name not in packages and name not in reads]
    if unknown:
        rows.append(("WARNING", f"{said(unknown)}; whether {title} reads that was not tested"))
    read = [name for name in required if name in reads and name not in refuses and name not in packages]
    if read:
        rows.append(("PASS", f"{said(read)}, which {title} reads{checked}"))
    return [{"id": "GLTF-EXTENSIONS", "status": status, "detail": detail} for status, detail in rows]


def _named(names: list[str]) -> str:
    return ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")


# Why a collision mesh stays out of a package for Unreal.
LEFT_OUT = {
    "skeletal": "skinned or moved by an animation, or named after a mesh that is; Unreal makes that a skeletal mesh, which takes no collision mesh from the file",
    "shared": "several meshes fit the name; give each mesh its own name",
    "unnamed": "no static mesh has that name; mesh-collision with mode=per-mesh makes one hull per mesh",
}


def _left_out(rows: list[dict]) -> str:
    groups = {why: [row["name"] for row in rows if row["why"] == why] for why in LEFT_OUT}
    return "; ".join(f"{_named(names)} ({LEFT_OUT[why]})" for why, names in groups.items() if names)


def _collision_plan(mesh: Path, profile: dict) -> tuple[list[dict], dict]:
    """How the target takes the collision meshes of the file: the check, and under `doc` the glTF JSON its packaged
    copy gets when a name has to change. A file without collision meshes adds nothing."""
    doc = _parse(mesh)[0]
    hulls = collision_nodes(doc)
    if not hulls:
        return [], {}
    engine, title = profile.get("collision"), profile["title"]
    count = f"{len(hulls)} collision mesh{'es' if len(hulls) > 1 else ''} ({_named([row['name'] for row in hulls])})"
    plan: dict = {"hulls": len(hulls), "engine": engine}
    if engine == "unity":
        status, detail = "WARNING", (f"{count}: {title} shows them as ordinary visible meshes until Editor~/AssetForgeColliders.cs, "
                                     "which is in this package, has made them into colliders; IMPORT.md says how")
    elif engine is None:
        status, detail = "WARNING", (f"{count}: only Godot and Unreal read such names, so {title} may show them as ordinary visible "
                                     "meshes. Look after the import, and hide or delete them there")
    else:
        change = name_collision(doc, engine)
        if change["renamed"] or change["removed"]:
            plan.update(renamed=change["renamed"], removed=change["removed"], doc=doc)
        lost = {row["node"] for row in change["removed"]}
        kept = [row for row in hulls if row["node"] not in lost and not change["left"]]
        exact = [row["name"] for row in kept if row["exact"]]
        status, detail = "PASS", count
        if change["left"]:
            status, detail = "WARNING", f"{count}: the file holds no other mesh, so {title} shows them as ordinary visible meshes"
        elif kept:
            detail += f": named {'<name>-convcolonly or <name>-colonly' if engine == 'godot' else 'UCX_<mesh>'}, which {title} makes into collision"
        if engine == "unreal" and exact:
            status, detail = "WARNING", detail + (f"; {_named(exact)} is an exact collision mesh, and Unreal fills it out to a convex one. For a hollow "
                                                  "shape set Collision Complexity to Use Complex Collision As Simple on the static mesh")
        if change["shared"]:
            status, detail = "WARNING", detail + (f"; several meshes fit the name of {_named(change['shared'])}, and Unreal gives such a collision mesh to the "
                                                  "first of them. Give each mesh its own name")
        if change["removed"]:
            status, detail = "WARNING", detail + (f"; left out of the package, because Unreal would show them as visible meshes: {_left_out(change['removed'])}. "
                                                  "Unreal makes its own collision there")
        plan["kept"] = len(kept)
    return [{"id": "COLLISION-NAMES", "status": status, "detail": detail}], plan


def _budget(checks: list[dict], name: str, value, limit, unit: str = "") -> None:
    if not limit:
        checks.append({"id": f"BUDGET-{name.upper()}", "status": "NOT_TESTED", "detail": f"no {name} budget in this profile"})
        return
    status = "PASS" if value <= limit else "FAIL"
    checks.append({
        "id": f"BUDGET-{name.upper()}",
        "status": status,
        "detail": f"{value}{unit} / budget {limit}",
    })


def export(project: Project, asset: Asset, target: str, dry_run: bool = False, namespace: str = "") -> dict:
    profile = load_profile(target, project)
    # Reuse the saved validation when nothing it judged changed; a full
    # validation can run the node validator per mesh and decode every sound.
    validation = _reusable(asset) or validate_asset(project, asset, persist=not dry_run)
    if validation["status"] == "FAIL":
        failed = [item for item in validation["checks"] if item["status"] == "FAIL"]
        detail = "; ".join(f"{item['id']}: {item['detail']}" for item in failed[:3])
        raise ExportBlocked(f"export blocked by validation: {detail}")

    mesh_items = [item for item in asset.manifest.get("artifacts", []) if item.get("role") == "mesh" or item.get("path", "").lower().endswith(".glb")]
    image_items = _image_artifacts(asset)
    if not mesh_items and _audio_artifacts(asset):
        return _export_audio(project, asset, profile, validation, dry_run, namespace)
    if not mesh_items and not image_items and any(item.get("role") == "motion-bvh" for item in asset.manifest.get("artifacts", [])):
        raise ExportError("a motion clip has no engine package: put it on a character with motion-retarget and export that")
    if profile.get("format") == "ogg":
        raise ExportError(f"the {profile['title']} profile packages sounds only; this asset has no finished audio")
    kind = "mesh" if mesh_items else "texture"
    needs: dict = {}
    budgets = profile.get("budgets") or {}

    if kind == "mesh":
        try:
            primary, declared = _primary_mesh(asset)
        except StoreError as exc:
            raise ExportError(f"cannot resolve the primary mesh: {exc}") from exc
        stats = inspect_glb(primary)
        checks = [
            {"id": "FORMAT-001", "status": "PASS", "detail": f"glTF binary, {stats['bytes']} bytes"},
            {
                "id": "PRIMARY-001",
                "status": "PASS" if declared else "WARNING",
                "detail": asset.manifest.get("primary", {}).get("mesh") or "manifest has no primary; deterministic label fallback used",
            },
        ]
        if budgets.get("mesh_triangles"):
            # An engine limit on one mesh says nothing about a model made of several.
            _budget(checks, "triangles", stats["max_mesh_triangles"], budgets["mesh_triangles"], " in the largest mesh")
            if budgets.get("triangles"):
                _budget(checks, "total_triangles", stats["triangles"], budgets["triangles"])
        else:
            _budget(checks, "triangles", stats["triangles"], budgets.get("triangles"))
        _budget(checks, "vertices", stats["vertices"], budgets.get("vertices"))
        _budget(checks, "textures", stats["images"], budgets.get("textures"))
        if budgets.get("joints") and stats["skins"]:
            _budget(checks, "joints", stats["rig"]["max_joints"], budgets.get("joints"))
        checks += _extension_checks(stats["extensions_required"], profile)
        collision_checks, collision = _collision_plan(primary, profile)
        checks += collision_checks
        packages = (profile.get("gltf") or {}).get("packages") or {}
        needs = {"collision": collision, "packages": [packages[name] for name in stats["extensions_required"] if name in packages]}
    else:
        try:
            primary, declared = _primary_image(asset)
        except StoreError as exc:
            raise ExportError(f"cannot resolve the primary image: {exc}") from exc
        info = images.inspect_image(primary)
        checks = [
            {"id": "FORMAT-002", "status": "PASS", "detail": f"{info['format']} image, {info['width']}x{info['height']}, {info['bytes']} bytes"},
            {
                "id": "PRIMARY-001",
                "status": "PASS" if declared else "WARNING",
                "detail": asset.manifest.get("primary", {}).get("image") or "manifest has no primary image; deterministic label fallback used",
            },
        ]
        for name in ("triangles", "vertices", "textures"):
            checks.append({"id": f"BUDGET-{name.upper()}", "status": "NOT_TESTED", "detail": "texture-only asset has no mesh budget"})

    texture_limit = int(budgets.get("texture_size") or 0)
    if not texture_limit:
        checks.append({"id": "BUDGET-TEXTURE_SIZE", "status": "NOT_TESTED", "detail": "no texture size budget"})
    elif not image_items and kind == "mesh" and stats.get("image_details"):
        # The usual GLB carries its textures inside the file; measure those.
        oversize = [
            f"image {item['index']} {item['width']}x{item['height']}"
            for item in stats["image_details"]
            if item["width"] and max(item["width"], item["height"]) > texture_limit
        ]
        unread = sum(1 for item in stats["image_details"] if not item["width"])
        if oversize:
            status, detail = "FAIL", "; ".join(oversize) + f" over {texture_limit}px"
        elif unread:
            status, detail = "NOT_TESTED", f"{unread} embedded image(s) have an unrecognized header"
        else:
            status, detail = "PASS", f"{len(stats['image_details'])} embedded texture(s) <= {texture_limit}px"
        checks.append({"id": "BUDGET-TEXTURE_SIZE", "status": status, "detail": detail})
    elif not image_items:
        checks.append({"id": "BUDGET-TEXTURE_SIZE", "status": "NOT_TESTED", "detail": "asset has no textures"})
    else:
        oversize = []
        for item in image_items:
            try:
                info = images.inspect_image(asset.resolve_artifact(item["path"]))
                if max(info["width"], info["height"]) > texture_limit:
                    oversize.append(f"{Path(item['path']).name} {info['width']}x{info['height']}")
            except Exception:
                oversize.append(f"{Path(item['path']).name} unreadable")
        checks.append({
            "id": "BUDGET-TEXTURE_SIZE",
            "status": "FAIL" if oversize else "PASS",
            "detail": "; ".join(oversize) if oversize else f"all loose textures <= {texture_limit}px",
        })

    texture_checks, engine_copies = _engine_textures(asset, profile, image_items)
    checks += texture_checks
    checks.append({
        "id": "ENGINE-IMPORT",
        "status": "NOT_TESTED",
        "detail": f"{profile['title']} was not launched; this is packaging and structural validation only",
    })
    summary = {status: 0 for status in ("PASS", "WARNING", "FAIL", "NOT_TESTED")}
    for item in checks:
        summary[item["status"]] += 1
    overall = "FAIL" if summary["FAIL"] else ("WARNING" if summary["WARNING"] else "PASS")

    plan = {
        "target": target,
        "asset": asset.id,
        "kind": kind,
        "profile": profile,
        "source": str(primary),
        "checks": checks,
        "summary": summary,
        "status": overall,
        "engine_import": "NOT_TESTED",
        "validation": validation["summary"],
        "open_looks": validation.get("open_looks") or [],
    }
    if dry_run:
        return plan
    if overall == "FAIL":
        raise ExportBlocked("export blocked by a failed check: " + "; ".join(item["detail"] for item in checks if item["status"] == "FAIL"))

    # Resolve everything before touching the folder: two artifacts with one
    # file name would overwrite each other in the package.
    copies: dict[str, Path] = {}
    for item in image_items + _data_artifacts(asset):
        source = asset.resolve_artifact(item["path"])
        name = engine_copies.get(source, {}).get("name", source.name)
        other = copies.get(name.lower())
        if other is not None and other != source:
            raise ExportError(f"two artifacts are both named {name}; the package needs distinct file names")
        copies[name.lower()] = source

    out_dir = asset.path("exports", target)
    if out_dir.exists():
        # The folder is this export's own; files left by an earlier export
        # would sit beside a record that does not list them.
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    files = []
    if kind == "mesh":
        target_name = f"{asset.id}{primary.suffix.lower()}"
        mesh_target = out_dir / target_name
        if collision.get("doc"):
            rewrite_json(primary, mesh_target, collision["doc"])
        else:
            shutil.copy2(primary, mesh_target)
        files.append({
            "path": mesh_target.name,
            "sha256": sha256_file(mesh_target),
            "bytes": mesh_target.stat().st_size,
            **({"renamed_nodes": collision["renamed"]} if collision.get("renamed") else {}),
            **({"removed_nodes": [row["name"] for row in collision["removed"]]} if collision.get("removed") else {}),
        })
        if collision.get("engine") == "unity":
            # Unity compiles nothing in a folder that ends in "~", so two packages in one project do not clash.
            script = out_dir / "Editor~" / "AssetForgeColliders.cs"
            script.parent.mkdir()
            shutil.copyfile(profile_dir().parent / "unity" / script.name, script)
            files.append({"path": script.relative_to(out_dir).as_posix(), "sha256": sha256_file(script), "bytes": script.stat().st_size})
    texture_dir = out_dir / "textures"
    for source in copies.values():
        texture_dir.mkdir(exist_ok=True)
        change = engine_copies.get(source, {})
        copy = texture_dir / change.get("name", source.name)
        change.get("write", shutil.copy2)(source, copy)
        files.append({"path": copy.relative_to(out_dir).as_posix(), "sha256": sha256_file(copy), "bytes": copy.stat().st_size,
                      **change.get("facts", {})})

    record = {
        "schema": 1,
        "target": target,
        "title": profile["title"],
        "asset": asset.id,
        "kind": kind,
        "created": now_iso(),
        "status": overall,
        "checks": checks,
        "files": files,
        "engine_import": "NOT_TESTED",
    }
    write_json(out_dir / "export.json", record)
    write_text(out_dir / "IMPORT.md", _import_notes(profile, record, needs))
    asset.add_export({"target": target, "path": out_dir.relative_to(project.root).as_posix(), "created": record["created"], "status": overall})
    return {**plan, "out_dir": str(out_dir), "files": files}


NAMESPACE = re.compile(r"^[a-z0-9_.-]{1,64}$")


def _resource(value: str) -> str:
    """Minecraft resource locations allow only lowercase a-z, 0-9, _ . -"""
    return re.sub(r"[^a-z0-9_.-]+", "_", value.lower()).strip("_.") or "sound"


def _event_name(stem: str) -> str:
    """greet1, greet2 -> greet: numbered takes of one line become variants
    of one sound event, which the game picks between at random."""
    base = re.sub(r"[_-]?\d+$", "", stem.lower())
    return re.sub(r"[^a-z0-9_.]", "_", base or stem.lower())


def _export_audio(project: Project, asset: Asset, profile: dict, validation: dict, dry_run: bool, namespace: str) -> dict:
    rules = profile.get("audio") or {}
    allowed = rules.get("formats") or sorted(audio.FORMATS)
    ffmpeg = providers.get("ffmpeg", project).get("path")
    ffprobe = audio.ffprobe_for(ffmpeg) if ffmpeg else None
    sources = [asset.resolve_artifact(item["path"]) for item in _audio_artifacts(asset)]
    kinds = {item.get("file"): item.get("kind") for item in _audio_settings(asset).get("items", [])}
    lengths: dict[str, float] = {}
    checks = []
    for path in sources:
        fmt = path.suffix.lower().lstrip(".")
        checks.append({"artifact": path.name, "id": "FORMAT-003", "status": "PASS" if fmt in allowed else "FAIL",
                       "detail": f".{fmt}" + ("" if fmt in allowed else f" is not accepted; {profile['title']} takes {', '.join('.' + f for f in allowed)} (re-run with --set format={allowed[0]})")})
        info = audio.probe(ffprobe, path) if ffprobe else {}
        lengths[path.name] = info.get("seconds") or 0.0
        codec_rule = (rules.get("codecs") or {}).get(fmt)
        if codec_rule:
            # Godot and Minecraft read Ogg Vorbis only; an Ogg holding Opus
            # passes a suffix check and then plays nothing in the game.
            if not ffprobe:
                checks.append({"artifact": path.name, "id": "AUDIO-CODEC", "status": "NOT_TESTED",
                               "detail": f"ffprobe is not available to read the codec; {profile['title']} needs .{fmt} as {codec_rule}"})
            elif not info.get("codec"):
                checks.append({"artifact": path.name, "id": "AUDIO-CODEC", "status": "NOT_TESTED",
                               "detail": f"ffprobe could not read the codec: {info.get('error') or 'no audio stream'}"})
            else:
                good = info["codec"] == codec_rule
                checks.append({"artifact": path.name, "id": "AUDIO-CODEC", "status": "PASS" if good else "FAIL",
                               "detail": f".{fmt} holds {info['codec']}" + ("" if good else
                                         f"; {profile['title']} plays .{fmt} only as {codec_rule} (re-run audio-process with --set format={fmt})")})
        if rules.get("max_seconds"):
            seconds = info.get("seconds")
            checks.append({"artifact": path.name, "id": "BUDGET-AUDIO_SECONDS", "status": "NOT_TESTED" if seconds is None else "PASS" if seconds <= rules["max_seconds"] else "FAIL",
                           "detail": f"{seconds} s / limit {rules['max_seconds']} s"})
        if rules.get("max_bytes"):
            size = path.stat().st_size
            checks.append({"artifact": path.name, "id": "BUDGET-AUDIO_BYTES", "status": "PASS" if size <= rules["max_bytes"] else "FAIL",
                           "detail": f"{size} / limit {rules['max_bytes']} bytes"})
        if rules.get("max_sample_rate") and info.get("sample_rate"):
            checks.append({"artifact": path.name, "id": "BUDGET-SAMPLE_RATE", "status": "PASS" if info["sample_rate"] <= rules["max_sample_rate"] else "FAIL",
                           "detail": f"{info['sample_rate']} Hz / limit {rules['max_sample_rate']} Hz"})
        if rules.get("positional_mono") and info.get("channels"):
            if kinds.get(path.name) == "music":
                checks.append({"artifact": path.name, "id": "AUDIO-POSITIONAL", "status": "PASS",
                               "detail": f"music, {info['channels']} ch: played without a position, so stereo is kept"})
            else:
                checks.append({"artifact": path.name, "id": "AUDIO-POSITIONAL", "status": "PASS" if info["channels"] == 1 else "WARNING",
                               "detail": "mono: plays from its position in the world" if info["channels"] == 1 else "stereo: the game plays it without distance falloff"})
    ns = namespace.strip().lower()
    if (profile.get("extends") or profile["id"]) == "minecraft":
        if not ns:
            ns = "modid"
            checks.append({"id": "NAMESPACE", "status": "WARNING", "detail": "no --namespace given; sounds.json uses 'modid', replace it with your mod or pack namespace"})
        elif not NAMESPACE.match(ns):
            raise ExportError("namespace must be lowercase letters, digits, '_', '-' or '.'")
    checks.append({"id": "ENGINE-IMPORT", "status": "NOT_TESTED", "detail": f"{profile['title']} was not launched; this is packaging and structural validation only"})
    summary = {status: 0 for status in ("PASS", "WARNING", "FAIL", "NOT_TESTED")}
    for item in checks:
        summary[item["status"]] += 1
    overall = "FAIL" if summary["FAIL"] else ("WARNING" if summary["WARNING"] else "PASS")
    plan = {"target": profile["id"], "asset": asset.id, "kind": "audio", "profile": profile, "source": [str(p) for p in sources],
            "checks": checks, "summary": summary, "status": overall, "engine_import": "NOT_TESTED", "validation": validation["summary"],
            "open_looks": validation.get("open_looks") or []}
    if dry_run:
        return plan
    if overall == "FAIL":
        raise ExportBlocked("export blocked: " + "; ".join(item["detail"] for item in checks if item["status"] == "FAIL"))
    out_dir = asset.path("exports", profile["id"])
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    files = []
    if (profile.get("extends") or profile["id"]) == "minecraft":
        # The asset's name, not its timestamped id: ids carry an uppercase T,
        # which a resource location rejects.
        group = _resource(str(asset.manifest.get("name") or asset.id))
        sound_dir = out_dir / "assets" / ns / "sounds" / group
        events: dict[str, list] = {}
        for path in sources:
            stem = _resource(path.stem)
            copy = sound_dir / f"{stem}{path.suffix.lower()}"
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, copy)
            files.append({"path": copy.relative_to(out_dir).as_posix(), "sha256": sha256_file(copy), "bytes": copy.stat().st_size})
            entry = {"name": f"{ns}:{group}/{stem}"}
            # Minecraft recommends streaming anything longer than a few
            # seconds so it is not loaded into memory whole.
            if kinds.get(path.name) == "music" or lengths.get(path.name, 0.0) > 10.0:
                entry["stream"] = True
            events.setdefault(f"{group}.{_event_name(stem)}", []).append(entry)
        sounds_json = out_dir / "assets" / ns / "sounds.json"
        write_json(sounds_json, {event: {"sounds": variants, "subtitle": f"subtitles.{ns}.{event}"} for event, variants in sorted(events.items())})
        files.append({"path": sounds_json.relative_to(out_dir).as_posix(), "sha256": sha256_file(sounds_json), "bytes": sounds_json.stat().st_size})
    else:
        for path in sources:
            copy = out_dir / "sounds" / path.name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, copy)
            files.append({"path": copy.relative_to(out_dir).as_posix(), "sha256": sha256_file(copy), "bytes": copy.stat().st_size})
    record = {"schema": 1, "target": profile["id"], "title": profile["title"], "asset": asset.id, "kind": "audio",
              "namespace": ns or None, "created": now_iso(), "status": overall, "checks": checks, "files": files, "engine_import": "NOT_TESTED"}
    write_json(out_dir / "export.json", record)
    write_text(out_dir / "IMPORT.md", _import_notes(profile, record))
    asset.add_export({"target": profile["id"], "path": out_dir.relative_to(project.root).as_posix(), "created": record["created"], "status": overall})
    return {**plan, "out_dir": str(out_dir), "files": files}


def _texture_steps(profile: dict, record: dict) -> list[str]:
    """What to set on the packaged normal maps and packed textures in this engine."""
    engine = profile.get("extends") or profile["id"]

    def quoted(paths) -> str:
        return ", ".join(f"`{Path(path).name}`" for path in paths)

    masks = quoted(item["path"] for item in record["files"] if "channels" in item)
    steps = []
    if engine == "unity" and masks:
        steps += [
            f"{masks}: metallic in R, occlusion in G, smoothness (1 - roughness) in A, made from the ORM texture because Unity's Lit "
            "shaders do not read ORM. Uncheck **sRGB (Color Texture)** in its import settings: it holds data, not colour.",
            "URP Lit: put that texture in **Metallic Map** and in **Occlusion Map**, set **Source** to **Metallic Alpha** and **Smoothness** to 1. "
            "HDRP Lit: put it in **Mask Map**.",
        ]
    title, setting, place = FLIP.get(engine, ("", "", ""))
    known = {Path(item["path"]).name: item["normal_convention"] for item in record["files"] if "normal_convention" in item}
    natural = load_profile(engine).get("normal_map") if title else ""
    own = bool(title) and profile.get("normal_map") not in (None, natural)  # the project's own profile asks for the other way
    for convention, way in (("opengl", "up (OpenGL)"), ("directx", "down (DirectX)")):
        fits = not title or natural == convention
        for can in (True, False):
            names = quoted(name for name, made in known.items() if made == convention and _can_flip(engine, name) == can)
            if not names:
                continue
            if own:
                kind = "Set **Texture Type** to **Normal map**. " if can and engine == "unity" else ""
                if fits:
                    todo = f"turn on {setting} {place}." if can else "make the file again with its green channel inverted."
                    steps.append(f"{names}: green points {way}, as {title} by itself reads it, but the profile {profile['id']} asks for the other way. "
                                 f"{kind}If your materials turn the green themselves, {todo}")
                else:
                    todo = f"Turn on {setting} {place}, unless your materials turn the green themselves." if can else "Your materials have to turn the green."
                    steps.append(f"{names}: green points {way}, as the profile {profile['id']} asks. {title} by itself reads it the other way. {kind}{todo}")
                continue
            if can:
                todo = f"leave {setting} off." if fits else f"turn on {setting} {place}."
                todo = f" Set **Texture Type** to **Normal map** and {todo}" if engine == "unity" else f" {todo[0].upper()}{todo[1:]}"
            else:
                todo = "" if fits else " Make the file again with its green channel inverted."
            steps.append(f"{names}: green points {way}" + (f", {'which' if fits else 'but not the way'} {title} reads.{todo}" if title else "."))
    unknown = quoted(item["artifact"] for item in record["checks"]
                     if item["id"] == "TEXTURE-NORMAL" and item["status"] == "WARNING" and item["artifact"] not in known and PICTURE not in item["detail"])
    if unknown:
        steps.append(f"{unknown}: nothing settles which way the green points. Look at the material under a light: if bumps look like dents, "
                     + (f"turn on {setting} {place}." if title else "invert its green channel."))
    return steps


def _mesh_steps(engine: str, needs: dict) -> list[str]:
    """What this engine does with the collision meshes and with levels of detail, and what is left to do."""
    collision, steps = needs.get("collision") or {}, []
    if collision and collision.get("kept", 1):
        steps += {
            "godot": ["The collision meshes (`-convcolonly`, `-colonly`) become static bodies with collision shapes; they are not shown."],
            "unreal": ["The `UCX_` meshes become the simple collision of the static mesh each one names; they are not shown."],
            "unity": [
                "The file holds collision meshes, and Unity shows them as ordinary visible ones. Copy `Editor~/AssetForgeColliders.cs` into an "
                "`Editor` folder of the project, once per project: a second copy stops its scripts from compiling. Then select the model in the "
                "Project window and run **Tools > AssetForge > Make Colliders**. It writes a prefab beside the model in which they are Mesh "
                "Colliders; use that prefab. Run it again after a new import: it adds what is missing and keeps your own changes."],
        }.get(collision.get("engine"), [])
    if collision.get("removed"):
        steps.append(f"Collision meshes left out of this package, because Unreal would show them as visible meshes: {_left_out(collision['removed'])}. "
                     "Unreal makes its own collision: check it in the Static Mesh Editor, or in the Physics Asset of a skeletal mesh.")
    return steps + {
        "godot": ["Levels of detail: nothing to do. Godot makes mesh LODs while it imports the file (**Generate LODs** in the Import dock)."],
        "unreal": ["Levels of detail: the import turns Nanite on, and a Nanite mesh needs no LODs. For a mesh without Nanite choose an "
                   "**LOD Group** in the Static Mesh Editor (LOD Settings); Unreal then makes the LODs."],
        "unity": ["Levels of detail: none are made for a GLB. **Generate Mesh LODs** belongs to Unity's own model importer (FBX, OBJ), not to "
                  "glTFast. Add an LOD Group, or run `MeshLodUtility.GenerateMeshLods` on a copy of the mesh in an editor script."],
    }.get(engine, [])


def _numbered(steps: list[str]) -> list[str]:
    return [f"{number}. {step}" for number, step in enumerate(steps, 1)]


def _import_notes(profile: dict, record: dict, needs: dict | None = None) -> str:
    engine = profile.get("extends") or profile["id"]
    lines = [
        f"# {profile['title']} import",
        "",
        f"Asset: `{record['asset']}`",
        f"Package status: **{record['status']}**",
        "",
        "## Files",
        "",
    ]
    for item in record["files"]:
        lines.append(f"- `{item['path']}`")
    lines += ["", "## Steps", ""]
    if record.get("kind") == "audio":
        if engine == "minecraft":
            ns = record.get("namespace") or "modid"
            lines += [
                f"1. Copy `assets/` into your resource pack, or merge it into `src/main/resources/assets/` of the mod whose namespace is `{ns}`.",
                f"2. If `assets/{ns}/sounds.json` already exists, merge the events instead of replacing the file.",
                f"3. Register each event in `sounds.json` (for example `{ns}:<event>`) as a SoundEvent in code, or play it with `/playsound {ns}:<event> master @s`.",
                "4. Add the subtitle keys to your language file; mono files play from their position, stereo ones do not fade with distance.",
            ]
        elif engine == "roblox":
            lines += [
                "1. Open the Asset Manager in Roblox Studio (or the Creator Dashboard) and import the files in `sounds/`.",
                "2. Each upload becomes an audio asset; put its ID in a Sound or AudioPlayer.",
                "3. Uploads go through Roblox moderation before they play for others.",
            ]
        elif engine == "godot":
            lines += [
                "1. Copy `sounds/` into the Godot project and let the editor import it.",
                "2. Godot suggests WAV for short repeated effects and Ogg Vorbis for music, speech and long effects.",
                "3. Set loop points in the import dock for anything that loops.",
            ]
        elif engine == "unreal":
            lines += [
                "1. Import the files in `sounds/` into the Content Browser; Unreal reads WAV, OGG, FLAC and MP3 as Sound Waves.",
                "2. Short repeated effects are usually Sound Cues or MetaSounds; music and speech are Sound Waves.",
                "3. Set looping on the Sound Wave asset for anything that loops.",
            ]
        elif engine == "unity":
            lines += [
                "1. Copy `sounds/` into the Unity project's `Assets/` folder and let the editor import it.",
                "2. Each file becomes an AudioClip; assign it to an AudioSource.",
                "3. Set Load Type and looping in the AudioClip's import settings.",
            ]
        else:
            lines += ["1. Use the files in `sounds/` in any engine or audio tool."]
    elif record.get("kind") == "texture":
        if engine == "roblox":
            lines += [
                "1. Open the Roblox Creator Dashboard or Studio's Asset Manager.",
                "2. Upload each PNG in `textures/` as an image asset.",
                "3. Apply the image to a material or decal; no mesh is included in this package.",
            ]
        elif engine == "godot":
            lines += _numbered([
                "Copy the PNG files into the Godot project.",
                "Let the editor import them as textures.",
                *_texture_steps(profile, record),
                "Assign them to a material; no `.glb` is included in this package. An ORM texture fits an ORMMaterial3D.",
            ])
        elif engine == "unreal":
            lines += _numbered([
                "Import the PNG files into the Content Browser as Texture2D assets.",
                "ORM, roughness, metallic, occlusion and height maps are linear data, but Unreal imports them as sRGB: set Compression to Masks "
                "(or uncheck sRGB) on each one you use.",
                *_texture_steps(profile, record),
                "Assign them to a material; no `.glb` is included in this package.",
            ])
        elif engine == "unity":
            lines += _numbered([
                "Copy the PNG files into the Unity project's `Assets/` folder.",
                *_texture_steps(profile, record),
                "Assign them to a material; no `.glb` is included in this package.",
            ])
        else:
            lines += [
                "1. Load the PNG in an image viewer or material authoring tool.",
                "2. ORM maps are linear data, not sRGB color; base color stays separate.",
            ]
        if any(item["path"].endswith(".json") for item in record["files"]):
            lines += [
                "",
                "The `.json` files beside the pictures are records for your code: frame rectangles and anchors of a "
                "sheet, or the maps of a material with their colour space and normal convention. No engine imports them by itself.",
            ]
    elif engine == "roblox":
        lines += [
            "1. Open Roblox Studio and choose **File > Import**.",
            "2. Select the `.glb` file in this folder.",
            "3. Check scale and pivot in the import preview before confirming.",
        ]
    elif engine == "godot":
        lines += _numbered([
            "Copy the `.glb` into the Godot project.",
            "Let the editor finish importing, then open the generated scene.",
            "Check scale, materials and lightmap UVs in the editor.",
            *_mesh_steps(engine, needs or {}),
            *_texture_steps(profile, record),
        ])
    elif engine == "unreal":
        lines += _numbered([
            "Copy the `.glb` into the project's `Content/` folder or drag it into the Content Browser; Unreal 5 imports glTF through Interchange as a static or skeletal mesh.",
            "Check the Interchange import options (scale, materials) before confirming.",
            "`assetforge engine-check <file.glb> --engine unreal` runs this import headlessly with UnrealEditor-Cmd.",
            *_mesh_steps(engine, needs or {}),
            *_texture_steps(profile, record),
        ])
    elif engine == "unity":
        extra = (needs or {}).get("packages")
        lines += _numbered([
            "Add the glTFast package (`com.unity.cloud.gltfast`) or UnityGLTF to the project (Window > Package Management > Package Manager, "
            "+ > Install package by name)." + (f" This file also needs {', '.join(f'`{name}`' for name in extra)}, or glTFast refuses it." if extra else ""),
            "Copy the `.glb` into `Assets/`; the importer creates the mesh, materials and prefab.",
            "Check scale and materials in the editor.",
            "`assetforge engine-check <file.glb> --engine unity` runs this import headlessly with the installed Unity editor.",
            *_mesh_steps(engine, needs or {}),
            *_texture_steps(profile, record),
        ])
    else:
        lines += ["1. Load the `.glb` in any glTF 2.0 viewer or engine importer.", "2. Check scale and materials."]
    lines += [
        "",
        "## Evidence boundary",
        "",
        profile.get("notes", ""),
        "",
        "This package passed structural checks and any configured budgets. "
        "No editor or engine import was executed, so visual quality, pivots, "
        "scale, materials and runtime behavior remain **NOT_TESTED**.",
        "",
    ]
    return "\n".join(lines)
