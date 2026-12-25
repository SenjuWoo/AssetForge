"""AssetForge audio worker.

Runs inside one of the isolated audio runtimes that `assetforge audio-setup`
creates, never inside AssetForge's own environment, and never imports the
assetforge package: it is started as `<runtime python> -I audio_worker.py
REQUEST.json` with an argument list. The request names the engine, the items
to make and where each WAV goes; the worker loads each model once, makes every
take, scores the takes it can score, and writes RESULT.json beside the request.

Engines and the model each one loads (licences checked 2026-11-13):
  qwen3-tts  Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign + -Base   Apache-2.0  voice design, cloning, 10 languages
  dia        nari-labs/Dia-1.6B-0626                       Apache-2.0  dialogue and nonverbals: (laughs) (gasps)
  kokoro     hexgrad/Kokoro-82M                            Apache-2.0  fast preset voices, CPU-capable
  moss-sfx   OpenMOSS-Team/MOSS-SoundEffect-v2.0           Apache-2.0  text to sound effect, 48 kHz, up to 30 s
  asr        openai/whisper-large-v3-turbo                 MIT         transcript check for speech takes
  clap       laion/larger_clap_general                     Apache-2.0  prompt/audio similarity for SFX takes
"""

from __future__ import annotations

import gc
import json
import math
import os
import re
import sys
import threading
import time
import traceback
from difflib import SequenceMatcher
from pathlib import Path

MODELS = {
    "qwen3-tts-design": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
    "qwen3-tts-base": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
    "dia": "nari-labs/Dia-1.6B-0626",
    "kokoro": "hexgrad/Kokoro-82M",
    "moss-sfx": "OpenMOSS-Team/MOSS-SoundEffect-v2.0",
    "asr": "openai/whisper-large-v3-turbo",
    "clap": "laion/larger_clap_general",
}

# GPU memory a model was measured to need, in MiB; audio.run_worker waits for it before the worker starts.
NEED_MIB = {"moss-sfx": 10500}

NONVERBAL = re.compile(r"\([^)]*\)|\[[^\]]*\]")


def cached(repo: str) -> str:
    """The local snapshot folder of `repo` when running offline. qwen_tts asks
    the Hub API about a repository id on every load, even with HF_HUB_OFFLINE
    set; a folder path skips that question."""
    if os.environ.get("HF_HUB_OFFLINE") != "1":
        return repo
    try:
        from huggingface_hub import snapshot_download

        return snapshot_download(repo, local_files_only=True)
    except Exception:
        return repo


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def device() -> str:
    import torch

    return "cuda" if torch.cuda.is_available() else "cpu"


class Watchdog:
    """Ends a worker that stops making progress. A model that spills out of
    VRAM (another program holds the card) does not crash: it crawls through
    shared memory, and a 30 minute run made no take at all. The watchdog
    writes the reason into result.json and exits, so the job fails with a
    cause instead of sitting until its overall timeout."""

    def __init__(self, result: dict, result_path: Path | None):
        self.result, self.result_path = result, result_path
        self.stage, self.limit, self.last = "start", 0.0, time.monotonic()
        self.lock = threading.Lock()
        thread = threading.Thread(target=self._watch, name="assetforge-watchdog", daemon=True)
        thread.start()

    def beat(self, stage: str, limit: float) -> None:
        with self.lock:
            self.stage, self.limit, self.last = stage, float(limit), time.monotonic()

    def _watch(self) -> None:
        while True:
            time.sleep(5.0)
            with self.lock:
                stage, limit, idle = self.stage, self.limit, time.monotonic() - self.last
            if limit > 0 and idle > limit:
                self.result["ok"] = False
                self.result["stalled"] = {"stage": stage, "seconds": round(idle, 1)}
                self.result["error"] = (f"no progress for {idle:.0f} s while {stage} ({vram_note()}). Another program "
                                        "probably holds the GPU and the model spilled into shared memory; close it "
                                        "and run again (ASSETFORGE_AUDIO_STALL_SECONDS changes the limit)")
                log(self.result["error"])
                if self.result_path is not None:
                    try:
                        self.result_path.write_text(json.dumps(self.result, indent=1, default=str), encoding="utf-8")
                    except OSError:
                        pass
                os._exit(3)


WATCH: Watchdog | None = None


def stall_limit(default: float) -> float:
    """Seconds without progress before the watchdog ends the job: ASSETFORGE_AUDIO_STALL_SECONDS, 0 disables."""
    value = os.environ.get("ASSETFORGE_AUDIO_STALL_SECONDS", "").strip()
    try:
        return max(0.0, float(value)) if value else default
    except ValueError:
        return default


