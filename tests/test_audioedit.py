"""assetforge audio: transient detection (pure) and, when FFmpeg is installed, real trims and loops."""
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
        for op in ("info", "trim", "loop", "muffle", "fade"):
            argv = ["audio", op, "a.wav"] + ([] if op == "info" else ["b.ogg"])
            self.assertEqual(parser.parse_args(argv).op, op)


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

    def test_unknown_output_type_is_refused(self):
        src = self.dir / "a.wav"
        subprocess.run([self.ff, "-v", "error", "-f", "lavfi", "-i", "sine=d=1", str(src)], check=True)
        with self.assertRaises(audioedit.AudioEditError):
            audioedit.muffle(self.ff, src, self.dir / "a.xyz")


if __name__ == "__main__":
    unittest.main()
