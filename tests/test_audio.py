"""Audio: runtimes, the worker protocol, finishing, checks and sound export.

A stub runtime (a bare venv) and a stub worker that writes tones stand in for
the model runtimes, so the contract is tested everywhere. Tests that need
FFmpeg skip without it; the real-model tests run only where
`assetforge audio-setup` has installed the runtimes.
"""

import contextlib
import io
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

from helpers import ROOT, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import audio, audio_worker, musiccheck, providers  # noqa: E402

FFMPEG = providers.get("ffmpeg").get("path")


def write_tone(path: Path, seconds: float = 1.0, lead: float = 0.4, tail: float = 0.4, rate: int = 24000,
               amplitude: float = 0.3, channels: int = 1) -> Path:
    """A 440 Hz tone with silence before and after."""
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = bytearray()
    total = int((lead + seconds + tail) * rate)
    for n in range(total):
        t = n / rate
        value = amplitude * math.sin(2 * math.pi * 440 * t) if lead <= t < lead + seconds else 0.0
        sample = struct.pack("<h", int(value * 32767))
        frames += sample * channels
    with wave.open(str(path), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(bytes(frames))
    return path


# Speaks the worker protocol: reads request.json, writes tones, writes result.json.
STUB_WORKER = r'''
import json, math, struct, sys, wave
from pathlib import Path

def tone(path, seconds=0.8, rate=24000, amp=0.25, second=False):
    # second: a stray hit 0.6 s after the tone ends, 6 dB quieter (what MOSS fills a one-shot's window with).
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = bytearray()
    end = 0.3 + seconds
    for n in range(int((end + (0.9 if second else 0.0) + 0.3) * rate)):
        t = n / rate
        v = amp * math.sin(2 * math.pi * 330 * t) if 0.3 <= t < end else 0.0
        if second and end + 0.6 <= t < end + 0.75:
            v = amp * 0.5 * math.sin(2 * math.pi * 330 * t)
        frames += struct.pack("<h", int(v * 32767))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate); w.writeframes(bytes(frames))

req_path = Path(sys.argv[1])
req = json.loads(req_path.read_text(encoding="utf-8"))
res = {"ok": True, "engine": req.get("engine"), "items": [], "request": req}
job = req["job"]
if job == "smoke":
    res.update(torch="stub", cuda=False, gpu=None, modules={m: "stub" for m in req.get("modules", [])})
elif job in ("speech", "sfx"):
    out = Path(req["out_dir"])
    if job == "speech" and req["engine"] == "qwen3-tts" and not req.get("ref_audio"):
        ref = out / "reference.wav"; tone(ref, 1.5)
        res["reference"] = {"path": str(ref), "seed": 1000, "designed": True}
        res["reference_audio"] = str(ref)
    for item in req["items"]:
        takes = []
        for k in range(int(req.get("takes") or 1)):
            # "hush": the best (last) take is silent; "mute": every take is.
            last = k == int(req.get("takes") or 1) - 1
            silent = "mute" in item["name"] or ("hush" in item["name"] and last)
            p = out / "takes" / f"{item['name']}-take{k + 1}.wav"; tone(p, amp=0.0 if silent else 0.25, second="slam" in item["name"])
            takes.append({"seed": k + 1, "path": str(p), "score": float(k), "clap": 0.31 + 0.01 * k})
            if "beam" in item["name"] and req.get("kinds"):
                # Every take matches the prompt; only the first is wood breaking, the last is a click and the best match.
                heard = [{"wood_break": 0.4}, {"thud": 0.4}, {"click": 0.4}][k % 3]
                takes[-1].update(kinds={n: heard.get(n, 0.02 if n == "wood_break" else 0.1) for n in req["kinds"]},
                                 signal={"seconds_within_20db": 0.4, "share_above_200hz": 0.7})
        entry = {"name": item["name"], "text": item["text"], "best": takes[-1]["path"], "seed": takes[-1]["seed"], "score": 1.0, "takes": takes}
        if job == "speech" and req.get("asr"):
            entry.update(asr_text=item["text"], asr_similarity=None if item["text"].startswith("(") else 0.95)
            if "drone" in item["name"]:
                # What Dia gave for a batch of breathy lines: a drone Whisper hears as a loop.
                entry.update(asr_text="Thank you. Thank you. Thank you. Thank you.", asr_similarity=0.0)
        if job == "sfx" and req.get("clap"):
            entry["clap"] = 0.42
        res["items"].append(entry)
    res["asr"] = bool(req.get("asr")); res["clap"] = bool(req.get("clap"))
elif job == "transcribe":
    for item in req["items"]:
        res["items"].append({"name": item["name"], "text": item["text"], "asr_text": "something else entirely", "asr_similarity": 0.2})
elif job == "clap":
    # The second take scores higher, so a test can see the ranking work.
    for k, item in enumerate(req["items"]):
        res["items"].append({"name": item["name"], "path": item["path"], "clap": 0.35 + 0.05 * k})
else:
    res = {"ok": False, "error": f"unknown job {job}"}
(req_path.with_name("result.json")).write_text(json.dumps(res), encoding="utf-8")
'''


def make_runtime(home: Path, name: str, marker: bool = True) -> Path:
    """A real but empty venv standing in for one audio runtime."""
    folder = home / "envs" / name
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(folder)], check=True, capture_output=True)
    if marker:
        (folder / audio.MARKER).write_text(json.dumps({"torch": "stub", "cuda": True, "gpu": "stub GPU"}), encoding="utf-8")
    return folder


class Lines(unittest.TestCase):
    def test_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "a.json").write_text(json.dumps({"greet 1": "Hello.", "bye": "Goodbye."}), encoding="utf-8")
            self.assertEqual([i["name"] for i in audio.load_lines(tmp / "a.json")], ["greet_1", "bye"])
            (tmp / "b.json").write_text(json.dumps(["One.", {"name": "two", "text": "Two."}]), encoding="utf-8")
            self.assertEqual([i["name"] for i in audio.load_lines(tmp / "b.json")], ["line01", "two"])
            (tmp / "c.txt").write_text("# comment\nhurt1: (gasps) Ah!\nJust a plain line\n", encoding="utf-8")
            items = audio.load_lines(tmp / "c.txt")
            self.assertEqual(items[0], {"name": "hurt1", "text": "(gasps) Ah!"})
            self.assertEqual(items[1]["name"], "line02")
            self.assertEqual(audio.load_lines(None, "Hi there.", "hi"), [{"name": "hi", "text": "Hi there."}])

    def test_json_prompts_are_never_dropped_silently(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "sfx.json").write_text(json.dumps([{"name": "door", "prompt": "a door creaks"}]), encoding="utf-8")
            self.assertEqual(audio.load_lines(tmp / "sfx.json"), [{"name": "door", "text": "a door creaks"}])
            (tmp / "bad.json").write_text(json.dumps([{"name": "door", "text": "a door"}, {"name": "bell"}]), encoding="utf-8")
            with self.assertRaisesRegex(audio.AudioError, "entry 2"):
                audio.load_lines(tmp / "bad.json")
            (tmp / "nested.json").write_text(json.dumps({"items": [{"name": "door", "text": "a door"}]}), encoding="utf-8")
            with self.assertRaisesRegex(audio.AudioError, "'items'"):
                audio.load_lines(tmp / "nested.json")

    def test_refusals(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            with self.assertRaises(audio.AudioError):
                audio.load_lines(None, "")
            (tmp / "d.txt").write_text("a: one\na: two\n", encoding="utf-8")
            with self.assertRaisesRegex(audio.AudioError, "duplicate"):
                audio.load_lines(tmp / "d.txt")
            # A long line is the caller's choice; the word check of the result judges it.
            self.assertEqual(len(audio.load_lines(None, "x " * 900)[0]["text"]), 1799)
            (tmp / "many.txt").write_text("\n".join(f"n{i}: word" for i in range(500)), encoding="utf-8")
            self.assertEqual(len(audio.load_lines(tmp / "many.txt")), 500)

    def test_names_that_differ_only_by_case_are_duplicates(self):
        # Hit.ogg and hit.ogg are one file on NTFS: the second line would overwrite the first.
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "case.txt").write_text("Hit: one\nhit: two\n", encoding="utf-8")
            with self.assertRaisesRegex(audio.AudioError, "duplicate line name 'hit'"):
                audio.load_lines(tmp / "case.txt")
            (tmp / "map.json").write_text(json.dumps({"Door": "open", "DOOR": "shut"}), encoding="utf-8")
            with self.assertRaisesRegex(audio.AudioError, "duplicate"):
                audio.load_lines(tmp / "map.json")