def beat(stage: str, limit: float) -> None:
    if WATCH is not None:
        WATCH.beat(stage, limit)


def vram_free_mib() -> tuple[int, int] | None:
    """(free, total) MiB of the CUDA device as the driver sees it, other programs included; None without CUDA."""
    try:
        import torch

        if not torch.cuda.is_available():
            return None
        free_bytes, total_bytes = torch.cuda.mem_get_info()
        return int(free_bytes // 2**20), int(total_bytes // 2**20)
    except Exception:
        return None


def vram_note() -> str:
    info = vram_free_mib()
    return "GPU memory unknown" if info is None else f"{info[0]} of {info[1]} MiB GPU memory free"


def check_vram(result: dict, model: str, need_mib: int) -> None:
    """Before a big model loads: warn when the card lacks room for it, and stop at once when far too little
    is free (ASSETFORGE_AUDIO_MIN_FREE_MIB, default 6000; 0 turns the stop off) instead of crawling."""
    info = vram_free_mib()
    if info is None:
        return
    free_mib, total_mib = info
    if free_mib >= need_mib:
        return
    value = os.environ.get("ASSETFORGE_AUDIO_MIN_FREE_MIB", "").strip()
    try:
        floor = max(0, int(float(value))) if value else 6000
    except ValueError:
        floor = 6000
    note = (f"{model} needs about {need_mib} MiB of GPU memory and {free_mib} of {total_mib} MiB are free: "
            "another program holds the rest")
    result.setdefault("warnings", []).append(note)
    log("warning: " + note)
    if floor and free_mib < floor:
        raise RuntimeError(note + f"; stopping instead of spilling into shared memory (less than {floor} MiB free; "
                           "ASSETFORGE_AUDIO_MIN_FREE_MIB=0 runs anyway)")


def free() -> None:
    """Collect garbage and return cached CUDA memory to the driver. It frees only what nothing references any
    more: the caller drops its own references first (`del engine`, `self.model = None`); a reference passed in
    here would only be a second name for the same model, so nothing is passed."""
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except ImportError:
        pass


def prime_hf_cache() -> None:
    """huggingface_hub caches its symlink test per model folder and marks the
    folder capable before testing, so the first parallel snapshot download of
    a new model can race into os.symlink on Windows without the privilege
    (WinError 1314). Test once at the cache root; if symlinks do not work
    there, answer no for every folder so files are copied instead."""
    try:
        import huggingface_hub.file_download as fd
        from huggingface_hub import constants
    except ImportError:
        return
    if not fd.are_symlinks_supported(constants.HF_HUB_CACHE):
        fd.are_symlinks_supported = lambda cache_dir=None: False


def eager_compile() -> None:
    """MOSS decorates a helper with torch.compile at import time. torch
    refuses torch.compile on Python 3.14 and there is no Triton on Windows,
    so the decorator becomes the identity and inference runs eagerly."""
    import torch

    def _eager(fn=None, **_kwargs):
        return fn if fn is not None else (lambda inner: inner)

    torch.compile = _eager
    # Each sampling step also marks a CUDA-graph boundary, which imports the
    # inductor compiler stack; on torch 2.9 under Python 3.14 that import
    # fails. Without compiled graphs the marker has nothing to do.
    torch.compiler.cudagraph_mark_step_begin = lambda: None


def seed_all(seed: int) -> None:
    import random

    import numpy as np
    import torch

    random.seed(seed)
    np.random.seed(seed % (2**32))
    torch.manual_seed(seed)


def to_mono(audio, sr: int):
    import numpy as np

    data = audio
    if hasattr(data, "detach"):
        data = data.detach().float().cpu().numpy()
    data = np.asarray(data, dtype=np.float32)
    data = np.squeeze(data)
    if data.ndim == 2:
        # (channels, samples) or (samples, channels): average the short axis.
        data = data.mean(axis=0) if data.shape[0] < data.shape[1] else data.mean(axis=1)
    return data.reshape(-1).astype(np.float32), int(sr)


def write_wav(path: str, audio, sr: int) -> None:
    import soundfile as sf

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, audio, sr, subtype="PCM_16" if audio.ndim == 1 else "PCM_16")


