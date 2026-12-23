"""Runs inside the ACE-Step runtime: change an existing piece of music.

    python -I acestep_worker.py REQUEST.json

ACE-Step 1.5 is more than text to song: it repaints a stretch of a track, covers it in another style, pulls one
instrument out, adds an instrument to it, or arranges an unfinished one. ComfyUI runs none of these, so AssetForge
calls the project's own Python. The worker never imports the assetforge package. It loads the model once, makes
every take, and writes RESULT.json beside the request after each one.
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

RATE = 48000
JOIN = 0.02  # seconds over which old and new music cross


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def load(path: str):
    """A track as float samples [frames, 2] at the model's rate (the caller hands over WAV files at that rate)."""
    import soundfile

    samples, rate = soundfile.read(path, dtype="float32", always_2d=True)
    if rate != RATE:
        raise ValueError(f"{Path(path).name} is at {rate} Hz, not {RATE}")
    return samples if samples.shape[1] == 2 else samples[:, :1].repeat(2, axis=1)


def save(path: Path, samples) -> None:
    import soundfile

    soundfile.write(str(path), samples, RATE, subtype="FLOAT")


def splice(source, made, start: float, end: float, fade: float = JOIN):
    """The source sample for sample outside start..end, the new music inside, joined over `fade` seconds within it.

    The model hands back the whole track through its codec; only the stretch that was asked for should change. Where the
    new music begins or ends the track there is nothing to join: it starts and stops with a short fade instead."""
    import numpy as np

    first, last = max(0, round(start * RATE)), min(len(made), round(end * RATE))
    weight = np.zeros(len(made), "float32")
    weight[first:last] = 1.0
    ramp = min(round(fade * RATE), max(1, (last - first) // 2))
    made = made.copy()
    if first > 0:  # the source has to reach past `first` by the ramp, or the join is a hole
        weight[first:first + ramp] = np.linspace(0, 1, ramp, dtype="float32")
    else:
        short = min(ramp, round(0.004 * RATE))
        made[:short] *= np.linspace(0, 1, short, dtype="float32")[:, None]
    if last < len(source):
        weight[last - ramp:last] = np.linspace(1, 0, ramp, dtype="float32")
    else:
        short = min(ramp, round(0.015 * RATE))
        made[last - short:last] *= np.linspace(1, 0, short, dtype="float32")[:, None]
    old = np.zeros_like(made)
    old[:min(len(source), len(made))] = source[:len(made)]
    return old * (1 - weight[:, None]) + made * weight[:, None]


HALF = round(0.5 * RATE)


def loudness(samples):
    """RMS in dB of every half second; a shorter rest at the end counts as one of its own."""
    import numpy as np

    return np.array([20 * np.log10(max(1e-6, float(np.sqrt((samples[at:at + HALF] ** 2).mean()))))
                     for at in range(0, max(1, len(samples)), HALF)])


def usual(samples) -> float | None:
    """The level the music plays at: the middle of its half seconds, silence left out."""
    import numpy as np

    levels = loudness(samples)
    heard = levels[levels > -45]
    return float(np.median(heard)) if len(heard) else None


def at_level(made, source, start: float, end: float) -> tuple:
    """The new stretch at the level of the music around it: the model writes every stretch at full level."""
    import numpy as np

    first, last = max(0, round(start * RATE)), round(end * RATE)
    near = [part for part in (source[max(0, first - 10 * RATE):first], source[last:last + 10 * RATE]) if len(part) >= RATE // 2]
    want = usual(np.concatenate(near)) if near else usual(source)
    have = usual(made[first:last])
    gain = 0.0 if want is None or have is None else max(-24.0, min(12.0, want - have))
    return made * np.float32(10 ** (gain / 20)), round(gain, 2)


def without_fades(samples):
    """The track without a quiet start or end (a fade, an intro on nothing), which no loop can hide: (part, first, last)."""
    import numpy as np

    levels, level = loudness(samples), usual(samples)
    if level is None:
        raise ValueError("the source is silent")
    loud = np.flatnonzero(levels > level - 6)
    first, last = int(loud[0]) * HALF, min(len(samples), (int(loud[-1]) + 1) * HALF)
    if last - first < 2 * RATE:
        raise ValueError("less than 2 s of the source play at its usual level; there is nothing to loop")
    return samples[first:last], first / RATE, last / RATE


def whole_bars(samples, bpm, beats):
    """As many whole bars from the start as fit, so the beat does not skip where the track repeats: (part, bars)."""
    if not bpm:
        return samples, 0
    bar = beats * 60.0 / bpm
    bars = int(len(samples) / RATE / bar + 1e-6)
    size = round(bars * bar * RATE)
    return (samples[:size], bars) if size >= 2 * RATE else (samples, 0)


def seam(samples) -> tuple[float, float]:
    """(the step from the last sample to the first, the largest step within 0.1 s of it) of a track that repeats."""
    import numpy as np

    near = np.concatenate([samples[-RATE // 10:], samples[:RATE // 10]])
    steps = np.abs(np.diff(near, axis=0)).max(axis=1)
    middle = len(samples[-RATE // 10:]) - 1
    return float(steps[middle]), float(np.delete(steps, middle).max())


def weights(request: dict) -> None:
    """Setup: the model files at their pinned revisions, from public repositories, without a login."""
    from huggingface_hub import snapshot_download

    for item in request["weights"]:
        log(f"{item['repo']} at {item['revision'][:12]}")
        snapshot_download(item["repo"], revision=item["revision"], local_dir=str(Path(request["checkpoints"]) / item["folder"]),
                          allow_patterns=item["files"] or None, token=False)


def handler_for(request: dict):
    root, checkpoints = request["root"], Path(request["checkpoints"])
    os.environ["ACESTEP_CHECKPOINTS_DIR"] = str(checkpoints)
    sys.path.insert(0, root)
    from acestep.handler import AceStepHandler

    model = request["model"]
    missing = [name for name in (model, "vae", "Qwen3-Embedding-0.6B") if not any((checkpoints / name).glob("*.safetensors"))]
    if missing:
        raise RuntimeError(f"no weights for {', '.join(missing)} in {checkpoints}; run `assetforge audio-setup music-edit`")

    class Handler(AceStepHandler):
        def _ensure_models_present(self, **_kwargs):
            # Checked above. Upstream would fetch its whole 10 GB main repository here, language model included.
            return None

    handler = Handler()
    # `project_root` is only used when no checkpoints folder is set.
    message, ok = handler.initialize_service(project_root=root, config_path=model, device=request.get("device") or "auto",
                                             offload_to_cpu=bool(request.get("offload")))
    if not ok:
        raise RuntimeError(message)
    return handler


def check_fields(fields: dict, params) -> None:
    unknown = sorted(set(fields) - set(params.__dataclass_fields__))
    if unknown:
        raise ValueError(f"ACE-Step has no parameter {', '.join(unknown)}; it knows {', '.join(sorted(params.__dataclass_fields__))}")


def make(handler, request: dict, source, seed: int, out: Path) -> dict:
    """One take. `loop` turns the track around its middle, repaints the old seam there, and turns it back."""
    import numpy as np
    from acestep.inference import GenerationConfig, GenerationParams, generate_music

    task = request["task"]
    turbo = "turbo" in request["model"]
    fields = {
        "task_type": "repaint" if task in ("loop", "extend") else task,
        "caption": request.get("tags") or "", "lyrics": request.get("lyrics") or "[Instrumental]",
        "instrumental": not request.get("lyrics"), "vocal_language": request.get("language") or "unknown",
        "bpm": request.get("bpm") or None, "keyscale": request.get("key") or "", "thinking": False,
        "use_cot_metas": False, "use_cot_caption": False, "use_cot_language": False, "enable_normalization": False,
        "inference_steps": int(request.get("steps") or (8 if turbo else 50)), "shift": 3.0 if turbo else 1.0,
        "guidance_scale": 7.0 if request.get("cfg") is None else float(request["cfg"]),
        "timesignature": str(request.get("time_signature") or ""), "reference_audio": request.get("reference") or None,
    }
    tracks = request.get("tracks") or []
    fields["instruction"] = handler.generate_instruction(fields["task_type"], tracks[0] if tracks else None, tracks)
    start, end, shift = request.get("start"), request.get("end"), 0
    cut, bars, kept, strength = None, 0, [], request.get("strength")
    if task == "extend":
        # Go on from where the music still plays: behind a fade the model would answer the silence.
        start = float(start) if start is not None else without_fades(source)[2]
        source = source[:max(RATE, round(start * RATE))]
        end = len(source) / RATE + float(request.get("seconds") or 15.0)
        start = len(source) / RATE - JOIN  # the join needs both: the old music fades out while the new fades in
    given = source
    if task == "loop":
        source, *cut = without_fades(source)
        source, bars = whole_bars(source, request.get("bpm"), int(request.get("time_signature") or 4))
        cut[1] = cut[0] + len(source) / RATE
        length, shift = len(source) / RATE, len(source) // 2
        width = min(float(request.get("seconds") or 4.0), length / 2)
        middle = shift / RATE
        given = np.roll(source, shift, axis=0)
        start, end = middle - width / 2, middle + width / 2
    if source is not None:
        path = out.with_name(out.stem + "-in.wav")
        save(path, given)
        fields["src_audio"] = str(path)
    if task in ("repaint", "loop", "extend", "lego"):
        length = len(source) / RATE
        start, end = float(start or 0.0), length if end is None else float(end)
        fields.update(repainting_start=start, repainting_end=end)
        if task != "lego":
            fields["chunk_mask_mode"] = "explicit"
            fields["repaint_mode"] = request.get("repaint_mode") or "balanced"
            fields["repaint_strength"] = 0.5 if strength is None else float(strength)
    elif task == "cover":
        fields["audio_cover_strength"] = 0.8 if strength is None else float(strength)
    elif task == "text2music":
        fields["duration"] = float(request.get("seconds") or 60)
    fields.update(request.get("extra") or {})
    check_fields(fields, GenerationParams)
    result = generate_music(handler, None, GenerationParams(**fields),
                            GenerationConfig(batch_size=1, use_random_seed=False, seeds=[seed], audio_format="wav32"), save_dir=None)
    if not result.success or not result.audios:
        raise RuntimeError(result.error or result.status_message or "ACE-Step returned no audio")
    made = result.audios[0]["tensor"].detach().cpu().float().numpy().T
    made = made if made.shape[1] == 2 else made[:, :1].repeat(2, axis=1)
    rate = int(result.audios[0].get("sample_rate") or RATE)
    if rate != RATE:
        raise RuntimeError(f"ACE-Step answered at {rate} Hz, not {RATE}")
    raw = made
    if task in ("repaint", "loop", "extend"):
        length = max(len(source), min(len(made), round(end * RATE)))
        made = np.pad(made, ((0, max(0, length - len(made))), (0, 0)))[:length]
        gain = 0.0
        if request.get("match_level", True):
            made, gain = at_level(made, given, start, end)
        made = splice(given, made, start, end)
        first, last = max(0, round(start * RATE)), min(len(made), round(end * RATE))
        if shift:
            kept = [[last - shift, first - shift + len(made), round(cut[0] * RATE) + last - shift]]
        else:
            kept = [row for row in ([0, first, 0], [last, len(source), last]) if row[1] > row[0]]
    if shift:
        made = np.roll(made, -shift, axis=0)
    save(out, made)
    row = {"path": str(out), "seed": seed, "seconds": round(len(made) / RATE, 3), "peak": round(float(np.abs(made).max()), 4),
           "steps": fields["inference_steps"], "instruction": fields["instruction"]}
    if task in ("repaint", "loop", "extend"):
        # `kept`: samples a to b of this take are the source's own from sample c on.
        row["gain_db"], row["kept"] = gain, kept
        inside = slice(round(max(0.0, start) * RATE), min(len(given), len(raw), round(end * RATE)))
        if inside.stop > inside.start:
            change = raw[inside] - given[inside]
            row["changed"] = round(float(np.sqrt((change ** 2).mean()) / max(1e-6, np.sqrt((given[inside] ** 2).mean()))), 3)
        import soundfile

        # Read back from the file: outside the new stretch every sample has to be the source's own.
        written = np.roll(soundfile.read(str(out), dtype="float32", always_2d=True)[0], shift, axis=0)[:len(given)]
        outside = np.ones(len(written), bool)
        outside[max(0, round(start * RATE)):round(end * RATE)] = False
        row["kept_error"] = round(float(np.abs(written - given)[outside].max()), 6) if outside.any() else None
    if cut:
        row["used"], row["bars"] = [round(value, 3) for value in cut], bars
    if task == "loop":
        row["seam_step"], row["near_step"] = (round(value, 5) for value in seam(made))
    return row


def main() -> int:
    request_path = Path(sys.argv[1])
    request = json.loads(request_path.read_text(encoding="utf-8"))
    result_path = request_path.with_name("result.json")
    result: dict = {"ok": False, "items": []}

    def write() -> None:
        result_path.write_text(json.dumps(result, indent=1), encoding="utf-8")

    try:
        started = time.time()
        if request.get("job") == "weights":
            weights(request)
            result["ok"] = True
            write()
            return 0
        import torch

        result.update(torch=torch.__version__, cuda=torch.cuda.is_available(),
                      gpu=torch.cuda.get_device_name(0) if torch.cuda.is_available() else None)
        if request.get("job") == "smoke":
            sys.path.insert(0, request["root"])
            from acestep.handler import AceStepHandler  # noqa: F401
            from acestep.inference import generate_music  # noqa: F401

            result["ok"] = True
            write()
            return 0
        source = load(request["source"]) if request.get("source") else None
        # What only the sound itself or upstream's code can tell, told before the model takes a minute to load.
        if request["task"] == "loop" or (request["task"] == "extend" and request.get("start") is None):
            without_fades(source)
        if request.get("extra"):
            sys.path.insert(0, request["root"])
            from acestep.inference import GenerationParams

            check_fields(request["extra"], GenerationParams)
        handler = handler_for(request)
        result["load_seconds"] = round(time.time() - started, 1)
        for number, seed in enumerate(request["seeds"], 1):
            began = time.time()
            row = make(handler, request, source, int(seed), Path(request["out"]) / f"take{number}.wav")
            row["generate_seconds"] = round(time.time() - began, 1)
            result["items"].append(row)
            log(f"take {number}: {row}")
            write()
        if torch.cuda.is_available():
            result["vram_gb"] = round(torch.cuda.max_memory_allocated() / 2**30, 2)
        result["ok"] = True
    except BaseException as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        traceback.print_exc()
        write()
        return 1
    write()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