class WorkerHelpers(unittest.TestCase):
    """The worker's scoring is plain Python; it imports no model at module level."""

    def test_transcript_similarity_ignores_nonverbal_tags(self):
        self.assertEqual(audio_worker.transcript_similarity("(laughs) Hello there!", "hello there"), 1.0)
        self.assertIsNone(audio_worker.transcript_similarity("(gasps)", "ah"))
        self.assertLess(audio_worker.transcript_similarity("Begone, wretch!", "be gone, rich"), 0.6)

    def test_a_near_silent_take_never_beats_an_audible_one(self):
        # A "quiet" prompt can make every take nearly empty; the one with sound
        # still wins even when the silent take matched the prompt better.
        silent = {"score": 4.4, "stats": {"peak": 0.004, "quiet": 1.0}}
        audible = {"score": 1.2, "stats": {"peak": 0.3, "quiet": 0.6}}
        self.assertIs(audio_worker.pick_best([silent, audible]), audible)
        self.assertFalse(audio_worker.usable(silent))
        self.assertIs(audio_worker.pick_best([silent]), silent)

    def test_default_worker_timeout_grows_with_the_batch(self):
        from types import SimpleNamespace
        from assetforge import runner
        recipe = {"params": {"timeout": {"type": "integer", "default": 3600}}}
        at_default = SimpleNamespace(params={"timeout": 3600}, recipe=recipe)
        self.assertEqual(runner._worker_timeout(at_default, 3), 3600)
        self.assertEqual(runner._worker_timeout(at_default, 39 * 3 * 2), 120 * 39 * 3 * 2)
        chosen = SimpleNamespace(params={"timeout": 600}, recipe=recipe)
        self.assertEqual(runner._worker_timeout(chosen, 500), 600)  # the caller's own limit stands

    def test_repeated_text_in_one_run_gets_its_own_seeds(self):
        # Field report 0.8.2: four lines with one prompt came out as four
        # identical files. A repeat is shifted; lines without repeats keep
        # the seeds they always had.
        items = [{"text": "boom"}, {"text": "hiss"}, {"text": "Boom "}, {"text": "boom"}]
        seeds = audio_worker.take_seeds(5, items, 2)
        self.assertEqual(seeds[0], [6, 23])
        self.assertEqual(seeds[1], [6, 23])
        flat = [s for row in (seeds[0], seeds[2], seeds[3]) for s in row]
        self.assertEqual(len(flat), len(set(flat)))

    def test_sfx_job_gives_repeats_their_own_seeds_and_records_each_take(self):
        # The real worker loop with the model, the WAV writer and the
        # measurements swapped out: no torch, no GPU.
        from unittest import mock
        seen = []

        class FakeMoss:
            def __init__(self, request):
                pass

            def generate(self, text, seed, seconds, steps, cfg):
                seen.append((text, seed))
                return [seed], 48000

        def fake_write(path, audio, sr):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(b"RIFF")

        with tempfile.TemporaryDirectory() as tmp:
            result_path = Path(tmp) / "result.json"
            request = {"items": [{"name": "boom1", "text": "boom"}, {"name": "boom2", "text": "boom"}],
                       "takes": 2, "seed": 0, "out_dir": tmp, "_result_path": result_path}
            result = {"ok": False, "items": []}
            with mock.patch.object(audio_worker, "MossSFX", FakeMoss), \
                    mock.patch.object(audio_worker, "write_wav", fake_write), \
                    mock.patch.object(audio_worker, "signal_stats", lambda a, sr: {"peak": 0.5, "quiet": 0.1, "clipped": 0.0}), \
                    mock.patch.object(audio_worker, "free", lambda *a: None), \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                audio_worker.sfx_job(request, result)
            seeds = [seed for _, seed in seen]
            self.assertEqual(len(seeds), 4)
            self.assertEqual(len(set(seeds)), 4)
            self.assertEqual(seeds[:2], [1, 18])  # the first line keeps its old seeds
            written = json.loads(result_path.read_text(encoding="utf-8"))
            self.assertEqual([t["name"] for t in written["takes_made"]], ["boom1", "boom1", "boom2", "boom2"])
            self.assertEqual(len(result["items"]), 2)

    def test_speech_score_prefers_the_take_that_says_the_words(self):
        stats = {"seconds": 1.5, "quiet": 0.1, "clipped": 0.0, "f0": 220.0}
        good = audio_worker.speech_score({"text": "Hello there traveler", "asr_similarity": 1.0}, stats, 220.0)
        bad = audio_worker.speech_score({"text": "Hello there traveler", "asr_similarity": 0.3}, stats, 220.0)
        self.assertGreater(good, bad)


