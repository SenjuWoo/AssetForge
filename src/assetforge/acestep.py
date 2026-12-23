"""Changing music that already exists, through ACE-Step 1.5's own code.

comfy-forge makes a song from tags (audio-music). ACE-Step can also repaint a stretch of a track, go on after its end,
close it into a loop, cover it in another style, pull an instrument out, or write a part for it; ComfyUI has none of
that, so AssetForge runs the project itself. It ships neither code nor weights: `assetforge audio-setup music-edit`
fetches the pinned commit and the pinned base model into the audio home and builds the locked runtime with uv.
`acestep_worker.py` runs inside it, under the same GPU lock as every other generator; no server, no port.
"""

from __future__ import annotations

import json
import math
import os
import shutil
from pathlib import Path

from . import audio, checkouts
from .util import run

CHECKOUT = checkouts.Checkout(
    "ace-step", "ACE-Step 1.5 (change existing music)", "1.5", "https://github.com/ACE-Music/ACE-Step-1.5.git",
    "2e59c9d00d62c86ddb3d3b779203a20663f001f7", "acestep/inference.py", "MIT (code and weights)", 12300.0, ("audio-music-edit",))
MODEL = "acestep-v15-base"
# (repository, revision, files, folder under checkpoints). The main repository also holds a language model and the
# turbo model, 10 GB in all; editing needs its codec and its text encoder only.
WEIGHTS = (
    ("ACE-Step/Ace-Step1.5", "19671f406d603126926c1b7e2adc169acbcade22", ("vae/*", "Qwen3-Embedding-0.6B/*"), ""),
    ("ACE-Step/acestep-v15-base", "e432212fec32b8965a14ffa57ae653438d6abd14", (), MODEL),
)
TASKS = ("repaint", "extend", "loop", "cover", "extract", "lego", "complete")
# What upstream's prompts name; another word still reaches the model.
TRACKS = ("woodwinds", "brass", "fx", "synth", "strings", "percussion", "keyboard", "guitar", "bass", "drums", "backing_vocals", "vocals")


class AceStepError(RuntimeError):
    pass


def home() -> Path:
    return audio.home() / "ace-step"


def override() -> Path | None:
    """A checkout the user built: ACE_STEP_ROOT. Selecting it is a decision, so nothing else is tried."""
    value = os.environ.get("ACE_STEP_ROOT", "").strip()
    return Path(os.path.expandvars(os.path.expanduser(value))) if value else None


def root() -> Path:
    return override() or home() / CHECKOUT.folder


def checkpoints() -> Path:
    """ACESTEP_CHECKPOINTS_DIR is upstream's own variable for a shared model folder."""
    value = os.environ.get("ACESTEP_CHECKPOINTS_DIR", "").strip()
    if value:
        return Path(os.path.expandvars(os.path.expanduser(value)))
    return override() / "checkpoints" if override() else home() / "checkpoints"


def _weights_in(folder: Path) -> bool:
    """Real model files, not the text pointers a Git clone without LFS leaves in their place."""
    files = list(folder.glob("*.safetensors")) if folder.is_dir() else []
    return bool(files) and not any(checkouts.is_pointer(file) for file in files)


def models() -> list[str]:
    """Every ACE-Step model in the checkpoints folder; one the user adds is usable by its folder name."""
    folder = checkpoints()
    return sorted(p.name for p in folder.glob("acestep-*") if _weights_in(p)) if folder.is_dir() else []


def problem() -> str:
    """Why it cannot run, with the fix; "" when it can."""
    folder = root()
    if override():
        if not (folder / CHECKOUT.marker).is_file():
            return f"ACE_STEP_ROOT points at {folder}: no {CHECKOUT.marker} there; fix it, or unset it and run `assetforge audio-setup music-edit`"
        if not checkouts.venv_python(folder).is_file():
            return f"ACE_STEP_ROOT points at {folder}: no .venv there; run `uv sync --locked --python 3.12` in it"
    elif not checkouts.proved(folder, CHECKOUT):
        return "not installed; run `assetforge audio-setup music-edit` (about 12 GB; needs uv and git, and a GPU to be quick)"
    missing = [name for name in ("vae", "Qwen3-Embedding-0.6B") if not _weights_in(checkpoints() / name)]
    if missing or not models():
        return f"no weights for {', '.join(missing or [MODEL])} in {checkpoints()}; run `assetforge audio-setup music-edit`"
    return ""


