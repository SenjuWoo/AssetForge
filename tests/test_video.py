"""assetforge video: timecode maths (pure) and, when FFmpeg is installed, one real end-to-end run."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from assetforge import video
from assetforge.cli import build_parser


class TimecodeMaths(unittest.TestCase):
    def test_every_frame_of_a_40s_loop_decodes(self):
        n = 1200
        for i in range(n):
            coarse, fine = video._tc_levels(i / n)
            p = video.timecode_decode(video.TC_BLACK, video.TC_WHITE, coarse, fine)
            self.assertAlmostEqual(p * n, i, delta=0.5, msg=f"frame {i}")

    def test_range_independent(self):
        # a decoder that maps 16-235 to 0-255 scales every block alike
        coarse, fine = video._tc_levels(0.3)
        s = lambda v: (v - 16) * 255 / 219
        p = video.timecode_decode(s(video.TC_BLACK), s(video.TC_WHITE), s(coarse), s(fine))
        self.assertAlmostEqual(p, 0.3, delta=0.001)

    def test_parser_has_every_op(self):
        p = build_parser()
        for op in ("info", "edit", "loop", "retime", "timecode", "timecode-read", "frames"):
            self.assertEqual(p.parse_args(["video", op, "a.mp4"] + (["b"] if op not in ("info", "timecode-read") else [])
                                          + (["--duration", "1"] if op == "retime" else [])).op, op)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg not installed")
class RealRun(unittest.TestCase):
    def test_loop_retime_timecode_frames(self):
        ff = shutil.which("ffmpeg")
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = d / "src.mp4"
            subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x240:rate=30:duration=3",
                            "-pix_fmt", "yuv420p", str(src)], check=True)
            lp = video.loop(ff, src, d / "loop.mp4", fade=0.5)
            self.assertEqual(lp["frames"], 75)                       # (3 - 0.5) s at 30 fps
            rt = video.retime(ff, d / "loop.mp4", d / "rt.mp4", duration=4.0, fps=30, smooth=False)
            self.assertEqual(rt["frames"], 120)
            self.assertTrue(rt["media_foundation_safe"])
            tc = video.timecode_stamp(ff, d / "rt.mp4", d / "tc.mp4")
            self.assertEqual(tc["stamped_frames"], 120)
            for f in (0, 37, 119):
                self.assertAlmostEqual(video.timecode_read(ff, d / "tc.mp4", f)["decoded_frame"], f, delta=0.5)
            fr = video.frames(ff, src, d / "fr", 6, gray=True)
            self.assertEqual(fr["count"], 6)
            ed = video.edit(ff, src, d / "ed.mp4", start=0.5, end=2.5, scale="80x-2", boomerang=True)
            self.assertEqual((ed["width"], ed["height"]), (80, 120))
