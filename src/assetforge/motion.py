"""Text-to-motion generation through Kimodo.

AssetForge does not ship Kimodo or its weights. `assetforge motion-setup`
builds an isolated uv runtime under the motion home (default
`~/.assetforge/motion`, or ASSETFORGE_MOTION_HOME) with its own pinned
Python 3.12, CUDA torch and Kimodo installed from a pinned git commit —
Kimodo is not published on PyPI. Generation runs
`python -m kimodo.scripts.generate` inside that runtime under the same
one-GPU lock the audio workers take, and writes NPZ + BVH (SOMA 77-joint
skeleton) into the asset's work folder. The runtime downloads the Kimodo
weights and the gated Llama-3-8B text encoder into the motion home's
`hf/` cache on first use, so generation needs Hugging Face access to
`meta-llama/Meta-Llama-3-8B-Instruct`: `runtime_state` reports that as its
own fact (token present or model cached) instead of letting the first run
die inside a download. AssetForge's own environment stays dependency-free.
"""

from __future__ import annotations

import json
import os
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
LLAMA_REPO = "meta-llama/Meta-Llama-3-8B-Instruct"
LLAMA_CACHE = "models--meta-llama--Meta-Llama-3-8B-Instruct"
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


def hf_token_present() -> bool:
    """Presence only — the value is never read into a report or a log line."""
    if os.environ.get("HF_TOKEN", "").strip() or os.environ.get("HUGGING_FACE_HUB_TOKEN", "").strip():
        return True
    candidates = [Path.home() / ".cache" / "huggingface" / "token"]
    hf_home_env = os.environ.get("HF_HOME", "").strip()
    if hf_home_env:
        candidates.append(Path(os.path.expandvars(os.path.expanduser(hf_home_env))) / "token")
    return any(path.is_file() for path in candidates)


def llama_cached() -> bool:
    """The gated text-encoder weights already sit in a cache Kimodo will read:
    the motion home's hf/ (HF_HOME is set there for generation) or the
    user's default Hugging Face cache."""
    roots = [hf_home() / "hub", Path.home() / ".cache" / "huggingface" / "hub"]
    hf_home_env = os.environ.get("HF_HOME", "").strip()
    if hf_home_env:
        roots.append(Path(os.path.expandvars(os.path.expanduser(hf_home_env))) / "hub")
    return any((root / LLAMA_CACHE).is_dir() for root in roots)


def hf_access() -> bool:
    return hf_token_present() or llama_cached()


def access_blocker() -> str:
    return (f"no Hugging Face access to {LLAMA_REPO}: request it at "
            f"https://huggingface.co/{LLAMA_REPO}, then set HF_TOKEN or run `hf auth login`; "
            "Kimodo's text encoder cannot download without it")


def runtime_state() -> dict:
    """What `motion-setup` proved, shaped like every other provider. The
    runtime is available only when its smoke test passed (marker written)
    AND the gated text encoder is reachable — those are separate facts, so
    each missing one names its own fix."""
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
                    "home": str(home()), "hf_access": hf_access(), "llama_cached": llama_cached(),
                    "text_encoder": LLAMA_REPO, "external_home": str(root) if external else None},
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
    if not hf_access():
        state["reason"] = access_blocker()
        return state
    return {**state, "available": True}


def _info(python: Path) -> dict:
    probe = ("import json, torch; print(json.dumps({'torch': torch.__version__, "
             "'cuda': torch.cuda.is_available(), "
             "'gpu': torch.cuda.get_device_name(0) if torch.cuda.is_available() else None}))")
    proc = run([str(python), "-c", probe], timeout=300)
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
        help_proc = run([str(python), "-m", "kimodo.scripts.generate", "--help"], timeout=600)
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
        seconds = float(duration)
    except (TypeError, ValueError):
        raise MotionError(f"duration must be seconds, not {duration!r}") from None
    if not 0.5 <= seconds <= 60:
        raise MotionError(f"duration must be between 0.5 and 60 seconds, not {duration!r}")
    try:
        count = int(samples)
    except (TypeError, ValueError):
        raise MotionError(f"samples must be a number, not {samples!r}") from None
    if not 1 <= count <= 8:
        raise MotionError(f"samples must be between 1 and 8, not {samples!r}")
    if model not in MODELS:
        raise MotionError(f"model must be one of {', '.join(MODELS)} (the SMPL-X and G1 Kimodo variants are not game-asset models)")
    if text_encoder_device not in ("", "cpu", "gpu", "auto"):
        raise MotionError(f"text_encoder_device must be cpu, gpu or auto, not {text_encoder_device!r}")
    return str(seconds), count


def generate(prompt: str, duration="5.0", samples=1, seed=0, model: str = DEFAULT_MODEL,
             text_encoder_device: str = "cpu", out_dir: Path | None = None, stem: str = "motion",
             timeout: float = 3600) -> dict:
    """Generate motion files with the Kimodo runtime under the shared GPU
    lock. Returns the files written (NPZ always, BVH alongside) and the
    exact argv, so the recipe record shows what ran."""
    duration, samples = check_args(prompt, duration, samples, model, text_encoder_device)
    if out_dir is None:
        raise MotionError("generate needs an output folder")
    out_dir = Path(out_dir)
    python, root, external = find_runtime()
    if python is None:
        raise MotionError(f"Kimodo runtime not installed at {root}; run `assetforge motion-setup kimodo`")
    if not external and not ((root or runtime_dir()) / MARKER).is_file():
        raise MotionError("Kimodo runtime exists but its smoke test has not passed; run `assetforge motion-setup kimodo`")
    if not hf_access():
        raise MotionError(access_blocker())
    out_dir.mkdir(parents=True, exist_ok=True)
    stem_path = out_dir / stem
    argv = [str(python), "-m", "kimodo.scripts.generate", str(prompt).strip(),
            "--model", model, "--duration", duration, "--num_samples", str(samples),
            "--output", str(stem_path), "--bvh"]
    try:
        seed = int(seed or 0)
    except (TypeError, ValueError):
        raise MotionError(f"seed must be a number, not {seed!r}") from None
    if seed:
        argv += ["--seed", str(seed)]
    env = {"HF_HOME": str(hf_home())}
    if text_encoder_device in ("cpu", "gpu"):
        env["TEXT_ENCODER_DEVICE"] = text_encoder_device
    with audio.gpu_lock():
        proc = run(argv, timeout=timeout, env=env)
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