def runtime_state() -> dict:
    reason, folder = problem(), root()
    marker = checkouts.read_marker(folder) or {}
    return {
        "id": "ace-step",
        "title": "Change existing music: ACE-Step 1.5 repaints, extends, loops, covers, separates and adds parts",
        "kind": "runtime",
        "path": None if reason else str(checkouts.venv_python(folder)),
        "version": None if reason else "your own checkout" if override() else CHECKOUT.version,
        "available": not reason,
        "capabilities": [f"music.{task}" for task in TASKS],
        "details": {"home": str(folder), "checkpoints": str(checkpoints()), "models": models(), "commit": marker.get("commit"),
                    "licenses": CHECKOUT.licence, "gpu": marker.get("gpu"), "cuda": marker.get("cuda"), "installed": marker.get("installed"),
                    "external_home": str(folder) if override() else None},
        "reason": reason,
        "use": "audio-music-edit: change a stretch of a track, extend it, close it into a loop, cover it, extract or add an instrument",
    }


def _worker(request: dict, work: Path, timeout: float) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    request_path, result_path = work / "request.json", work / "result.json"
    result_path.unlink(missing_ok=True)
    request_path.write_text(json.dumps({**request, "root": str(root()), "checkpoints": str(checkpoints())}, indent=1), encoding="utf-8")
    worker = Path(__file__).with_name("acestep_worker.py")
    done = run([str(checkouts.venv_python(root())), "-I", str(worker), str(request_path)], timeout=timeout, cwd=work, isolate_python=True)
    (work / "worker.log").write_text((done.get("stdout") or "") + (done.get("stderr") or ""), encoding="utf-8")
    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise AceStepError(f"ACE-Step ended without a result: {checkouts.tail(done)}") from None
    if done["returncode"] != 0 or not result.get("ok"):
        raise AceStepError(result.get("error") or checkouts.tail(done))
    return result


def setup(log=print) -> dict:
    """Fetch, build, download the weights and prove the imports. Idempotent: what is there at its pin is kept."""
    entry = {"runtime": "music-edit", "path": str(root()), "ok": False}
    if override():
        entry.update(ok=not problem(), error=problem() or None, note="ACE_STEP_ROOT is set: your own checkout is used as it is")
        return entry
    try:
        with checkouts.one_setup(home() / "setup.lock", log):
            return _setup(entry, log)
    except checkouts.CheckoutError as exc:
        entry["error"] = str(exc)
        return entry


def _setup(entry: dict, log) -> dict:
    folder = root()
    try:
        checkouts.place(CHECKOUT, home(), log)
        checkouts.uv_sync(folder, log, "about 6 GB")
        log(f"downloading the model weights into {checkpoints()} (6.3 GB)")
        _worker({"job": "weights", "weights": [{"repo": repo, "revision": revision, "files": list(files), "folder": sub}
                                               for repo, revision, files, sub in WEIGHTS]}, home() / "smoke", timeout=6 * 3600)
        try:
            ready = _worker({"job": "smoke"}, home() / "smoke", timeout=900)
        except AceStepError as exc:
            if not checkouts.card_full(exc):
                (folder / checkouts.MARKER).unlink(missing_ok=True)  # it does not run: an earlier proof no longer holds
            raise
    except (checkouts.CheckoutError, AceStepError) as exc:
        entry["error"] = str(exc)
        return entry
    facts = {name: ready.get(name) for name in ("torch", "cuda", "gpu")}
    checkouts.write_marker(folder, CHECKOUT, **facts)
    shutil.rmtree(home() / "smoke", ignore_errors=True)
    entry.update(ok=True, **facts)
    return entry


def _seconds(name: str, value) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise AceStepError(f"{name} must be a number, not {value!r}") from None
    if not math.isfinite(number) or number < 0:
        raise AceStepError(f"{name} must be 0 or more, not {value!r}")
    return number


