"""Small audio edits through FFmpeg for clips that already exist: inspect, trim a hit to its transient, make a
seamless loop, muffle (as if heard through sand, a wall or water), fade.

Every function takes the ffmpeg path (the `ffmpeg` provider) and returns a JSON-able dict about the result. The
output format follows the output file's extension: .ogg (Vorbis, what Godot 4 and Minecraft read, and what recipe
finishing writes), .opus (Opus), .wav (16-bit PCM), .flac, .mp3, .m4a (AAC).
"""

from __future__ import annotations

import json
import sys
import tempfile
from array import array
from pathlib import Path

from . import audio as _audio
from .util import run as _util_run

ANALYSIS_RATE = 48000
# Samples per slice when scanning a clip: big enough that the C-level max()/min() dominate, small enough that a
# slice copy is cheap.
SCAN_CHUNK = 1 << 16

# Filter chains for `muffle`. "sand" is the chain that made generated lines sound buried in a finished project;
# "wall" and "underwater" are starting points that nobody has judged by ear yet.
MUFFLE = {
    "sand": "highpass=f=100,lowpass=f=750,lowpass=f=900,aecho=0.7:0.6:18|31:0.22|0.12",
    "wall": "highpass=f=80,lowpass=f=1200,lowpass=f=1500,aecho=0.8:0.5:12|24:0.18|0.08",
    "underwater": "lowpass=f=350,lowpass=f=450,chorus=0.6:0.8:40:0.3:0.25:2,aecho=0.8:0.7:30:0.3",
}

# Kept in step with audio.FORMATS (recipe finishing) for the extensions both write.
CODECS = {
    ".ogg": ["-c:a", "libvorbis", "-q:a", "6"],
    ".opus": ["-c:a", "libopus", "-b:a", "96k"],
    ".wav": ["-c:a", "pcm_s16le"],
    ".flac": ["-c:a", "flac"],
    ".mp3": ["-c:a", "libmp3lame", "-q:a", "2"],
    ".m4a": ["-c:a", "aac", "-b:a", "160k"],
}


class AudioEditError(RuntimeError):
    pass


def ffprobe_for(ffmpeg: str) -> str:
    """The ffprobe beside `ffmpeg` (or on PATH), or an AudioEditError. The lookup itself is audio.ffprobe_for."""
    found = _audio.ffprobe_for(ffmpeg)
    if not found:
        raise AudioEditError("ffprobe not found next to ffmpeg or on PATH")
    return found


def _run(cmd: list[str], timeout: float = 1800) -> str:
    """stdout of a finished command, or an AudioEditError. Goes through util.run: the child and everything it
    starts sit in a kill-on-close job (Windows) or their own process group, so a timeout leaves nothing behind."""
    result = _util_run(cmd, timeout=timeout)
    if result.get("timed_out"):
        raise AudioEditError(f"{Path(cmd[0]).name} did not finish within {timeout:g} s")
    if result.get("returncode") is None:
        raise AudioEditError(f"cannot run {cmd[0]}: {result.get('error') or 'the program did not start'}")
    if result["returncode"] != 0:
        tail = (result.get("stderr") or "").strip()[-400:] or f"exit code {result['returncode']}, no message"
        raise AudioEditError(f"{Path(cmd[0]).name} failed: {tail}")
    return result.get("stdout") or ""


def _codec(out: Path) -> list[str]:
    codec = CODECS.get(out.suffix.lower())
    if codec is None:
        raise AudioEditError(f"unsupported output type {out.suffix or '(none)'}; use one of {', '.join(sorted(CODECS))}")
    return codec


def info(ffmpeg: str, src: Path) -> dict:
    data = json.loads(_run([ffprobe_for(ffmpeg), "-v", "error", "-show_entries",
                            "stream=codec_type,codec_name,sample_rate,channels:format=duration,size",
                            "-of", "json", str(src)], timeout=300) or "{}")
    stream = next((s for s in data.get("streams") or [] if s.get("codec_type") == "audio"), None)
    if not stream:
        raise AudioEditError(f"no audio stream in {src}")
    return {"path": str(src), "codec": stream.get("codec_name"), "sample_rate": int(stream.get("sample_rate") or 0),
            "channels": int(stream.get("channels") or 0),
            "duration": round(float(data.get("format", {}).get("duration") or 0.0), 4),
            "bytes": int(data.get("format", {}).get("size") or 0)}


def _duration(ffmpeg: str, src: Path) -> float:
    seconds = info(ffmpeg, src)["duration"]
    if seconds <= 0:
        raise AudioEditError(f"{src}: no duration in the container; convert it first: ffmpeg -i {src.name} out.wav")
    return seconds


def _samples(ffmpeg: str, src: Path):
    """The clip as mono 16-bit samples at ANALYSIS_RATE: a sequence of ints backed by FFmpeg's output buffer (two
    bytes a sample), not a Python list (a 10-minute clip was 29 M int objects, over 1 GB)."""
    # Samples go to a temp file, not stdout: util.run hands back text, and PCM is bytes.
    with tempfile.TemporaryDirectory(prefix="assetforge-pcm-") as tmp:
        pcm = Path(tmp) / "mono.s16le"
        _run([ffmpeg, "-v", "error", "-y", "-i", str(src), "-ac", "1", "-ar", str(ANALYSIS_RATE), "-f", "s16le",
              str(pcm)])
        raw = pcm.read_bytes() if pcm.is_file() else b""
    even = len(raw) - len(raw) % 2
    if sys.byteorder == "little":
        return memoryview(raw)[:even].cast("h")  # s16le is already the native layout: no copy
    samples = array("h")
    samples.frombytes(raw[:even])
    samples.byteswap()
    return samples


