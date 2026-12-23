"""Text-to-motion generation through Kimodo.

AssetForge does not ship Kimodo or its weights. `assetforge motion-setup`
builds an isolated uv runtime under the motion home (default
`~/.assetforge/motion`, or ASSETFORGE_MOTION_HOME) with its own pinned
Python 3.12, CUDA torch and Kimodo installed from a pinned git commit —
Kimodo is not published on PyPI. Generation runs
`python -m kimodo.scripts.generate` inside that runtime under the same
one-GPU lock the audio workers take, and writes NPZ + BVH (SOMA 77-joint
skeleton) into the asset's work folder. The first generation downloads
the Kimodo weights and the two public LLM2Vec text-encoder checkpoints
into the motion home's `hf/` cache. The encoder itself is three pieces:
the gated Meta-Llama-3-8B weights plus two public LLM2Vec adapters on
top of them (both adapters' configs name the gated repo as base, and
transformers resolves it at load). Generation therefore needs one of:
Hugging Face access to that repo (HF_TOKEN set or `hf auth login`, and
the weights download into the cache on first use), or a complete local
drop-in folder (`<motion home>/text-encoders`, or $TEXT_ENCODERS_DIR)
holding the two public adapters with both adapter configs pointed at a
local copy of the Llama weights. `runtime_state` reports which route
exists instead of letting the first run die inside the fetch. Generation always runs the local text encoder
(TEXT_ENCODER_MODE=local), never a remote service. AssetForge's own
environment stays dependency-free.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from . import audio
from .util import now_iso, run

# Kimodo is developed on Linux and tested on Python 3.10+; 3.12 is the
# interpreter the isolated runtime pins regardless of what AssetForge runs on.
PYTHON = "3.12"
KIMODO_VERSION = "1.0.0"
# The exact commit motion-setup was proven with (the user's local checkout).
KIMODO_GIT = "kimodo @ git+https://github.com/nv-tlabs/kimodo.git@e1c219c99b4b94ba48be1fb6a1cbc64ecee4c954"
# Only the SOMA-skeleton models under the NVIDIA Open Model License.
# Kimodo-SMPL-X-RP-v1.2 is under NVIDIA's R&D Model License and needs a
# gated MPI body-model download; the G1 models make robot CSV, not assets.
MODELS = ("Kimodo-SOMA-RP-v1.2", "Kimodo-SOMA-SEED-v1.1")
DEFAULT_MODEL = MODELS[0]
# Any model the installed Kimodo knows can be named; the two above are the ones setup downloads and detection looks for.
MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
# The prompt encoder Kimodo loads (kimodo/model/load_model.py): a public
# LLM2Vec base checkpoint plus its public PEFT adapter. The adapter's
# config names the gated meta-llama repo as its base, and PEFT resolves
# that config at load — the one gated fetch (see generation_blocker).
TEXT_ENCODER_REPOS = ("McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp",
                      "McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised")
LLAMA_REPO = "meta-llama/Meta-Llama-3-8B-Instruct"
MARKER = "assetforge-runtime.json"


class MotionError(RuntimeError):
    pass


def home() -> Path:
    value = os.environ.get("ASSETFORGE_MOTION_HOME", "").strip()
    return Path(os.path.expandvars(os.path.expanduser(value))) if value else Path.home() / ".assetforge" / "motion"


def hf_home() -> Path:
    return home() / "hf"


def runtime_dir() -> Path:
    return home() / "envs" / "kimodo"


def _python_in(root: Path) -> Path:
    return root / "Scripts" / "python.exe" if sys.platform == "win32" else root / "bin" / "python"


def runtime_python() -> Path:
    return _python_in(runtime_dir())


def override_home() -> Path | None:
    """A Kimodo venv the user made themselves: ASSETFORGE_KIMODO_HOME, or
    KIMODO_HOME. Selecting it is a decision, like the other env overrides:
    the runtime is used as found, with no smoke-marker requirement."""
    value = os.environ.get("ASSETFORGE_KIMODO_HOME", "").strip() or os.environ.get("KIMODO_HOME", "").strip()
    return Path(os.path.expandvars(os.path.expanduser(value))) if value else None


def find_runtime() -> tuple[Path | None, Path | None, bool]:
    """(python, root, external) for the Kimodo runtime, or (None, None, False)."""
    external = override_home()
    if external is not None:
        python = _python_in(external)
        return (python, external, True) if python.exists() else (None, external, True)
    python = runtime_python()
    return (python, runtime_dir(), False) if python.exists() else (None, runtime_dir(), False)


def _cache_roots() -> list[Path]:
    """HF hub caches Kimodo will read: the motion home's hf/ (HF_HOME is
    set there for generation), $HF_HOME, and the default user cache."""
    roots = [hf_home() / "hub", Path.home() / ".cache" / "huggingface" / "hub"]
    hf_home_env = os.environ.get("HF_HOME", "").strip()
    if hf_home_env:
        roots.append(Path(os.path.expandvars(os.path.expanduser(hf_home_env))) / "hub")
    return roots


def cached_repos() -> list[str]:
    """Which of the public downloads already sit in a cache (a snapshot
    directory with files in it counts; an empty folder is just a folder)."""
    found = []
    for repo in (*MODELS, *TEXT_ENCODER_REPOS):
        folder = "models--" + repo.replace("/", "--")
        for root in _cache_roots():
            snapshots = root / folder / "snapshots"
            if snapshots.is_dir() and any(p.is_file() for p in snapshots.rglob("*")):
                found.append(repo)
                break
    return found


def hf_token_file() -> Path | None:
    """The first saved Hugging Face token file (`hf auth login`), or None.
    Generation sets HF_HOME to the motion home, which would hide a token
    saved in the default cache, so generate() hands this path to the child
    as HF_TOKEN_PATH. Only the path is used, never the value."""
    explicit = os.environ.get("HF_TOKEN_PATH", "").strip()
    candidates = [Path(os.path.expandvars(os.path.expanduser(explicit)))] if explicit else []
    candidates += [hf_home() / "token", Path.home() / ".cache" / "huggingface" / "token"]
    hf_home_env = os.environ.get("HF_HOME", "").strip()
    if hf_home_env:
        candidates.append(Path(os.path.expandvars(os.path.expanduser(hf_home_env))) / "token")
    return next((path for path in candidates if path.is_file()), None)


def hf_token_present() -> bool:
    """Presence only — the value is never read into a report or a log line."""
    if os.environ.get("HF_TOKEN", "").strip() or os.environ.get("HUGGING_FACE_HUB_TOKEN", "").strip():
        return True
    return hf_token_file() is not None


def llama_weights_root() -> Path | None:
    """The hub cache that already holds the gated repo's weights (config
    plus at least one safetensors shard), or None."""
    folder = "models--" + LLAMA_REPO.replace("/", "--")
    for root in _cache_roots():
        for snap in (root / folder / "snapshots").glob("*"):
            if (snap / "config.json").is_file() and any(snap.glob("*.safetensors")):
                return root
    return None


def child_hub_cache() -> tuple[Path, bool]:
    """(hub cache the generation child reads, whether the Llama weights are in it).

    generate() sets HF_HOME to the motion home, so the child reads
    `<motion home>/hf/hub`. Weights cached elsewhere (the default user cache)
    are used by pointing HF_HUB_CACHE there, but only while the motion hub
    holds no models yet: HF_HUB_CACHE is one folder, and redirecting it would
    hide the Kimodo checkpoint and adapters already cached under the motion
    home (they would download again). Detection counts the weights only when
    the child will actually read them."""
    motion_hub = hf_home() / "hub"
    root = llama_weights_root()
    if root is None:
        return motion_hub, False
    if os.path.normcase(os.path.abspath(root)) == os.path.normcase(os.path.abspath(motion_hub)):
        return motion_hub, True
    try:
        motion_has_models = motion_hub.is_dir() and any(item.name.startswith("models--") for item in motion_hub.iterdir())
    except OSError:
        motion_has_models = False
    return (motion_hub, False) if motion_has_models else (root, True)


def llama_weights_cached() -> bool:
    """The gated repo's weights sit in a cache the generation child reads."""
    return child_hub_cache()[1]


