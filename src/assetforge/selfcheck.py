"""Self-checks: the payload checks `doctor` shows and `assetforge verify`.

`verify --quick` needs no external tool: it checks the packaged data and the
tables that must agree, dry-runs every built-in recipe in a temporary project
and runs a small end-to-end smoke (pictures with Pillow, a GLB written from
bytes). Without --quick it also asks each available provider for its
version, runs the official glTF validator on the smoke GLB and an FFmpeg
`audio info` / `video info` on a 0.2 s clip, when those tools are present.
The temporary project is removed afterwards.
"""

from __future__ import annotations

import json
import re
import shutil
import struct
import subprocess
import tempfile
import time
import zlib
from pathlib import Path

from . import __version__

PACKAGE = Path(__file__).resolve().parent
DATA = PACKAGE / "data"
CHECKOUT = PACKAGE.parent.parent  # src/assetforge -> the repository root, when run from a checkout

# Packaged data the code loads by path (pyproject package-data); a wheel
# that misses one of these installs but fails at the first use.
DATA_GLOBS = ("recipes/*.json", "profiles/*.json", "*.mjs", "blender/*.py", "godot/*.gd", "unreal/*.py", "audio/*.txt")


def _item(check_id: str, status: str, detail: str, fix: str | None = None, file: str | None = None) -> dict:
    item = {"id": check_id, "status": status, "detail": detail}
    if fix:
        item["fix"] = fix
    if file:
        item["file"] = file
    return item


def _read(path: Path):
    with open(path, encoding="utf-8-sig") as fh:
        return json.load(fh)


# ----------------------------------------------------------- payload checks
def payload_checks() -> list[dict]:
    """What a broken install or a bad edit breaks: built-in recipes, the step
    tables, schemas and profiles, packaged data. PASS or FAIL each."""
    from . import recipes, runner

    checks: list[dict] = []
    bad = []
    count = 0
    for path in sorted(recipes.builtin_dir().glob("*.json")):
        try:
            recipes._validate(_read(path), str(path))
            count += 1
        except (OSError, ValueError) as exc:
            bad.append(_item(f"recipe:{path.stem}", "FAIL", str(exc), "repair the recipe file or reinstall AssetForge", str(path)))
    checks.extend(bad)
    if not bad:
        checks.append(_item("recipes", "PASS", f"{count} built-in recipe(s) load and name only known steps"))

    handlers, steps = set(runner.HANDLERS), set(recipes.STEP_NAMES)
    if handlers == steps:
        checks.append(_item("step-handlers", "PASS", f"{len(steps)} step(s), each with a handler"))
    else:
        checks.append(_item("step-handlers", "FAIL",
                            f"runner.HANDLERS and recipes.STEP_NAMES differ: only handlers {sorted(handlers - steps)}, "
                            f"only step names {sorted(steps - handlers)}",
                            "add the missing entry to runner.HANDLERS or recipes.STEP_NAMES", str(PACKAGE / "runner.py")))

    for label, folder, required in (("profiles", DATA / "profiles", True), ("schemas", CHECKOUT / "schemas", False)):
        if not folder.is_dir():
            if required:
                checks.append(_item(label, "FAIL", f"{folder} is missing", "reinstall AssetForge"))
            continue
        broken = []
        files = sorted(folder.glob("*.json"))
        for path in files:
            try:
                if not isinstance(_read(path), dict):
                    raise ValueError("not a JSON object")
            except (OSError, ValueError) as exc:
                broken.append(_item(f"{label}:{path.stem}", "FAIL", f"does not parse: {exc}", f"repair {path.name}", str(path)))
        checks.extend(broken)
        if not broken:
            checks.append(_item(label, "PASS", f"{len(files)} file(s) parse"))

    missing = [pattern for pattern in DATA_GLOBS if not any(DATA.glob(pattern))]
    if missing:
        checks.append(_item("data-files", "FAIL", f"no packaged data for {', '.join('data/' + m for m in missing)}",
                            "reinstall AssetForge; the package data is incomplete", str(DATA)))
    else:
        checks.append(_item("data-files", "PASS", "packaged data present: " + ", ".join("data/" + m for m in DATA_GLOBS)))
    return checks