def request_for(params: dict) -> dict:
    """The worker's request from the recipe's params; every mistake is told before the model loads."""
    task = str(params.get("task") or "auto")
    if task not in ("auto", *TASKS):
        raise AceStepError(f"task must be auto, {', '.join(TASKS)}, not {task!r}")
    tracks = [word.strip().lower().replace(" ", "_") for word in str(params.get("tracks") or "").split(",") if word.strip()]
    tags, lyrics = str(params.get("tags") or "").strip(), str(params.get("lyrics") or "").strip()
    start, end, seconds = (_seconds(name, params.get(name)) for name in ("start", "end", "seconds"))
    if task == "auto":
        if tracks:
            raise AceStepError("say what to do with the instruments in tracks: --set task=extract, lego or complete")
        task = "loop" if start is None and end is None else "repaint"
    if task == "repaint" and start is None and end is None:
        raise AceStepError("task=repaint needs the stretch to change: --set start=15 --set end=22 (seconds)")
    if task in ("repaint", "lego") and end is not None and end <= (start or 0):
        raise AceStepError(f"end ({end:g}) must be after start ({start or 0:g})")
    if task in ("extract", "lego") and len(tracks) != 1:
        raise AceStepError(f"task={task} works on one instrument: --set tracks=drums (the model knows {', '.join(TRACKS)})")
    if task == "complete" and not tracks:
        raise AceStepError(f"task=complete needs the instruments to add: --set tracks=drums,bass (the model knows {', '.join(TRACKS)})")
    if task != "extract" and not tags:
        raise AceStepError('describe the music with --set "tags=genre, mood, instruments, tempo"; the model follows it together with the track')
    strength = _seconds("strength", params.get("strength"))
    if strength is not None and strength > 1:
        raise AceStepError(f"strength goes from 0 to 1, not {strength:g}")
    beats = str(params.get("time_signature") or "").strip()
    if beats not in ("", "2", "3", "4", "6"):
        raise AceStepError(f"time_signature must be 2, 3, 4 or 6 beats in a bar, not {beats!r}")
    out = {"task": task, "tags": tags, "lyrics": lyrics, "tracks": tracks, "start": start, "end": end, "seconds": seconds,
           "language": str(params.get("language") or "").strip(), "key": str(params.get("key") or "").strip(),
           "bpm": int(_seconds("bpm", params.get("bpm")) or 0) or None, "time_signature": beats or None, "steps": int(_seconds("steps", params.get("steps")) or 0) or None,
           "cfg": _seconds("cfg", params.get("cfg")), "strength": strength,
           "offload": bool(params.get("offload")), "match_level": bool(params.get("match_level", True))}
    extra = str(params.get("extra") or "").strip()
    if extra:
        try:
            out["extra"] = json.loads(extra)
        except ValueError as exc:
            raise AceStepError(f"extra must be a JSON object of ACE-Step parameters: {exc}") from None
        if not isinstance(out["extra"], dict):
            raise AceStepError('extra must be a JSON object of ACE-Step parameters, like {"velocity_norm_threshold": 2.0}')
    return out


def fit(request: dict, length: float) -> dict:
    """The request held against the track's real length: a stretch past its end would change nothing, or add silence."""
    start, end = request.get("start"), request.get("end")
    if request["task"] not in ("repaint", "lego", "extend"):
        return request
    if start is not None and start > length - (0 if request["task"] == "extend" else 0.05) + 1e-3:
        raise AceStepError(f"start ({start:g} s) is past the end of the track, which lasts {length:.2f} s")
    if request["task"] != "extend" and end is not None and end > length + 0.1:
        raise AceStepError(f"end ({end:g} s) is past the end of the track, which lasts {length:.2f} s; task=extend goes on after it")
    return {**request, "end": length} if end is not None and end > length else request


def edit(request: dict, source: Path, out: Path, seeds: list[int], model: str, work: Path, timeout: float,
         reference: Path | None = None) -> dict:
    """Make the takes; `source` and `reference` are 48 kHz WAV files. Returns the worker's result."""
    reason = problem()
    if reason:
        raise AceStepError(f"ACE-Step: {reason}")
    model = model or MODEL
    if model not in models():
        raise AceStepError(f"no model {model!r} in {checkpoints()}; there: {', '.join(models())}")
    if "turbo" in model and request["task"] in ("extract", "lego", "complete"):
        raise AceStepError(f"{model} was not trained for {request['task']}; use the base model")
    out.mkdir(parents=True, exist_ok=True)
    with audio.gpu_lock():
        return _worker({**request, "model": model, "source": str(source), "reference": str(reference) if reference else None,
                        "seeds": seeds, "out": str(out)}, work, timeout)