def default_text_encoder_dir() -> Path:
    return home() / "text-encoders"


def _base_folder_ok(adapter_config: Path) -> bool:
    """The folder an adapter config points at holds a full base checkpoint
    (config plus weights) — the drop-in's local Llama copy."""
    try:
        base = json.loads(adapter_config.read_text(encoding="utf-8")).get("base_model_name_or_path")
    except (OSError, ValueError):
        return False
    if not base or base == LLAMA_REPO:
        return False
    folder = Path(os.path.expandvars(os.path.expanduser(str(base))))
    return (folder / "config.json").is_file() and any(folder.glob("*.safetensors"))


def _dropin_complete(root: Path) -> bool:
    base, adapter = TEXT_ENCODER_REPOS
    return ((root / base / "config.json").is_file()
            and _base_folder_ok(root / base / "adapter_config.json")
            and _base_folder_ok(root / adapter / "adapter_config.json"))


def text_encoder_dir() -> Path | None:
    """A complete local text-encoder folder, from $TEXT_ENCODERS_DIR or
    the drop-in folder under the motion home. Complete means both public
    adapters are present and both of their configs point at a local
    folder holding the full Llama weights — an empty folder the user is
    still filling does not count."""
    env = os.environ.get("TEXT_ENCODERS_DIR", "").strip()
    candidates = [Path(os.path.expandvars(os.path.expanduser(env)))] if env else [default_text_encoder_dir()]
    for root in candidates:
        if _dropin_complete(root):
            return root
    return None


