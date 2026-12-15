"""Regression tests for the media audit (0.10.x): video pipes and odd sizes, image depth, orientation and
transparency, atlas limits before decoding, audio edits, the GPU lock, shared-file linking and offline retries.

FFmpeg tests skip without FFmpeg; Pillow tests skip without Pillow. No model runs: stub workers stand in."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT

sys.path.insert(0, str(ROOT / "src"))

from assetforge import audio, audioedit, images, texture, video  # noqa: E402

try:
    from PIL import Image
    PIL_OK = True
except ImportError:  # pragma: no cover
    PIL_OK = False

FF = shutil.which("ffmpeg")
FF_OK = bool(FF and shutil.which("ffprobe"))


def pil(path):
    """A decoded image with its file closed (Windows cannot delete the temp folder around an open file)."""
    with Image.open(path) as image:
        copy = image.copy()
        copy.format = image.format
        return copy


def ffmpeg(*args):
    subprocess.run([FF, "-v", "error", "-y", *args], check=True, capture_output=True)


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()


# ------------------------------------------------------------------- video
@unittest.skipUnless(FF_OK, "FFmpeg not installed")
class VideoOddSizes(_Tmp):
    def odd_clip(self) -> Path:
        # FFV1 stores odd sizes (libx264 yuv420p cannot), like a screen capture or a cropped export would.
        src = self.dir / "odd.mkv"
        ffmpeg("-f", "lavfi", "-i", "testsrc2=size=321x241:rate=30:duration=2", "-c:v", "ffv1", str(src))
        return src

    def test_every_encode_of_an_odd_source_plays_at_an_even_size(self):
        src = self.odd_clip()
        results = {
            "edit": video.edit(FF, src, self.dir / "edit.mp4"),
            "loop": video.loop(FF, src, self.dir / "loop.mp4", fade=0.5),
            "retime": video.retime(FF, src, self.dir / "retime.mp4", duration=1.0, fps=30, smooth=False),
            "timecode": video.timecode_stamp(FF, src, self.dir / "tc.mp4"),
        }
        for op, result in results.items():
            self.assertEqual((result["width"], result["height"]), (320, 240), op)
            self.assertTrue(result["media_foundation_safe"], op)
        self.assertEqual(results["timecode"]["stamped_frames"], 60)
        for frame in (0, 29, 59):
            self.assertAlmostEqual(video.timecode_read(FF, self.dir / "tc.mp4", frame)["decoded_frame"], frame, delta=0.5)

    def test_timecode_does_not_hang_when_the_encoder_dies(self):
        src = self.dir / "src.mp4"
        ffmpeg("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=30:duration=3", "-pix_fmt", "yuv420p", str(src))
        out = self.dir / "a folder"  # the encoder cannot write its output here and exits
        out.mkdir()
        outcome = {}

        def stamp():
            try:
                video.timecode_stamp(FF, src, out)
            except Exception as exc:  # checked below
                outcome["error"] = exc
        worker = threading.Thread(target=stamp, daemon=True)
        worker.start()
        worker.join(120)
        self.assertFalse(worker.is_alive(), "timecode_stamp hung after the encoder died")
        self.assertIsInstance(outcome.get("error"), video.VideoError)
        self.assertIn("encode failed", str(outcome["error"]))

    def test_a_stream_without_container_duration_is_a_clear_error(self):
        raw = self.dir / "in.h264"
        ffmpeg("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=30:duration=1", "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-f", "h264", str(raw))
        if video.info(FF, raw)["duration"]:
            self.skipTest("this FFmpeg reports a duration for raw H.264")
        for call in (lambda: video.retime(FF, raw, self.dir / "r.mp4", duration=2.0),
                     lambda: video.frames(FF, raw, self.dir / "f", 3),
                     lambda: video.loop(FF, raw, self.dir / "l.mp4")):
            with self.assertRaisesRegex(video.VideoError, "no duration in the container; remux first"):
                call()

    def test_frames_counts_only_this_run(self):
        src = self.dir / "src.mp4"
        ffmpeg("-f", "lavfi", "-i", "testsrc2=size=64x64:rate=30:duration=2", "-pix_fmt", "yuv420p", str(src))
        folder = self.dir / "frames"
        folder.mkdir()
        keep = folder / "notes.txt"
        keep.write_text("mine", encoding="utf-8")
        self.assertEqual(video.frames(FF, src, folder, 10)["count"], 10)
        second = video.frames(FF, src, folder, 3)
        self.assertEqual(second["count"], 3)
        self.assertEqual(len(list(folder.glob("frame_*.png"))), 3)
        self.assertTrue(keep.is_file())


class ProcessFailures(unittest.TestCase):
    def test_a_missing_program_or_a_timeout_is_a_tool_error(self):
        missing = str(Path(tempfile.gettempdir()) / "no-such-ffmpeg-here.exe")
        with self.assertRaises(video.VideoError):
            video._run([missing, "-version"])
        with self.assertRaises(audioedit.AudioEditError):
            audioedit._run([missing, "-version"])
        slow = [sys.executable, "-c", "import time; time.sleep(30)"]
        with self.assertRaisesRegex(video.VideoError, "did not finish"):
            video._run(slow, timeout=0.5)
        with self.assertRaisesRegex(audioedit.AudioEditError, "did not finish"):
            audioedit._run(slow, timeout=0.5)

    def test_media_commands_go_through_util_run_and_one_ffprobe_lookup(self):
        # util.run owns the job object and kill-tree; a private subprocess.run left a timed-out child's tree alive.
        calls = []

        def fake(cmd, timeout=120, **_):
            calls.append((cmd, timeout))
            return {"cmd": cmd, "returncode": 1, "stdout": "", "stderr": "boom", "timed_out": False}

        with mock.patch.object(video, "_util_run", side_effect=fake), \
                mock.patch.object(audioedit, "_util_run", side_effect=fake):
            with self.assertRaisesRegex(video.VideoError, "failed: boom"):
                video._run(["ffmpeg", "-version"], timeout=7)
            with self.assertRaisesRegex(audioedit.AudioEditError, "failed: boom"):
                audioedit._run(["ffmpeg", "-version"], timeout=9)
        self.assertEqual([t for _, t in calls], [7, 9])
        with mock.patch.object(audio, "ffprobe_for", return_value=None):
            with self.assertRaisesRegex(video.VideoError, "ffprobe not found"):
                video.ffprobe_for("ffmpeg")
            with self.assertRaisesRegex(audioedit.AudioEditError, "ffprobe not found"):
                audioedit.ffprobe_for("ffmpeg")
        with mock.patch.object(audio, "ffprobe_for", return_value="probe-sentinel"):
            self.assertEqual(video.ffprobe_for("ffmpeg"), "probe-sentinel")
            self.assertEqual(audioedit.ffprobe_for("ffmpeg"), "probe-sentinel")


# --------------------------------------------------------------- audio edits
class AudioEditCodecs(unittest.TestCase):
    def test_ogg_is_vorbis_like_recipe_finishing(self):
        self.assertIn("libvorbis", audioedit.CODECS[".ogg"])
        self.assertIn("libopus", audioedit.CODECS[".opus"])
        for ext in (".ogg", ".wav", ".mp3", ".flac"):
            self.assertEqual(audioedit.CODECS[ext], audio.FORMATS[ext[1:]], ext)

    def test_onset_reads_arrays_and_lists_alike(self):
        from array import array
        samples = [0] * 200_000 + [100] * 10 + [20000] + [0] * 100
        for kind in (samples, array("h", samples), memoryview(array("h", samples))):
            self.assertAlmostEqual(audioedit.onset(kind, 48000, -24.0), 200_010 / 48000, places=6)
            self.assertAlmostEqual(audioedit.onset(kind, 48000, -50.0), 200_000 / 48000, places=6)
        self.assertIsNone(audioedit.onset(array("h"), 48000))


@unittest.skipUnless(FF_OK, "FFmpeg not installed")
class AudioEditReal(_Tmp):
    def test_trim_to_ogg_writes_vorbis_and_opus_writes_opus(self):
        src = self.dir / "hit.wav"
        ffmpeg("-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=0.3", "-f", "lavfi", "-i", "sine=f=220:d=0.5",
               "-filter_complex", "[0][1]concat=n=2:v=0:a=1", str(src))
        self.assertEqual(audioedit.trim(FF, src, self.dir / "hit.ogg")["codec"], "vorbis")
        self.assertEqual(audioedit.trim(FF, src, self.dir / "hit.opus")["codec"], "opus")

    def test_ten_minutes_are_scanned_without_a_python_list(self):
        src = self.dir / "long.wav"
        ffmpeg("-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono:d=1", "-f", "lavfi", "-i", "sine=f=440:d=599:sample_rate=48000",
               "-filter_complex", "[0][1]concat=n=2:v=0:a=1", "-ac", "1", str(src))
        tracemalloc.start()
        try:
            samples = audioedit._samples(FF, src)
            start = audioedit.onset(samples, audioedit.ANALYSIS_RATE)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertNotIsInstance(samples, list)
        self.assertAlmostEqual(start, 1.0, delta=0.01)
        # The list version peaked above 1 GB for this clip; the raw samples are 57.6 MB.
        self.assertLess(peak, 300 * 2**20, f"peak {peak / 2**20:.0f} MiB")


# -------------------------------------------------------------------- images
@unittest.skipUnless(PIL_OK, "Pillow is not installed")
class ImageDepth(_Tmp):
    def sixteen_bit_png(self, value: int = 32768) -> Path:
        path = self.dir / "height16.png"
        Image.new("I;16", (64, 64), value).save(path)
        self.assertEqual(pil(path).mode, "I;16")
        return path

    def test_16_bit_is_scaled_not_clipped_everywhere(self):
        src = self.sixteen_bit_png()
        orm = images.pack_orm(src, src, src, self.dir / "orm.png")
        self.assertEqual(orm["mode"], "RGB")
        self.assertEqual(pil(self.dir / "orm.png").getpixel((5, 5)), (128, 128, 128))
        images.convert_image(src, self.dir / "c.jpg")
        self.assertTrue(all(abs(c - 128) <= 2 for c in pil(self.dir / "c.jpg").getpixel((5, 5))))
        images.thumbnail(src, self.dir / "t.png", size=16)
        self.assertEqual(pil(self.dir / "t.png").getpixel((3, 3)), (128, 128, 128))
        opened = images.open_image(src)
        self.assertEqual((opened.mode, opened.getpixel((0, 0))), ("L", 128))
        self.assertEqual(texture.height_from_color(opened, blur=0).getextrema(), (128, 128))

    def test_inspect_still_reports_the_stored_depth(self):
        self.assertEqual(images.inspect_image(self.sixteen_bit_png())["mode"], "I;16")

    def test_every_deep_mode_maps_to_8_bit(self):
        big_endian = Image.frombytes("I;16B", (2, 1), bytes([0x80, 0x00, 0xFF, 0xFF]))
        self.assertEqual(list(images.to_8bit(big_endian).tobytes()), [128, 255])
        wide = Image.new("I", (2, 1))
        wide.putpixel((0, 0), 0)
        wide.putpixel((1, 0), 65535)
        self.assertEqual(list(images.to_8bit(wide).tobytes()), [0, 255])
        unit = Image.new("F", (2, 1))
        unit.putpixel((0, 0), 0.0)
        unit.putpixel((1, 0), 0.5)
        self.assertEqual(list(images.to_8bit(unit).tobytes()), [0, 128])  # 0..1 data keeps its absolute level
        metres = Image.new("F", (2, 1))
        metres.putpixel((0, 0), -40.0)
        metres.putpixel((1, 0), 960.0)
        self.assertEqual(list(images.to_8bit(metres).tobytes()), [0, 255])  # other units stretch min..max
        rgb = Image.new("RGB", (1, 1), (1, 2, 3))
        self.assertIs(images.to_8bit(rgb), rgb)


@unittest.skipUnless(PIL_OK, "Pillow is not installed")
class ImageOrientationAndAlpha(_Tmp):
    def sideways_photo(self) -> Path:
        # Stored 40x20, left half red; orientation 6 means "turn 90 degrees clockwise to view".
        image = Image.new("RGB", (40, 20), (0, 0, 255))
        image.paste((255, 0, 0), (0, 0, 20, 20))
        exif = Image.Exif()
        exif[images.EXIF_ORIENTATION] = 6
        path = self.dir / "photo.jpg"
        image.save(path, quality=95, exif=exif)
        return path

    def test_photos_are_turned_upright(self):
        photo = self.sideways_photo()
        upright = images.open_image(photo)
        self.assertEqual(upright.size, (20, 40))
        red, green, blue = upright.convert("RGB").getpixel((10, 5))  # the stored left half is now on top
        self.assertGreater(red, 200)
        self.assertLess(blue, 60)
        self.assertEqual(images.thumbnail(photo, self.dir / "t.png", size=40)["width"], 20)
        atlas = images.make_atlas([photo], self.dir / "atlas.png", self.dir / "atlas.json", padding=0)
        self.assertEqual((atlas["width"], atlas["height"]), (20, 40))
        self.assertEqual(images.inspect_image(photo)["width"], 40)  # the file as stored

    def test_finish_keeps_palette_transparency(self):
        source = Image.new("P", (16, 16), 1)
        source.putpalette([0, 0, 0, 200, 50, 50] + [0] * 762)
        source.paste(0, (0, 0, 8, 16))
        source.info["transparency"] = 0
        path = self.dir / "pal.png"
        source.save(path, transparency=0)
        self.assertNotIn("A", pil(path).getbands())
        result = images.finish(path, self.dir / "out.png")
        self.assertTrue(result["alpha"])
        out = pil(self.dir / "out.png")
        self.assertEqual(out.mode, "RGBA")
        self.assertEqual(out.getpixel((2, 2))[3], 0)
        self.assertEqual(out.getpixel((12, 2))[3], 255)
        self.assertIs(texture._has_alpha, images.has_alpha)

    def test_atlas_refuses_before_decoding_any_frame(self):
        paths = []
        for index in range(2):
            path = self.dir / f"wide{index}.png"
            Image.new("RGBA", (5000, 64)).save(path)
            paths.append(path)
        with mock.patch.object(images, "open_image", side_effect=AssertionError("decoded before the limit check")):
            with self.assertRaisesRegex(images.ImageError, "side limit"):
                images.make_atlas(paths, self.dir / "a.png", self.dir / "a.json", columns=2)


# ---------------------------------------------------------------- GPU lock
class GpuLock(_Tmp):
    def setUp(self):
        super().setUp()
        self.patch = mock.patch.dict(os.environ, {"ASSETFORGE_AUDIO_HOME": str(self.dir / "home")})
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        super().tearDown()

    def test_nested_entry_in_one_thread_does_not_deadlock_or_release_early(self):
        errors = []

        def probe():
            try:
                with audio.gpu_lock(wait=0):
                    pass
            except audio.AudioError as exc:
                errors.append(str(exc))
        with audio.gpu_lock(wait=0) as outer:
            with audio.gpu_lock(wait=0) as inner:
                self.assertEqual(inner, outer)
            # Still held after the inner block: another thread is refused.
            thread = threading.Thread(target=probe)
            thread.start()
            thread.join(30)
        self.assertEqual(len(errors), 1)
        self.assertIn("GPU busy", errors[0])
        thread = threading.Thread(target=probe)  # released by the outer block
        thread.start()
        thread.join(30)
        self.assertEqual(len(errors), 1)

    def test_another_thread_waits_for_the_holder(self):
        times = {}

        def waiter():
            with audio.gpu_lock(wait=30):
                times["entered"] = time.monotonic()
        notice = io.StringIO()
        with mock.patch.dict(os.environ, {"ASSETFORGE_JSON": ""}), contextlib.redirect_stderr(notice):
            with audio.gpu_lock(wait=0):
                thread = threading.Thread(target=waiter)
                thread.start()
                time.sleep(0.6)
                self.assertNotIn("entered", times)
                times["released"] = time.monotonic()
            thread.join(30)
        self.assertGreaterEqual(times["entered"], times["released"])
        self.assertIn("waiting for the GPU", notice.getvalue())


# ------------------------------------------------------------ shared files
class LinkDuplicates(_Tmp):
    def setUp(self):
        super().setUp()
        self.home = self.dir / "home"
        self.patch = mock.patch.dict(os.environ, {"ASSETFORGE_AUDIO_HOME": str(self.home)})
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        super().tearDown()

    def write(self, rel: str, data: bytes) -> Path:
        path = self.home / "envs" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_a_file_changed_after_hashing_is_not_replaced(self):
        data = os.urandom(200 * 1024)
        first = self.write("a/torch.dll", data)
        second = self.write("b/torch.dll", data)
        real_digest = audio._digest
        changed = bytes(reversed(data))

        def digest_then_change(path):
            value = real_digest(path)
            if path == second:
                second.write_bytes(changed)  # same size, new bytes, as an install running beside it would
                stamp = os.stat(second)
                os.utime(second, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 5_000_000_000))
            return value
        with mock.patch.object(audio, "_digest", side_effect=digest_then_change):
            result = audio.link_duplicates([self.home / "envs"])
        self.assertEqual(result["linked"], 0)
        self.assertEqual(result.get("skipped_changed"), 1)
        self.assertEqual(second.read_bytes(), changed)
        self.assertEqual(first.read_bytes(), data)

    def test_leftover_temp_links_are_swept(self):
        self.write("a/x.bin", b"1")
        leftover = self.write("a/model.bin.aflink", b"stale")
        audio.link_duplicates([self.home / "envs"])
        self.assertFalse(leftover.exists())


# ------------------------------------------------------- worker and ffmpeg
CHECK_MISS_STUB = """import json, os, sys
from pathlib import Path
req = Path(sys.argv[1]); out = req.with_name('result.json')
with req.with_name('calls.txt').open('a') as fh: fh.write(os.environ.get('HF_HUB_OFFLINE', '-') + '\\n')
offline = os.environ.get('HF_HUB_OFFLINE') == '1'
if offline:
    out.write_text(json.dumps({'ok': True, 'items': [{'name': 'a'}], 'asr': False,
                               'asr_error': 'OSError: cannot find the requested files in the local cache'}))