def table_checks() -> list[dict]:
    """HANDLERS, STEP_NAMES, STEP_PROVIDERS and the recipe schema's step enum agree."""
    from . import recipes, runner

    steps = set(recipes.STEP_NAMES)
    checks = []
    providers_keys = set(runner.STEP_PROVIDERS)
    if providers_keys == steps:
        checks.append(_item("table:step-providers", "PASS", "every step has a provider entry"))
    else:
        checks.append(_item("table:step-providers", "FAIL",
                            f"runner.STEP_PROVIDERS and recipes.STEP_NAMES differ: only providers {sorted(providers_keys - steps)}, "
                            f"only step names {sorted(steps - providers_keys)}",
                            "enter the step in runner.STEP_PROVIDERS", str(PACKAGE / "runner.py")))
    schema_path = CHECKOUT / "schemas" / "recipe.schema.json"
    if schema_path.is_file():
        try:
            enum = set(_read(schema_path)["properties"]["steps"]["items"]["enum"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            checks.append(_item("table:schema-steps", "FAIL", f"cannot read the steps enum: {exc}", None, str(schema_path)))
        else:
            if enum == steps:
                checks.append(_item("table:schema-steps", "PASS", "the recipe schema lists every step"))
            else:
                checks.append(_item("table:schema-steps", "FAIL",
                                    f"schema steps enum and recipes.STEP_NAMES differ: only schema {sorted(enum - steps)}, "
                                    f"only step names {sorted(steps - enum)}",
                                    "update schemas/recipe.schema.json", str(schema_path)))
    return checks


def version_checks() -> list[dict]:
    """VERSION, pyproject.toml and the package agree (only from a checkout)."""
    version_file, pyproject = CHECKOUT / "VERSION", CHECKOUT / "pyproject.toml"
    if not (version_file.is_file() and pyproject.is_file()):
        return []
    found = {"VERSION": version_file.read_text(encoding="utf-8").strip(), "__init__": __version__}
    match = re.search(r'^version = "([^"]+)"', pyproject.read_text(encoding="utf-8"), re.M)
    found["pyproject.toml"] = match.group(1) if match else None
    if len(set(found.values())) == 1:
        return [_item("version-mirrors", "PASS", f"{__version__} in VERSION, pyproject.toml and the package")]
    return [_item("version-mirrors", "FAIL", ", ".join(f"{key} {value}" for key, value in found.items()),
                  "make VERSION, pyproject.toml and src/assetforge/__init__.py agree", str(version_file))]


# ------------------------------------------------------------------ fixtures
def _png(path: Path, size: int = 64) -> Path:
    """A small RGBA gradient written from bytes, so no image library is needed."""
    rows = b"".join(b"\x00" + b"".join(bytes(((x * 4) % 256, (y * 4) % 256, 128, 255)) for x in range(size)) for y in range(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return path


def _subject_png(path: Path, size: int = 64) -> Path:
    """A filled figure on a plain white background (what image-cutout and
    image-lattice expect), written from bytes like `_png`."""
    def pixel(x: int, y: int) -> bytes:
        # A rounded body: wider at the hips, so a lattice band has something to move.
        cx, half = size / 2, size * (0.16 + 0.10 * (y / size))
        inside = size * 0.15 <= y <= size * 0.85 and abs(x + 0.5 - cx) <= half
        return bytes((200, 80 + y, 60, 255)) if inside else bytes((255, 255, 255, 255))

    rows = b"".join(b"\x00" + b"".join(pixel(x, y) for x in range(size)) for y in range(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return path


def _glb(path: Path) -> Path:
    """One indexed triangle with normals and a material: a valid glTF 2.0 binary."""
    binary = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0) + struct.pack("<9f", 0, 0, 1, 0, 0, 1, 0, 0, 1) + struct.pack("<3I", 0, 1, 2)
    doc = {
        "asset": {"version": "2.0", "generator": "AssetForge verify"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": "Triangle"}],
        "meshes": [{"name": "Triangle", "primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2, "material": 0, "mode": 4}]}],
        "materials": [{"name": "Mat", "pbrMetallicRoughness": {"baseColorFactor": [0.8, 0.2, 0.2, 1], "metallicFactor": 0, "roughnessFactor": 0.7}}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]},
            {"bufferView": 1, "componentType": 5126, "count": 3, "type": "VEC3"},
            {"bufferView": 2, "componentType": 5125, "count": 3, "type": "SCALAR"},
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 36, "target": 34962},
            {"buffer": 0, "byteOffset": 36, "byteLength": 36, "target": 34962},
            {"buffer": 0, "byteOffset": 72, "byteLength": 12, "target": 34963},
        ],
        "buffers": [{"byteLength": len(binary)}],
    }
    text = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    total = 12 + 8 + len(text) + 8 + len(binary)
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(text), 0x4E4F534A) + text
                     + struct.pack("<II", len(binary), 0x004E4942) + binary)
    return path


def _wav(path: Path, seconds: float = 0.2) -> Path:
    import math
    import wave

    rate = 22050
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(rate)
        fh.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(int(rate * seconds))))
    return path


class _Fixtures:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        self.png = _png(root / "verify.png")
        self.glb = _glb(root / "verify.glb")
        self.folder = root / "frames"
        self.folder.mkdir(exist_ok=True)
        _png(self.folder / "a.png", 16)
        self.text = root / "verify.txt"
        self.text.write_text("verify: a line\n", encoding="utf-8")

    def for_kind(self, kind: str) -> Path:
        return {"image": self.png, "mesh": self.glb, "directory": self.folder}.get(kind, self.text)


def _dry_inputs(recipe: dict, fixtures: _Fixtures) -> dict:
    inputs = {}
    spec = recipe.get("input") or {}
    if spec.get("name") and spec.get("required"):
        inputs[spec["name"]] = fixtures.for_kind(spec.get("kind", "file"))
    for name, item in (recipe.get("inputs") or {}).items():
        if item.get("required"):
            inputs[name] = fixtures.for_kind(item.get("kind", "file"))
    return inputs


def _dry_params(recipe: dict) -> dict[str, str]:
    overrides = {}
    for name, spec in (recipe.get("params") or {}).items():
        if spec.get("required") and spec.get("default") in (None, ""):
            choices = spec.get("choices")
            overrides[name] = str(choices[0]) if choices else ("1" if spec.get("type") == "integer" else "verify")
    if "comfyforge.workflow" in recipe.get("steps", []):
        overrides["workflow"] = "verify"  # needed unless a graph file is given, so not marked required
    if "acestep.edit" in recipe.get("steps", []):
        overrides["tags"] = "verify"  # every task but one needs them
    return overrides


# ------------------------------------------------------------------ the run
class _Run:
    def __init__(self):
        self.checks: list[dict] = []
        self.skipped: list[dict] = []
        self.failures: list[dict] = []

    def add(self, item: dict, seconds: float = 0.0) -> None:
        self.checks.append({"id": item["id"], "status": item["status"], "detail": item["detail"], "seconds": round(seconds, 3)})
        if item["status"] == "FAIL":
            self.failures.append({"check": item["id"], "file": item.get("file"), "cause": item["detail"]})

    def skip(self, check_id: str, reason: str) -> None:
        self.checks.append({"id": check_id, "status": "SKIPPED", "detail": reason, "seconds": 0.0})
        self.skipped.append({"id": check_id, "reason": reason})

    def timed(self, check_id: str, func) -> None:
        """Run func() -> (status, detail[, file]); any exception is a FAIL with its message."""
        start = time.perf_counter()
        try:
            result = func()
        except Exception as exc:  # noqa: BLE001 - a self-check reports, it does not crash
            result = ("FAIL", f"{type(exc).__name__}: {exc}")
        status, detail = result[0], result[1]
        file = result[2] if len(result) > 2 else None
        self.add(_item(check_id, status, detail, file=file), time.perf_counter() - start)


def _quick_providers(project) -> None:
    """In --quick, answer provider lookups for the temporary project from
    Pillow alone: no tool is probed (detection runs a dozen subprocesses),
    so steps that need one report it missing instead of running it."""
    from . import providers

    try:
        import PIL

        version = getattr(PIL, "__version__", None)
    except ImportError:
        version = None
    pillow = {"id": "pillow", "title": "Pillow image processing", "available": bool(version), "version": version,
              "reason": None if version else "Pillow is not installed"}
    providers.preset(project, [pillow])


def run(quick: bool = False, project=None) -> dict:
    """Every self-check; `failures` empty means healthy."""
    from . import exporters, providers, recipes, runner
    from .store import Project

    started = time.perf_counter()
    result = _Run()
    for item in payload_checks():
        result.add(item)
    for item in table_checks():
        result.add(item)
    for item in version_checks():
        result.add(item)
    if project is not None:
        broken = recipes.problems(project)
        for item in broken:
            result.add(_item(f"project-recipe:{item['stem']}", "FAIL", item["error"], file=item["file"]))
        if not broken:
            result.add(_item("project-recipes", "PASS", f"every recipe in {project.root / 'recipes'} loads"))

    temp = Path(tempfile.mkdtemp(prefix="assetforge-verify-"))
    try:
        with providers.snapshot():
            work = Project.init(temp / "project", "verify")
            if quick:
                _quick_providers(work)
            fixtures = _Fixtures(temp / "fixtures")

            def dry_runs():
                failed = []
                builtin = recipes.load_all()
                for rid, recipe in builtin.items():
                    try:
                        params = recipes.resolve_params(recipe, _dry_params(recipe))
                        report, _, _ = runner.execute(work, recipe, _dry_inputs(recipe, fixtures), params, dry_run=True)
                        if not report.get("dry_run"):
                            failed.append(f"{rid}: not a dry-run report")
                    except Exception as exc:  # noqa: BLE001
                        failed.append(f"{rid}: {type(exc).__name__}: {exc}")
                if failed:
                    return "FAIL", "; ".join(failed[:5]) + (f" (+{len(failed) - 5} more)" if len(failed) > 5 else "")
                return "PASS", f"{len(builtin)} recipe(s) dry-run with placeholder inputs"

            result.timed("dry-run:all-recipes", dry_runs)

            def smoke(recipe_id: str, inputs: dict, export: bool):
                def check():
                    recipe = recipes.get(recipe_id)
                    job, asset, _ = runner.execute(work, recipe, inputs, recipes.resolve_params(recipe, {}))
                    if job.data["status"] != "SUCCEEDED":
                        return "FAIL", f"job {job.data['status']}: {job.data.get('error')}"
                    report = exporters.validate_asset(work, asset)
                    if report["status"] == "FAIL":
                        bad = [f"{item['id']}: {item['detail']}" for item in report["checks"] if item["status"] == "FAIL"]
                        return "FAIL", "validate: " + "; ".join(bad[:3])
                    detail = f"run, validate {report['status']}"
                    if export:
                        plan = exporters.export(work, asset, "generic", dry_run=True)
                        if plan["status"] == "FAIL":
                            return "FAIL", "export generic --dry-run: " + "; ".join(
                                item["detail"] for item in plan["checks"] if item["status"] == "FAIL")
                        detail += f", export generic --dry-run {plan['status']}"
                    return "PASS", detail
                return check

            pillow = providers.get("pillow", work).get("available")
            subject = _subject_png(fixtures.root / "subject.png")
            for recipe_id, inputs in (("image-prep", {"image": fixtures.png}), ("texture-pbr", {"image": fixtures.png}),
                                      ("pixel-art", {"image": fixtures.png}), ("image-cutout", {"image": subject}),
                                      ("image-finish", {"image": fixtures.png}), ("image-lattice", {"image": subject})):
                if quick and recipe_id == "image-lattice":
                    # Its numpy import alone costs ~0.4 s; --quick stays under a second, the full run covers it.
                    result.skip(f"smoke:{recipe_id}", "--quick")
                elif pillow:
                    result.timed(f"smoke:{recipe_id}", smoke(recipe_id, inputs, export=True))
                else:
                    result.skip(f"smoke:{recipe_id}", "Pillow is not installed")
            result.timed("smoke:glb-inspect", smoke("glb-inspect", {"mesh": fixtures.glb}, export=False))

            if quick:
                for check_id in ("providers:versions", "official:gltf-validator", "ffmpeg:audio-info", "ffmpeg:video-info"):
                    result.skip(check_id, "--quick")
            else:
                _full_checks(result, work, fixtures)
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    return {
        "schema": 1,
        "version": __version__,
        "mode": "quick" if quick else "full",
        "checks": result.checks,
        "skipped": result.skipped,
        "failures": result.failures,
        "seconds": round(time.perf_counter() - started, 2),
    }


def _full_checks(result: _Run, work, fixtures: _Fixtures) -> None:
    from . import official, providers

    items = providers.detect(work)

    def versions():
        available = [item for item in items if item.get("available")]
        silent = [item["id"] for item in available if not item.get("version")]
        detail = f"{len(available)} of {len(items)} provider(s) available"
        if silent:
            return "FAIL", detail + f"; no version answer from {', '.join(silent)}"
        return "PASS", detail + ": " + ", ".join(f"{item['id']} {item['version']}" for item in available)

    result.timed("providers:versions", versions)

    if official.available(work):
        def validator():
            check = official.check(work, fixtures.glb)
            status = "PASS" if check["status"] in ("PASS", "WARNING") else "FAIL"
            return status, f"{check['status']}: {check['detail']}"
        result.timed("official:gltf-validator", validator)
    else:
        result.skip("official:gltf-validator", "the official glTF validator is not installed")

    ffmpeg = providers.get("ffmpeg", work).get("path")
    if not ffmpeg:
        result.skip("ffmpeg:audio-info", "FFmpeg is not installed")
        result.skip("ffmpeg:video-info", "FFmpeg is not installed")
        return
    from . import audioedit
    from . import video as video_lib

    def audio_info():
        info = audioedit.info(ffmpeg, _wav(fixtures.root / "clip.wav"))
        return "PASS", f"audio info read {json.dumps(info)[:160]}"

    def video_info():
        clip = fixtures.root / "clip.mp4"
        made = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                               "testsrc=size=64x64:rate=10", "-t", "0.2", "-pix_fmt", "yuv420p", str(clip)],
                              capture_output=True, text=True, timeout=60)
        if made.returncode != 0 or not clip.is_file():
            return "FAIL", f"FFmpeg could not make a test clip: {(made.stderr or '').strip()[-300:]}"
        info = video_lib.info(ffmpeg, clip)
        return "PASS", f"video info read {json.dumps(info)[:160]}"

    result.timed("ffmpeg:audio-info", audio_info)
    result.timed("ffmpeg:video-info", video_info)
