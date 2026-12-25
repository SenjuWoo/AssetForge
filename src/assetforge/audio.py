"""Audio runtimes, finishing and checks.

AssetForge does not ship model code. `assetforge audio-setup` builds isolated
runtimes with uv under the audio home (default `~/.assetforge/audio`, or
ASSETFORGE_AUDIO_HOME), outside AppData on purpose: a sandboxed host such as
an MSIX app redirects AppData writes, and the runtimes must be visible to
every shell. Generation runs `audio_worker.py` inside a runtime; finishing and
measuring use FFmpeg. AssetForge's own environment stays dependency-free.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import shutil
import sys
import threading
import time
from pathlib import Path

from . import gpuwatch
from .audio_worker import NEED_MIB
from .util import now_iso, run

TORCH = ["torch==2.9.1", "torchaudio==2.9.1"]
TORCH_INDEX = {"cuda": "https://download.pytorch.org/whl/cu128", "cpu": "https://download.pytorch.org/whl/cpu"}

# One runtime per dependency set; the pins are the set proven together on
# Python 3.14 (2026-11-13). Engines name what the worker can run in each.
RUNTIMES = {
    "speech": {
        "title": "Speech: Qwen3-TTS voice design and cloning, Dia nonverbal dialogue, Whisper transcript check",
        "packages": ["qwen-tts==0.1.1", "soundfile==0.14.0", "hf-xet==1.8.0"],
        "modules": ["qwen_tts", "transformers"],
        "engines": ["qwen3-tts", "dia", "asr"],
        "models": ["Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign", "Qwen/Qwen3-TTS-12Hz-1.7B-Base", "nari-labs/Dia-1.6B-0626", "openai/whisper-large-v3-turbo"],
        "licenses": "Apache-2.0 (Qwen3-TTS, Dia); MIT (Whisper)",
    },
    "sfx": {
        "title": "Sound effects: MOSS-SoundEffect v2, CLAP prompt match",
        "packages": [
            "numpy==2.5.4", "einops==0.8.2", "pillow==13.0.0", "tqdm==4.70.1", "safetensors==0.8.0",
            "transformers==4.57.1", "diffusers==0.37.1", "ftfy==6.3.1", "regex==2026.11.9", "soundfile==0.14.0",
            "imageio==2.38.1", "descript-audiotools==0.7.2", "hf-xet==1.8.0",
        ],
        # Installed without its own pins: upstream pins numpy 1.26 and gradio,
        # which do not install on Python 3.14 and are not needed to infer.
        "no_deps": ["moss-soundeffect-v2 @ git+https://github.com/OpenMOSS/MOSS-TTS.git@6d24d68d3cb785c9ce8b627e18e1ae83c162c7f0#subdirectory=moss_soundeffect_v2"],
        "modules": ["moss_soundeffect_v2", "transformers"],
        "engines": ["moss-sfx", "clap"],
        "models": ["OpenMOSS-Team/MOSS-SoundEffect-v2.0", "laion/larger_clap_general"],
        "licenses": "Apache-2.0 (MOSS-SoundEffect v2, CLAP)",
    },
    "kokoro": {
        "title": "Fast voice: Kokoro-82M preset voices",
        "packages": [
            "kokoro==0.9.4", "soundfile==0.14.0", "hf-xet==1.8.0",
            # misaki asks spaCy to download this at first use, and spaCy then
            # installs into whatever Python it finds; ship it in the runtime.
            "en-core-web-sm @ https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl",
        ],
        "modules": ["kokoro"],
        "engines": ["kokoro"],
        "models": ["hexgrad/Kokoro-82M"],
        "licenses": "Apache-2.0",
    },
}

ENGINE_RUNTIME = {engine: name for name, spec in RUNTIMES.items() for engine in spec["engines"]}
SPEECH_ENGINES = ("qwen3-tts", "dia", "kokoro")
AUDIO_SUFFIXES = {".wav", ".ogg", ".mp3", ".flac", ".m4a", ".aac", ".opus", ".aif", ".aiff"}
FORMATS = {
    "ogg": ["-c:a", "libvorbis", "-q:a", "6"],
    "wav": ["-c:a", "pcm_s16le"],
    "mp3": ["-c:a", "libmp3lame", "-q:a", "2"],
    "flac": ["-c:a", "flac"],
}
MARKER = "assetforge-runtime.json"


class AudioError(RuntimeError):
    pass


def home() -> Path:
    value = os.environ.get("ASSETFORGE_AUDIO_HOME", "").strip()
    return Path(os.path.expandvars(os.path.expanduser(value))) if value else Path.home() / ".assetforge" / "audio"


def hf_home() -> Path:
    return home() / "hf"


def runtime_dir(name: str) -> Path:
    return home() / "envs" / name


def runtime_python(name: str) -> Path:
    folder = runtime_dir(name)
    return folder / "Scripts" / "python.exe" if sys.platform == "win32" else folder / "bin" / "python"


def lock_file(name: str) -> Path:
    return Path(__file__).resolve().parent / "data" / "audio" / f"{name}.txt"


def worker_path() -> Path:
    """The worker script. ASSETFORGE_AUDIO_WORKER swaps in another script that
    speaks the same request/result protocol (the tests use a stub)."""
    override = os.environ.get("ASSETFORGE_AUDIO_WORKER", "").strip()
    return Path(override) if override else Path(__file__).resolve().parent / "audio_worker.py"


def runtime_state(name: str) -> dict:
    """What `audio-setup` proved about one runtime. A runtime is available
    only after its smoke test passed and wrote the marker."""
    spec = RUNTIMES[name]
    python = runtime_python(name)
    marker = runtime_dir(name) / MARKER
    state = {
        "id": f"audio-{name}",
        "title": spec["title"],
        "kind": "runtime",
        "path": str(python) if python.exists() else None,
        "version": None,
        "available": False,
        "capabilities": [f"audio.{engine}" for engine in spec["engines"]],
        "details": {"runtime": name, "engines": spec["engines"], "models": spec["models"], "licenses": spec["licenses"], "home": str(home())},
        "reason": "",
        "use": "",
    }
    if not python.exists():
        state["reason"] = f"not installed; run `assetforge audio-setup {name}`"
        return state
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state["reason"] = f"runtime exists but its smoke test has not passed; run `assetforge audio-setup {name}`"
        return state
    state["available"] = True
    state["version"] = data.get("torch")
    state["details"].update({k: data.get(k) for k in ("cuda", "gpu", "modules", "installed", "packages")})
    if not data.get("cuda"):
        state["reason"] = "runs on CPU: generation is slow"
    return state


def uv_path() -> str | None:
    found = shutil.which("uv")
    if found:
        return found
    for candidate in (Path.home() / ".local" / "bin" / ("uv.exe" if sys.platform == "win32" else "uv"),
                      Path.home() / ".cargo" / "bin" / ("uv.exe" if sys.platform == "win32" else "uv")):
        if candidate.is_file():
            return str(candidate)
    return None


def base_python() -> str:
    """The interpreter the runtimes are built from: the one AssetForge itself
    runs on, so no second Python is downloaded."""
    return getattr(sys, "_base_executable", None) or sys.executable


def _gpu_present() -> bool:
    smi = shutil.which("nvidia-smi")
    if not smi:
        return False
    return run([smi, "-L"], timeout=20)["returncode"] == 0


GPU_WAIT_DEFAULT = 4 * 3600.0


def _lock_handle(handle) -> None:
    handle.seek(0)
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock_handle(handle) -> None:
    handle.seek(0)
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def gpu_wait_seconds() -> float:
    value = os.environ.get("ASSETFORGE_AUDIO_GPU_WAIT", "").strip()
    try:
        return max(0.0, float(value)) if value else GPU_WAIT_DEFAULT
    except ValueError:
        raise AudioError(f"ASSETFORGE_AUDIO_GPU_WAIT must be a number of seconds, not {value!r}") from None


def gpu_lock_path() -> Path:
    """The lock file: ASSETFORGE_GPU_LOCK, else `<audio home>/gpu.lock`. A second card, or a test run that must not
    queue behind real work, names its own file."""
    value = os.environ.get("ASSETFORGE_GPU_LOCK", "").strip()
    return Path(value).expanduser() if value else home() / "gpu.lock"


# Called with a sentence when a job starts to queue for the GPU and with "" when it gets it (or gives up),
# so whoever polls the job sees why nothing moves. The runner sets it for the job it executes.
on_gpu_wait = None
gpu_job = ""  # what this process does, for whoever queues behind it


def _holder_file(lock: Path) -> Path:
    return lock.with_name(lock.name + ".holder.json")


def gpu_holder(lock: Path | None = None) -> str:
    """Who holds the GPU lock, as its holder wrote it; "" when unknown. Information only: the lock file decides."""
    try:
        data = json.loads(_holder_file(lock or gpu_lock_path()).read_text(encoding="utf-8"))
        return f"{data['what']} (pid {data['pid']}, since {data['since']})"
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def _waiting(text: str) -> None:
    if on_gpu_wait is not None:
        with contextlib.suppress(Exception):
            on_gpu_wait(text)


def _say_waiting(text: str, terminal: str = "") -> None:
    """Tell the job's record, and a person at a terminal: with --json stderr stays empty."""
    if os.environ.get("ASSETFORGE_JSON") != "1":
        print(terminal or text, file=sys.stderr, flush=True)
    _waiting(text)