def generation_blocker() -> str | None:
    """Why generation cannot start yet, or None. Two routes around the
    one gated config fetch: HF access to the Llama repo, or the local
    drop-in folder (which the wrapper finds via TEXT_ENCODERS_DIR)."""
    if text_encoder_dir() is not None or hf_token_present() or llama_weights_cached():
        return None
    return (f"no text-encoder route: request access at https://huggingface.co/{LLAMA_REPO} "
            "and set HF_TOKEN (or run `hf auth login`), or drop the two public LLM2Vec "
            f"adapters into {default_text_encoder_dir()} ({TEXT_ENCODER_REPOS[0]} and "
            f"{TEXT_ENCODER_REPOS[1]}) and a local copy of the Llama weights at "
            f"{default_text_encoder_dir()}/{LLAMA_REPO}, with both adapter_config.json "
            "base_model_name_or_path values pointed at that local weights folder")


def runtime_state() -> dict:
    """What `motion-setup` proved, shaped like every other provider. The
    runtime is available only when its smoke test passed (marker written)
    AND a text-encoder route exists — those are separate facts, so each
    missing one names its own fix."""
    python, root, external = find_runtime()
    state = {
        "id": "kimodo",
        "title": "Text-to-motion: Kimodo-SOMA generates human motion from a prompt (NPZ + SOMA-77 BVH)",
        "kind": "runtime",
        "path": str(python) if python else None,
        "version": None,
        "available": False,
        "capabilities": ["motion.generate"],
        "details": {"runtime": "kimodo", "models": list(MODELS), "licenses": "Apache-2.0 (Kimodo code, SOMA-X); NVIDIA Open Model License (Kimodo-SOMA weights)",
                    "home": str(home()), "text_encoder_repos": list(TEXT_ENCODER_REPOS),
                    "cached": cached_repos(), "hf_token_present": hf_token_present(),
                    "text_encoder_dir": str(text_encoder_dir()) if text_encoder_dir() else None,
                    "external_home": str(root) if external else None},
        "reason": "",
        "use": "",
    }
    if python is None:
        state["reason"] = (f"not installed at {root}; run `assetforge motion-setup kimodo`"
                           if external else "not installed; run `assetforge motion-setup kimodo`")
        return state
    if not external:
        try:
            data = json.loads(((root or runtime_dir()) / MARKER).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state["reason"] = "runtime exists but its smoke test has not passed; run `assetforge motion-setup kimodo`"
            return state
        state["version"] = f"{KIMODO_VERSION} (torch {data.get('torch')})"
        state["details"].update({k: data.get(k) for k in ("cuda", "gpu", "installed", "device")})
        if not data.get("cuda"):
            state["details"]["reason_note"] = "runs on CPU: generation is slow"
    else:
        state["version"] = KIMODO_VERSION
    blocker = generation_blocker()
    if blocker:
        state["reason"] = blocker
        return state
    return {**state, "available": True}


def _info(python: Path) -> dict:
    probe = ("import json, torch; print(json.dumps({'torch': torch.__version__, "
             "'cuda': torch.cuda.is_available(), "
             "'gpu': torch.cuda.get_device_name(0) if torch.cuda.is_available() else None}))")
    proc = run([str(python), "-I", "-c", probe], timeout=300, isolate_python=True)
    if proc["returncode"] != 0:
        raise MotionError(f"torch import failed in {python}:\n{(proc.get('stderr') or '').strip()[-2000:]}")
    return json.loads(proc["stdout"].strip().splitlines()[-1])


def setup(device: str = "auto", log=print) -> list[dict]:
    """Create or update the Kimodo runtime with uv, then smoke-test it.
    Idempotent: uv only changes what differs from the pins. Downloads no
    model weights — the first generation does that (and needs HF access)."""
    uv = audio.uv_path()
    if not uv:
        raise MotionError("uv is not on PATH; install uv (https://docs.astral.sh/uv/) and run motion-setup again")
    if device == "auto":
        device = "cuda" if audio._gpu_present() else "cpu"
    folder = runtime_dir()
    python = runtime_python()
    entry = {"runtime": "kimodo", "path": str(folder), "device": device, "ok": False}
    # A re-run that fails half-way must not leave the previous run's marker
    # reporting a ready runtime with stale torch/CUDA facts.
    (folder / MARKER).unlink(missing_ok=True)
    steps = []
    if not python.exists():
        # A machine may set uv's Python downloads to never; creating this
        # runtime opts its pinned interpreter in, and nothing else.
        steps.append(("create the runtime", [uv, "venv", "--python", PYTHON, str(folder)],
                      {"UV_PYTHON_DOWNLOADS": "automatic"}))
    steps.append((f"torch for {device}", [uv, "pip", "install", "--python", str(python), "torch==2.9.1",
                                          "--index-url", audio.TORCH_INDEX[device]], None))
    # Kimodo's own pyproject deliberately does not declare torch, and the
    # package is not on PyPI, so it installs from the pinned git commit
    # with its declared dependencies (transformers==5.1.0 among them).
    steps.append(("kimodo", [uv, "pip", "install", "--python", str(python), KIMODO_GIT], None))
    uv_env = audio.uv_environment(uv)
    for label, cmd, extra_env in steps:
        log(f"[kimodo] {label}")
        proc = run(cmd, timeout=3600, env={**uv_env, **extra_env} if extra_env else uv_env)
        if proc["returncode"] != 0:
            tail = "\n".join((proc.get("stderr") or proc.get("error") or "").strip().splitlines()[-15:])
            entry["error"] = f"{label} failed: {tail}"
            return [entry]
    try:
        log("[kimodo] smoke test (kimodo_gen --help)")
        help_proc = run([str(python), "-I", "-m", "kimodo.scripts.generate", "--help"], timeout=600,
                        isolate_python=True)
        if help_proc["returncode"] != 0:
            raise MotionError("kimodo_gen --help failed:\n"
                              + "\n".join((help_proc.get("stderr") or help_proc.get("stdout") or "").strip().splitlines()[-15:]))
        marker = _info(python)
    except MotionError as exc:
        entry["error"] = str(exc)
        return [entry]
    marker.update({"installed": now_iso(), "device": device, "kimodo": KIMODO_VERSION, "git": KIMODO_GIT})
    folder.mkdir(parents=True, exist_ok=True)
    (folder / MARKER).write_text(json.dumps(marker, indent=1), encoding="utf-8")
    entry.update(ok=True, **{k: marker.get(k) for k in ("torch", "cuda", "gpu")})
    return [entry]


def check_args(prompt: str, duration, samples, model: str, text_encoder_device: str) -> tuple[str, int]:
    """Validate generation inputs the way the recipe will run them; returns
    the normalized (duration string, samples). One place, so the CLI, the
    recipe handler and the tests agree."""
    if not str(prompt).strip():
        raise MotionError('describe the motion with --set prompt="a person walks forward and sits down"')
    try:
        # Kimodo takes one length for all sentences of the prompt, or one per sentence separated by spaces.
        seconds = [float(part) for part in str(duration).replace(",", " ").split()]
    except (TypeError, ValueError):
        raise MotionError(f"duration must be seconds, not {duration!r}") from None
    if not seconds or not all(0 < value < float("inf") for value in seconds):
        raise MotionError(f"duration must be more than 0 seconds, not {duration!r}")
    try:
        count = int(samples)
    except (TypeError, ValueError):
        raise MotionError(f"samples must be a number, not {samples!r}") from None
    if count < 1:
        raise MotionError(f"samples must be 1 or more, not {samples!r}")
    if not MODEL_NAME.match(str(model)):
        raise MotionError(f"model must be a Kimodo model name such as {DEFAULT_MODEL}, not {model!r}")
    if text_encoder_device not in ("", "cpu", "gpu", "auto"):
        raise MotionError(f"text_encoder_device must be cpu, gpu or auto, not {text_encoder_device!r}")
    return " ".join(str(value) for value in seconds), count


def generate(prompt: str, duration="5.0", samples=1, seed=0, model: str = DEFAULT_MODEL,
             text_encoder_device: str = "cpu", out_dir: Path | None = None, stem: str = "motion",
             timeout: float = 3600) -> dict:
    """Generate motion files with the Kimodo runtime under the shared GPU
    lock. Returns the files written (NPZ always, BVH alongside) and the
    exact argv, so the recipe record shows what ran."""
    duration, samples = check_args(prompt, duration, samples, model, text_encoder_device)
    if out_dir is None:
        raise MotionError("generate needs an output folder")
    # Absolute: --output is built from it and the child runs with cwd=out_dir.
    out_dir = Path(out_dir).resolve()
    python, root, external = find_runtime()
    if python is None:
        raise MotionError(f"Kimodo runtime not installed at {root}; run `assetforge motion-setup kimodo`")
    if not external and not ((root or runtime_dir()) / MARKER).is_file():
        raise MotionError("Kimodo runtime exists but its smoke test has not passed; run `assetforge motion-setup kimodo`")
    blocker = generation_blocker()
    if blocker:
        raise MotionError(blocker)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem_path = out_dir / stem
    # -I: the runtime's own packages only (a caller's PYTHONPATH once put a
    # foreign PIL ahead of the runtime's), and no cwd module shadowing.
    argv = [str(python), "-I", "-m", "kimodo.scripts.generate", str(prompt).strip(),
            "--model", model, "--duration", duration, "--num_samples", str(samples),
            "--output", str(stem_path), "--bvh"]
    try:
        seed = int(seed or 0)
    except (TypeError, ValueError):
        raise MotionError(f"seed must be a number, not {seed!r}") from None
    if seed:
        argv += ["--seed", str(seed)]
    env = {"HF_HOME": str(hf_home())}
    # HF_HOME moves the token and hub cache the child reads; keep what
    # detection counted: the saved token file and the cache with the weights.
    token_file = hf_token_file()
    if token_file is not None:
        env["HF_TOKEN_PATH"] = str(token_file)
    hub, _ = child_hub_cache()
    if hub != hf_home() / "hub":
        env["HF_HUB_CACHE"] = str(hub)
    # Local text encoder, always: Kimodo's auto mode probes a remote
    # encoder service first and only falls back when it is unreachable.
    if "TEXT_ENCODER_MODE" not in os.environ:
        env["TEXT_ENCODER_MODE"] = "local"
    # A complete drop-in folder routes the encoder local files; the
    # wrapper joins it with each repo id, so the adapter config (patched
    # to the local base folder) never resolves the gated repo.
    dropin = text_encoder_dir()
    # An incomplete folder named by the variable must not reach the child.
    env["TEXT_ENCODERS_DIR"] = str(dropin) if dropin is not None else None
    if text_encoder_device in ("cpu", "gpu"):
        env["TEXT_ENCODER_DEVICE"] = text_encoder_device
    with audio.gpu_lock():
        proc = run(argv, timeout=timeout, cwd=out_dir, env=env, isolate_python=True)
    files = sorted(p for p in out_dir.rglob(f"{stem}*")
                   if p.is_file() and p.suffix.lower() in (".npz", ".bvh"))
    if proc["returncode"] != 0 or not files:
        tail = "\n".join((proc.get("stderr") or proc.get("stdout") or proc.get("error") or "").strip().splitlines()[-15:])
        what = f"exit {proc['returncode']}" if proc["returncode"] != 0 else "produced no motion files"
        raise MotionError(f"Kimodo generation failed ({what}):\n{tail}")
    log_tail = "\n".join(((proc.get("stdout") or "") + "\n" + (proc.get("stderr") or "")).strip().splitlines()[-15:])
    return {"files": files, "argv": argv, "model": model, "duration": duration, "samples": samples,
            "seed": seed, "prompt": str(prompt).strip(), "text_encoder_device": text_encoder_device,
            "log_tail": log_tail}