elif json.loads(req.read_text()).get('online_fails'):
    out.write_text(json.dumps({'ok': False, 'error': 'ConnectionError: no network'}))
else:
    out.write_text(json.dumps({'ok': True, 'items': [{'name': 'a'}], 'asr': True}))
"""


class OfflineCheckRetry(_Tmp):
    def setUp(self):
        super().setUp()
        self.home = self.dir / "home"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(self.home / "envs" / "speech")],
                       check=True, capture_output=True)
        for repo in audio.RUNTIMES["speech"]["models"]:
            folder = self.home / "hf" / "hub" / ("models--" + repo.replace("/", "--"))
            (folder / "snapshots" / "abc").mkdir(parents=True)
            (folder / "refs").mkdir(parents=True)
            (folder / "refs" / "main").write_text("abc", encoding="utf-8")
        stub = self.dir / "stub.py"
        stub.write_text(CHECK_MISS_STUB, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "HF_HUB_OFFLINE"}
        env.update(ASSETFORGE_AUDIO_HOME=str(self.home), ASSETFORGE_AUDIO_WORKER=str(stub), ASSETFORGE_AUDIO_GPU_WAIT="60")
        self.patch = mock.patch.dict(os.environ, env, clear=True)
        self.patch.start()
        self.work = self.dir / "work"

    def tearDown(self):
        self.patch.stop()
        super().tearDown()

    def calls(self):
        return (self.work / "calls.txt").read_text().split()

    def test_a_check_that_missed_the_offline_cache_runs_once_more_online(self):
        result = audio.run_worker("speech", {"job": "speech"}, self.work, timeout=60)
        self.assertEqual(self.calls(), ["1", "-"])
        self.assertTrue(result["asr"])
        self.assertNotIn("asr_error", result)
        self.assertIn("retry online", (self.work / "worker.log").read_text())

    def test_a_failed_online_retry_keeps_the_first_result(self):
        result = audio.run_worker("speech", {"job": "speech", "online_fails": True}, self.work, timeout=60)
        self.assertEqual(self.calls(), ["1", "-"])
        self.assertTrue(result["ok"])
        self.assertIn("asr_error", result)
        self.assertEqual(json.loads((self.work / "result.json").read_text())["asr_error"], result["asr_error"])


class WorkerLogBytes(_Tmp):
    def test_bytes_or_none_from_a_timed_out_run_still_log(self):
        fake = {"cmd": [], "returncode": None, "stdout": b"partial \xff output", "stderr": None, "timed_out": True}
        with mock.patch.object(audio, "run", return_value=fake):
            proc, result = audio._attempt(["x"], self.dir, self.dir / "result.json", 1, {})
        self.assertIsNone(result)
        self.assertIn("partial", (self.dir / "worker.log").read_text(encoding="utf-8"))
        self.assertIsInstance(proc["stdout"], str)


@unittest.skipUnless(FF_OK, "FFmpeg not installed")
class BarLevels(_Tmp):
    def test_an_ffmpeg_failure_is_reported_not_read_as_zero_bars(self):
        with self.assertRaisesRegex(audio.AudioError, "could not measure the bars"):
            audio.bar_levels(FF, self.dir / "missing.wav", 2.0)

    def test_an_unreadable_length_is_its_own_error(self):
        src = self.dir / "bed.wav"
        ffmpeg("-f", "lavfi", "-i", "sine=f=220:d=12:sample_rate=48000", str(src))
        with mock.patch.object(audio, "ffprobe_for", return_value=None):
            with self.assertRaisesRegex(audio.AudioError, "cannot read the length"):
                audio.make_loop(FF, src, self.dir / "loop.wav", 2.0)


if __name__ == "__main__":
    unittest.main()