# Which thread of this process holds the GPU lock, per lock file, and how deeply it has entered it.
_GPU_GUARD = threading.Lock()
_GPU_HELD: dict[str, list] = {}  # lock path -> [thread ident, depth]


@contextlib.contextmanager
def gpu_lock(wait: float | None = None, need_mib: int = 0, what: str = "the model"):
    """One AssetForge GPU generator at a time, across processes and projects:
    the audio workers and the comfy-forge backends (images, music, 3D) all take
    it. Two audio workers at once filled a 16 GB card and stalled, and a third
    ran a live batch out of memory. The lock is an OS file lock on
    `gpu_lock_path()`, so it is released when its holder exits or dies;
    a waiting job queues for up to `wait` seconds (ASSETFORGE_AUDIO_GPU_WAIT,
    default 4 hours; 0 fails at once). It orders AssetForge's own GPU jobs
    only: a ComfyUI or another program that AssetForge did not start does not
    take it.

    `need_mib` is the GPU memory the job was measured to need, when somebody
    measured it: holding the lock, it then waits for another program to give
    that much back, and fails with that program's name before it loads
    anything (gpuwatch.wait_for_memory).

    Reentrant within one thread: a job that holds the lock and runs a nested
    step that takes it too (a CLAP check inside the music backend's block)
    enters at once, and the lock is released only when the outermost block
    ends. Another thread of the same process still waits like another
    process does."""
    wait = gpu_wait_seconds() if wait is None else max(0.0, float(wait))
    path = gpu_lock_path()
    key = os.path.normcase(os.path.abspath(path))
    me = threading.get_ident()
    with _GPU_GUARD:
        held = _GPU_HELD.get(key)
        nested = held is not None and held[0] == me
        if nested:
            held[1] += 1
    if nested:
        try:
            yield path
        finally:
            with _GPU_GUARD:
                held[1] -= 1
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+b")
    started = time.monotonic()
    deadline = started + wait
    told = False
    try:
        while True:
            try:
                _lock_handle(handle)
                break
            except OSError:
                holder = gpu_holder(path) or "another AssetForge job"
                if time.monotonic() >= deadline:
                    raise AudioError(f"GPU busy: {holder} holds {path} (waited {wait:g} s; "
                                     "ASSETFORGE_AUDIO_GPU_WAIT sets the wait)") from None
                if not told:
                    _say_waiting(f"queued for the GPU behind {holder}, for at most {wait:g} s", f"waiting for the GPU: {holder} holds {path}")
                    told = True
                time.sleep(min(2.0, max(0.05, deadline - time.monotonic())))
        with _GPU_GUARD:
            _GPU_HELD[key] = [me, 1]
        if told:
            _waiting("")
        with contextlib.suppress(OSError):
            _holder_file(path).write_text(json.dumps({
                "pid": os.getpid(), "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "what": gpu_job or "an AssetForge job"}), encoding="utf-8")
        queued = time.monotonic() - started if told else 0.0
        try:
            memory = 0.0
            try:
                if need_mib:
                    memory = gpuwatch.wait_for_memory(need_mib, what, told=_say_waiting)
            except gpuwatch.GpuFull as exc:
                raise AudioError(str(exc)) from None
            finally:
                if need_mib:
                    _waiting("")
                # The lock orders AssetForge's own jobs only; record who else is on the card.
                with contextlib.suppress(Exception):
                    gpuwatch.note(waited=queued, memory=memory)
            yield path
        finally:
            with _GPU_GUARD:
                _GPU_HELD.pop(key, None)
            with contextlib.suppress(OSError):
                _holder_file(path).unlink()
            with contextlib.suppress(OSError):
                _unlock_handle(handle)
    finally:
        handle.close()


# Hugging Face reaches the hub on every load to resolve `main`. When a model's
# repository moves `main` (even for a README edit) the whole snapshot is
# downloaded again beside the old one: 11 GB for MOSS-SoundEffect. A runtime
# whose models are all cached therefore runs offline and uses the cached
# revision; a model that is missing is fetched by one online retry.
OFFLINE_MISS = re.compile(
    r"offline|LocalEntryNotFound|outgoing traffic has been disabled|cannot find the requested files|"
    r"not (?:find|found) .{0,40}(?:cache|snapshot)|couldn't connect",
    re.I,
)


def model_cached(repo: str) -> bool:
    folder = hf_home() / "hub" / ("models--" + repo.replace("/", "--"))
    snapshots = folder / "snapshots"
    try:
        return (folder / "refs" / "main").is_file() and any(child.is_dir() for child in snapshots.iterdir())
    except OSError:
        return False


def models_cached(name: str) -> bool:
    return all(model_cached(repo) for repo in RUNTIMES[name]["models"])


def run_worker(name: str, request: dict, work_dir: Path, timeout: float) -> dict:
    """Run one worker job in runtime `name`; return its result or raise with
    the worker's own error and the tail of its log."""
    python = runtime_python(name)
    if not python.exists():
        raise AudioError(f"audio runtime {name!r} is not installed; run `assetforge audio-setup {name}`")
    work_dir.mkdir(parents=True, exist_ok=True)
    request_path = work_dir / "request.json"
    result_path = work_dir / "result.json"
    request_path.write_text(json.dumps(request, indent=1), encoding="utf-8")
    env = {
        "HF_HOME": str(hf_home()),
        "HF_HUB_DISABLE_SYMLINKS_WARNING": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "TORCHDYNAMO_DISABLE": "1",
        "PYTHONIOENCODING": "utf-8",
        "TOKENIZERS_PARALLELISM": "false",
    }
    smoke = request.get("job") == "smoke"
    # A value the user set wins; the import smoke test loads no model.
    offline = not smoke and "HF_HUB_OFFLINE" not in os.environ and models_cached(name)
    argv = [str(python), "-I", str(worker_path()), str(request_path)]
    # The import smoke test of `audio-setup` loads no model; it does not queue.
    with contextlib.nullcontext() if smoke else gpu_lock(need_mib=NEED_MIB.get(str(request.get("engine")), 0), what=str(request.get("engine"))):
        proc, result = _attempt(argv, work_dir, result_path, timeout, dict(env, HF_HUB_OFFLINE="1") if offline else env)
        if offline and result is not None and not result.get("ok") and not result.get("items") \
                and OFFLINE_MISS.search(str(result.get("error") or "") + proc["stderr"][-4000:]):
            # A file the cache lacks (a model this runtime has not used yet).
            proc, result = _attempt(argv, work_dir, result_path, timeout, env, append=True)
        elif offline and result is not None and result.get("ok") and _check_missed_offline(result):
            # The job ran but its optional Whisper or CLAP check could not load from a partial cache, which would
            # turn the check into NOT_TESTED without a word. The check runs inside the job (it scores and ranks the
            # takes), so the job runs once more online. If that retry fails (no network), the first result stands.
            first_proc, first = proc, result
            proc, result = _attempt(argv, work_dir, result_path, timeout, env, append=True)
            if result is None or not result.get("ok"):
                proc, result = first_proc, first
                result_path.write_text(json.dumps(first, indent=1), encoding="utf-8")
    saved = _saved_takes(result)
    if proc.get("timed_out"):
        raise AudioError(f"audio worker timed out after {timeout:g}s{saved}; see {work_dir / 'worker.log'}")
    if result is None:
        tail = "\n".join((proc.get("stderr") or proc.get("error") or "").strip().splitlines()[-12:])
        raise AudioError(f"audio worker wrote no result (exit {proc.get('returncode')}): {tail}")
    if not result.get("ok"):
        # The worker rewrites result.json after every take, so a run killed
        # mid-batch (out of memory, for one) leaves a result with no error.
        error = result.get("error") or f"it stopped before finishing (exit {proc.get('returncode')})"
        if result.get("stalled") and gpuwatch.enabled():
            error += f"; {gpuwatch.holders(gpuwatch.snapshot())}"      # a program that came after the model had loaded
        raise AudioError(f"audio worker failed: {error}{saved}; see {work_dir / 'worker.log'}")
    return result


def _check_missed_offline(result: dict) -> bool:
    """True when the Whisper or CLAP check failed to load because the offline cache lacked a file."""
    return any(OFFLINE_MISS.search(str(result.get(key) or "")) for key in ("asr_error", "clap_error"))


def _text(value) -> str:
    """Process output as text: bytes (POSIX TimeoutExpired carries raw bytes) are decoded, None is empty."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def _attempt(argv: list, work_dir: Path, result_path: Path, timeout: float, env: dict, append: bool = False):
    if result_path.exists():
        result_path.unlink()
    proc = run(argv, timeout=timeout, cwd=work_dir, env=env)
    for key in ("stdout", "stderr", "error"):
        if key in proc:
            proc[key] = _text(proc[key])
    proc.setdefault("stdout", "")
    proc.setdefault("stderr", "")
    log_path = work_dir / "worker.log"
    # The online retry keeps the offline attempt's log above its own.
    previous = log_path.read_text(encoding="utf-8", errors="replace") + "\n--- retry online ---\n" if append and log_path.exists() else ""
    log_path.write_text(previous + proc["stdout"] + proc["stderr"], encoding="utf-8", errors="replace")
    try:
        result = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        result = None
    return proc, result


def _saved_takes(result: dict | None) -> str:
    """The takes a failed run already wrote, and how to finish them."""
    takes = [t for t in (result or {}).get("takes_made") or [] if t.get("path") and Path(t["path"]).is_file()]
    if not takes:
        return ""
    folder = Path(takes[0]["path"]).parent
    return (f"; {len(takes)} take(s) were saved in {folder}: finish them with "
            f"`assetforge run audio-process --input \"{folder}\"`")


# ------------------------------------------------------------- shared files
# The three runtimes pin the same torch and CUDA wheels, about 4.4 GB each.
# uv installs a package by linking it from its cache, so the runtimes share one
# copy on disk, but only when uv hardlinks: its cache must be on the same volume
# as the runtimes, or uv silently copies. AssetForge asks for hardlinks and, when
# uv's cache is on another volume, gives uv a cache inside the audio home.
LINK_MIN_BYTES = 64 * 1024


def _volume(path: Path):
    """st_dev of the nearest existing folder, so a path not yet created can be compared."""
    for candidate in (path, *path.parents):
        try:
            return os.stat(candidate).st_dev
        except OSError:
            continue
    return None


def _uv_cache_default(uv: str) -> Path | None:
    configured = os.environ.get("UV_CACHE_DIR", "").strip()
    if configured:
        return Path(os.path.expanduser(configured))
    proc = run([uv, "cache", "dir"], timeout=60)
    text = (proc.get("stdout") or "").strip()
    return Path(text.splitlines()[-1]) if proc.get("returncode") == 0 and text else None


def uv_environment(uv: str) -> dict:
    """Environment for uv calls that keeps the runtimes on one shared set of files."""
    env = {"UV_LINK_MODE": "hardlink"}
    cache = _uv_cache_default(uv)
    if cache is None or _volume(cache) != _volume(home()):
        env["UV_CACHE_DIR"] = str(home() / "uv-cache")
    return env


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 22), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _files(roots: list[Path]):
    for root in roots:
        if not root.is_dir():
            continue
        for folder, _dirs, names in os.walk(root):
            for name in names:
                path = Path(folder) / name
                try:
                    info = os.lstat(path)
                except OSError:
                    continue
                if path.is_symlink() or not os.path.isfile(path):
                    continue
                yield path, info


def disk_usage(roots: list[Path]) -> dict:
    """Bytes as listed (what a per-file scan adds up) and bytes on disk, where a
    file hardlinked from several runtimes counts once."""
    listed = 0
    inodes = {}
    for _path, info in _files(roots):
        listed += info.st_size
        inodes[(info.st_dev, info.st_ino)] = info.st_size
    return {"listed_bytes": listed, "disk_bytes": sum(inodes.values()), "files": len(inodes)}


def link_duplicates(roots: list[Path], min_bytes: int = LINK_MIN_BYTES, log=None) -> dict:
    """Replace identical files under `roots` with hardlinks to one copy.

    This migrates runtimes that uv copied instead of linking (a cache on another
    volume, an older uv), and model snapshots that ship the same weights, without
    reinstalling or downloading anything. Only whole, byte-identical files on one
    volume are linked. uv and the Hugging Face hub replace a file instead of
    writing into it, so a later update of one runtime does not change another.
    A file whose size or modification time changed after it was hashed (an
    install running beside this) is skipped, and `*.aflink` temp links left by
    an interrupted earlier pass are removed first.
    """
    for root in roots:
        if not root.is_dir():
            continue
        for folder, _dirs, names in os.walk(root):
            for name in names:
                if name.endswith(".aflink"):
                    with contextlib.suppress(OSError):
                        os.unlink(os.path.join(folder, name))
    by_size: dict = {}
    for path, info in _files(roots):
        if info.st_size < min_bytes:
            continue
        # One representative per inode: files already linked are one file.
        by_size.setdefault((info.st_dev, info.st_size), {}).setdefault(info.st_ino, path)
    linked = saved = failed = skipped = 0
    for (_dev, size), inodes in by_size.items():
        if len(inodes) < 2:
            continue
        groups: dict = {}
        hashed: dict = {}  # path -> (size, mtime_ns) when it was hashed
        for path in inodes.values():
            try:
                before = _stamp(path)
                groups.setdefault(_digest(path), []).append(path)
                hashed[path] = before
            except OSError:
                failed += 1
        for paths in groups.values():
            keep = min(paths, key=str)
            for other in paths:
                if other == keep:
                    continue
                if _stamp_or_none(keep) != hashed[keep] or _stamp_or_none(other) != hashed[other]:
                    # Written to since it was hashed: the bytes may no longer match.
                    skipped += 1
                    if log:
                        log(f"skipped {other}: it or {keep.name} changed while linking")
                    continue
                temp = other.with_name(other.name + ".aflink")
                try:
                    if temp.exists():
                        temp.unlink()
                    os.link(keep, temp)
                    try:
                        os.replace(temp, other)
                    except PermissionError:
                        # A read-only file cannot be replaced on Windows.
                        os.chmod(other, 0o666)
                        os.replace(temp, other)
                except OSError as exc:
                    failed += 1
                    with contextlib.suppress(OSError):
                        temp.unlink()
                    if log:
                        log(f"could not link {other}: {exc}")
                    continue
                linked += 1
                saved += size
    result = {"linked": linked, "saved_bytes": saved, "failed": failed}
    if skipped:
        result["skipped_changed"] = skipped
    return result


def _stamp(path: Path) -> tuple[int, int]:
    info = os.stat(path)
    return info.st_size, info.st_mtime_ns


def _stamp_or_none(path: Path):
    try:
        return _stamp(path)
    except OSError:
        return None


def shared_roots() -> list[Path]:
    """Where identical files are linked: the runtimes and the model cache."""
    return [home() / "envs", hf_home()]


def setup(names: list[str], device: str = "auto", log=print) -> list[dict]:
    """Create or update runtimes with uv, then smoke-test each. Idempotent:
    uv only changes what differs from the pins."""
    uv = uv_path()
    if not uv:
        raise AudioError("uv is not on PATH; install uv (https://docs.astral.sh/uv/) and run audio-setup again")
    if device == "auto":
        device = "cuda" if _gpu_present() else "cpu"
    uv_env = uv_environment(uv)
    results = []
    for name in names:
        spec = RUNTIMES[name]
        folder = runtime_dir(name)
        python = runtime_python(name)
        steps = []
        if not python.exists():
            steps.append(("create the runtime", [uv, "venv", "--python", base_python(), str(folder)]))
        steps.append((f"torch for {device}", [uv, "pip", "install", "--python", str(python), *TORCH, "--index-url", TORCH_INDEX[device]]))
        # On Windows the full frozen set that was proven together is installed;
        # elsewhere uv resolves the top-level pins.
        lock = lock_file(name)
        if sys.platform == "win32" and lock.is_file():
            steps.append((f"packages from {lock.name}", [uv, "pip", "install", "--python", str(python), "-r", str(lock)]))
        else:
            steps.append(("packages", [uv, "pip", "install", "--python", str(python), *spec["packages"]]))
        if spec.get("no_deps"):
            steps.append(("pinned source packages", [uv, "pip", "install", "--python", str(python), "--no-deps", *spec["no_deps"]]))
        entry = {"runtime": name, "path": str(folder), "device": device, "ok": False}
        for label, cmd in steps:
            log(f"[{name}] {label}")
            proc = run(cmd, timeout=3600, env=uv_env)
            if proc["returncode"] != 0:
                tail = "\n".join((proc.get("stderr") or proc.get("error") or "").strip().splitlines()[-15:])
                entry["error"] = f"{label} failed: {tail}"
                break
        else:
            try:
                smoke = run_worker(name, {"job": "smoke", "engine": name, "modules": spec["modules"]}, folder / "smoke", timeout=600)
            except AudioError as exc:
                entry["error"] = str(exc)
            else:
                marker = {k: smoke.get(k) for k in ("torch", "cuda", "gpu", "modules")}
                marker.update({"installed": now_iso(), "device": device, "packages": spec["packages"] + spec.get("no_deps", [])})
                (folder / MARKER).write_text(json.dumps(marker, indent=1), encoding="utf-8")
                entry.update(ok=True, **marker)
        results.append(entry)
    # Link whatever uv still copied (another volume, an older install).
    shared = link_duplicates([home() / "envs"], log=log)
    if shared["linked"]:
        log(f"linked {shared['linked']} identical runtime files, {shared['saved_bytes'] / 2**30:.2f} GiB freed")
    return results


# --------------------------------------------------------------------- lines
LINE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9_.-]{0,63})\s*[:=|]\s*(.+?)\s*$")


def _item_name(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", value.strip()).strip("._")
    return cleaned[:64] or "line"


def load_lines(path: Path | None, text: str = "", name: str = "") -> list[dict]:
    """Lines to make: a JSON object {name: text}, a JSON list of {name, text},
    a text file of `name: text` lines (plain lines are numbered), or one
    `--set text=...`. Names become file names, so they must be unique."""
    items: list[dict] = []
    if path is not None:
        raw = path.read_text(encoding="utf-8-sig")
        if path.suffix.lower() == ".json":
            data = json.loads(raw)
            if isinstance(data, dict):
                for key, value in data.items():
                    if not isinstance(value, str):
                        raise AudioError(f"{path.name}: {key!r} must map to a text string")
                    items.append({"name": str(key), "text": value})
            elif isinstance(data, list):
                for index, entry in enumerate(data, 1):
                    # An entry that names no words used to be dropped without a word.
                    words = entry if isinstance(entry, str) else (entry.get("text") or entry.get("prompt")) if isinstance(entry, dict) else None
                    if not isinstance(words, str) or not words.strip():
                        raise AudioError(f"{path.name}: entry {index} has no \"text\" (or \"prompt\") string")
                    name = entry.get("name") if isinstance(entry, dict) else None
                    items.append({"name": str(name or f"line{index:02d}"), "text": words})
                    if isinstance(entry, dict) and isinstance(entry.get("kind"), str):
                        items[-1]["kind"] = entry["kind"]       # audio-sfx: the kind of sound, for this entry alone
            else:
                raise AudioError(f"{path.name}: expected a JSON object or list")
        else:
            for index, line in enumerate((l for l in raw.splitlines() if l.strip() and not l.lstrip().startswith("#")), 1):
                match = LINE.match(line)
                items.append({"name": match.group(1), "text": match.group(2)} if match else {"name": f"line{index:02d}", "text": line.strip()})
    if text.strip():
        items.append({"name": name or "line01", "text": text.strip()})
    if not items:
        raise AudioError("nothing to make: pass --set text=... (or prompt=...) or an input file of lines")
    seen = set()
    for item in items:
        item["name"] = _item_name(item["name"])
        # Names become file names, and NTFS/APFS treat "Hit" and "hit" as one file: compare without case.
        key = item["name"].casefold()
        if key in seen:
            raise AudioError(f"duplicate line name {item['name']!r}")
        seen.add(key)
    return items


# --------------------------------------------------------------------- ffmpeg
def ffprobe_for(ffmpeg: str) -> str | None:
    """The ffprobe beside `ffmpeg`, else the one on PATH, else None. The one lookup in AssetForge: audioedit and
    video wrap it in their own error when they cannot work without it."""
    sibling = Path(ffmpeg).with_name("ffprobe.exe" if ffmpeg.lower().endswith(".exe") else "ffprobe")
    if sibling.is_file():
        return str(sibling)
    return shutil.which("ffprobe")


def _why(result: dict) -> str:
    """The reason a tool run failed. FFmpeg can exit non-zero without a word
    (a crash on Windows, a killed process); say so instead of an empty reason."""
    text = (result.get("stderr") or result.get("error") or "").strip()[-300:]
    if text:
        return text
    if result.get("returncode") is None:
        return "ffmpeg did not finish"
    return f"ffmpeg exited with code {result['returncode']} and printed nothing"


def probe(ffprobe: str, path: Path) -> dict:
    proc = run([ffprobe, "-v", "error", "-show_entries", "format=duration,format_name:stream=codec_type,codec_name,sample_rate,channels",
                "-of", "json", str(path)], timeout=60)
    if proc["returncode"] != 0:
        return {"ok": False, "error": (proc.get("stderr") or proc.get("error") or "").strip()[-300:]}
    data = json.loads(proc["stdout"] or "{}")
    stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not stream:
        return {"ok": False, "error": "no audio stream"}
    duration = float((data.get("format") or {}).get("duration") or 0)
    return {"ok": duration > 0, "codec": stream.get("codec_name"), "sample_rate": int(stream.get("sample_rate") or 0),
            "channels": int(stream.get("channels") or 0), "seconds": round(duration, 3), "container": (data.get("format") or {}).get("format_name")}


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return None if number != number or number in (float("inf"), float("-inf")) else round(number, 2)


def measure(ffmpeg: str, path: Path, silence_db: float = -50.0) -> dict:
    """One decode pass: edge silence, mean/max volume, integrated loudness,
    true peak and loudness range."""
    chain = f"silencedetect=n={silence_db}dB:d=0.05,volumedetect,loudnorm=I=-16:TP=-1:LRA=11:print_format=json"
    proc = run([ffmpeg, "-hide_banner", "-nostats", "-i", str(path), "-af", chain, "-f", "null", "-"], timeout=300)
    err = proc.get("stderr") or ""
    if proc["returncode"] != 0:
        raise AudioError(f"ffmpeg could not decode {path.name}: {_why(proc)}")
    result: dict = {}
    block = err[err.rfind("{"):err.rfind("}") + 1] if "{" in err else ""
    try:
        data = json.loads(block) if block else {}
    except ValueError:
        data = {}
    result["lufs"] = _number(data.get("input_i"))
    result["true_peak"] = _number(data.get("input_tp"))
    result["lra"] = _number(data.get("input_lra"))
    mean = re.search(r"mean_volume:\s*(-?[\d.]+|-inf) dB", err)
    peak = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", err)
    result["mean_db"] = _number(mean.group(1)) if mean else None
    result["max_db"] = _number(peak.group(1)) if peak else None
    if result["lufs"] is not None and result["lufs"] <= -69:
        result["lufs"] = None  # gated out: too short or too quiet to measure
    starts = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*(-?[\d.]+)", err)]
    result["silence"] = list(zip(starts, ends + [None] * (len(starts) - len(ends))))
    # The input header FFmpeg prints anyway ("Duration: 00:00:02.50"): the clip length without ffprobe, so the
    # edge-silence check still knows where the clip ends. "Duration: N/A" (a raw stream) leaves it None.
    length = re.search(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)", err)
    result["container_seconds"] = (round(int(length.group(1)) * 3600 + int(length.group(2)) * 60
                                         + float(length.group(3)), 3) if length else None)
    return result


def edge_silence(silence: list, seconds: float) -> tuple[float, float]:
    lead = trail = 0.0
    for start, end in silence:
        if start <= 0.01 and end is not None:
            lead = end
        if end is None or end >= seconds - 0.01:
            trail = seconds - start
    return round(max(lead, 0.0), 3), round(max(trail, 0.0), 3)


def bar_levels(ffmpeg: str, path: Path, bar_seconds: float) -> list[float]:
    """RMS level (dB) of each whole bar, measured by FFmpeg in one pass."""
    samples = max(1, round(48000 * bar_seconds))
    result = run([ffmpeg, "-hide_banner", "-nostats", "-loglevel", "error", "-i", str(path), "-af",
                  f"aresample=48000,asetnsamples=n={samples}:p=0,astats=metadata=1:reset=1,"
                  "ametadata=mode=print:key=lavfi.astats.Overall.RMS_level:file=-",
                  "-f", "null", "-"], timeout=300)
    if result.get("returncode") != 0:
        raise AudioError(f"ffmpeg could not measure the bars of {path.name}: {_why(result)}")
    text = (result.get("stdout") or "") + (result.get("stderr") or "")
    levels = []
    for value in re.findall(r"RMS_level=(-?[\d.]+|-inf)", text):
        levels.append(-120.0 if value == "-inf" else float(value))
    return levels


def make_loop(ffmpeg: str, source: Path, target: Path, bar_seconds: float) -> dict:
    """Make a seamless loop from whole bars. The loop runs from the first to
    the last bar at full level, so a quiet intro or a fading outro is left
    out. Its last bar is crossfaded into its first: playback wraps from where
    the body ends straight into the blend that begins with that same audio."""
    ffprobe = ffprobe_for(ffmpeg)
    if not ffprobe:
        raise AudioError("cannot read the length of the track to cut whole bars: ffprobe was not found next to ffmpeg or on PATH")
    facts = probe(ffprobe, source)
    seconds = facts.get("seconds") or 0.0
    if seconds <= 0:
        raise AudioError(f"cannot read the length of {source.name} to cut whole bars: {facts.get('error') or 'ffprobe reports no duration'}")
    whole = int(seconds // bar_seconds) if bar_seconds > 0 else 0
    levels = bar_levels(ffmpeg, source, bar_seconds)[:whole]
    if len(levels) < 4:
        raise AudioError(f"{seconds:.1f} s is under 4 bars of {bar_seconds:.2f} s; make the track longer or the tempo faster to loop it")
    ordered = sorted(levels)
    median = ordered[len(ordered) // 2]
    full = [index for index, level in enumerate(levels) if level >= median - 6.0]
    first, last = full[0], full[-1]
    if last - first + 1 < 4:
        raise AudioError(f"only {last - first + 1} bars of {bar_seconds:.2f} s are at full level; make the track longer to loop it")
    start, end, fade = first * bar_seconds, (last + 1) * bar_seconds, bar_seconds
    graph = (
        f"[0:a]asplit=3[a][b][c];"
        f"[a]atrim={start:.6f}:{start + fade:.6f},asetpts=PTS-STARTPTS,afade=t=in:st=0:d={fade:.6f}:curve=qsin[head];"
        f"[b]atrim={end - fade:.6f}:{end:.6f},asetpts=PTS-STARTPTS,afade=t=out:st=0:d={fade:.6f}:curve=qsin[tail];"
        f"[c]atrim={start + fade:.6f}:{end - fade:.6f},asetpts=PTS-STARTPTS[body];"
        f"[head][tail]amix=inputs=2:normalize=0:duration=first[seam];"
        f"[seam][body]concat=n=2:v=0:a=1[out]"
    )
    result = run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(source), "-filter_complex", graph,
                  "-map", "[out]", "-c:a", "pcm_f32le", str(target)], timeout=300)
    if result["returncode"] != 0 or not target.is_file():
        raise AudioError(f"ffmpeg could not build the loop: {_why(result)}")
    kept = levels[first:last + 1]
    return {"bars": last - first, "bar_seconds": round(bar_seconds, 4), "seconds": round(end - start - fade, 3),
            "first_bar": first, "last_bar": last, "source_bars": len(levels), "source_seconds": round(seconds, 3),
            "quiet_inside": [first + i for i, level in enumerate(kept) if level < median - 6.0],
            "median_db": round(median, 1)}


def mix_to(ffmpeg: str, source: Path, channels: int) -> list[str]:
    """The filters that bring a sound to one or two channels at the level it has. FFmpeg's own way turns two equal
    channels into one that is 3 dB louder, one into two that are 3 dB quieter, and surround into a louder pair."""
    if channels == 1:
        return ["aresample=rematrix_maxval=1", "aformat=channel_layouts=mono"]
    ffprobe = ffprobe_for(ffmpeg)
    if ffprobe:
        mono = probe(ffprobe, source).get("channels") == 1
    else:
        said = run([ffmpeg, "-hide_banner", "-i", str(source)], timeout=60).get("stderr") or ""
        mono = re.search(r"Audio: .*?\d+ Hz, mono\b", said) is not None
    return ["pan=stereo|c0=c0|c1=c0"] if mono else ["aresample=rematrix_maxval=1", "aformat=channel_layouts=stereo"]


def finish(ffmpeg: str, source: Path, target: Path, fmt: str = "ogg", loudness="peak", true_peak: float = -1.0,
           sample_rate: int = 44100, channels: int = 1, trim: bool = True, highpass: int = 0, work: Path | None = None,
           loop_bar: float = 0.0, seamless: bool = False) -> dict:
    """Trim edge silence, fade the cut ends, then apply one fixed gain that
    reaches the loudness target without passing the true-peak ceiling, and
    encode. No compressor or limiter touches the sound. With loop_bar (the
    length of one bar in seconds) the file is made into a seamless loop
    instead: only trailing silence is trimmed, so the bar grid that starts at
    0 s stays put, and no edge fades are applied. `seamless` marks a file
    that already repeats: nothing at its ends is touched. loudness="keep"
    leaves the level alone unless it passes the true-peak ceiling."""
    if fmt not in FORMATS:
        raise AudioError(f"format must be one of {', '.join(FORMATS)}")
    work = work or target.parent
    work.mkdir(parents=True, exist_ok=True)
    stage = work / f"{target.stem}.stage.wav"
    filters = mix_to(ffmpeg, source, channels)
    if highpass:
        filters.append(f"highpass=f={int(highpass)}")
    edge = "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.03"
    if loop_bar and not seamless:
        if trim:
            filters += ["areverse", edge.replace("0.03", "0.08"), "areverse"]
    elif not seamless:
        if trim:
            filters += [edge, "areverse", edge.replace("0.03", "0.08"), "areverse"]
        filters += ["afade=t=in:d=0.004", "areverse", "afade=t=in:d=0.015", "areverse"]
    first = run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(source), "-af", ",".join(filters),
                 "-ac", str(channels), "-ar", str(sample_rate), "-c:a", "pcm_f32le", str(stage)], timeout=300)
    if first["returncode"] != 0:
        raise AudioError(f"ffmpeg could not prepare {source.name}: {_why(first)}")
    if not stage.is_file():
        # FFmpeg writes nothing when trimming leaves no samples at all.
        raise AudioError(f"{source.name} is silent after trimming")
    looped = None
    if loop_bar:
        loop_stage = work / f"{target.stem}.loop.wav"
        try:
            looped = make_loop(ffmpeg, stage, loop_stage, float(loop_bar))
        finally:
            stage.unlink(missing_ok=True)
        stage = loop_stage
    before = measure(ffmpeg, stage)
    if before.get("max_db") is None or before["max_db"] <= -60:
        stage.unlink(missing_ok=True)
        raise AudioError(f"{source.name} is silent after trimming")
    peak = before["true_peak"] if before.get("true_peak") is not None else before["max_db"]
    mode = "peak"
    gain = true_peak - peak
    if loudness == "keep":
        mode, gain = "level kept" if gain >= 0 else "lowered to the true-peak ceiling", min(0.0, gain)
    elif loudness not in (None, "", "peak") and before.get("lufs") is not None:
        wanted = float(loudness) - before["lufs"]
        mode = "loudness" if wanted <= gain else "loudness (peak-limited)"
        gain = min(wanted, gain)
    target.parent.mkdir(parents=True, exist_ok=True)
    second = run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(stage), "-af", f"volume={gain:.2f}dB",
                  "-ac", str(channels), "-ar", str(sample_rate), *FORMATS[fmt], str(target)], timeout=300)
    stage.unlink(missing_ok=True)
    if second["returncode"] != 0 or not target.is_file():
        raise AudioError(f"ffmpeg could not encode {target.name}: {_why(second)}")
    return {"gain_db": round(gain, 2), "mode": mode, "before": {k: before.get(k) for k in ("lufs", "true_peak", "max_db")}, "loop": looped}


def check_finish(params: dict) -> None:
    """The finishing params a run would only trip over after the sound was made."""
    loudness = str(params.get("loudness") or "peak").strip()
    try:
        if loudness not in ("peak", "keep") and not math.isfinite(float(loudness)):
            raise ValueError
    except ValueError:
        raise AudioError("loudness must be a LUFS number such as -18, peak, or keep") from None
    try:
        if not math.isfinite(float(params.get("true_peak") or "-1")):
            raise ValueError
    except ValueError:
        raise AudioError("true_peak must be a number of dBTP such as -1") from None


def kept_difference(ffmpeg: str, made: Path, source: Path, kept: list, gain_db: float, channels: int = 2) -> float:
    """The loudest difference, in dB of full scale, between the parts of `made` that should be the source's own and the
    source turned by `gain_db`. Both are 48 kHz, the source in stereo; `kept` holds [first, end, first in the source] in
    samples. A `made` with one channel is held against the middle of the source's two."""
    worst = -200.0
    one, middle = ("", "") if channels == 2 else ("pan=stereo|c0=c0|c1=c0,", "pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1,")
    for first, end, origin in kept:
        size = end - first
        graph = (f"[0:a]atrim=start_sample={first}:end_sample={first + size},asetpts=PTS-STARTPTS,{one}aformat=sample_fmts=dblp[a];"
                 f"[1:a]atrim=start_sample={origin}:end_sample={origin + size},asetpts=PTS-STARTPTS,volume={gain_db:.2f}dB:precision=double,{middle}"
                 "aformat=sample_fmts=dblp[b];[a][b]amerge=inputs=2,pan=stereo|c0=c0-c2|c1=c1-c3,astats=measure_perchannel=none")
        done = run([ffmpeg, "-hide_banner", "-nostats", "-i", str(made), "-i", str(source), "-filter_complex", graph, "-f", "null", "-"], timeout=300)
        said = done.get("stderr") or ""
        peak, count = re.search(r"Peak level dB: (\S+)", said), re.search(r"Number of samples: (\d+)", said)
        if done["returncode"] != 0 or not peak or not count:
            raise AudioError(f"could not compare {made.name} with its source: {_why(done)}")
        if abs(int(count.group(1)) - size) > 1:
            raise AudioError(f"{made.name} holds {count.group(1)} of the {size} samples that should be the source's own")
        worst = max(worst, -200.0 if "inf" in peak.group(1) else float(peak.group(1)))
    return worst


def checks(ffmpeg: str, path: Path, loudness=None, true_peak: float = -1.0, sample_rate: int | None = None,
           channels: int | None = None) -> tuple[list[dict], dict]:
    """Structural and level checks for one finished file. They prove the file
    decodes and sits at sane levels, not that it sounds right."""
    ffprobe = ffprobe_for(ffmpeg)
    name = path.name
    out: list[dict] = []
    info = probe(ffprobe, path) if ffprobe else {"ok": True, "seconds": None}
    if not info.get("ok"):
        out.append({"artifact": name, "id": "AUDIO-001", "status": "FAIL", "detail": f"does not decode: {info.get('error')}"})
        return out, info
    out.append({"artifact": name, "id": "AUDIO-001", "status": "PASS",
                "detail": f"{info.get('codec')} {info.get('sample_rate')} Hz {info.get('channels')} ch {info.get('seconds')} s" if ffprobe else "decodes (ffprobe not found)"})
    level = measure(ffmpeg, path)
    # Without ffprobe the length comes from FFmpeg's own decode header; with neither, trailing silence cannot be
    # measured and AUDIO-005 says so instead of passing on a clamped 0 s.
    seconds = info.get("seconds") or level.get("container_seconds") or 0.0
    if level.get("max_db") is None or level["max_db"] <= -40:
        out.append({"artifact": name, "id": "AUDIO-002", "status": "FAIL", "detail": f"silent: max {level.get('max_db')} dB"})
    else:
        out.append({"artifact": name, "id": "AUDIO-002", "status": "PASS", "detail": f"max {level['max_db']} dB, mean {level.get('mean_db')} dB"})
    tp = level.get("true_peak")
    if tp is None:
        out.append({"artifact": name, "id": "AUDIO-003", "status": "NOT_TESTED", "detail": "true peak not measurable"})
    elif tp > -0.1:
        out.append({"artifact": name, "id": "AUDIO-003", "status": "FAIL", "detail": f"true peak {tp} dBTP: clips"})
    elif tp > true_peak + 0.6:
        out.append({"artifact": name, "id": "AUDIO-003", "status": "WARNING", "detail": f"true peak {tp} dBTP above the {true_peak} ceiling"})
    else:
        out.append({"artifact": name, "id": "AUDIO-003", "status": "PASS", "detail": f"true peak {tp} dBTP"})
    lufs = level.get("lufs")
    if loudness in (None, "", "peak", "keep"):
        out.append({"artifact": name, "id": "AUDIO-004", "status": "PASS" if lufs is not None else "NOT_TESTED",
                    "detail": (f"{lufs} LUFS integrated ({'the level of the source is kept' if loudness == 'keep' else 'peak-normalized, no loudness target'})" if lufs is not None else "too short to measure integrated loudness")})
    elif lufs is None:
        out.append({"artifact": name, "id": "AUDIO-004", "status": "NOT_TESTED", "detail": "too short to measure integrated loudness"})
    else:
        delta = lufs - float(loudness)
        status = "PASS" if abs(delta) <= 1.5 else "WARNING"
        why = "" if status == "PASS" else ("; quieter because the true-peak ceiling limited the gain" if delta < 0 else "")
        out.append({"artifact": name, "id": "AUDIO-004", "status": status, "detail": f"{lufs} LUFS (target {float(loudness):g}){why}"})
    if seconds > 0:
        lead, trail = edge_silence(level["silence"], seconds)
        out.append({"artifact": name, "id": "AUDIO-005", "status": "WARNING" if lead > 0.25 or trail > 0.6 else "PASS",
                    "detail": f"{lead} s silence before, {trail} s after"})
    else:
        out.append({"artifact": name, "id": "AUDIO-005", "status": "NOT_TESTED",
                    "detail": "clip length unknown (no ffprobe, and FFmpeg reported no duration): edge silence not measured"})
    wrong = []
    if sample_rate and info.get("sample_rate") and info["sample_rate"] != sample_rate:
        wrong.append(f"{info['sample_rate']} Hz (wanted {sample_rate})")
    if channels and info.get("channels") and info["channels"] != channels:
        wrong.append(f"{info['channels']} ch (wanted {channels})")
    if sample_rate or channels:
        out.append({"artifact": name, "id": "AUDIO-006", "status": "FAIL" if wrong else "PASS", "detail": "; ".join(wrong) or "sample rate and channels as requested"})
    info.update(level)
    return out, info
