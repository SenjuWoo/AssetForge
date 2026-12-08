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

    def test_long_clip_decodes_exactly_with_the_finer_block(self):
        # Two blocks resolve p to 1/3440: at 3,600 frames 160 decoded >0.5 frame off. Three blocks are exact
        # at 9,000 frames, clean and with +-1 code value of noise on every code block.
        n = 9000
        for noise in (0, 1, -1):
            worst = 0.0
            for i in range(n):
                coarse, fine = video._tc_levels(i / n)
                finer = video._tc_finer(i / n)
                p = video.timecode_decode(video.TC_BLACK, video.TC_WHITE, coarse + noise, fine - noise, finer + noise)
                err = abs(p * n - i)
                worst = max(worst, min(err, n - err))  # phase wraps: frame 0 may read as n
            self.assertLess(worst, 0.5, f"noise {noise}: worst error {worst:.3f} frame")

    @staticmethod
    def _strip(levels, w=400, h=64):
        # A grey frame whose bottom TC_ROWS rows hold len(levels) equal blocks, as the stamp draws them.
        raw = bytearray(w * h)
        for y in range(h - video.TC_ROWS, h):
            for x in range(w):
                raw[y * w + x] = int(round(levels[min(x * len(levels) // w, len(levels) - 1)]))
        return bytes(raw), w, h

    def test_reader_takes_both_strip_layouts(self):
        # 0.10-0.17 stamped four blocks in quarters; 0.18.0 stamps five in fifths. Clips stamped before keep reading.
        n = 3000
        for i in (0, 1, 777, 1500, 2950, 2999):  # 2999: coarse within a code of white
            coarse, fine = video._tc_levels(i / n)
            vals = video.timecode_blocks(*self._strip([video.TC_BLACK, video.TC_WHITE, coarse, fine]))
            self.assertEqual(len(vals), 4, i)
            p = video.timecode_decode(*vals)
            self.assertLess(abs(p * n - i), 0.5, f"four blocks, frame {i}: {p * n:.2f}")
            finer = video._tc_finer(i / n)
            vals = video.timecode_blocks(*self._strip([video.TC_BLACK, video.TC_WHITE, coarse, fine, finer]))
            self.assertEqual(len(vals), 5, i)
            p = video.timecode_decode(*vals)
            self.assertLess(abs(p * n - i), 0.5, f"five blocks, frame {i}: {p * n:.2f}")

    def test_unknown_frame_rate_is_a_video_error(self):
        from unittest import mock

        probe = json.dumps({"streams": [{"codec_type": "video", "width": 64, "height": 64, "r_frame_rate": "0/0"}],
                            "format": {"duration": "1.0"}})
        with mock.patch.object(video, "ffprobe_for", return_value="ffprobe"), \
                mock.patch.object(video, "_run", return_value=probe):
            with self.assertRaisesRegex(video.VideoError, "unknown frame rate"):
                video.info("ffmpeg", Path("still.mp4"))

    def test_crf_outside_1_to_51_is_a_usage_error(self):
        from helpers import run_cli

        with tempfile.TemporaryDirectory() as d:
            for crf in ("0", "52"):
                result = run_cli(["video", "edit", "missing.mp4", "out.mp4", "--crf", crf, "--json"], Path(d))
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("between 1 and 51", json.loads(result.stdout)["error"]["message"])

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

    def test_boomerang_plays_neither_end_twice(self):
        # 10 frames -> 0..9 then 8..1: 18 frames. The old graph ended on a second frame 0 (19 frames), so the loop
        # stalled on frame 0 at every wrap.
        ff = shutil.which("ffmpeg")
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            src = d / "ten.mp4"
            subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=64x64:rate=10:duration=1",
                            "-pix_fmt", "yuv420p", str(src)], check=True)
            self.assertEqual(video.info(ff, src, count_frames=True)["frames"], 10)
            ed = video.edit(ff, src, d / "boom.mp4", boomerang=True)
            self.assertEqual(ed["frames"], 18)

            def gray(index: int) -> bytes:
                return subprocess.run([ff, "-v", "error", "-i", str(d / "boom.mp4"), "-vf", f"select=eq(n\\,{index})",
                                       "-fps_mode", "passthrough", "-frames:v", "1", "-f", "rawvideo",
                                       "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout

            first, second, last = gray(0), gray(1), gray(17)
            diff = lambda a, b: sum(abs(x - y) for x, y in zip(a, b)) / len(a)
            self.assertGreater(diff(first, last), 0.5 * diff(first, second), "last frame repeats frame 0")