class Runtimes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "audio home"
        self.env = mock_env = {"ASSETFORGE_AUDIO_HOME": str(self.home)}
        self._old = {k: os.environ.get(k) for k in mock_env}
        os.environ.update(mock_env)

    def tearDown(self):
        for key, value in self._old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def test_missing_runtime_says_what_to_run(self):
        state = audio.runtime_state("speech")
        self.assertFalse(state["available"])
        self.assertIn("assetforge audio-setup speech", state["reason"])

    def test_runtime_without_smoke_marker_is_not_available(self):
        make_runtime(self.home, "sfx", marker=False)
        state = audio.runtime_state("sfx")
        self.assertFalse(state["available"])
        self.assertIn("smoke test", state["reason"])

    def test_runtime_with_marker_is_a_provider(self):
        make_runtime(self.home, "kokoro")
        item = providers.get("audio-kokoro")
        self.assertTrue(item["available"])
        self.assertIn("kokoro", item["details"]["engines"])

    def test_worker_errors_surface(self):
        make_runtime(self.home, "speech")
        stub = Path(self.tmp.name) / "stub.py"
        stub.write_text(STUB_WORKER, encoding="utf-8")
        os.environ["ASSETFORGE_AUDIO_WORKER"] = str(stub)
        try:
            with self.assertRaisesRegex(audio.AudioError, "unknown job"):
                audio.run_worker("speech", {"job": "nope"}, Path(self.tmp.name) / "work", timeout=60)
        finally:
            os.environ.pop("ASSETFORGE_AUDIO_WORKER", None)

    def test_gpu_lock_lets_one_audio_job_in_at_a_time(self):
        # The lock is reentrant within one thread (0.10.x), so the second job is another thread.
        import threading
        errors = []

        def other():
            try:
                with audio.gpu_lock(wait=0):
                    pass
            except audio.AudioError as exc:
                errors.append(str(exc))
        with audio.gpu_lock(wait=0):
            thread = threading.Thread(target=other)
            thread.start()
            thread.join(30)
        self.assertEqual(len(errors), 1)
        self.assertIn("GPU busy", errors[0])
        with audio.gpu_lock(wait=0):
            pass  # released on exit

    def test_two_workers_never_overlap(self):
        # Field report 0.9.0: two audio workers at once filled the GPU and
        # stalled. The second run_worker queues until the first is done.
        import threading
        make_runtime(self.home, "sfx")
        stub = Path(self.tmp.name) / "slow.py"
        stub.write_text(
            "import json, sys, time\n"
            "from pathlib import Path\n"
            "req = Path(sys.argv[1]); start = time.time(); time.sleep(1.0)\n"
            "req.with_name('result.json').write_text(json.dumps({'ok': True, 'items': [], 'start': start, 'end': time.time()}))\n",
            encoding="utf-8")
        os.environ["ASSETFORGE_AUDIO_WORKER"] = str(stub)
        results, errors = {}, []

        def job(n):
            try:
                results[n] = audio.run_worker("sfx", {"job": "sfx"}, Path(self.tmp.name) / f"work{n}", timeout=120)
            except Exception as exc:  # surfaced below
                errors.append(exc)
        try:
            # The second job's "waiting for the GPU" notice is expected; keep it out of the log.
            with contextlib.redirect_stderr(io.StringIO()):
                threads = [threading.Thread(target=job, args=(n,)) for n in (1, 2)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(180)
        finally:
            os.environ.pop("ASSETFORGE_AUDIO_WORKER", None)
        self.assertEqual(errors, [])
        first, second = sorted(results.values(), key=lambda r: r["start"])
        self.assertLessEqual(first["end"], second["start"])

    def test_a_killed_batch_names_the_takes_it_saved(self):
        # Field report 0.9.0: an out-of-memory kill left result.json with no
        # items, so the takes already made looked lost.
        make_runtime(self.home, "sfx")
        stub = Path(self.tmp.name) / "dies.py"
        stub.write_text(
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "req = Path(sys.argv[1]); take = req.parent / 'takes' / 'boom-take1.wav'\n"
            "take.parent.mkdir(parents=True, exist_ok=True); take.write_bytes(b'RIFF')\n"
            "req.with_name('result.json').write_text(json.dumps({'ok': False, 'items': [], 'takes_made': [{'name': 'boom', 'seed': 1, 'path': str(take)}]}))\n"
            "os._exit(3)\n",
            encoding="utf-8")
        os.environ["ASSETFORGE_AUDIO_WORKER"] = str(stub)
        try:
            with self.assertRaises(audio.AudioError) as caught:
                audio.run_worker("sfx", {"job": "sfx"}, Path(self.tmp.name) / "work", timeout=60)
        finally:
            os.environ.pop("ASSETFORGE_AUDIO_WORKER", None)
        message = str(caught.exception)
        self.assertIn("stopped before finishing (exit 3)", message)
        self.assertIn("1 take(s) were saved", message)
        self.assertIn("assetforge run audio-process --input", message)

    def test_cli_lists_runtimes_without_installing(self):
        result = run_cli(["audio-setup", "--list", "--json"], Path(self.tmp.name), self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual([item["id"] for item in data["runtimes"]], ["audio-speech", "audio-sfx", "audio-kokoro", "ace-step"])
        self.assertEqual(Path(data["home"]), self.home)
        self.assertFalse((self.home / "envs").exists())


@unittest.skipUnless(FFMPEG, "ffmpeg is not available")
class Finishing(unittest.TestCase):
    def test_finish_trims_levels_and_encodes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            source = write_tone(tmp / "raw.wav", amplitude=0.1)
            target = tmp / "out" / "line.ogg"
            applied = audio.finish(FFMPEG, source, target, fmt="ogg", loudness="-18", true_peak=-1.0, sample_rate=44100, channels=1)
            self.assertTrue(target.is_file())
            checks, info = audio.checks(FFMPEG, target, loudness="-18", true_peak=-1.0, sample_rate=44100, channels=1)
            by_id = {c["id"]: c for c in checks}
            self.assertEqual(by_id["AUDIO-001"]["status"], "PASS")
            self.assertEqual(by_id["AUDIO-002"]["status"], "PASS")
            self.assertEqual(by_id["AUDIO-005"]["status"], "PASS", by_id["AUDIO-005"]["detail"])
            self.assertEqual(by_id["AUDIO-006"]["status"], "PASS")
            self.assertNotEqual(by_id["AUDIO-003"]["status"], "FAIL")
            self.assertLess(info["seconds"], 1.3)  # 0.8 s of edge silence trimmed
            self.assertIn(applied["mode"], ("loudness", "loudness (peak-limited)"))

    def test_trailing_silence_still_warns_without_ffprobe(self):
        # Without ffprobe the clip length used to be None, trailing silence clamped to 0 s and AUDIO-005 passed.
        with tempfile.TemporaryDirectory() as tmp:
            from unittest import mock

            source = write_tone(Path(tmp) / "tail.wav", seconds=1.0, lead=0.0, tail=1.5)
            with mock.patch.object(audio, "ffprobe_for", return_value=None):
                checks, _ = audio.checks(FFMPEG, source)
            by_id = {c["id"]: c for c in checks}
            self.assertEqual(by_id["AUDIO-005"]["status"], "WARNING", by_id["AUDIO-005"]["detail"])
            self.assertIn("1.5 s after", by_id["AUDIO-005"]["detail"])

    def test_peak_mode_reaches_the_ceiling(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            target = tmp / "fx.wav"
            audio.finish(FFMPEG, write_tone(tmp / "raw.wav", amplitude=0.05), target, fmt="wav", loudness="peak", true_peak=-1.0)
            _, info = audio.checks(FFMPEG, target)
            self.assertAlmostEqual(info["true_peak"], -1.0, delta=0.6)

    def test_an_ffmpeg_failure_without_a_message_names_the_exit_code(self):
        self.assertEqual(audio._why({"returncode": 3221225477, "stderr": "", "error": None}), "ffmpeg exited with code 3221225477 and printed nothing")
        self.assertEqual(audio._why({"returncode": 1, "stderr": "  bad input\n"}), "bad input")
        self.assertEqual(audio._why({"returncode": None, "stderr": "", "error": "timed out"}), "timed out")

    def test_silence_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            with self.assertRaisesRegex(audio.AudioError, "silent"):
                audio.finish(FFMPEG, write_tone(tmp / "raw.wav", amplitude=0.0), tmp / "x.ogg")

    def test_wrong_channel_count_fails_the_format_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            stereo = write_tone(tmp / "s.wav", channels=2)
            checks, _ = audio.checks(FFMPEG, stereo, channels=1)
            self.assertEqual({c["id"]: c["status"] for c in checks}["AUDIO-006"], "FAIL")

    def test_loop_is_whole_bars_and_wraps_without_a_jump(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # 9.3 s of steady tone at 120 bpm in 4/4: a bar is 2 s, so 4 whole
            # bars (8 s) fit; the loop keeps 3 after the 1-bar crossfade.
            source = write_tone(tmp / "music.wav", seconds=9.3, lead=0.0, tail=0.0, rate=48000)
            target = tmp / "loop.ogg"
            applied = audio.finish(FFMPEG, source, target, fmt="ogg", loudness="peak", sample_rate=48000, channels=1, loop_bar=2.0)
            self.assertEqual(applied["loop"]["bars"], 3)
            _, info = audio.checks(FFMPEG, target)
            self.assertAlmostEqual(info["seconds"], 6.0, delta=0.05)
            self.assertEqual((applied["loop"]["first_bar"], applied["loop"]["last_bar"], applied["loop"]["quiet_inside"]), (0, 3, []))

    def test_loop_leaves_out_a_quiet_outro(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # 8 s of tone then 2.1 s of silence: bar 5 is the "outro" and must
            # not be crossfaded into bar 1.
            source = write_tone(tmp / "song.wav", seconds=8.0, lead=0.0, tail=2.1, rate=48000)
            loop = audio.make_loop(FFMPEG, source, tmp / "loop.wav", 2.0)
            self.assertEqual((loop["source_bars"], loop["first_bar"], loop["last_bar"], loop["bars"]), (5, 0, 3, 3))
            self.assertAlmostEqual(loop["seconds"], 6.0, delta=0.01)

    def test_loop_refuses_a_track_under_four_bars(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            source = write_tone(tmp / "short.wav", seconds=5.0, lead=0.0, tail=0.0, rate=48000)
            with self.assertRaisesRegex(audio.AudioError, "under 4 bars"):
                audio.finish(FFMPEG, source, tmp / "x.ogg", loop_bar=2.0)


@unittest.skipUnless(FFMPEG, "ffmpeg is not available")
class Recipes(unittest.TestCase):
    """Whole recipes through the CLI with the stub runtime and worker."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "audio home"
        stub = self.root / "stub_worker.py"
        stub.write_text(STUB_WORKER, encoding="utf-8")
        for name in ("speech", "sfx", "kokoro"):
            make_runtime(self.home, name)
        self.env = {"ASSETFORGE_AUDIO_HOME": str(self.home), "ASSETFORGE_AUDIO_WORKER": str(stub)}
        self.project = self.root / "project"
        self.assertEqual(run_cli(["init", str(self.project), "--name", "T"], self.root, self.env).returncode, 0)

    def tearDown(self):
        self.tmp.cleanup()

    def run_recipe(self, *args):
        result = run_cli(["run", *args, "--json"], self.project, self.env)
        return result, (json.loads(result.stdout) if result.stdout.strip().startswith("{") else {})

    def manifest(self, payload):
        asset = payload["asset"]["id"] if isinstance(payload.get("asset"), dict) else payload["asset"]
        folder = next((self.project / "assets").glob(f"{asset}*"))
        return json.loads((folder / "asset.json").read_text(encoding="utf-8")), folder

    def test_voice_lines_become_checked_ogg_files(self):
        lines = self.root / "lines in a folder!" / "princess.txt"
        lines.parent.mkdir()
        lines.write_text("greet1: Hello there.\ngreet2: Welcome, dear.\nhurt1: (gasps)\n", encoding="utf-8")
        result, payload = self.run_recipe("audio-voice", "--input", str(lines), "--set", "voice=a warm princess", "--set", "takes=2")
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest, folder = self.manifest(payload)
        sounds = [a for a in manifest["artifacts"] if a["role"] == "audio"]
        self.assertEqual(sorted(Path(a["path"]).name for a in sounds), ["greet1.ogg", "greet2.ogg", "hurt1.ogg"])
        self.assertEqual(len([a for a in manifest["artifacts"] if a["role"] == "audio-take"]), 6)
        self.assertTrue(any(a["role"] == "audio-reference" for a in manifest["artifacts"]))
        checks = manifest["validation"]
        asr = {c["artifact"]: c["status"] for c in checks if c["id"] == "AUDIO-ASR"}
        self.assertEqual(asr, {"greet1.ogg": "PASS", "greet2.ogg": "PASS", "hurt1.ogg": "NOT_TESTED"})
        self.assertTrue(any(c["id"] == "AUDIO-LISTEN" and c["status"] == "NOT_TESTED" for c in checks))
        request = json.loads((folder / "work" / "voice" / "request.json").read_text(encoding="utf-8"))
        self.assertEqual(request["voice"], "a warm princess")
        self.assertTrue(request["asr"])

    def test_qwen_needs_a_voice_or_a_reference(self):
        result, _ = self.run_recipe("audio-voice", "--set", "text=Hello.")
        self.assertEqual(result.returncode, 6)
        self.assertIn("describe the voice", result.stderr + result.stdout)

    def test_reference_needs_its_transcript(self):
        ref = write_tone(self.root / "ref.wav")
        result, _ = self.run_recipe("audio-voice", "--input", f"reference={ref}", "--set", "text=Hello.")
        self.assertEqual(result.returncode, 6)
        self.assertIn("ref_text", result.stderr + result.stdout)

    def _only_asset(self):
        folder = next((self.project / "assets").iterdir())
        return json.loads((folder / "asset.json").read_text(encoding="utf-8")), folder

    def test_kokoro_is_checked_by_the_speech_runtime(self):
        result, _ = self.run_recipe("audio-voice", "--set", "engine=kokoro", "--set", "text=Welcome to my village.", "--set", "name=welcome")
        # The stub transcriber hears other words, and the only line failing its transcript fails the job.
        self.assertEqual(result.returncode, 5, result.stderr)
        self.assertIn("transcript", result.stderr + result.stdout)
        manifest, folder = self._only_asset()
        self.assertEqual(manifest["status"], "FAILED")
        self.assertTrue((folder / "work" / "voice" / "asr" / "result.json").is_file())
        self.assertTrue((folder / "outputs" / "welcome.ogg").is_file())  # kept for inspection

    def test_one_line_failing_its_transcript_is_flagged_and_the_batch_succeeds(self):
        lines = self.root / "lines.txt"
        lines.write_text("greet1: Hello there.\ndrone1: Please come closer.\n", encoding="utf-8")
        result, payload = self.run_recipe("audio-voice", "--input", str(lines), "--set", "voice=soft", "--set", "takes=1")
        self.assertEqual(result.returncode, 5, result.stderr)
        manifest, folder = self.manifest(payload)
        asr = {c["artifact"]: c for c in manifest["validation"] if c["id"] == "AUDIO-ASR"}
        self.assertEqual(asr["drone1.ogg"]["status"], "FAIL")
        self.assertIn("no speech", asr["drone1.ogg"]["detail"])
        report = json.loads(next(folder.rglob("audio.json")).read_text(encoding="utf-8"))
        self.assertEqual({i["name"]: i["usable"] for i in report["items"]}, {"greet1": True, "drone1": False})

    def test_every_line_failing_its_transcript_fails_the_job(self):
        lines = self.root / "lines.txt"
        lines.write_text("drone1: Please come closer.\ndrone2: Stay with me.\n", encoding="utf-8")
        result, _ = self.run_recipe("audio-voice", "--input", str(lines), "--set", "voice=soft", "--set", "takes=1")
        self.assertEqual(result.returncode, 5, result.stderr)
        self.assertIn("every one of 2 line(s) failed its transcript check", result.stderr + result.stdout)

    def test_sfx_records_prompt_match(self):
        result, payload = self.run_recipe("audio-sfx", "--set", "prompt=a wooden door creaks open", "--set", "name=door", "--set", "format=wav")
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest, _ = self.manifest(payload)
        clap = [c for c in manifest["validation"] if c["id"] == "AUDIO-CLAP"]
        self.assertEqual(clap[0]["status"], "PASS")
        self.assertEqual(manifest["primary"]["audio"].rsplit("/", 1)[-1], "door.wav")

    def test_sfx_keeps_the_take_that_is_the_asked_kind_of_sound(self):
        payload = self.run_recipe("audio-sfx", "--set", "prompt=a wooden beam cracks and splinters", "--set", "name=beam", "--set", "takes=3")[1]
        manifest, folder = self.manifest(payload)
        check = {c["id"]: c for c in manifest["validation"]}["AUDIO-CLAP"]
        self.assertEqual(check["status"], "PASS", check["detail"])
        self.assertIn("wood_break number 1 of", check["detail"])
        report = folder / "outputs" / "audio-generation.json"
        item = json.loads(report.read_text(encoding="utf-8"))["items"][0]
        self.assertTrue(item["best"].endswith("take1.wav"), item["best"])      # take 3 has the best score
        self.assertEqual([t["judged"]["status"] for t in item["takes"]], ["PASS", "WARNING", "WARNING"])
        self.assertEqual((item["takes"][0]["judged"]["kind"], item["takes"][0]["judged"]["rank"]), ("wood_break", 1))
        self.assertEqual(item["takes"][0]["signal"]["share_above_200hz"], 0.7)
        # Finishing the same takes again repeats the verdict, not a new one from the prompt match.
        again = self.run_recipe("audio-process", "--input", f"source={report}")[1]
        self.assertEqual({c["id"]: c["detail"] for c in self.manifest(again)[0]["validation"]}["AUDIO-CLAP"], check["detail"])

    def test_sfx_limits_and_kind_belong_to_the_caller(self):
        run = ("audio-sfx", "--set", "prompt=a wooden beam cracks", "--set", "name=beam", "--set", "takes=1")
        long = self.run_recipe(*run, "--set", "break_seconds=0.5")[1]
        self.assertEqual({c["id"]: c["status"] for c in self.manifest(long)[0]["validation"]}["AUDIO-CLAP"], "WARNING")
        off = self.run_recipe(*run, "--set", "kind=off")[1]
        self.assertIn("prompt match 0.31", {c["id"]: c["detail"] for c in self.manifest(off)[0]["validation"]}["AUDIO-CLAP"])
        for bad in ("kind=wood_brake", "kind_top=99", "match_warn=0.5"):
            result, _ = self.run_recipe(*run, "--set", bad)
            self.assertEqual(result.returncode, 6, (bad, result.stderr))

    def test_a_stray_second_hit_is_flagged_and_tail_trim_cuts_it(self):
        prompts = self.root / "sfx.txt"
        prompts.write_text("slam: a heavy door slams\ndoor: a door creaks\n", encoding="utf-8")
        result, payload = self.run_recipe("audio-sfx", "--input", str(prompts), "--set", "format=wav")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        manifest, folder = self.manifest(payload)
        tail = {c["artifact"]: c for c in manifest["validation"] if c["id"] == "AUDIO-TAIL"}
        self.assertEqual({k: c["status"] for k, c in tail.items()}, {"slam.wav": "WARNING", "door.wav": "PASS"})
        self.assertIn("tail=trim", tail["slam.wav"]["detail"])
        long = json.loads((folder / "outputs" / "audio.json").read_text(encoding="utf-8"))
        long = {i["name"]: i["seconds"] for i in long["items"]}
        self.assertGreater(long["slam"], 1.6)  # the tone, the gap and the stray hit

        trimmed, payload = self.run_recipe("audio-sfx", "--input", str(prompts), "--set", "format=wav", "--set", "tail=trim")
        self.assertEqual(trimmed.returncode, 0, trimmed.stderr + trimmed.stdout)
        manifest, folder = self.manifest(payload)
        tail = {c["artifact"]: c for c in manifest["validation"] if c["id"] == "AUDIO-TAIL"}
        self.assertEqual({k: c["status"] for k, c in tail.items()}, {"slam.wav": "PASS", "door.wav": "PASS"})
        self.assertIn("cut at", tail["slam.wav"]["detail"])
        report = json.loads((folder / "outputs" / "audio.json").read_text(encoding="utf-8"))
        cut = {i["name"]: i["seconds"] for i in report["items"]}
        self.assertLess(cut["slam"], 1.0)  # the 0.8 s tone and its fade; the stray hit is gone
        self.assertAlmostEqual(cut["door"], long["door"], delta=0.02)  # one event: untouched

    def test_tail_is_not_checked_on_voice_lines(self):
        result, payload = self.run_recipe("audio-voice", "--set", "text=Hello there.", "--set", "voice=calm", "--set", "takes=1")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        manifest, _ = self.manifest(payload)
        self.assertFalse(any(c["id"] == "AUDIO-TAIL" for c in manifest["validation"]))

    def test_unfinishable_best_take_falls_back_and_the_batch_goes_on(self):
        prompts = self.root / "sfx.txt"
        prompts.write_text("door: a door creaks\nhush: a quiet sigh\nmute: nothing at all\nbell: a bell rings\n", encoding="utf-8")
        result, payload = self.run_recipe("audio-sfx", "--input", str(prompts), "--set", "takes=2", "--set", "format=wav")
        self.assertEqual(result.returncode, 5, result.stderr + result.stdout)
        manifest, folder = self.manifest(payload)
        sounds = sorted(Path(a["path"]).name for a in manifest["artifacts"] if a["role"] == "audio")
        self.assertEqual(sounds, ["bell.wav", "door.wav", "hush.wav"])
        checks = manifest["validation"]
        take = [c for c in checks if c["id"] == "AUDIO-TAKE"]
        self.assertEqual([(c["artifact"], c["status"]) for c in take], [("hush.wav", "WARNING")])
        self.assertIn("hush-take1.wav", take[0]["detail"])
        clap = {c["artifact"]: c["detail"] for c in checks if c["id"] == "AUDIO-CLAP"}
        self.assertIn("0.31", clap["hush.wav"])  # the score of the take that was used
        failed = [c for c in checks if c["id"] == "AUDIO-FINISH"]
        self.assertEqual([(c["artifact"], c["status"]) for c in failed], [("mute", "FAIL")])
        self.assertIn("silent", failed[0]["detail"])
        report = json.loads((folder / "outputs" / "audio.json").read_text(encoding="utf-8"))
        self.assertEqual([i["name"] for i in report["items"] if i.get("error")], ["mute"])
        validate = run_cli(["validate", manifest["id"], "--json"], self.project, self.env)
        self.assertEqual(validate.returncode, 5, validate.stdout)
        self.assertIn("AUDIO-FINISH", validate.stdout)

    def test_a_fallback_take_does_not_inherit_the_best_takes_transcript(self):
        result, payload = self.run_recipe("audio-voice", "--set", "engine=kokoro", "--set", "text=Welcome.", "--set", "name=hush", "--set", "takes=2")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        manifest, _ = self.manifest(payload)
        asr = [c for c in manifest["validation"] if c["id"] == "AUDIO-ASR"]
        self.assertEqual([c["status"] for c in asr], ["NOT_TESTED"])
        self.assertIn("hush-take1.wav", asr[0]["detail"])

    def test_every_item_unfinishable_fails_the_run(self):
        result, _ = self.run_recipe("audio-sfx", "--set", "prompt=nothing", "--set", "name=mute")
        self.assertEqual(result.returncode, 6)
        self.assertIn("silent", result.stderr + result.stdout)

    def test_finish_again_from_the_generation_report(self):
        prompts = self.root / "sfx.txt"
        prompts.write_text("door: a door creaks\nhush: a quiet sigh\n", encoding="utf-8")
        result, payload = self.run_recipe("audio-sfx", "--input", str(prompts), "--set", "takes=2")
        self.assertEqual(result.returncode, 0, result.stderr)
        _, folder = self.manifest(payload)
        generation = folder / "outputs" / "audio-generation.json"
        again, payload = self.run_recipe("audio-process", "--input", str(generation), "--set", "format=flac")
        self.assertEqual(again.returncode, 0, again.stderr + again.stdout)
        manifest, _ = self.manifest(payload)
        self.assertEqual(sorted(Path(a["path"]).name for a in manifest["artifacts"] if a["role"] == "audio"), ["door.flac", "hush.flac"])
        self.assertTrue(any(c["id"] == "AUDIO-TAKE" and c["artifact"] == "hush.flac" for c in manifest["validation"]))
        clap = {c["artifact"]: c["status"] for c in manifest["validation"] if c["id"] == "AUDIO-CLAP"}
        self.assertEqual(clap, {"door.flac": "PASS", "hush.flac": "PASS"})  # carried from the report
        # No model ran: no generation report in the new asset.
        self.assertFalse(any(Path(a["path"]).name == "audio-generation.json" for a in manifest["artifacts"]))

    def test_generation_report_with_missing_takes_is_refused(self):
        report = self.root / "audio-generation.json"
        report.write_text(json.dumps({"items": [{"name": "x", "text": "x", "best": str(self.root / "gone.wav"), "takes": []}]}), encoding="utf-8")
        result, _ = self.run_recipe("audio-process", "--input", str(report))
        self.assertEqual(result.returncode, 6)
        self.assertIn("gone.wav", result.stderr + result.stdout)

    def test_missing_runtime_is_exit_4(self):
        shutil.rmtree(self.home / "envs" / "sfx")
        result, _ = self.run_recipe("audio-sfx", "--set", "prompt=rain")
        self.assertEqual(result.returncode, 4)

    def test_process_a_folder_then_export_for_minecraft(self):
        source = self.root / "raw sounds"
        write_tone(source / "greet1.wav")
        write_tone(source / "greet2.wav", seconds=0.6)
        write_tone(source / "hurt.wav", channels=2)
        (source / "notes.txt").write_text("not audio", encoding="utf-8")
        result, payload = self.run_recipe("audio-process", "--input", str(source))
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest, folder = self.manifest(payload)
        asset = manifest["id"]
        self.assertEqual(len([a for a in manifest["artifacts"] if a["role"] == "audio"]), 3)
        validate = run_cli(["validate", asset, "--json"], self.project, self.env)
        self.assertEqual(validate.returncode, 0, validate.stdout + validate.stderr)
        bad = run_cli(["export", asset, "--target", "minecraft", "--namespace", "Bad Name", "--json"], self.project, self.env)
        self.assertNotEqual(bad.returncode, 0)
        export = run_cli(["export", asset, "--target", "minecraft", "--namespace", "villageprincess", "--json"], self.project, self.env)
        self.assertEqual(export.returncode, 0, export.stdout + export.stderr)
        out = folder / "exports" / "minecraft"
        sounds = json.loads((out / "assets" / "villageprincess" / "sounds.json").read_text(encoding="utf-8"))
        group = "raw-sounds-audio-process"  # the asset's name, lowercased; never the timestamped id
        self.assertEqual(sorted(sounds), [f"{group}.greet", f"{group}.hurt"])
        self.assertEqual(len(sounds[f"{group}.greet"]["sounds"]), 2)
        self.assertEqual(sounds[f"{group}.greet"]["sounds"][0]["name"], f"villageprincess:{group}/greet1")
        self.assertTrue((out / "assets" / "villageprincess" / "sounds" / group / "greet1.ogg").is_file())
        for event in sounds.values():
            for entry in event["sounds"]:
                self.assertRegex(entry["name"], r"^[a-z0-9_.-]+:[a-z0-9_./-]+$")
        self.assertIn("NOT_TESTED", (out / "IMPORT.md").read_text(encoding="utf-8"))

    def test_roblox_refuses_a_format_it_does_not_take(self):
        source = write_tone(self.root / "x.wav")
        result, payload = self.run_recipe("audio-process", "--input", str(source), "--set", "format=wav")
        self.assertEqual(result.returncode, 0, result.stderr)
        asset = self.manifest(payload)[0]["id"]
        plan = run_cli(["export", asset, "--target", "godot", "--dry-run", "--json"], self.project, self.env)
        self.assertEqual(plan.returncode, 0, plan.stderr)
        mc = run_cli(["export", asset, "--target", "minecraft", "--dry-run", "--json"], self.project, self.env)
        self.assertEqual(json.loads(mc.stdout)["status"], "FAIL")

    def test_probe_routes_audio(self):
        wav = write_tone(self.root / "probe me.wav")
        result = run_cli(["probe", str(wav), "--json"], self.root, self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["kind"], "audio")
        self.assertEqual(report["recommend"][0]["recipe"], "audio-process")


# Stands in for comfy-forge's TOOLS/music.py generate: same flags, same
# closing JSON line. An even seed "ends early" (music, then silence).
STUB_MUSIC = r'''
import argparse, json, math, os, struct, sys, wave
p = argparse.ArgumentParser()
p.add_argument("cmd"); p.add_argument("--url"); p.add_argument("--out"); p.add_argument("--timeout")
p.add_argument("--tags"); p.add_argument("--duration", type=float); p.add_argument("--bpm"); p.add_argument("--key")
p.add_argument("--time-signature"); p.add_argument("--language"); p.add_argument("--variant"); p.add_argument("--format")
p.add_argument("--instrumental", action="store_true"); p.add_argument("--lyrics"); p.add_argument("--lyrics-file")
p.add_argument("--seed", type=int); p.add_argument("--steps"); p.add_argument("--cfg")
a = p.parse_args()
os.makedirs(a.out, exist_ok=True)
with open(os.path.join(a.out, "..", f"argv-{a.seed}.json"), "w") as fh:
    json.dump(sys.argv[1:], fh)
rate, total = 48000, int(a.duration * 48000)
playing = total // 2 if a.seed % 2 == 0 else total
frames = bytearray()
for n in range(total):
    v = 0.3 * math.sin(2 * math.pi * 220 * n / rate) if n < playing else 0.0
    if "beat" in a.tags:
        # A clear beat at 125 bpm whatever is asked (odd seed), or at the tempo asked (even seed), with a thin tone on top.
        bpm = 125 if a.seed % 2 else float(a.bpm)
        t = n / rate % (60 / bpm)
        v = 0.5 * math.sin(2 * math.pi * 200 * t) * math.exp(-t * 60) + 0.004 * math.sin(2 * math.pi * 12345 * n / rate)
    frames += struct.pack("<h", int(v * 32767)) * 2
dest = os.path.join(a.out, f"comfy-forge_{a.seed:05d}.wav")
with wave.open(dest, "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(rate); w.writeframes(bytes(frames))
print(f"ok   audio       {dest}")
print(json.dumps({"seed": a.seed, "variant": a.variant, "files": [dest]}))
'''


def make_comfy_forge(root: Path) -> Path:
    (root / "TOOLS").mkdir(parents=True)
    (root / "presets").mkdir()
    (root / "TOOLS" / "image-stack.ps1").write_text("# stub\n", encoding="utf-8")
    (root / "presets" / "presets.json").write_text("[]", encoding="utf-8")
    (root / "TOOLS" / "music.py").write_text(STUB_MUSIC, encoding="utf-8")
    (root / "VERSION").write_text("0.8.0\n", encoding="utf-8")
    return root


class _StubComfy:
    """A local HTTP server that answers /system_stats like ComfyUI."""

    def __enter__(self):
        import http.server
        import threading

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"system": {"comfyui_version": "stub"}}).encode()
                self.send_response(200 if self.path == "/system_stats" else 404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


@unittest.skipUnless(FFMPEG, "ffmpeg is not available")
class Music(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.forge = make_comfy_forge(self.root / "comfy forge!")
        self.home = self.root / "audio home"
        stub = self.root / "stub_worker.py"
        stub.write_text(STUB_WORKER, encoding="utf-8")
        make_runtime(self.home, "sfx")
        self.env = {"COMFY_FORGE_ROOT": str(self.forge), "ASSETFORGE_AUDIO_HOME": str(self.home), "ASSETFORGE_AUDIO_WORKER": str(stub)}
        self.project = self.root / "project"
        run_cli(["init", str(self.project), "--name", "T"], self.root, self.env)

    def tearDown(self):
        self.tmp.cleanup()

    def test_provider_is_comfy_forge_and_old_name_still_works(self):
        # The whole provider record (details, capabilities) is the --full listing.
        result = run_cli(["providers", "--json", "--full"], self.root, self.env)
        items = {item["id"]: item for item in json.loads(result.stdout)["providers"]}
        self.assertTrue(items["comfy-forge"]["available"])
        self.assertTrue(items["comfy-forge"]["details"]["music"])
        self.assertIn("music.generate.delegated", items["comfy-forge"]["capabilities"])
        legacy = {"COMFY_KIT_ROOT": str(self.forge), "ASSETFORGE_AUDIO_HOME": str(self.home)}
        old = run_cli(["providers", "--json"], self.root, legacy)
        self.assertTrue({i["id"]: i for i in json.loads(old.stdout)["providers"]}["comfy-forge"]["available"])

    def test_track_through_a_running_backend(self):
        with _StubComfy() as comfy:
            result = run_cli(["run", "audio-music", "--set", "tags=tavern music, lute", "--set", "seconds=3", "--set", "name=Tavern Theme",
                              "--set", "backend=running", "--set", f"url={comfy.url}", "--json"], self.project, self.env)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        payload = json.loads(result.stdout)
        asset = payload["asset"]["id"] if isinstance(payload.get("asset"), dict) else payload["asset"]
        folder = next((self.project / "assets").glob(f"{asset}*"))
        manifest = json.loads((folder / "asset.json").read_text(encoding="utf-8"))
        checks = {c["id"]: c for c in manifest["validation"]}
        self.assertEqual(checks["AUDIO-006"]["status"], "PASS")  # 48 kHz stereo by default
        self.assertEqual(checks["AUDIO-CLAP"]["status"], "PASS")
        self.assertEqual(checks["AUDIO-LENGTH"]["status"], "PASS")
        self.assertNotIn("AUDIO-LYRICS", checks)  # no lyrics: instrumental
        report = json.loads((folder / "outputs" / "music-generation.json").read_text(encoding="utf-8"))
        # Take 2 scored higher on CLAP but stopped halfway; the full take wins.
        self.assertTrue(report["best"].endswith("comfy-forge_00001.wav"), report["best"])
        argv = json.loads((folder / "work" / "music" / "argv-1.json").read_text(encoding="utf-8"))
        self.assertIn("--instrumental", argv)
        self.assertEqual(argv[argv.index("--url") + 1], comfy.url)
        self.assertTrue((folder / "outputs" / "Tavern_Theme.ogg").is_file())
        export = run_cli(["export", manifest["id"], "--target", "minecraft", "--namespace", "mymod", "--json"], self.project, self.env)
        self.assertEqual(export.returncode, 0, export.stdout + export.stderr)
        data = json.loads(export.stdout)
        self.assertEqual({c["id"]: c["status"] for c in data["checks"]}["AUDIO-POSITIONAL"], "PASS")
        sounds = json.loads((folder / "exports" / "minecraft" / "assets" / "mymod" / "sounds.json").read_text(encoding="utf-8"))
        entry = next(iter(sounds.values()))["sounds"][0]
        self.assertTrue(entry["stream"])
        self.assertEqual(entry["name"], "mymod:tavern_theme/tavern_theme")  # group from the asset name, file from the line name

    @unittest.skipIf(musiccheck.numpy_missing(), "numpy is not installed")
    def test_tempo_and_tones_of_every_take_are_measured(self):
        with _StubComfy() as comfy:
            result = run_cli(["run", "audio-music", "--set", "tags=a steady beat", "--set", "seconds=12", "--set", "bpm=120", "--set", "loop=true",
                              "--set", "name=beat", "--set", "backend=running", "--set", f"url={comfy.url}", "--json"], self.project, self.env)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        folder = next((self.project / "assets").glob("beat-*"))
        report = json.loads((folder / "outputs" / "music-generation.json").read_text(encoding="utf-8"))
        first, second = (take["tempo"] for take in report["takes"])
        self.assertEqual(first["asked"], 120)
        self.assertAlmostEqual(first["near_asked"]["bpm"], 125, delta=0.3)
        self.assertAlmostEqual(second["near_asked"]["bpm"], 120, delta=0.3)
        self.assertTrue(report["best"].endswith("00018.wav"), report["best"])       # the loop is cut to the tempo asked
        self.assertEqual([round(t["hz"]) for t in report["takes"][0]["tones"]], [12345])
        checks = {c["id"]: c for c in json.loads((folder / "asset.json").read_text(encoding="utf-8"))["validation"]}
        self.assertEqual(checks["AUDIO-TEMPO"]["status"], "PASS", checks["AUDIO-TEMPO"]["detail"])
        self.assertEqual(checks["AUDIO-TONES"]["status"], "WARNING")
        # The same takes finished again with the notch: the tone goes, the tempo verdict stays.
        again = run_cli(["run", "audio-process", "--input", f"source={folder / 'outputs' / 'music-generation.json'}", "--set", "notch=true", "--set", "format=wav",
                         "--json"], self.project, self.env)
        self.assertEqual(again.returncode, 0, again.stderr + again.stdout)
        manifests = [json.loads(p.read_text(encoding="utf-8")) for p in (self.project / "assets").glob("*/asset.json")]
        checks = [c for m in manifests if "audio-process" in json.dumps(m) for c in m["validation"] if c["id"] in ("AUDIO-TEMPO", "AUDIO-TONES")]
        self.assertEqual({c["id"]: c["status"] for c in checks}, {"AUDIO-TEMPO": "PASS", "AUDIO-TONES": "PASS"}, checks)
        self.assertEqual(len(checks), 2)

    def test_loop_through_the_recipe(self):
        with _StubComfy() as comfy:
            result = run_cli(["run", "audio-music", "--set", "tags=ambient loop", "--set", "seconds=10", "--set", "bpm=120",
                              "--set", "loop=true", "--set", "takes=1", "--set", "name=ambient", "--set", "backend=running",
                              "--set", f"url={comfy.url}", "--json"], self.project, self.env)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        folder = next((self.project / "assets").glob("ambient-*"))
        checks = {c["id"]: c for c in json.loads((folder / "asset.json").read_text(encoding="utf-8"))["validation"]}
        self.assertEqual(checks["AUDIO-LOOP"]["status"], "PASS", checks["AUDIO-LOOP"]["detail"])
        self.assertIn("4 bars of 2.0 s", checks["AUDIO-LOOP"]["detail"])
        self.assertNotIn("AUDIO-LENGTH", checks)

    def test_lyrics_are_sent_and_marked_unchecked(self):
        lyrics = self.root / "song.txt"
        lyrics.write_text("[Verse]\nRaise your mugs\n", encoding="utf-8")
        with _StubComfy() as comfy:
            result = run_cli(["run", "audio-music", "--input", str(lyrics), "--set", "tags=folk song", "--set", "seconds=2",
                              "--set", "takes=1", "--set", "backend=running", "--set", f"url={comfy.url}", "--json"], self.project, self.env)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        folder = next((self.project / "assets").glob("song-audio-music-*"))
        argv = json.loads((folder / "work" / "music" / "argv-1.json").read_text(encoding="utf-8"))
        self.assertIn("--lyrics-file", argv)
        manifest = json.loads((folder / "asset.json").read_text(encoding="utf-8"))
        self.assertEqual({c["id"]: c["status"] for c in manifest["validation"]}["AUDIO-LYRICS"], "NOT_TESTED")

    def test_no_backend_is_exit_4(self):
        result = run_cli(["run", "audio-music", "--set", "tags=x", "--set", "backend=running", "--set", "url=http://127.0.0.1:9",
                          "--json"], self.project, dict(self.env, COMFYUI_URL=""))
        if result.returncode == 0:
            self.skipTest("a real ComfyUI is running on a comfy-forge port")
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertIn("no ComfyUI answered", result.stderr + result.stdout)

    def test_bad_parameters_fail_before_any_backend(self):
        for bad in (["--set", "key=H major"], ["--set", "seconds=0.0"], ["--set", "bpm=-10"]):
            result = run_cli(["run", "audio-music", "--set", "tags=x", "--set", "backend=running", *bad, "--json"], self.project, self.env)
            self.assertEqual(result.returncode, 6, (bad, result.stderr))

    def test_comfy_root_beside_the_interpreter(self):
        from assetforge import comfybackend

        portable = self.root / "portable"
        (portable / "ComfyUI" / "comfy").mkdir(parents=True)
        (portable / "ComfyUI" / "main.py").write_text("", encoding="utf-8")
        (portable / "python_embeded").mkdir()
        python = portable / "python_embeded" / "python.exe"
        python.write_text("", encoding="utf-8")
        self.assertEqual(comfybackend.comfy_root(python), portable / "ComfyUI")
        with self.assertRaises(comfybackend.BackendError):
            comfybackend.comfy_root(self.root / "nowhere" / "python.exe")


def _real(runtime: str) -> bool:
    if os.environ.get("ASSETFORGE_SKIP_REAL_AUDIO"):
        return False
    return bool(FFMPEG) and audio.runtime_state(runtime)["available"]


@unittest.skipUnless(_real("kokoro"), "kokoro runtime is not installed (assetforge audio-setup kokoro)")
class RealKokoro(unittest.TestCase):
    def setUp(self):
        # A real audio job elsewhere on this machine holds the GPU for minutes;
        # waiting for it would only time the test out.
        try:
            with audio.gpu_lock(wait=2):
                pass
        except audio.AudioError:
            self.skipTest("another AssetForge audio job holds the GPU")

    def test_kokoro_speaks_a_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "p"
            run_cli(["init", str(project), "--name", "T"], Path(tmp))
            result = run_cli(["run", "audio-voice", "--set", "engine=kokoro", "--set", "text=Welcome to my village.",
                              "--set", "name=welcome", "--set", "check=false", "--json"], project)
            self.assertEqual(result.returncode, 0, result.stderr)
            out = next((project / "assets").glob("*/outputs/welcome.ogg"))
            checks, info = audio.checks(FFMPEG, out, loudness="-18")
            self.assertGreater(info["seconds"], 0.8)
            self.assertEqual({c["id"]: c["status"] for c in checks}["AUDIO-002"], "PASS")


if __name__ == "__main__":
    unittest.main()
