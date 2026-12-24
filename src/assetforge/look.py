"""`assetforge look`: turn any result into pictures a reviewer can judge.

A model, a sound or a clip is not something a language model (or a person at a
terminal) can look at. This makes the pictures: a mesh rendered with its own
materials from every side, its triangles, and a strip per animation; a sound
as waveform and spectrogram; a clip as a sheet of timed frames; a BVH motion as
stick figures over time and its path on the ground; a texture as itself. Nothing is judged here: `assetforge review` records the judgement.
What was drawn is noted on the asset, so a judgement can say which sides nobody looked at.
"""

from __future__ import annotations

import hashlib
import math
import re
import tempfile
from pathlib import Path

from . import adapters, providers
from .util import now_iso, safe_name, sha256_file

IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tga", ".tif", ".tiff", ".dds"}
MODELS = {".glb", ".gltf", ".blend", ".stl", ".obj", ".ply", ".fbx"}
SOUNDS = {".wav", ".ogg", ".mp3", ".flac", ".m4a", ".opus", ".aac"}
CLIPS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
MOTION = {".bvh"}
VIEWS = "round,wire"  # a side that is not on the sheet is a side nobody looked at
# Degrees from the front (90 is the viewer's right) and upward: the renderer's own table, in data/blender/look.py.
ANGLES = {"front": (0.0, 4.0), "q34": (35.0, 22.0), "side": (90.0, 4.0), "back": (180.0, 4.0), "q34back": (145.0, 22.0),
          "top": (0.0, 89.0), "bottom": (0.0, -89.0)}
# Names for the sides the renderer takes as AZIMUTH:ELEVATION.
SIDES = {"front-right": "45:4", "right": "90:4", "back-right": "135:4", "back-left": "225:4", "left": "270:4", "front-left": "315:4"}
ROUND = ("front", "front-right", "right", "back-right", "back", "back-left", "left", "front-left", "top", "bottom")
VIEW_NAMES = ("round", *ROUND, "q34", "side", "q34back", "closeup", "wire")
TILES = 6  # views on one sheet; more go on the next, so a tile never shrinks
SEEN = 30.0  # a side counts as looked at when a view was drawn within this many degrees of it
SHOWN = 60.0  # and the reference picture shows what lies within this many degrees of its own direction
SIZE = 1568  # the longest side a sheet is drawn at by default; --size changes it
# What a finished asset is judged by, in the order a reviewer wants it.
DELIVERED = ("mesh", "texture", "image", "audio", "video", "motion-bvh", "final", "bundle", "page")
FULL_SIZE_PICTURES = 6  # more than this and an asset's pictures are read as pages of one sheet
PER_SHEET = 36


class LookError(RuntimeError):
    pass


class LookUnavailable(LookError):
    """The tool that draws this kind of file is not installed."""


def expand(views: str) -> list[tuple[str, str]]:
    """(name for the reader, view for the renderer) of a --views list, each angle once."""
    wanted: list[tuple[str, str]] = []
    taken: list = []
    for name in (item.strip() for item in str(views).split(",") if item.strip()):
        for label in ROUND if name == "round" else (name,):
            view = SIDES.get(label, label)
            drawn = direction(view) or view
            if drawn not in taken:
                taken.append(drawn)
                wanted.append((label, view))
    return wanted


def direction(view: str) -> tuple[float, float] | None:
    """(azimuth, elevation) a named view or AZ:EL is seen from; None for wire and closeup, which are not a side."""
    view = SIDES.get(view, view)
    if view in ANGLES:
        return ANGLES[view]
    try:
        azimuth, elevation = (float(part) for part in view.split(":"))
    except ValueError:
        return None
    return azimuth % 360, max(-89.0, min(89.0, elevation))


def apart(one: tuple[float, float], other: tuple[float, float]) -> float:
    """Degrees between two directions."""
    (a, b), (c, d) = ([math.radians(value) for value in pair] for pair in (one, other))
    cosine = math.sin(b) * math.sin(d) + math.cos(b) * math.cos(d) * math.cos(a - c)
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


