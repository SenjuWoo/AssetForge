"""What a music take really plays: its tempo beside the one asked, and the thin steady tones the model leaves in it.

A music model treats the bpm as a wish, and its decoder can ring at fixed high frequencies. Both are measured from the
samples (numpy, from the optional `images` extra) and reported; neither says how the music sounds. The metre is not
measured: telling three from four needs the first beat of the bar, which cannot be told reliably from the onsets.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from .audio import AudioError, _why, ffprobe_for, probe
from .util import run

TOLERANCE = 1.0            # percent of the tempo asked; 1 % is over half a beat after 16 bars of four
SLOWEST, FASTEST = 40.0, 250.0      # pulses looked for, per minute
TOP_BEAT = 200.0           # a faster pulse divides the beat
SURE_BEAT = 170.0          # up to here a pulse with none faster is taken for the beat; above, half of it is as likely
NEAR = 0.08                # a pulse this close to the tempo asked is that tempo, played too fast or too slow
CLEAR = 0.12               # correlation from which a pulse is one; noise and held chords stay under it
RIVAL = 0.08               # pulses within this of the strongest are as good
# Pulses that share a grid with the one asked and are another tempo: every ratio of whole numbers up to 8 between a half
# and three (every fifth sixteenth note of 120 bpm is a steady 96). Half and double are told apart later.
CROSS = tuple(sorted({a / b for a in range(1, 9) for b in range(1, 9) if 0.5 < a / b <= 3 and a / b not in (1, 2)}))
SURE_CROSS = 0.03          # their half, own and divided beats repeat this much better: the take plays that tempo
SAME = 0.003               # what one and the same beat differs by when its period falls between two steps
EVEN = 0.02                # a pulse three times as fast repeats as well: no accent tells which one is the beat
HOP = 0.005

TONES_FROM, TONES_TO = 9000.0, 20000.0      # Hz: lower down a steady tone may be an instrument, higher up nobody hears it
TONE_OVER = 8.0            # dB over the spectrum around it, in steps of about 1.5 Hz
TONE_WIDTH = 12.0          # Hz: wider is a resonance or a cymbal
TONE_STEADY = 0.75         # share of the track's eight parts that must show it
TONE_PARTS = 8
TONE_LEVEL = -90.0         # dBFS: one step of 16-bit audio


def numpy_missing() -> str:
    try:
        import numpy  # noqa: F401
    except ImportError:
        return "needs numpy (pip install numpy, or Install.ps1 -WithImages)"
    return ""


def read(ffmpeg: str, path: Path):
    """The samples of a sound as (float32 array of shape [n, channels], rate), nothing resampled or mixed."""
    import numpy as np

    ffprobe = ffprobe_for(ffmpeg)
    if not ffprobe:
        raise AudioError("ffprobe not found next to ffmpeg or on PATH")
    facts = probe(ffprobe, path)
    rate, channels = int(facts.get("sample_rate") or 0), int(facts.get("channels") or 0)
    if not rate or not channels:
        raise AudioError(f"{path.name}: sample rate or channels unknown")
    with tempfile.TemporaryDirectory(prefix="assetforge-pcm-") as tmp:
        raw = Path(tmp) / "samples.f32le"
        done = run([ffmpeg, "-v", "error", "-y", "-i", str(path), "-vn", "-c:a", "pcm_f32le", "-f", "f32le", str(raw)], timeout=600)
        if done["returncode"] != 0 or not raw.is_file():
            raise AudioError(f"ffmpeg could not read {path.name}: {_why(done)}")
        samples = np.fromfile(raw, dtype="<f4")
    return samples[:len(samples) // channels * channels].reshape(-1, channels), rate


# --------------------------------------------------------------------- tempo
def _onsets(samples, rate: int):
    """How much the sound rises, every HOP seconds: 30 bands on a log scale, so a soft pluck counts beside a drum."""
    import numpy as np

    mono = np.asarray(samples, dtype=np.float64)
    mono = mono if mono.ndim == 1 else mono.mean(1)
    size, hop = int(0.0215 * rate), int(round(HOP * rate))
    if len(mono) < size * 4:
        return np.zeros(0), hop / rate
    window, freqs = np.hanning(size), np.fft.rfftfreq(size, 1 / rate)
    edges = np.geomspace(40, min(14000, rate * 0.45), 31)
    bands = np.stack([(freqs >= low) & (freqs < max(high, low + 1.01 * rate / size)) for low, high in zip(edges, edges[1:])], 1).astype(float)
    frames = np.lib.stride_tricks.sliding_window_view(mono, size)[::hop]
    level = np.concatenate([np.abs(np.fft.rfft(frames[at:at + 2000] * window)) @ bands for at in range(0, len(frames), 2000)])
    level = np.log10(level + 0.01 * level.mean() + 1e-9)
    rise = np.maximum(0.0, level[2:] - level[:-2]).mean(1)
    # Level the slow swells, so that a loud chorus does not outweigh the verse.
    wide = max(1, int(2.0 / HOP))
    around = np.convolve(np.pad(rise, wide, mode="edge"), np.ones(2 * wide + 1) / (2 * wide + 1), "valid")
    return rise / (around + 1e-6), hop / rate


def _repeats(rise):
    """Autocorrelation of the onsets, 1 at lag 0, each lag weighed by how much of the track it covers."""
    import numpy as np

    size = 1 << int(np.ceil(np.log2(2 * len(rise))))
    full = np.fft.irfft(np.abs(np.fft.rfft(rise - rise.mean(), size)) ** 2, size)[:len(rise)]
    if full[0] <= 0:
        return np.zeros(len(rise))
    line = full / full[0] * len(rise) / (len(rise) - np.arange(len(rise)))
    return np.convolve(np.pad(line, 2, mode="reflect"), np.array([1, 2, 3, 2, 1]) / 9, "valid")      # hands play within some milliseconds


def tempo(samples, rate: int, asked: float | None = None) -> dict:
    """The pulse of a track: {"bpm", "pulses", "near_asked", "strength", "why"}.

    `bpm` is the beat, or None (unknown) when nothing repeats clearly or when more than one pulse may be the beat: half
    and double tempo lie on one grid, and which of them a listener counts cannot be measured here; `why` says so.
    `pulses` are all that were found. `near_asked` is the one that belongs to the tempo `asked`: near it (`times` 1), or
    near its half, its double or its bar (a third, a quarter) when only that is played. How far it is off holds whichever pulse is the beat.
    `cross` is a pulse two thirds, three quarters, one and a half times (and so on) as fast that explains the accents as
    well as the one near the tempo asked, or better (`sure`): every third eighth note of 140 bpm is a steady 93.3 too."""
    import numpy as np

    out: dict = {"bpm": None, "pulses": [], "near_asked": None, "cross": None, "strength": 0.0, "why": ""}
    rise, step = _onsets(samples, rate)
    seconds = len(rise) * step
    if seconds < 6.0:
        return {**out, "why": "under 6 s of sound"}
    line = _repeats(rise)
    lags = np.arange(len(line)) * step

    def strength(periods, first: int = 1, last: int = 4):
        """Mean correlation at the multiples first..last of each period."""
        return np.interp(np.multiply.outer(np.arange(first, last + 1), periods), lags, line).mean(0)

    def refine(period: float) -> float:
        """The period to a small fraction of a step, from ever later repeats, up to a third of the track away."""
        reach = 4
        while True:
            around = period + np.linspace(-1, 1, 161) * 3 * step / reach
            period = float(around[int(np.argmax(strength(around, max(1, reach // 2), reach)))])
            if 2 * reach * period > seconds / 3:
                return period
            reach *= 2

    periods = 60.0 / np.geomspace(FASTEST * 1.05, SLOWEST / 1.05, 1400)       # fastest first
    curve = strength(periods)
    peaks = [i for i in range(1, len(periods) - 1) if curve[i - 1] <= curve[i] > curve[i + 1]]
    top = max((float(curve[i]) for i in peaks), default=0.0)
    # Every second repeat of half a beat is a whole beat; it is a pulse of its own only when the others repeat as well.
    alone = np.interp(np.multiply.outer(np.array([1, 3, 5]), periods), lags, line).mean(0)
    peaks = [i for i in peaks if alone[i] >= 0.25 * top]
    out["strength"] = round(top, 3)
    if top < CLEAR:
        return {**out, "why": "no steady pulse stands out"}
    found = [(60.0 / refine(float(periods[i])), float(curve[i])) for i in peaks if curve[i] >= max(CLEAR, 0.4 * top)]
    out["pulses"] = [{"bpm": round(bpm, 2), "strength": round(value, 3)} for bpm, value in found]
    for times in (1, 2, 0.5, 0.25, 1 / 3) if asked else ():
        # Every third or fifth pulse repeats too, a little: half and double only count when nothing repeats better.
        close = [(value, bpm) for bpm, value in found if abs(bpm / (asked * times) - 1) <= NEAR and (times == 1 or value >= top - RIVAL)]
        if close and times < 0.5 and any(max(close)[1] * 1.1 < bpm <= TOP_BEAT for bpm, _ in found):
            continue        # a beat is heard as well, and it is not the one asked
        if close:
            value, bpm = max(close)
            out["near_asked"] = {"bpm": round(bpm, 2), "times": times, "off_percent": round(100 * (bpm / (asked * times) - 1), 2), "strength": round(value, 3)}
            break
    near = out["near_asked"]
    if near and near["times"] == 1:
        def pulse(bpm: float) -> float:
            return float(strength(60.0 / bpm))

        def holds(bpm: float) -> float:
            """How well a beat explains the track: its half, itself, and it divided in two or three."""
            return (pulse(bpm / 2) + pulse(bpm) + max(pulse(bpm * 2), pulse(bpm * 3))) / 3

        better, times = max((holds(near["bpm"] * times) - holds(near["bpm"]), times) for times in CROSS)
        if near["bpm"] * 3 <= TOP_BEAT and pulse(near["bpm"] * 3) >= pulse(near["bpm"]) - EVEN:
            better, times = max((better, times), (0.0, 3))
        if better >= -SAME:
            # Two thirds of the beat are also how 3/4 and 6/8 differ, on one grid: that is never sure.
            out["cross"] = {"bpm": round(near["bpm"] * times, 2), "sure": better >= SURE_CROSS and times != 2 / 3}
            other = f"{near['bpm'] * times:.1f} bpm"
            return {**out, "why": f"the accents fit {other} better than {near['bpm']:.1f}" if out["cross"]["sure"] else f"the accents fit {other} as well as {near['bpm']:.1f}"}
    beats = [(bpm, value) for bpm, value in found if bpm <= TOP_BEAT]
    if not beats:
        return {**out, "why": "the pulse is too fast to be a beat"}
    fastest, value = beats[0]
    # Three beats in the time of four pulses, and the like: takes in three do this. Then the asked tempo may be there unheard.
    across = [fastest * times for times in (0.75, 2 / 3, 4 / 3, 1.5) if asked and not near and abs(fastest * times / asked - 1) <= NEAR]
    if across:
        return {**out, "why": f"the clearest pulse, {fastest:.1f} bpm, may be the beat or run across one of {across[0]:.1f} bpm"}
    if value >= top - RIVAL and fastest <= SURE_BEAT and (not near or near["times"] != 1 or abs(near["bpm"] / fastest - 1) < 0.01):
        return {**out, "bpm": round(fastest, 2)}
    middle = near["bpm"] if near else max(beats, key=lambda pair: pair[1])[0]
    likely = {round(bpm, 1) for bpm, _ in beats if any(abs(bpm / (middle * times) - 1) < 0.02 for times in (0.5, 1, 2))}
    if len(likely) == 1:
        likely.add(round(middle / 2, 1))
    return {**out, "why": "half and double tempo cannot be told apart: " + " or ".join(f"{bpm:.1f}" for bpm in sorted(likely)) + " bpm"}


def tempo_check(name: str, found: dict | None, asked: float, tolerance: float = TOLERANCE, loop: bool = False) -> dict:
    """AUDIO-TEMPO: the pulse of a take beside the tempo asked. It judges the grid, not the feel and not the metre."""
    check = {"artifact": name, "id": "AUDIO-TEMPO", "status": "NOT_TESTED"}
    if not found or not found.get("pulses"):
        return {**check, "detail": f"asked {asked:g} bpm; measured tempo unknown: {(found or {}).get('why') or 'not measured'}"}
    near, bpm = found.get("near_asked"), found.get("bpm")
    beat = f"beat {bpm:.1f} bpm" if bpm else f"beat unknown, {found['why']}"
    if near:
        off = abs(near["off_percent"])
        share = {2: ", twice the tempo asked", 0.5: ", half the tempo asked", 0.25: ", a quarter of the tempo asked", 1 / 3: ", a third of the tempo asked"}.get(near["times"], "")
        detail = f"asked {asked:g} bpm; a steady pulse at {near['bpm']:.2f} bpm{share} ({near['off_percent']:+.2f} %, tolerance {tolerance:g} %); {beat}"
        if share and off <= tolerance:
            return {**check, "detail": detail + "; whether it plays at that tempo or leaves beats out cannot be told"}
        cross = found.get("cross")
        if cross and off <= tolerance and not cross["sure"]:
            return {**check, "detail": detail + "; which of the two is the beat cannot be told"}
        if cross and cross["sure"]:
            off = float("inf")
    else:
        off = float("inf")
        detail = f"asked {asked:g} bpm; no pulse near it, its half, its double or its bar; {beat}"
    if off > tolerance and loop:
        detail += "; the loop is cut to bars of the tempo asked, so the beat may skip at its seam"
    return {**check, "status": "PASS" if off <= tolerance else "WARNING", "detail": detail}


# --------------------------------------------------------------------- steady tones
def _spectra(samples, rate: int, size: int, parts: int):
    """Mean power per frequency step (0 dB = a full-scale sine) in `parts` stretches of a track, and the step in Hz."""
    import numpy as np

    sound = np.asarray(samples, dtype=np.float32)
    sound = sound[:, None] if sound.ndim == 1 else sound
    window = np.hanning(size)[:, None]
    out = np.zeros((parts, size // 2 + 1))
    for part, group in enumerate(np.array_split(np.arange(0, len(sound) - size + 1, size // 2), parts)):
        for start in group:
            out[part] += (np.abs(np.fft.rfft(sound[start:start + size] * window, axis=0)) ** 2).mean(1)
        out[part] *= 16 / size ** 2 / max(1, len(group))
    return out, rate / size


def tones_unheard(samples, rate: int) -> str:
    """Why steady tones cannot be looked for in a sound; "" when they can."""
    if rate / 2 - 200 <= TONES_FROM:
        return f"a sample rate of {rate} Hz holds nothing above {TONES_FROM / 1000:g} kHz"
    least = _tone_window(rate) * (TONE_PARTS + 1) // 2 / rate
    return "" if len(samples) / rate >= least else f"shorter than {least:.1f} s: a steady tone cannot be told from a short one"


def _tone_window(rate: int) -> int:
    import numpy as np

    return 1 << int(round(np.log2(rate / 1.5)))


def steady_tones(samples, rate: int, over_db: float = TONE_OVER) -> list[dict] | None:
    """Narrow tones between 9 and 20 kHz that sound through a track: [{"hz", "over_db", "dbfs"}], lowest first.

    A tone counts when it stands `over_db` over the spectrum around it, is no wider than TONE_WIDTH and shows in
    TONE_STEADY of the track's parts, so a cymbal, a hiss or one held note is none. None: not measured (tones_unheard)."""
    import numpy as np

    if tones_unheard(samples, rate):
        return None
    size, parts = _tone_window(rate), TONE_PARTS
    table, step = _spectra(samples, rate, size, parts)
    whole, table = 10 * np.log10(table.mean(0) + 1e-20), 10 * np.log10(table + 1e-20)
    wide, side = int(150 / step), int(10 / step)
    out: list[dict] = []
    for at in range(int(TONES_FROM / step), int(min(TONES_TO, rate / 2 - 200) / step)):
        if whole[at] < whole[at - side:at + side + 1].max() or whole[at] < TONE_LEVEL:
            continue
        height = float(whole[at] - np.median(whole[at - wide:at + wide + 1]))
        if height < over_db:
            continue
        edge = whole[at] - min(10.0, height / 2)
        reach = int(TONE_WIDTH / step)
        near = np.flatnonzero(whole[at - reach:at + reach + 1] < edge) - reach
        if not (near < 0).any() or not (near > 0).any() or (near[near > 0].min() - near[near < 0].max()) * step > TONE_WIDTH:
            continue
        here = table[:, at - 1:at + 2].max(1) - np.median(table[:, at - wide:at + wide + 1], axis=1)
        if (here >= over_db / 2).mean() < TONE_STEADY:
            continue
        left, middle, right = whole[at - 1:at + 2]
        curve = left - 2 * middle + right
        out.append({"hz": round(float((at + (0.5 * (left - right) / curve if curve else 0.0)) * step), 2), "over_db": round(height, 1), "dbfs": round(float(middle), 1)})
    return out


def tones_check(name: str, tones: list[dict] | None, why: str = "", removed: int = 0) -> dict:
    """AUDIO-TONES: steady narrow tones in a take, before it is encoded."""
    check = {"artifact": name, "id": "AUDIO-TONES"}
    said = f"; {removed} notched out" if removed else ""
    if tones is None:
        return {**check, "status": "NOT_TESTED", "detail": why or "not measured"}
    if not tones:
        return {**check, "status": "PASS", "detail": f"no steady narrow tone from {TONES_FROM / 1000:g} to {TONES_TO / 1000:g} kHz{said}"}
    listed = ", ".join(f"{t['hz']:.0f} Hz ({t['dbfs']:.0f} dBFS, {t['over_db']:.0f} dB over the sound around it)"
                       for t in sorted(tones, key=lambda t: -t["over_db"])[:4])
    return {**check, "status": "WARNING", "detail": f"{len(tones)} steady narrow tone(s) from {tones[0]['hz']:.0f} to {tones[-1]['hz']:.0f} Hz, the clearest {listed}; "
                                                    f"they can whistle faintly in quiet passages{said or '; notch=true takes them out'}"}
