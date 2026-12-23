"""Motion between poses through NVIDIA MotionBricks.

Kimodo makes a clip from words. MotionBricks fills what is between clips: it joins two, closes one into a loop, walks a
gait along a path, or meets any poses at any place. AssetForge ships neither the code nor the weights.
`assetforge motion-setup motionbricks` fetches the pinned commit and its one model into the motion home, builds the
locked runtime with uv, and prepares the model for this graphics card once, which takes some minutes. Upstream has
viewers but writes no file; `motionbricks_worker.py` does that part. The runtime needs an NVIDIA card (TensorRT).
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path

from . import audio, checkouts, motion
from .util import run

CHECKOUT = checkouts.Checkout(
    "motionbricks", "MotionBricks (motion between poses)", "0.2.0", "https://github.com/NVlabs/motionbricks.git",
    "54fc563aeaaf819a753d72cc9fdc6713989cdd43", "motionbricks/assets/onnx/soma/mmm_v6_soma_fp32.onnx",
    "Apache-2.0 (code); NVIDIA Open Model Agreement (SOMA weights)", 5000.0, ("motion-inbetween",))
MODEL = CHECKOUT.marker
MODES = ("join", "loop", "path", "keys")
RATE, CONTEXT = 30, 4  # the model's frames per second, and the poses it reads at a gap
TOKENS = (6, 16)  # how long one gap may be with the pinned model, in its own unit of four frames


class MotionBricksError(RuntimeError):
    pass


def home() -> Path:
    return motion.home() / "motionbricks"


def plans() -> Path:
    """Where TensorRT keeps the model prepared for this card; it outlives a new checkout."""
    return home() / "plans"


def override() -> Path | None:
    """A checkout the user built: MOTIONBRICKS_ROOT. Selecting it is a decision, so nothing else is tried."""
    value = os.environ.get("MOTIONBRICKS_ROOT", "").strip()
    return Path(os.path.expandvars(os.path.expanduser(value))) if value else None


def root() -> Path:
    return override() or home() / CHECKOUT.folder


def problem() -> str:
    """Why it cannot run, with the fix; "" when it can."""
    folder, external = root(), override() is not None
    if external:
        if not (folder / "motionbricks" / "model").is_dir():
            return f"MOTIONBRICKS_ROOT points at {folder}: no motionbricks package there; fix it, or unset it and run `assetforge motion-setup motionbricks`"
        if not checkouts.venv_python(folder).is_file():
            return f"MOTIONBRICKS_ROOT points at {folder}: no .venv there; run `uv sync --locked --python 3.12` in it"
    elif not checkouts.proved(folder, CHECKOUT):
        return "not installed; run `assetforge motion-setup motionbricks` (about 5 GB; needs an NVIDIA card, uv, git and git-lfs)"
    model = folder / MODEL
    if not model.is_file() or checkouts.is_pointer(model):
        return f"the SOMA model was not fetched in {folder}; run " + (
            f"`git lfs pull --include {MODEL}` there" if external else "`assetforge motion-setup motionbricks` again")
    return ""


def runtime_state() -> dict:
    reason, folder = problem(), root()
    marker = checkouts.read_marker(folder) or {}
    return {
        "id": "motionbricks",
        "title": "Motion between poses: MotionBricks joins and loops clips, walks a path, meets key poses",
        "kind": "runtime",
        "path": None if reason else str(checkouts.venv_python(folder)),
        "version": None if reason else CHECKOUT.version if not override() else "your own checkout",
        "available": not reason,
        "capabilities": ["motion.inbetween"],
        "details": {"home": str(folder), "commit": marker.get("commit"), "licenses": CHECKOUT.licence, "gpu": marker.get("gpu"),
                    "installed": marker.get("installed"), "external_home": str(folder) if override() else None},
        "reason": reason,
        "use": "motion-inbetween: join two clips, close a loop, walk a gait along a path, or meet key poses, as a SOMA BVH",
    }


def _worker(folder: Path, request: dict, work: Path, timeout: float) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    plans().mkdir(parents=True, exist_ok=True)
    request_path, result_path = work / "request.json", work / "result.json"
    result_path.unlink(missing_ok=True)
    request_path.write_text(json.dumps({**request, "root": str(folder), "cache": str(plans())}, indent=1), encoding="utf-8")
    worker = Path(__file__).with_name("motionbricks_worker.py")
    with audio.gpu_lock():
        done = run([str(checkouts.venv_python(folder)), "-I", str(worker), str(request_path), str(result_path)], timeout=timeout, cwd=work,
                   isolate_python=True)
    (work / "worker.log").write_text((done.get("stdout") or "") + (done.get("stderr") or ""), encoding="utf-8")
    if done["returncode"] != 0 or not result_path.is_file():
        said = checkouts.tail(done, 60)
        # The worker ends with one plain sentence when the request is at fault; a traceback is everything else.
        lines = said.splitlines()
        raise MotionBricksError(said if "Traceback" in said else (
            lines[-1] if lines else f"MotionBricks ended without a word (exit code {done['returncode']})"))
    return json.loads(result_path.read_text(encoding="utf-8"))


def setup(log=print) -> dict:
    """Fetch, build and prepare. Idempotent: what is there and at the pinned commit is kept."""
    entry = {"runtime": "motionbricks", "path": str(root()), "ok": False}
    if override():
        entry.update(ok=not problem(), error=problem() or None, note="MOTIONBRICKS_ROOT is set: your own checkout is used as it is")
        return entry
    if not audio._gpu_present():
        raise MotionBricksError("MotionBricks runs its model with TensorRT, which needs an NVIDIA card; none was found")
    try:
        with checkouts.one_setup(home() / "setup.lock", log):
            return _setup(entry, log)
    except checkouts.CheckoutError as exc:
        entry["error"] = str(exc)
        return entry


def _setup(entry: dict, log) -> dict:
    folder = root()
    try:
        checkouts.place(CHECKOUT, home(), log, lfs=(MODEL,))
        checkouts.uv_sync(folder, log, "about 3 GB")
        log("preparing the model for this card (some minutes the first time)")
        ready = _worker(folder, {"mode": "prepare"}, home() / "smoke", timeout=3600)
    except checkouts.CheckoutError as exc:
        entry["error"] = str(exc)
        return entry
    except audio.AudioError as exc:  # the GPU stayed busy: nothing was learned about the install
        entry["error"] = f"everything is in place, but the model was not tried: {exc}; run this again when the GPU is free"
        return entry
    except MotionBricksError as exc:
        if checkouts.card_full(exc):
            entry["error"] = f"everything is in place, but the graphics card had no room to try the model: {exc}; run this again when it is free"
            return entry
        (folder / checkouts.MARKER).unlink(missing_ok=True)
        entry["error"] = f"the model did not load: {exc}"
        return entry
    checkouts.write_marker(folder, CHECKOUT, gpu=ready.get("gpu"))
    entry.update(ok=True, gpu=ready.get("gpu"), prepare_seconds=ready.get("load_seconds"))
    return entry


def _number(name: str, value, least: float | None = None) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise MotionBricksError(f"{name} must be seconds as a number, not {value!r}" if name != "speed" else
                                f"speed must be metres per second as a number, not {value!r}") from None
    if not math.isfinite(number) or (least is not None and number < least):
        raise MotionBricksError(f"{name} must be {least:g} or more, not {value!r}")
    return number


def _gap(name: str, seconds: float | None) -> None:
    """A length the model cannot make. A checkout of the user's own may hold another model: its worker decides."""
    if seconds is None or override() or TOKENS[0] <= round((seconds * RATE + 7) / 4) <= TOKENS[1]:
        return
    shortest, longest = ((4 * count - 7) / RATE for count in TOKENS)
    raise MotionBricksError(f"{name}: one gap lasts {shortest:.2f} to {longest:.2f} s with this model, not {seconds:g} s; "
                            "for a longer one put a pose in between (mode=keys)")


