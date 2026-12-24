"""MESH-SIDES: does a model hold up from every side, or only in the picture it was judged by?

A reference picture laid over simple geometry looks right from the front and is smeared,
mirrored, flat or open everywhere else, and every structural check passes it. AssetForge has no
detector of its own for that: `eyeproof model` (Ultimate AI Starter Bundle, 1.1.0 or later) reads
the mesh, measures twelve sides and draws them on one sheet. What it suspects is a WARNING here
with the side to open, never a FAIL: grain, symmetry and touching parts can be meant. Without it
the check is NOT_TESTED and names the command. Nothing waits for it and nothing is refused.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from . import providers
from .glb import _parse, GlbError
from .store import StoreError
from .util import run, safe_name, sha256_file

CHECK = "MESH-SIDES"
SECONDS = 300.0  # one model; ASSETFORGE_SIDES_TIMEOUT changes it
KEPT = 12        # suspects kept on the record; the count is always the whole one
# eyeproof's view names in the words `assetforge look --views` takes. Both count degrees from the front, the same way round.
VIEWS = {"front": "front", "yaw45": "front-right", "yaw90": "right", "yaw135": "back-right", "back": "back", "yaw225": "back-left",
         "yaw270": "left", "yaw315": "front-left", "above": "top", "below": "bottom", "high-back": "215:40", "low-front": "35:-40"}
MOST = 8         # models of one run measured by themselves; the record names the rest
_measured: dict[tuple, tuple[dict, Path | None]] = {}


def starter(path) -> list[str]:
    """How to start this eyeproof: a program as it is, its Python file with the Python on PATH."""
    path = Path(path).absolute()  # it runs in a folder of its own
    if path.suffix.lower() == ".py":
        return [shutil.which("python") or shutil.which("python3") or sys.executable, str(path)]
    return [str(path)]


def switched_off() -> bool:
    return os.environ.get("ASSETFORGE_SIDES", "").strip().lower() in ("0", "off", "false", "no")


def _timeout() -> float:
    try:
        value = float(os.environ.get("ASSETFORGE_SIDES_TIMEOUT") or SECONDS)
    except ValueError:
        return SECONDS
    return value if value > 0 else SECONDS


def not_measured(why: str, name: str) -> dict:
    return {"id": CHECK, "status": "NOT_TESTED",
            "detail": f"the sides were not measured: {why}. By hand: eyeproof model {name} --out SHEET.png"}


def _words(suspect: dict) -> dict:
    """One suspect as {kind, detail, value?, view?}, whichever word this eyeproof uses for the text."""
    row = {"kind": str(suspect.get("kind") or "suspect")}
    row["detail"] = next((str(suspect[key]) for key in ("detail", "what", "why") if suspect.get(key)), "")
    if isinstance(suspect.get("value"), (int, float)):
        row["value"] = suspect["value"]
    view = str(suspect.get("view") or "")
    if view:
        row["view"] = VIEWS.get(view, view)
    return row


def _reference(result: dict) -> dict | None:
    """Which side the reference picture shows, when an outline could be read from it."""
    rows = result.get("references") or result.get("reference") or []
    row = next((item for item in ([rows] if isinstance(rows, dict) else rows) if isinstance(item, dict)), None)
    if row is None:
        return None
    best = row.get("best_view")
    overlap = row.get("best_overlap") if best else row.get("outline_overlap")
    if overlap is None:
        return None
    view = str(best or row.get("view") or "front")
    return {"view": VIEWS.get(view, view), "overlap": overlap}


def recorded(checks, name: str) -> dict | None:
    """The MESH-SIDES result a manifest holds for this mesh."""
    return next((item for item in checks or [] if isinstance(item, dict) and item.get("id") == CHECK
                 and item.get("artifact") in (name, Path(name).name)), None)


HULLS = re.compile(r"(-(conv)?colonly|_(conv)?colonly)$|^(UCX|UBX|USP|UCP)_", re.I)


def _hulls(path: Path) -> int:
    """How many nodes are collision hulls (Godot and Unreal names): they cover the model and are never seen in a game."""
    try:
        return sum(1 for node in _parse(path)[0].get("nodes") or [] if HULLS.search(str(node.get("name") or "")))
    except (GlbError, OSError, AttributeError, TypeError):
        return 0


def check(project, path: Path, reference: Path | None = None, front: float | None = None, flat: bool = False,
          sheet: Path | None = None, known: dict | None = None) -> dict:
    """The MESH-SIDES check of one model file. `sheet` is where the picture of the twelve sides goes (None:
    it is not kept). `known` is the result on record: it stands while the file, the reference and the tool are
    the ones it was measured with, so validating again costs nothing."""
    path = Path(path)
    if flat:
        return {"id": CHECK, "status": "NOT_TESTED", "detail": "declared flat: a card has no other sides to measure"}
    if _hulls(path):
        return not_measured("the file holds collision hulls that cover the model; measure the model they were made for", path.name)
    if switched_off():
        return not_measured("ASSETFORGE_SIDES=0 switches this check off", path.name)
    tool = providers.get("eyeproof", project)
    if not tool.get("available"):
        return not_measured(str(tool.get("reason") or "eyeproof is not installed"), path.name)
    now = {"tool": f"eyeproof {tool.get('version')}", "sha256": sha256_file(path),
           "reference": sha256_file(reference) if reference else None, "front": front}
    before = (known or {}).get("measured") or {}
    if (before.get("tool"), before.get("sha256")) == (now["tool"], now["sha256"]) \
            and (reference is None or before.get("reference") == now["reference"]) \
            and (front is None or before.get("front") == front):
        return {key: value for key, value in known.items() if key != "artifact"}
    key = tuple(now.values())
    row, drawn = _measured.get(key) or (None, None)
    if row is None or (sheet is not None and (drawn != sheet or not sheet.is_file())):
        row = _measure(tool, path, reference, front, sheet, now)
        _measured[key] = (row, sheet)
    return dict(row)


def picture_of(asset, known: dict | None) -> Path | None:
    """The picture this model was made from, where the record says so: the one it was measured with before, or the
    picture an image-to-3D run started from. Any other picture input may be a texture or a sheet of several views."""
    name = (known or {}).get("reference")
    if not name and (asset.manifest.get("source") or {}).get("recipe") == "comfy-3d":
        given = [item.get("path") for item in asset.manifest.get("inputs") or [] if item.get("kind") == "image"]
        name = given[0] if len(given) == 1 else None
    if not name:
        return None
    try:
        return asset.resolve_artifact(name)
    except StoreError:
        return None


def of_asset(project, asset, path: Path, name: str, keep: bool = True, reference: Path | None = None,
             front: float | None = None) -> dict:
    """The check of one mesh of an asset. With `keep` the sheet of the sides becomes a preview of the asset; the
    caller saves the manifest. What the last measurement was told (the picture, which way is front) still holds."""
    known = recorded(asset.manifest.get("validation"), name)
    if front is None:
        front = ((known or {}).get("measured") or {}).get("front")
    picture = Path(reference) if reference else picture_of(asset, known)
    sheet = asset.path("previews", f"{safe_name(Path(path).stem)}-sides.png") if keep else None
    row = check(project, path, picture, front, bool(asset.manifest.get("flat")), sheet, known)
    if "sheet" not in row and row.get("measured") and sheet is not None and sheet.is_file():
        row["sheet"] = asset.add_artifact(sheet, "preview", "every side, measured by eyeproof", save=False)["path"]
    if "reference" not in row and row.get("measured") and picture is not None:
        try:
            row["reference"] = asset.relative(picture)
        except StoreError:
            row["reference"] = picture.name  # a picture outside the project is named, not linked
    return row


def _measure(tool: dict, path: Path, reference, front, sheet, now: dict) -> dict:
    # The run gets a folder of its own, so every path is a whole one: a caller may have named them from where it stands.
    command = [*((tool.get("details") or {}).get("command") or starter(tool["path"])), "model", str(path.absolute())]
    if reference:
        command += ["--reference", str(Path(reference).absolute())]
    if front is not None:
        command += [f"--front={front:g}"]
    with tempfile.TemporaryDirectory(prefix="assetforge-sides-") as folder:
        # Drawn in a folder of its own and moved to its place only when the run was whole.
        drawn = Path(folder) / "sides.png"
        done = run([*command, "--out", str(drawn)], timeout=_timeout(), cwd=folder, isolate_python=True, end_tree=True)
        try:
            result = json.loads(done.get("stdout") or "")
        except ValueError:
            result = None
        if done.get("timed_out"):
            return not_measured(f"eyeproof ran past {_timeout():g} s (ASSETFORGE_SIDES_TIMEOUT raises it)", path.name)
        if done.get("returncode") != 0 or not isinstance(result, dict) or not isinstance(result.get("suspects_total"), int):
            said = result.get("error") if isinstance(result, dict) else None
            said = said or done.get("error") or (done.get("stderr") or done.get("stdout") or "").strip()[-300:]
            return not_measured(f"eyeproof gave no measurement ({said or 'exit code ' + str(done.get('returncode'))})", path.name)
        if sheet is not None and drawn.is_file():
            sheet.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(drawn), str(sheet))
    suspects = [_words(item) for item in result.get("suspects") or [] if isinstance(item, dict)]
    total = result["suspects_total"]
    row = {"id": CHECK, "status": "WARNING" if total else "PASS", "measured": now,
           "suspects_total": total, "suspects": suspects[:KEPT]}
    if total:
        told = "; ".join(item["kind"] + (f" {item['value']:g}" if "value" in item else "")
                         + (f" (open the view {item['view']})" if "view" in item else "")
                         + (f": {item['detail']}" if item["detail"] else "") for item in suspects[:3])
        row["detail"] = (f"{now['tool']} suspects {total} thing(s): {told}" + (f"; and {total - 3} more" if total > 3 else "")
                         + ". Open the sides and settle each one")
    else:
        row["detail"] = f"{now['tool']} measured every side and suspects nothing; likeness and taste stay with whoever looks"
    shown = _reference(result) if reference else None
    if shown:
        row["shows"] = shown
    if isinstance(result.get("notes"), list) and result["notes"]:
        row["notes"] = [str(note) for note in result["notes"]][:6]
    return row
