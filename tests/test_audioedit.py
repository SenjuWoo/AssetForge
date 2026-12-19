"""assetforge audio: transient detection (pure) and, when FFmpeg is installed, real trims and loops."""
import math
import shutil
import struct
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

import sys

from helpers import ROOT

sys.path.insert(0, str(ROOT / "src"))

from assetforge import audioedit  # noqa: E402
from assetforge.cli import build_parser  # noqa: E402


class Onset(unittest.TestCase):
    def test_first_sample_near_the_peak(self):
        samples = [0] * 4800 + [100] * 10 + [20000] + [0] * 100
        # 100 is below -24 dB of the 20000 peak; the onset is the peak sample itself.
        self.assertAlmostEqual(audioedit.onset(samples, 48000, -24.0), 4810 / 48000, places=6)
        self.assertAlmostEqual(audioedit.onset(samples, 48000, -50.0), 4800 / 48000, places=6)

    def test_silence_has_no_onset(self):
        self.assertIsNone(audioedit.onset([0] * 1000, 48000))

    def test_parser_has_every_op(self):
        parser = build_parser()
        for op in ("info", "trim", "first-event", "loop", "muffle", "fade"):
            argv = ["audio", op, "a.wav"] + ([] if op == "info" else ["b.ogg"])
            self.assertEqual(parser.parse_args(argv).op, op)


def _burst(seconds: float, amp: int, rate: int = 48000) -> list[int]:
    return [int(amp * math.sin(2 * math.pi * 330 * n / rate)) for n in range(int(seconds * rate))]


def _decay(seconds: float, amp: int, half_life: float, rate: int = 48000) -> list[int]:
    return [int(amp * 0.5 ** (n / rate / half_life) * math.sin(2 * math.pi * 330 * n / rate)) for n in range(int(seconds * rate))]


class TailHit(unittest.TestCase):
    """The stray-hit detector on synthetic one-shots (pure, no FFmpeg)."""

    RATE = 48000

    def test_a_hit_after_the_sound_died_is_found(self):
        samples = [0] * 4800 + _burst(0.5, 20000) + [0] * 48000 + _burst(0.2, 8000) + [0] * 4800
        hit = audioedit.tail_hit(samples, self.RATE)
        self.assertIsNotNone(hit)
        self.assertAlmostEqual(hit["main"], 0.1, delta=0.02)
        self.assertAlmostEqual(hit["hit"], 1.6, delta=0.03)
        self.assertTrue(0.6 <= hit["cut"] < hit["hit"], hit)
        self.assertAlmostEqual(hit["hit_db"], -8.0, delta=1.0)

    def test_one_event_with_a_long_decay_is_not_a_tail_hit(self):
        self.assertIsNone(audioedit.tail_hit(_decay(2.0, 20000, 0.15) + [0] * 4800, self.RATE))

    def test_ripples_inside_one_sound_are_not_tail_hits(self):
        # A splat: four bursts 6-10 dB apart that never fall near silence between them.
        samples = []
        for amp in (20000, 9000, 16000, 7000):
            samples += _burst(0.12, amp) + _burst(0.08, amp // 4)
        self.assertIsNone(audioedit.tail_hit(samples, self.RATE))

    def test_a_quiet_rustle_after_the_sound_is_not_a_tail_hit(self):
        # 40 dB under the peak: under the level a listener hears as a second hit.
        samples = _burst(0.4, 20000) + [0] * 24000 + _burst(0.3, 200)
        self.assertIsNone(audioedit.tail_hit(samples, self.RATE))

    def test_silence_and_empty_clips_have_no_tail_hit(self):
        self.assertIsNone(audioedit.tail_hit([0] * 9600, self.RATE))
        self.assertIsNone(audioedit.tail_hit([], self.RATE))


def _read(path: Path) -> list[int]:
    with wave.open(str(path)) as w:
        raw = w.readframes(w.getnframes())
    return list(struct.unpack(f"<{len(raw) // 2}h", raw))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg not installed")
class RealRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.ff = shutil.which("ffmpeg")

    def tearDown(self):
        self.tmp.cleanup()

    def test_trim_starts_just_before_the_hit(self):
        src = self.dir / "hit.wav"
        subprocess.run([self.ff, "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=0.5", "-f", "lavfi",
                        "-i", "sine=f=220:d=1", "-filter_complex", "[0][1]concat=n=2:v=0:a=1", str(src)], check=True)
        result = audioedit.trim(self.ff, src, self.dir / "hit.ogg", pre=0.04)
        self.assertAlmostEqual(result["onset"], 0.5, delta=0.01)
        self.assertAlmostEqual(result["removed"], 0.46, delta=0.01)
        self.assertLess(result["duration"], 1.1)

    def test_loop_has_the_promised_length_and_no_seam(self):
        src = self.dir / "bed.wav"
        subprocess.run([self.ff, "-v", "error", "-f", "lavfi", "-i", "sine=f=330:d=8:sample_rate=48000",
                        "-f", "lavfi", "-i", "anoisesrc=d=8:a=0.05:r=48000", "-filter_complex", "amix=inputs=2",
                        "-ac", "1", str(src)], check=True)
        out = self.dir / "loop.wav"
        result = audioedit.loop(self.ff, src, out, fade=2.0)
        self.assertAlmostEqual(result["duration"], 6.0, delta=0.01)
        samples = _read(out)
        steps = sorted(abs(b - a) for a, b in zip(samples, samples[1:]))
        seam = abs(samples[0] - samples[-1])
        # The jump from the last sample back to the first is no bigger than the clip's own large steps.
        self.assertLessEqual(seam, steps[int(len(steps) * 0.99)])

    def test_first_event_cuts_the_stray_hit_with_a_fade(self):
        src = self.dir / "slam.wav"
        samples = [0] * 4800 + _burst(0.5, 20000) + [0] * 48000 + _burst(0.2, 8000) + [0] * 4800
        with wave.open(str(src), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(48000)
            w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
        out = self.dir / "slam-first.wav"
        result = audioedit.first_event(self.ff, src, out)
        self.assertIsNotNone(result["tail"])
        self.assertAlmostEqual(result["duration"], result["cut"], delta=0.01)
        self.assertLess(result["duration"], 1.6)
        self.assertIsNone(audioedit.find_tail_hit(self.ff, out))
        cut = _read(out)
        self.assertLess(max(abs(v) for v in cut[-48:]), 200)  # faded out, no click at the cut
        again = audioedit.first_event(self.ff, out, self.dir / "again.wav")
        self.assertIsNone(again["tail"])
        self.assertAlmostEqual(again["duration"], result["duration"], delta=0.01)

    def test_unknown_output_type_is_refused(self):
        src = self.dir / "a.wav"
        subprocess.run([self.ff, "-v", "error", "-f", "lavfi", "-i", "sine=d=1", str(src)], check=True)
        with self.assertRaises(audioedit.AudioEditError):
            audioedit.muffle(self.ff, src, self.dir / "a.xyz")


if __name__ == "__main__":
    unittest.main()