def request_for(params: dict, has_to: bool) -> dict:
    """The worker's request from the recipe's params; every mistake is told before the model loads."""
    path_text, keys_text = str(params.get("path") or "").strip(), str(params.get("keys") or "").strip()
    mode = str(params.get("mode") or "auto")
    if mode == "auto":
        mode = "keys" if keys_text else "path" if path_text else "join" if has_to else "loop"
    if mode not in MODES:
        raise MotionBricksError(f"mode must be auto, {', '.join(MODES)}, not {mode!r}")
    out: dict = {"mode": mode}
    for name in ("start", "end", "to_start", "to_end"):
        out[name] = _number(name, params.get(name), 0)
    for name in ("seconds", "speed"):
        out[name] = _number(name, params.get(name), 0) or None
    _gap("seconds", out["seconds"])
    for first, last in (("start", "end"), ("to_start", "to_end")):
        if out[last] is not None and out[last] <= (out[first] or 0):
            raise MotionBricksError(f"{last} ({out[last]:g}) must be after {first} ({out[first] or 0:g})")
    if mode == "join" and not has_to:
        raise MotionBricksError("mode=join needs the clip to go on with: --input to=NEXT.bvh")
    if mode == "path":
        try:
            points = [[float(part) for part in point.split(",")] for point in path_text.split()]
        except ValueError:
            points = []
        if len(points) < 2 or any(len(point) != 2 or not all(map(math.isfinite, point)) for point in points):
            raise MotionBricksError('mode=path needs two or more ground points in metres, x,z each: --set "path=0,0 0,3 3,3"')
        if any(math.dist(a, b) <= 0.01 for a, b in zip(points, points[1:])):
            raise MotionBricksError("path names the same point twice in a row")
        out["path"] = points
    if mode == "keys":
        try:
            rows = json.loads(keys_text)
        except ValueError as exc:
            raise MotionBricksError(f"keys must be a JSON list: {exc}") from None
        known = {"clip", "time", "until", "at", "facing", "seconds", "poses"}
        if not isinstance(rows, list) or len(rows) < 2 or not all(isinstance(row, dict) for row in rows):
            raise MotionBricksError('mode=keys needs two or more poses: --set \'keys=[{"time": 0.5}, {"clip": "to", "time": 1, "at": [0, 2]}]\'')
        for number, row in enumerate(rows):
            wrong = sorted(set(row) - known)
            if wrong:
                raise MotionBricksError(f"keys[{number}] has {', '.join(wrong)}; a pose knows {', '.join(sorted(known))}")
            if row.get("clip") not in (None, "", "source", "to"):
                raise MotionBricksError(f"keys[{number}]: clip must be source or to, not {row['clip']!r}")
            if row.get("clip") == "to" and not has_to:
                raise MotionBricksError(f"keys[{number}] takes its pose from the clip \"to\", which was not given (--input to=CLIP.bvh)")
            at = row.get("at")
            if at is not None and (not isinstance(at, list) or len(at) != 2 or not all(_finite(v) for v in at)):
                raise MotionBricksError(f"keys[{number}]: at must be a ground point [x, z] in metres")
            for name in sorted(known - {"clip", "at"}):
                if row.get(name) is not None and not (_finite(row[name]) and (name == "facing" or row[name] >= 0)):
                    raise MotionBricksError(f"keys[{number}]: {name} must be a number" + ("" if name == "facing" else ", 0 or more"))
            if row.get("until") is not None and row["until"] <= (row.get("time") or 0):
                raise MotionBricksError(f"keys[{number}]: until ({row['until']:g}) must be after time ({row.get('time') or 0:g})")
            if row.get("poses") is not None and row["poses"] not in range(1, CONTEXT + 1):
                raise MotionBricksError(f"keys[{number}]: poses must be 1 to {CONTEXT}")
            _gap(f"keys[{number}] seconds", row.get("seconds") or None)
        out["keys"] = rows
    return out