def signal_stats(audio, sr: int) -> dict:
    """Cheap health numbers for one take: length, peak, clipped share,
    share of near-silent 50 ms windows, and median pitch of voiced frames."""
    import numpy as np

    n = len(audio)
    seconds = n / sr if sr else 0.0
    peak = float(np.max(np.abs(audio))) if n else 0.0
    clipped = float(np.mean(np.abs(audio) > 0.985)) if n else 0.0
    win = max(1, int(0.05 * sr))
    if n >= win:
        env = np.convolve(np.abs(audio), np.ones(win) / win, "same")
        quiet = float(np.mean(env < 0.01))
    else:
        quiet = 1.0
    return {"seconds": round(seconds, 3), "peak": round(peak, 4), "clipped": round(clipped, 5), "quiet": round(quiet, 3), "f0": round(median_f0(audio, sr), 1)}


def signal_measures(audio, sr: int) -> dict:
    """Two cheap numbers that tell a break from what the model sometimes makes instead: the seconds a take spends
    within 20 dB of its peak (4 ms steps; a click has next to none) and the share of its energy above 200 Hz
    (a bass boom has little), leaving out the rumble under 35 Hz that small speakers do not play. soundkind.judge
    reads them."""
    import numpy as np

    hop = max(1, int(0.004 * sr))
    count = -(-len(audio) // hop)
    if not count or not np.any(audio):
        return {"seconds_within_20db": 0.0, "share_above_200hz": 0.0}
    level = np.abs(np.pad(np.asarray(audio, dtype=np.float64), (0, count * hop - len(audio)))).reshape(count, hop).max(1)
    power = np.abs(np.fft.rfft(audio)) ** 2
    freqs = np.fft.rfftfreq(len(audio), 1 / sr)
    high = float(power[freqs >= 200].sum() / max(power[freqs >= 35].sum(), 1e-20))
    return {"seconds_within_20db": round(float((level > level.max() * 0.1).sum() * hop / sr), 3), "share_above_200hz": round(high, 3)}


# A take whose loudest sample is under -40 dBFS is nearly empty: AUDIO-002
# calls the same level silent, and finishing usually trims it to nothing.
SILENT_PEAK = 0.01


def usable(take: dict) -> bool:
    return float((take.get("stats") or {}).get("peak", 1.0)) >= SILENT_PEAK


def pick_best(candidates: list[dict]) -> dict:
    """The best-scoring take that has sound in it. A near-silent take can
    still score well against a prompt like "a quiet sigh", but it cannot be
    finished, so it only wins when every take is silent."""
    return max(candidates, key=lambda c: (usable(c), c["score"]))


def median_f0(audio, sr: int) -> float:
    import numpy as np

    hop, win = int(0.02 * sr), int(0.04 * sr)
    if win <= 0 or len(audio) < win * 2:
        return 0.0
    lo, hi = int(sr / 500), int(sr / 70)
    found = []
    step = max(hop, (len(audio) - win) // 400)  # at most ~400 frames per take
    window = np.hanning(win)
    for start in range(0, len(audio) - win, step):
        frame = audio[start:start + win] * window
        if np.sqrt(np.mean(frame ** 2)) < 0.02:
            continue
        ac = np.correlate(frame, frame, "full")[win - 1:]
        if hi >= len(ac):
            continue
        k = lo + int(np.argmax(ac[lo:hi]))
        if ac[0] > 0 and ac[k] > 0.35 * ac[0]:
            found.append(sr / k)
    return float(np.median(found)) if len(found) >= 5 else 0.0


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", NONVERBAL.sub(" ", text.lower()))


def transcript_similarity(expected: str, heard: str) -> float | None:
    want = words(expected)
    if not want:
        return None  # nonverbal-only line: nothing to compare
    return round(SequenceMatcher(None, want, words(heard)).ratio(), 3)


def speech_score(item: dict, stats: dict, ref_f0: float) -> float:
    """Higher is better. Transcript match dominates when it exists; length,
    dead air, clipping and pitch distance from the reference break ties."""
    score = 0.0
    similarity = item.get("asr_similarity")
    if similarity is not None:
        score += similarity * 10.0
    spoken = max(1, len(words(item["text"])))
    expected = 0.33 * spoken + 0.45 * len(NONVERBAL.findall(item["text"])) + 0.35
    score -= abs(math.log(max(stats["seconds"], 0.1) / expected)) * 2.0
    score -= stats["quiet"] * 2.0
    score -= stats["clipped"] * 50.0
    if ref_f0 and stats["f0"]:
        score -= abs(math.log(stats["f0"] / ref_f0)) * 4.0
    return round(score, 3)


# --------------------------------------------------------------------- engines
class QwenTTS:
    def __init__(self, request: dict):
        self.request = request
        self.model = None
        self.kind = None

    def load(self, kind: str):
        if self.kind == kind:
            return self.model
        import torch
        from qwen_tts import Qwen3TTSModel

        if self.model is not None:
            self.model = None
            self.kind = None
            free()
        repo = MODELS["qwen3-tts-design" if kind == "design" else "qwen3-tts-base"]
        log(f"loading {repo}")
        kwargs = {"device_map": "cuda:0" if device() == "cuda" else "cpu", "dtype": torch.bfloat16 if device() == "cuda" else torch.float32}
        try:
            import flash_attn  # noqa: F401

            kwargs["attn_implementation"] = "flash_attention_2"
        except ImportError:
            kwargs["attn_implementation"] = "sdpa"
        self.model = Qwen3TTSModel.from_pretrained(cached(repo), **kwargs)
        self.kind = kind
        return self.model

    def design(self, text: str, seed: int):
        model = self.load("design")
        seed_all(seed)
        wavs, sr = model.generate_voice_design(text=text, language=self.request.get("language") or "English", instruct=self.request["voice"])
        return to_mono(wavs[0], sr)

    def clone(self, text: str, seed: int, ref_audio: str, ref_text: str):
        model = self.load("base")
        seed_all(seed)
        prompt = getattr(self, "_prompt", None)
        if prompt is None:
            self._prompt = prompt = model.create_voice_clone_prompt(ref_audio=ref_audio, ref_text=ref_text)
        wavs, sr = model.generate_voice_clone(text=text, language=self.request.get("language") or "English", voice_clone_prompt=prompt)
        return to_mono(wavs[0], sr)


class Dia:
    SR = 44100

    def __init__(self, request: dict):
        import torch
        from transformers import AutoProcessor, DiaForConditionalGeneration

        log(f"loading {MODELS['dia']}")
        self.torch = torch
        self.dev = device()
        self.proc = AutoProcessor.from_pretrained(MODELS["dia"])
        dtype = torch.float16 if self.dev == "cuda" else torch.float32
        self.model = DiaForConditionalGeneration.from_pretrained(MODELS["dia"], torch_dtype=dtype).to(self.dev).eval()

    @staticmethod
    def script(text: str) -> str:
        return text if text.lstrip().startswith("[S1]") or text.lstrip().startswith("[S2]") else f"[S1] {text}"

    def generate(self, text: str, seed: int, ref_audio=None, ref_text: str = ""):
        import numpy as np
        import soundfile as sf

        seed_all(seed)
        line = self.script(text)
        if ref_audio:
            audio, sr = sf.read(ref_audio, dtype="float32")
            audio, sr = to_mono(audio, sr)
            if sr != self.SR:
                import torchaudio

                audio = torchaudio.functional.resample(self.torch.from_numpy(audio), sr, self.SR).numpy()
            prompt = self.script(ref_text) + " " + line
            inputs = self.proc(text=[prompt], audio=[audio], padding=True, return_tensors="pt").to(self.dev)
            prompt_len = self.proc.get_audio_prompt_len(inputs["decoder_attention_mask"])
        else:
            inputs = self.proc(text=[line], padding=True, return_tensors="pt").to(self.dev)
            prompt_len = None
        budget = int(86 * (2.5 + 0.09 * len(line)))
        with self.torch.inference_mode():
            out = self.model.generate(**inputs, max_new_tokens=budget, guidance_scale=3.0, temperature=1.8, top_p=0.90, top_k=45)
        decoded = self.proc.batch_decode(out, audio_prompt_len=prompt_len) if prompt_len is not None else self.proc.batch_decode(out)
        return to_mono(np.asarray(decoded[0].float().cpu().numpy() if hasattr(decoded[0], "cpu") else decoded[0]), self.SR)


class Kokoro:
    def __init__(self, request: dict):
        from kokoro import KPipeline

        voice = request.get("voice") or "af_heart"
        lang = request.get("kokoro_lang") or voice[0]
        log(f"loading {MODELS['kokoro']} voice {voice}")
        self.voice = voice
        self.pipe = KPipeline(lang_code=lang, repo_id=MODELS["kokoro"])

    def generate(self, text: str, seed: int, speed: float = 1.0):
        import numpy as np

        seed_all(seed)
        parts = [audio for _, _, audio in self.pipe(text, voice=self.voice, speed=speed) if audio is not None]
        if not parts:
            raise RuntimeError(f"kokoro produced no audio for {text!r}")
        return to_mono(np.concatenate([p.numpy() if hasattr(p, "numpy") else np.asarray(p) for p in parts]), 24000)


class MossSFX:
    def __init__(self, request: dict):
        import torch

        eager_compile()
        from moss_soundeffect_v2 import MossSoundEffectPipeline

        log(f"loading {MODELS['moss-sfx']}")
        self.torch = torch
        dev = device()
        if dev == "cuda":
            check_vram(request.setdefault("_result", {}), "MOSS-SoundEffect", NEED_MIB["moss-sfx"])
        self.pipe = MossSoundEffectPipeline.from_pretrained(MODELS["moss-sfx"], torch_dtype=torch.bfloat16 if dev == "cuda" else torch.float32, device=dev)
        if dev == "cuda":
            # The DiT loads in float32 and runs under bf16 autocast, which
            # re-casts every weight on every step: on a 16 GB card the 30 s
            # window overflowed into shared memory and stalled. Storing the
            # float weights in bf16 (complex RoPE buffers untouched) peaks
            # near 10 GB at about 0.2 s per step (measured 2026-11-13).
            for param in self.pipe.transformer.parameters():
                if param.is_floating_point():
                    param.data = param.data.to(torch.bfloat16)
            torch.cuda.empty_cache()

    def generate(self, prompt: str, seed: int, seconds: float, steps: int, cfg: float):
        seed_all(seed)
        with self.torch.inference_mode():
            # The pipeline seeds its own noise; without seed= every take is identical.
            audio = self.pipe(prompt=prompt, seconds=seconds, num_inference_steps=steps, cfg_scale=cfg, seed=seed)
        if hasattr(audio, "audios"):
            audio = audio.audios
        sr = getattr(self.pipe, "sample_rate", 48000)
        data = audio[0] if getattr(audio, "ndim", 0) == 3 else audio
        return to_mono(data, sr)


class Whisper:
    def __init__(self):
        import torch
        from transformers import pipeline

        log(f"loading {MODELS['asr']}")
        dev = device()
        self.pipe = pipeline("automatic-speech-recognition", model=MODELS["asr"], dtype=torch.float16 if dev == "cuda" else torch.float32, device=0 if dev == "cuda" else -1)

    def hear(self, audio, sr: int, language: str = "english") -> str:
        # Resample here: given 44.1 kHz input, the transformers 4.57 pipeline
        # returns a run of dots instead of words (seen 2026-11-13).
        if sr != 16000:
            import torch
            import torchaudio

            audio = torchaudio.functional.resample(torch.from_numpy(audio), sr, 16000).numpy()
            sr = 16000
        options = {"generate_kwargs": {"language": language.lower(), "task": "transcribe"}}
        if len(audio) > 30 * sr:
            # Whisper's window is 30 s; longer input (a TTS take that ran away)
            # needs long-form generation, which transformers only allows with
            # timestamps. Without them it raises and the whole set stopped.
            options["return_timestamps"] = True
        result = self.pipe({"raw": audio, "sampling_rate": sr}, **options)
        return (result.get("text") or "").strip()


def listen(asr, record: dict, audio, sr: int, language: str, text: str) -> None:
    """Transcript check on one take. A failure is recorded on that take (scored as unheard),
    never raised: one bad take must not stop the lines after it."""
    try:
        record["asr_text"] = asr.hear(audio, sr, language)
    except Exception as exc:  # noqa: BLE001 - any recogniser failure is this take's, not the job's
        record["asr_text"] = ""
        record["asr_error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
        log(f"transcript check failed on a {len(audio) / max(sr, 1):.1f} s take: {record['asr_error']}")
    record["asr_similarity"] = transcript_similarity(text, record["asr_text"])


class Clap:
    SR = 48000

    def __init__(self):
        from transformers import ClapModel, ClapProcessor

        log(f"loading {MODELS['clap']}")
        self.dev = device()
        self.model = ClapModel.from_pretrained(MODELS["clap"]).to(self.dev).eval()
        self.proc = ClapProcessor.from_pretrained(MODELS["clap"])

    def similarity(self, prompt: str, audio, sr: int) -> float:
        import torch

        if sr != self.SR:
            import torchaudio

            audio = torchaudio.functional.resample(torch.from_numpy(audio), sr, self.SR).numpy()
        inputs = self.proc(text=[prompt], audios=[audio], sampling_rate=self.SR, return_tensors="pt", padding=True).to(self.dev)
        with torch.inference_mode():
            text = self.model.get_text_features(input_ids=inputs["input_ids"], attention_mask=inputs["attention_mask"])
            sound = self.model.get_audio_features(input_features=inputs["input_features"], is_longer=inputs.get("is_longer"))
        text = text / text.norm(dim=-1, keepdim=True)
        sound = sound / sound.norm(dim=-1, keepdim=True)
        return round(float((text * sound).sum()), 4)

    def _text(self, prompts: list[str]):
        import torch

        words = self.proc(text=prompts, return_tensors="pt", padding=True).to(self.dev)
        with torch.inference_mode():
            text = self.model.get_text_features(input_ids=words["input_ids"], attention_mask=words["attention_mask"])
        return text / text.norm(dim=-1, keepdim=True)

    def kinds(self, texts: dict, audio, sr: int) -> dict:
        """Similarity of one take with every kind of sound in `texts` ({name: description}); the words are read once."""
        import torch

        if getattr(self, "_kinds", (None,))[0] != texts:
            self._kinds = (dict(texts), self._text(list(texts.values())))
        if sr != self.SR:
            import torchaudio

            audio = torchaudio.functional.resample(torch.from_numpy(audio), sr, self.SR).numpy()
        heard = self.proc(audios=[audio], sampling_rate=self.SR, return_tensors="pt").to(self.dev)
        with torch.inference_mode():
            sound = self.model.get_audio_features(input_features=heard["input_features"], is_longer=heard.get("is_longer"))
        sound = sound / sound.norm(dim=-1, keepdim=True)
        return {name: round(float(value), 4) for name, value in zip(texts, (self._kinds[1] @ sound.T).squeeze(1).tolist())}


# --------------------------------------------------------------------- jobs
def take_seeds(base_seed: int, items: list[dict], takes: int) -> list[list[int]]:
    """Seed of every take, per item. Take k of a line is base + 17k + 1, as it
    always was; a line whose text repeats an earlier line in the same run is
    shifted by 7919 per repeat, so variants of one sound are separate
    generations instead of copies. A run without repeated text keeps the seeds
    (and so the audio) it made before."""
    seen: dict[str, int] = {}
    out = []
    for item in items:
        key = " ".join(str(item.get("text", "")).split()).casefold()
        repeat = seen.get(key, 0)
        seen[key] = repeat + 1
        out.append([base_seed + 17 * k + 1 + 7919 * repeat for k in range(takes)])
    return out


def note_take(result: dict, result_path: Path | None, item: dict, take: dict) -> None:
    """Record a finished take in result.json at once, so a run that dies later
    (out of GPU memory, killed, timed out) still lists the takes it saved."""
    result.setdefault("takes_made", []).append({"name": item["name"], "text": item.get("text"), "seed": take["seed"], "path": take["path"]})
    if result_path is not None:
        try:
            result_path.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
        except OSError:
            pass


def speech_job(request: dict, result: dict) -> None:
    engine = request["engine"]
    items = request["items"]
    takes = max(1, int(request.get("takes") or 1))
    base_seed = int(request.get("seed") or 0)
    ref_audio = request.get("ref_audio") or ""
    ref_text = request.get("ref_text") or ""
    out_dir = Path(request["out_dir"])
    takes_dir = out_dir / "takes"
    language = request.get("language") or "English"
    load_limit = stall_limit(900.0 if os.environ.get("HF_HUB_OFFLINE") == "1" else 3600.0)
    take_limit = stall_limit(600.0)

    beat(f"loading {engine}", load_limit)
    if engine == "qwen3-tts":
        generator = QwenTTS(request)
        if not ref_audio and not request.get("voice"):
            raise RuntimeError("qwen3-tts needs a voice description (--set voice=...) or a reference recording")
    elif engine == "dia":
        generator = Dia(request)
    elif engine == "kokoro":
        generator = Kokoro(request)
    else:
        raise RuntimeError(f"unknown speech engine {engine}")

    asr = None
    if request.get("asr"):
        beat("loading Whisper", load_limit)
        try:
            asr = Whisper()
        except Exception as exc:  # the check is optional; its absence is reported
            result["asr_error"] = f"{type(exc).__name__}: {exc}"

    if engine == "qwen3-tts" and not ref_audio:
        # Design one reference voice from the description, then clone it for
        # every line, so a whole set of lines keeps one voice. The auditions
        # are scored like takes; the best becomes reference.wav.
        ref_text = request.get("reference_text") or "Hello there. This is how I sound when I speak, calm and clear, and sometimes a little louder."
        auditions = []
        for k in range(max(2, takes + 1)):
            seed = base_seed + 1000 + k
            beat(f"designing reference voice {k + 1}", take_limit)
            audio, sr = generator.design(ref_text, seed)
            stats = signal_stats(audio, sr)
            path = takes_dir / f"reference-{seed}.wav"
            write_wav(str(path), audio, sr)
            audition = {"seed": seed, "path": str(path), "stats": stats, "text": ref_text}
            if asr:
                listen(asr, audition, audio, sr, language, ref_text)
            audition["score"] = speech_score(audition, stats, 0.0)
            audition["usable"] = usable(audition)
            auditions.append((audition, audio, sr))
            log(f"reference audition seed {seed}: score {audition['score']} {stats} {audition.get('asr_text', '')!r}")
        best, audio, sr = max(auditions, key=lambda a: (usable(a[0]), a[0]["score"]))
        ref_audio = str(out_dir / "reference.wav")
        write_wav(ref_audio, audio, sr)
        result["reference"] = dict(best, path=ref_audio, designed=True)
        result["auditions"] = [a[0] for a in auditions]

    ref_f0 = 0.0
    if ref_audio:
        import soundfile as sf

        data, sr = sf.read(ref_audio, dtype="float32")
        data, sr = to_mono(data, sr)
        ref_f0 = median_f0(data, sr)

    seeds = take_seeds(base_seed, items, takes)
    for index, item in enumerate(items):
        candidates = []
        for k in range(takes):
            seed = seeds[index][k]
            beat(f"making {item['name']} take {k + 1}", take_limit)
            t0 = time.time()
            if engine == "qwen3-tts":
                audio, sr = generator.clone(item["text"], seed, ref_audio, ref_text)
            elif engine == "dia":
                audio, sr = generator.generate(item["text"], seed, ref_audio or None, ref_text)
            else:
                audio, sr = generator.generate(item["text"], seed, float(request.get("speed") or 1.0))
            stats = signal_stats(audio, sr)
            take = {"seed": seed, "stats": stats, "seconds_to_make": round(time.time() - t0, 2), "text": item["text"]}
            if asr:
                listen(asr, take, audio, sr, language, item["text"])
            take["score"] = speech_score(take, stats, ref_f0)
            take["usable"] = usable(take)
            path = takes_dir / f"{item['name']}-take{k + 1}.wav"
            write_wav(str(path), audio, sr)
            take["path"] = str(path)
            candidates.append(take)
            note_take(result, request.get("_result_path"), item, take)
            log(f"{item['name']} take {k + 1}: score {take['score']} {stats} {take.get('asr_text', '')!r}")
        best = pick_best(candidates)
        result["items"].append({"name": item["name"], "text": item["text"], "best": best["path"], "seed": best["seed"], "score": best["score"],
                                "asr_text": best.get("asr_text"), "asr_similarity": best.get("asr_similarity"), "stats": best["stats"], "takes": candidates})
    result["asr"] = bool(asr)
    result["reference_audio"] = ref_audio or None
    result["reference_text"] = ref_text or None


def sfx_job(request: dict, result: dict) -> None:
    items = request["items"]
    takes = max(1, int(request.get("takes") or 1))
    base_seed = int(request.get("seed") or 0)
    seconds = max(0.5, min(float(request.get("seconds") or 3), 30.0))  # MOSS-SoundEffect v2 is trained on up to 30 s
    steps = max(1, int(request.get("steps") or 100))
    cfg = float(request.get("cfg") or 4.0)
    takes_dir = Path(request["out_dir"]) / "takes"
    made = []
    request["_result"] = result
    # A cached model loads in under two minutes; a first run downloads about 11 GB.
    beat("loading MOSS-SoundEffect", stall_limit(900.0 if os.environ.get("HF_HUB_OFFLINE") == "1" else 3600.0))
    engine = MossSFX(request)
    seeds = take_seeds(base_seed, items, takes)
    # About 0.2 s per step on a free 16 GB card: 100 steps make a take in ~20 s.
    take_limit = stall_limit(max(300.0, steps * 3.0))
    for index, item in enumerate(items):
        for k in range(takes):
            seed = seeds[index][k]
            beat(f"making {item['name']} take {k + 1}", take_limit)
            t0 = time.time()
            audio, sr = engine.generate(item["text"], seed, seconds, steps, cfg)
            path = takes_dir / f"{item['name']}-take{k + 1}.wav"
            write_wav(str(path), audio, sr)
            made.append((item, {"seed": seed, "path": str(path), "stats": signal_stats(audio, sr), "seconds_to_make": round(time.time() - t0, 2)}, audio, sr))
            note_take(result, request.get("_result_path"), item, made[-1][1])
            log(f"{item['name']} take {k + 1}: {made[-1][1]['stats']}")
    # Drop the ~10 GB MOSS model before CLAP loads: `del` removes this function's reference, then free() can
    # actually release it (passing `engine` to free() left this name holding the model on the GPU).
    del engine
    free()
    beat("scoring takes", stall_limit(900.0))
    clap = None
    if request.get("clap"):
        try:
            clap = Clap()
        except Exception as exc:
            result["clap_error"] = f"{type(exc).__name__}: {exc}"
    by_item: dict[str, list[dict]] = {}
    for item, take, audio, sr in made:
        if clap:
            take["clap"] = clap.similarity(item["text"], audio, sr)
            if request.get("kinds") and not result.get("kinds_error"):
                # The order of the kinds is a second opinion; without it the prompt match decides alone, as it always did.
                try:
                    take["kinds"] = clap.kinds(request["kinds"], audio, sr)
                    take["signal"] = signal_measures(audio, sr)
                except Exception as exc:  # noqa: BLE001 - never lose the takes over a check
                    result["kinds_error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
        stats = take["stats"]
        # A whoosh or a click is mostly silence by nature, so quiet share only
        # counts when the take is nearly empty; prompt match decides.
        take["score"] = round(take.get("clap", 0.0) * 10.0 - (5.0 if stats["quiet"] > 0.98 else 0.0) - stats["clipped"] * 50.0, 3)
        take["usable"] = usable(take)
        by_item.setdefault(item["name"], []).append(take)
    for item in items:
        candidates = by_item[item["name"]]
        best = pick_best(candidates)
        result["items"].append({"name": item["name"], "text": item["text"], "best": best["path"], "seed": best["seed"], "score": best["score"],
                                "clap": best.get("clap"), "stats": best["stats"], "takes": candidates})
    result["clap"] = bool(clap)


def clap_job(request: dict, result: dict) -> None:
    """CLAP similarity for files made elsewhere (music from comfy-forge)."""
    import soundfile as sf

    clap = Clap()
    for item in request["items"]:
        data, sr = sf.read(item["path"], dtype="float32")
        data, sr = to_mono(data, sr)
        # CLAP reads about 10 s; score the middle of a long track, not its intro.
        if len(data) > sr * 12:
            mid = len(data) // 2
            data = data[max(0, mid - sr * 5): mid + sr * 5]
        result["items"].append({"name": item["name"], "path": item["path"], "clap": clap.similarity(item["text"], data, sr)})


def transcribe_job(request: dict, result: dict) -> None:
    """Whisper check for files made elsewhere (Kokoro runs in its own runtime)."""
    import soundfile as sf

    asr = Whisper()
    language = request.get("language") or "English"
    for item in request["items"]:
        data, sr = sf.read(item["path"], dtype="float32")
        data, sr = to_mono(data, sr)
        entry = {"name": item["name"], "text": item["text"]}
        listen(asr, entry, data, sr, language, item["text"])
        result["items"].append(entry)


def smoke(request: dict, result: dict) -> None:
    """Import check for `audio-setup`: proves the runtime loads its packages
    and sees the GPU, without downloading weights."""
    import torch

    result["torch"] = torch.__version__
    result["cuda"] = torch.cuda.is_available()
    result["gpu"] = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    eager_compile()
    for module in request.get("modules") or []:
        mod = __import__(module)
        result.setdefault("modules", {})[module] = getattr(mod, "__version__", "present")


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: audio_worker.py REQUEST.json", file=sys.stderr)
        return 2
    request_path = Path(sys.argv[1])
    request = json.loads(request_path.read_text(encoding="utf-8"))
    result_path = request_path.with_name("result.json")
    result: dict = {"ok": False, "engine": request.get("engine"), "models": {}, "items": []}
    request["_result_path"] = result_path
    os.environ.setdefault("TORCHDYNAMO_DISABLE", "1")  # MOSS wraps its DiT in torch.compile; Triton is absent on Windows
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    started = time.time()
    global WATCH
    try:
        prime_hf_cache()
        kind = request.get("job")
        if kind in ("sfx", "speech"):
            WATCH = Watchdog(result, result_path)
        if kind == "smoke":
            smoke(request, result)
        elif kind == "speech":
            speech_job(request, result)
        elif kind == "sfx":
            sfx_job(request, result)
        elif kind == "transcribe":
            transcribe_job(request, result)
        elif kind == "clap":
            clap_job(request, result)
        else:
            raise RuntimeError(f"unknown job {kind!r}")
        result["ok"] = True
        if WATCH is not None:
            WATCH.beat("finishing", 0.0)
    except Exception as exc:
        if WATCH is not None:
            WATCH.beat("failed", 0.0)
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["traceback"] = traceback.format_exc()[-4000:]
    result["models"] = {k: v for k, v in MODELS.items()}
    result["seconds"] = round(time.time() - started, 2)
    result_path.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
