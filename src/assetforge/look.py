"""`assetforge look`: turn any result into pictures a reviewer can judge.

A model, a sound or a clip is not something a language model (or a person at a
terminal) can look at. This makes the pictures: a mesh rendered with its own
materials from several sides, its triangles, and a strip per animation; a sound
as waveform and spectrogram; a clip as a sheet of timed frames; a BVH motion as
stick figures over time and its path on the ground; a texture as itself. Nothing is judged here: `assetforge review` records the judgement.
"""

from __future__ import annotations

import hashlib
import re
import tempfile
from pathlib import Path

from . import adapters, providers
from .util import safe_name

IMAGES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tga", ".tif", ".tiff", ".dds"}
MODELS = {".glb", ".gltf", ".blend", ".stl", ".obj", ".ply", ".fbx"}
SOUNDS = {".wav", ".ogg", ".mp3", ".flac", ".m4a", ".opus", ".aac"}
CLIPS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
MOTION = {".bvh"}
VIEWS = "q34,front,side,back,top,wire"
VIEW_NAMES = ("front", "q34", "side", "back", "q34back", "top", "bottom", "closeup", "wire")
SIZE = 1568  # the longest side a sheet is drawn at by default; --size changes it
# What a finished asset is judged by, in the order a reviewer wants it.
DELIVERED = ("mesh", "texture", "image", "audio", "video", "motion-bvh", "final", "bundle", "page")
FULL_SIZE_PICTURES = 6  # more than this and an asset's pictures are read as pages of one sheet
PER_SHEET = 36


class LookError(RuntimeError):
    pass


class LookUnavailable(LookError):
    """The tool that draws this kind of file is not installed."""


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


def mesh(project, path: Path, out: Path, size: int, of: str, views: str = VIEWS, animations: str = "all",
         frames: int = 8, engine: str = "auto", timeout: float = 1800) -> tuple[list[dict], dict]:
    provider = providers.get("blender", project)
    if not provider.get("available"):
        raise LookUnavailable(f"a model needs Blender to be rendered: {provider.get('reason') or 'not installed'}")
    name = safe_name(path.stem)
    folder = out / f"{name}-views"
    folder.mkdir(parents=True, exist_ok=True)
    for stale in [*folder.glob("view-*.png"), *folder.glob("anim-*.png")]:
        stale.unlink()
    args = [f"--out-dir={folder}", f"--views={views}", f"--animations={animations}", f"--frames={frames}",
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
    labels = [item["name"] for item in report["views"]]
    if shots:
        sheet = _grid(shots, labels, out / f"{name}-views.png", size, 3 if len(shots) > 2 else len(shots))
        pictures += ([_picture(sheet, "views: " + ", ".join(labels), of)] if sheet is not None
                     else [_picture(shot, f"view {label}", of) for shot, label in zip(shots, labels)])
    for index, strip in enumerate(report["animations"]):
        files = [folder / file_name for file_name in strip["files"]]
        what = f"animation {strip['name']!r}, {strip['seconds']:g} s, {len(files)} moments in reading order"
        times = [f"{strip['seconds'] * step / max(len(files), 1):.2f}s" for step in range(len(files))]
        sheet = _grid(files, times, out / f"{name}-anim-{index:02d}.png", size, 4)
        pictures += [_picture(sheet, what, of)] if sheet is not None else [_picture(shot, what, of) for shot in files]
    facts = {key: report[key] for key in ("engine", "objects", "materials", "dimensions", "seconds")}
    facts["single_views"] = str(folder)
    if note:
        facts["note"] = note
    return pictures, facts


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
    out = out or item.path("previews", "look")
    looked: list[dict] = []
    skipped: list[dict] = []
    given = [record["path"] for record in item.manifest.get("inputs") or [] if record.get("kind") == "image" and record.get("path")]
    stems = [Path(name).stem.lower() for name in [record["path"] for record in subjects(item)]]
    given_stems = [Path(name).stem.lower() for name in given]

    def home(name: str, base: Path, among: list[str]) -> Path:
        """Pictures are named after the file; files that share a name get a folder each, or one would hide the other."""
        shared = among.count(Path(name).stem.lower()) > 1
        return base / hashlib.sha256(name.encode("utf-8")).hexdigest()[:8] if shared else base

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
            attempt(name, lambda path, name=name: file(project, path, home(name, out, stems), size, of=name, **options))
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
    return {"looked": looked, "previews": made, "skipped": skipped, "folder": str(out)}