def _finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def fit(request: dict, lengths: dict[str, float]) -> None:
    """The request held against how long the clips really are; the worker cuts them the same way."""
    def holds(what: str, clip: str, start: float | None, end: float | None) -> None:
        last = int(math.floor(lengths[clip] * RATE + 1e-6))
        first, stop = round((start or 0) * RATE), last if end is None else min(round(end * RATE), last)
        if stop - first + 1 < CONTEXT:
            raise MotionBricksError(f"{what}: {start or 0:g} to {'the end' if end is None else format(end, 'g')} s holds {max(0, stop - first + 1)} "
                                    f"frame(s) at {RATE} fps, and at least {CONTEXT} are needed; the clip lasts {lengths[clip]:.2f} s")

    if request["mode"] == "keys":
        for number, row in enumerate(request["keys"]):
            begin = row.get("time") or 0.0
            holds(f"keys[{number}]", row.get("clip") or "source", begin, row["until"] if row.get("until") is not None else begin + (CONTEXT - 1) / RATE)
        return
    holds("source", "source", request.get("start"), request.get("end"))
    if request["mode"] == "join":
        holds("to", "to", request.get("to_start"), request.get("to_end"))


def inbetween(request: dict, clips: dict[str, Path], out: Path, work: Path, timeout: float = 1800) -> dict:
    """Run one request; returns the worker's measurements."""
    reason = problem()
    if reason:
        raise MotionBricksError(f"MotionBricks: {reason}")
    out.parent.mkdir(parents=True, exist_ok=True)
    return _worker(root(), {**request, "clips": {name: str(Path(path).resolve()) for name, path in clips.items()},
                            "out": str(Path(out).resolve())}, Path(work).resolve(), timeout)