def onset(samples, rate: int, threshold_db: float = -24.0) -> float | None:
    """Seconds to the first sample within `threshold_db` of the clip's peak; None for a silent clip. `samples` is
    any sliceable sequence of ints (a list, an array or a memoryview); it is scanned a slice at a time."""
    total = len(samples)
    peak = 0
    for start in range(0, total, SCAN_CHUNK):
        part = samples[start:start + SCAN_CHUNK]
        peak = max(peak, max(part), -min(part))
    if peak == 0:
        return None
    level = peak * 10 ** (threshold_db / 20.0)
    for start in range(0, total, SCAN_CHUNK):
        part = samples[start:start + SCAN_CHUNK]
        if max(part) >= level or -min(part) >= level:
            for index, value in enumerate(part):
                if abs(value) >= level:
                    return (start + index) / rate
    return None


def _write(ffmpeg: str, src: Path, out: Path, filters: str | None = None, extra: list[str] | None = None) -> None:
    codec = _codec(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-v", "error", "-y", "-i", str(src)] + (extra or [])
    if filters:
        cmd += ["-af", filters]
    _run(cmd + ["-vn"] + codec + [str(out)])


def trim(ffmpeg: str, src: Path, out: Path, pre: float = 0.04, threshold_db: float = -24.0) -> dict:
    """Cut the silence before a hit: start `pre` seconds before the first sample within `threshold_db` of the
    peak. Generated hits often begin with 0.3-0.6 s of near silence."""
    start = onset(_samples(ffmpeg, src), ANALYSIS_RATE, threshold_db)
    if start is None:
        raise AudioEditError(f"{src.name} is silent; nothing to trim to")
    cut = max(0.0, start - pre)
    # A 3 ms fade-in keeps the cut from clicking.
    _write(ffmpeg, src, out, filters=f"atrim=start={cut:.6f},asetpts=PTS-STARTPTS,afade=t=in:d=0.003")
    result = info(ffmpeg, out)
    result.update(onset=round(start, 4), removed=round(cut, 4))
    return result


def loop(ffmpeg: str, src: Path, out: Path, fade: float = 2.0, start: float = 0.0, end: float | None = None) -> dict:
    """A seamless loop: the last `fade` seconds crossfade (equal power) into the first, so playing the result end
    to start has no seam. Length = (end - start) - fade."""
    length = (end if end is not None else _duration(ffmpeg, src)) - start
    if fade <= 0 or length <= 2 * fade:
        raise AudioEditError(f"a {fade:g} s crossfade needs more than {2 * fade:g} s of audio; this is {length:.2f} s")
    a, f = start, fade
    z = start + length
    graph = (f"[0:a]asplit=3[x][y][z];"
             f"[x]atrim={a + f:.6f}:{z - f:.6f},asetpts=PTS-STARTPTS[body];"
             f"[y]atrim={z - f:.6f}:{z:.6f},asetpts=PTS-STARTPTS,afade=t=out:d={f:.6f}:curve=qsin[tail];"
             f"[z]atrim={a:.6f}:{a + f:.6f},asetpts=PTS-STARTPTS,afade=t=in:d={f:.6f}:curve=qsin[head];"
             f"[tail][head]amix=inputs=2:duration=longest:normalize=0[seam];"
             f"[body][seam]concat=n=2:v=0:a=1[out]")
    codec = _codec(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    _run([ffmpeg, "-v", "error", "-y", "-i", str(src), "-filter_complex", graph, "-map", "[out]", "-vn"] + codec + [str(out)])
    result = info(ffmpeg, out)
    result.update(fade=f, expected_duration=round(length - f, 4))
    return result


def muffle(ffmpeg: str, src: Path, out: Path, preset: str = "sand") -> dict:
    """Make a clip sound heard through something: sand, a wall or water (see MUFFLE)."""
    chain = MUFFLE.get(preset)
    if chain is None:
        raise AudioEditError(f"preset must be one of {', '.join(MUFFLE)}")
    _write(ffmpeg, src, out, filters=chain)
    result = info(ffmpeg, out)
    result.update(preset=preset, filters=chain)
    return result


def fade(ffmpeg: str, src: Path, out: Path, fade_in: float = 0.0, fade_out: float = 1.5) -> dict:
    """Fade in and/or out; a one-shot with a long tail (thunder) wants about 1.5 s out."""
    duration = _duration(ffmpeg, src)
    parts = []
    if fade_in > 0:
        parts.append(f"afade=t=in:d={fade_in:.6f}")
    if fade_out > 0:
        parts.append(f"afade=t=out:st={max(0.0, duration - fade_out):.6f}:d={fade_out:.6f}")
    _write(ffmpeg, src, out, filters=",".join(parts) or None)
    result = info(ffmpeg, out)
    result.update(fade_in=fade_in, fade_out=fade_out)
    return result