def unseen(views) -> list[str]:
    """The sides of ROUND that none of these views shows."""
    looked = [found for found in map(direction, views) if found]
    return [name for name in ROUND if all(apart(direction(name), found) > SEEN for found in looked)]


def bad_view(views: str) -> str:
    """The first view nobody can draw, or "": a wrong name is told before Blender starts."""
    for view in (item.strip() for item in str(views).split(",") if item.strip()):
        if view not in VIEW_NAMES and not re.fullmatch(r"-?\d+(\.\d+)?:-?\d+(\.\d+)?", view):
            return view
    return ""


def kind_of(path: Path) -> str | None:
    suffix = Path(path).suffix.lower()
    for name, known in (("image", IMAGES), ("mesh", MODELS), ("audio", SOUNDS), ("video", CLIPS), ("motion", MOTION)):
        if suffix in known:
            return name
    return None


def _picture(path: Path, what: str, of: str) -> dict:
    row = {"path": str(path), "what": what, "of": of}
    try:
        from PIL import Image

        with Image.open(path) as opened:
            row["width"], row["height"] = opened.size
    except Exception:  # noqa: BLE001 - the size is a convenience, the path is the answer
        pass
    return row


def _grid(files: list[Path], labels: list[str], target: Path, side: int, columns: int) -> Path | None:
    """Pictures in rows with a label over each, `side` pixels wide. None without Pillow."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    columns = max(1, min(columns, len(files)))
    gap, strip = 6, 18
    cell = max(48, (side - gap * (columns - 1)) // columns)
    tiles = []
    for path in files:
        with Image.open(path) as opened:
            tile = opened.convert("RGBA")
        tile.thumbnail((cell, cell), Image.LANCZOS)
        tiles.append(tile)
    high = max(tile.height for tile in tiles)
    rows = -(-len(files) // columns)
    sheet = Image.new("RGB", (columns * cell + gap * (columns - 1), rows * (high + strip + gap)), (24, 24, 26))
    draw = ImageDraw.Draw(sheet)
    for index, (tile, label) in enumerate(zip(tiles, labels)):
        x = (index % columns) * (cell + gap)
        y = (index // columns) * (high + strip + gap)
        draw.text((x + 4, y + 3), label, fill=(235, 235, 235))
        sheet.paste(tile, (x + (cell - tile.width) // 2, y + strip), tile)
    target.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(target)
    return target


def image(path: Path, out: Path, size: int, of: str) -> list[dict]:
    """The picture itself; a transparent, huge, tiny or engine-format one as a copy any viewer shows as it is."""
    from . import images

    try:
        from PIL import Image, ImageDraw

        opened = images.open_image(path)
    except (ImportError, images.ImageError) as exc:
        raise LookError(str(exc)) from exc
    full = opened.size
    clear = opened.mode in ("RGBA", "LA", "PA") or "transparency" in opened.info
    tiny = max(full) <= size // 4
    if not clear and not tiny and max(full) <= size and path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
        return [_picture(path, f"picture ({full[0]}x{full[1]})", of)]
    shown = opened.convert("RGBA")
    if max(full) > size:
        shown.thumbnail((size, size), Image.LANCZOS)
    elif tiny:
        # Pixel art and icons: whole steps, no smoothing, so single pixels stay judgeable.
        factor = max(1, size // 2 // max(full))
        shown = shown.resize((full[0] * factor, full[1] * factor), Image.NEAREST)
    back = Image.new("RGBA", shown.size, (58, 58, 62, 255))
    if clear:
        # A checkerboard shows halos and holes that one flat colour hides.
        draw = ImageDraw.Draw(back)
        for y in range(0, shown.height, 12):
            for x in range((y // 12 % 2) * 12, shown.width, 24):
                draw.rectangle((x, y, x + 11, y + 11), fill=(92, 92, 98, 255))
    back.alpha_composite(shown)
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{safe_name(path.stem)}-look.png"
    back.convert("RGB").save(target)
    note = f"picture ({full[0]}x{full[1]}" + (f", shown at {shown.width}x{shown.height}" if shown.size != full else "")
    return [_picture(target, note + (", transparency as a checkerboard)" if clear else ")"), of)]


def _beside(reference: Path, shot: Path, label: str, target: Path, size: int, of: str) -> list[dict]:
    """The picture the model was made after next to the one side it can speak for."""
    try:
        sheet = _grid([reference, shot], ["the reference", label], target, size, 2)
    except Exception:  # noqa: BLE001 - a picture Pillow cannot read; the views are still worth showing
        return []
    return [_picture(sheet, f"the reference beside {label}: likeness from this side only", of)] if sheet is not None else []


def mesh(project, path: Path, out: Path, size: int, of: str, views: str = VIEWS, animations: str = "all",
         frames: int = 8, engine: str = "auto", timeout: float = 1800, reference: Path | None = None,
         reference_view: str = "") -> tuple[list[dict], dict]:
    """Views, wireframe and animation strips. `reference` is the picture the model was made after; it is laid beside
    `reference_view` (the front when nobody said), and the sides it cannot show are marked."""
    provider = providers.get("blender", project)
    if not provider.get("available"):
        raise LookUnavailable(f"a model needs Blender to be rendered: {provider.get('reason') or 'not installed'}")
    name = safe_name(path.stem)
    folder = out / f"{name}-views"
    folder.mkdir(parents=True, exist_ok=True)
    for stale in [*folder.glob("view-*.png"), *folder.glob("anim-*.png"), *out.glob(f"{name}-views*.png"), out / f"{name}-reference.png"]:
        stale.unlink(missing_ok=True)
    wanted = expand(views)
    pictured = expand(reference_view or "front")[0] if reference else None
    if pictured and direction(pictured[1]) not in [direction(view) for _, view in wanted]:
        wanted.append(pictured)
    args = [f"--out-dir={folder}", f"--views={','.join(view for _, view in wanted)}", f"--animations={animations}", f"--frames={frames}",
            f"--size={max(64, size // 2)}"]
    note, report = "", {}
    for choice in ("eevee", "cycles") if engine == "auto" else (engine,):
        try:
            report = adapters.blender_script(provider, "look.py", "AFLOOK ", [*args, f"--engine={choice}"], source=path,
                                             cwd=Path(tempfile.gettempdir()), timeout=timeout,
                                             what=f"render {path.name}")["report"]
            break
        except adapters.AdapterError as exc:
            # EEVEE needs a graphics driver; Cycles renders on any machine. A wrong view or
            # animation name would fail there too, so that one is reported at once.
            if choice == "eevee" and engine == "auto" and "ValueError" not in str(exc):
                note = f"EEVEE did not render here ({str(exc)[:160]}); Cycles was used"
                continue
            raise LookError(str(exc)) from exc
    pictures: list[dict] = []
    shots = [folder / item["file"] for item in report["views"]]
    names = [label for label, _ in wanted] if len(wanted) == len(shots) else [item["name"] for item in report["views"]]
    labels = list(names)
    if pictured and len(wanted) == len(shots):
        side = direction(pictured[1])
        at = next(index for index, (_, view) in enumerate(wanted) if direction(view) == side)
        pictures += _beside(Path(reference), shots[at], names[at] + ("" if reference_view else " (assumed; --reference-view names another)"),
                            out / f"{name}-reference.png", size, of)
        labels = [label + (" - not in the reference" if direction(view) and apart(direction(view), side) > SHOWN else "")
                  for label, view in wanted]
    for start in range(0, len(shots), TILES):
        files, titles = shots[start:start + TILES], labels[start:start + TILES]
        target = out / (f"{name}-views.png" if not start else f"{name}-views-{start // TILES + 1}.png")
        sheet = _grid(files, titles, target, size, 3)
        pictures += ([_picture(sheet, "views: " + ", ".join(titles), of)] if sheet is not None
                     else [_picture(shot, f"view {label}", of) for shot, label in zip(files, titles)])
    for index, strip in enumerate(report["animations"]):
        files = [folder / file_name for file_name in strip["files"]]
        what = f"animation {strip['name']!r}, {strip['seconds']:g} s, {len(files)} moments in reading order"
        times = [f"{strip['seconds'] * step / max(len(files), 1):.2f}s" for step in range(len(files))]
        sheet = _grid(files, times, out / f"{name}-anim-{index:02d}.png", size, 4)
        pictures += [_picture(sheet, what, of)] if sheet is not None else [_picture(shot, what, of) for shot in files]
    facts = {key: report[key] for key in ("engine", "objects", "materials", "dimensions", "seconds")}
    facts["single_views"] = str(folder)
    facts["views"] = names
    if not report["animations"] and animations != "none" and _never_posed(path):
        note = "; ".join(part for part in (note, "rigged, but the file has no clip: these pictures show it at rest only") if part)
    if note:
        facts["note"] = note
    return pictures, facts


def _never_posed(path: Path) -> bool:
    """A GLB with a skin and no animation: nobody has seen its rig bend."""
    from .glb import GlbError, inspect_glb

    if path.suffix.lower() != ".glb":
        return False
    try:
        stats = inspect_glb(path)
    except (GlbError, OSError):
        return False
    return bool(stats["skins"]) and not stats["animations"]


def _ffmpeg(project) -> str:
    provider = providers.get("ffmpeg", project)
    if not provider.get("available") or not provider.get("path"):
        raise LookUnavailable(f"a sound or a clip needs FFmpeg to be drawn: {provider.get('reason') or 'not on PATH'}")
    return provider["path"]


def sound(project, path: Path, out: Path, size: int, of: str) -> tuple[list[dict], dict]:
    from . import audio

    ffmpeg = _ffmpeg(project)
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{safe_name(path.stem)}-sound.png"
    width = max(480, size) // 2 * 2
    # Both rows end at one width, or vstack refuses them; the legend carries the time and frequency axes.
    chain = (f"[0:a]asplit[a][b];[a]showwavespic=s={width}x{width // 10 * 2}:colors=0x6fc3ff,format=rgb24[w];"
             f"[b]showspectrumpic=s={width}x{width // 6 * 2}:legend=1:scale=log,scale={width}:-2,format=rgb24[s];"
             "[w][s]vstack")
    done = adapters.run([ffmpeg, "-v", "error", "-y", "-i", str(path), "-filter_complex", chain, "-frames:v", "1",
                         str(target)], timeout=600)
    if done.get("returncode") != 0 or not target.is_file():
        raise LookError(f"FFmpeg could not draw {path.name}: {(done.get('stderr') or done.get('error') or '')[-300:]}")
    try:
        facts = audio.measure(ffmpeg, path)
    except audio.AudioError as exc:
        facts = {"note": str(exc)}
    return [_picture(target, "waveform over a spectrogram (time left to right, frequency upward)", of)], facts


def clip(project, path: Path, out: Path, size: int, of: str, frames: int = 12) -> tuple[list[dict], dict]:
    from . import video

    ffmpeg = _ffmpeg(project)
    name = safe_name(path.stem)
    folder = out / f"{name}-frames"
    try:
        meta = video.info(ffmpeg, path)
        video.frames(ffmpeg, path, folder, frames, scale=f"{max(64, size // 2) // 2 * 2}x-2")
    except video.VideoError as exc:
        raise LookError(str(exc)) from exc
    files = sorted(folder.glob("frame_*.png"))
    if not files:
        raise LookError(f"FFmpeg took no frame out of {path.name}")
    seconds = float(meta.get("duration") or 0)
    labels = [f"{(index + 0.5) * seconds / len(files):.2f}s" for index in range(len(files))]
    sheet = _grid(files, labels, out / f"{name}-clip.png", size, 4)
    facts = {key: meta[key] for key in ("duration", "fps", "width", "height") if key in meta}
    facts["single_frames"] = str(folder)
    if sheet is not None:
        return [_picture(sheet, f"{len(files)} frames of {seconds:g} s in reading order", of)], facts
    return [_picture(shot, "frame", of) for shot in files], facts


def motion(path: Path, out: Path, size: int, of: str) -> tuple[list[dict], dict]:
    from . import bvh

    target = out / f"{safe_name(path.stem)}-motion.png"
    try:
        facts = bvh.sheet(path, target, width=max(640, size))
    except bvh.BvhError as exc:
        raise LookError(str(exc)) from exc
    except ImportError as exc:
        raise LookUnavailable(f"Pillow draws a motion clip and is not installed: {exc}") from exc
    facts.pop("picture")
    return [_picture(target, "stick figures over time (front above side), then the path on the ground", of)], facts


def file(project, path: Path, out: Path, size: int = SIZE, of: str = "", **options) -> dict:
    """Pictures of one file: {file, kind, pictures, facts}. Raises LookError with the reason when there are none."""
    path = Path(path).resolve()
    kind = kind_of(path)
    of = of or path.name
    if kind is None:
        raise LookError(f"{path.name}: nothing here draws {path.suffix or 'a file without an extension'}")
    chosen = {key: value for key, value in options.items() if value not in (None, "", 0)}
    facts: dict = {}
    if kind == "image":
        pictures = image(path, out, size, of)
    elif kind == "mesh":
        pictures, facts = mesh(project, path, out, size, of, **chosen)
    elif kind == "motion":
        pictures, facts = motion(path, out, size, of)
    elif kind == "audio":
        pictures, facts = sound(project, path, out, size, of)
    else:
        pictures, facts = clip(project, path, out, size, of, **{k: v for k, v in chosen.items() if k == "frames"})
    return {"file": str(path), "kind": kind, "pictures": pictures, "facts": facts}


def subjects(item) -> list[dict]:
    """What to look at in an asset: its deliverables, the primary ones first, never a copied source mesh
    that a later step replaced."""
    primary = list((item.manifest.get("primary") or {}).values())
    rows = [record for record in item.manifest.get("artifacts") or [] if record.get("role") in DELIVERED
            and not (record.get("label") == "source" and primary and record.get("path") not in primary)]
    rows.sort(key=lambda record: (record.get("path") not in primary, DELIVERED.index(record["role"])))
    return rows


def asset(project, item, out: Path | None = None, size: int = SIZE, **options) -> dict:
    """Pictures of an asset: the picture it was made from, its deliverables, and the sheets its recipe rendered."""
    from . import sides  # needs the store, which this module otherwise does without

    out = out or item.path("previews", "look")
    looked: list[dict] = []
    skipped: list[dict] = []
    shown: list[str] = []  # stills drawn as pages of a sheet
    given = [record["path"] for record in item.manifest.get("inputs") or [] if record.get("kind") == "image" and record.get("path")]
    stems = [Path(name).stem.lower() for name in [record["path"] for record in subjects(item)]]
    given_stems = [Path(name).stem.lower() for name in given]

    def home(name: str, base: Path, among: list[str]) -> Path:
        """Pictures are named after the file; files that share a name get a folder each, or one would hide the other."""
        shared = among.count(Path(name).stem.lower()) > 1
        return base / hashlib.sha256(name.encode("utf-8")).hexdigest()[:8] if shared else base

    def of_mesh(name: str) -> dict:
        """The options for this model, with the picture the record says it was made after and the side that shows."""
        known = sides.recorded(item.manifest.get("validation"), name)
        after = None if options.get("reference") else sides.picture_of(item, known)
        found = {**options, **({"reference": after} if after else {})}
        # A model that was turned for the measurement has its sides named from there, not from the file's own front.
        if after and not options.get("reference_view") and not ((known or {}).get("measured") or {}).get("front"):
            found["reference_view"] = ((known or {}).get("shows") or {}).get("view") or ""
        return found

    def attempt(name, work) -> None:
        # One file that cannot be drawn is reported; the others are still worth a look.
        try:
            looked.append(work(item.resolve_artifact(name)))
        except Exception as exc:  # noqa: BLE001
            skipped.append({"file": name, "why": str(exc)})

    for record in item.manifest.get("inputs") or []:
        if record.get("path") in given:
            attempt(record["path"], lambda path, name=record.get("name"), key=record["path"]: {
                "file": str(path), "kind": "reference", "facts": {},
                "pictures": image(path, home(key, out / "input", given_stems), size, f"input {name}")})
    stills = []
    for record in subjects(item):
        name = record["path"]
        if kind_of(name) == "image":
            stills.append(name)
        else:
            chosen = of_mesh(name) if kind_of(name) == "mesh" else options
            before = len(looked)
            attempt(name, lambda path, name=name, chosen=chosen: file(project, path, home(name, out, stems), size, of=name, **chosen))
            measured = sides.recorded(item.manifest.get("validation"), name)
            if len(looked) > before and measured and measured.get("suspects"):
                looked[-1]["facts"]["suspected"] = measured["detail"]
    if len(stills) <= FULL_SIZE_PICTURES:
        for name in stills:
            attempt(name, lambda path, name=name: file(project, path, home(name, out, stems), size, of=name))
    else:
        for start in range(0, len(stills), PER_SHEET):
            part = stills[start:start + PER_SHEET]
            try:
                paths = [item.resolve_artifact(name) for name in part]
                sheet = _grid(paths, [path.stem for path in paths], out / f"pictures-{start // PER_SHEET + 1:02d}.png", size, 6)
            except Exception as exc:  # noqa: BLE001
                skipped.append({"file": f"{part[0]} and {len(part) - 1} more", "why": str(exc)})
                continue
            if sheet is not None:
                what = f"pictures {start + 1}-{start + len(part)} of {len(stills)}"
                shown += part
                looked.append({"file": str(paths[0].parent), "kind": "image", "facts": {},
                               "pictures": [_picture(sheet, what, "the asset's pictures")]})
    made = []
    for record in item.manifest.get("artifacts") or []:
        if record.get("role") == "preview":
            try:
                path = item.resolve_artifact(record["path"])
            except Exception as exc:  # noqa: BLE001
                skipped.append({"file": record.get("path"), "why": str(exc)})
                continue
            made.append(_picture(path, f"rendered by the recipe: {record.get('label') or path.stem}", record["path"]))
    _note(project, item, looked, shown)
    return {"looked": looked, "previews": made, "skipped": skipped, "folder": str(out)}


def _note(project, item, looked: list[dict], shown: list[str]) -> None:
    """Which files were drawn, byte for byte, and from which sides. `review` compares its verdict with this."""
    views = {name: ["picture"] for name in shown}
    for row in looked:
        if row["kind"] != "reference" and Path(row["file"]).is_file():
            views[item.relative(Path(row["file"]))] = row["facts"].get("views") or [row["kind"]]
    # The manifest as it is now, not as it was before minutes of rendering. An unfinished asset belongs to its job.
    fresh = project.asset(item.id)
    if not views or fresh.manifest.get("status") not in (None, "COMPLETE"):
        return
    noted = {record["file"]: record for record in fresh.manifest.get("looks") or [] if isinstance(record, dict) and record.get("file")}
    for name, seen in views.items():
        digest = sha256_file(fresh.resolve_artifact(name))
        before = noted.get(name) or {}
        noted[name] = {"file": name, "sha256": digest, "at": now_iso(),
                       "views": list(dict.fromkeys([*(before.get("views") or [] if before.get("sha256") == digest else []), *seen]))}
    fresh.manifest["looks"] = item.manifest["looks"] = list(noted.values())
    fresh.save()
