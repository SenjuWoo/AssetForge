"""The runtimes that change what exists: MotionBricks (motion-inbetween), ACE-Step (audio-music-edit), the pinned Git
checkouts under both and under godot-mcp, and the BVH reader and sheet.

The models are stood in for at the worker call, so the recipes, their checks and their mistakes are tested everywhere.
The real models are proved by `motion-setup motionbricks` and `audio-setup music-edit` on a machine that has the card.
"""

import dataclasses
import importlib.util
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import wave
from pathlib import Path
from unittest import mock

from helpers import ROOT, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import acestep, assetspec, audio, bvh, checkouts, engines, exporters, look, motionbricks, providers, recipes, runner  # noqa: E402
from assetforge.store import Project  # noqa: E402

try:
    import numpy as np
except ImportError:
    np = None
try:
    import PIL
except ImportError:
    PIL = None
FFMPEG = providers.get("ffmpeg").get("available")


def write_bvh(path: Path, frames: int = 40, step: float = 4.0) -> Path:
    """A three-joint figure 100 units tall that walks `step` units a frame along +Z."""
    head = """HIERARCHY
ROOT Hips
{
  OFFSET 0 0 0
  CHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation
  JOINT Spine
  {
    OFFSET 0 50 0
    CHANNELS 3 Zrotation Xrotation Yrotation
    End Site
    {
      OFFSET 0 30 0
    }
  }
  JOINT LeftLeg
  {
    OFFSET 10 -10 0
    CHANNELS 3 Zrotation Xrotation Yrotation
    End Site
    {
      OFFSET 0 -80 0
    }
  }
}
"""
    rows = [f"0 90 {step * i} 0 0 0 0 0 0 0 {20 * math.sin(i / 4):.4f} 0" for i in range(frames)]
    path.write_text(f"{head}MOTION\nFrames: {frames}\nFrame Time: 0.033333\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return path


def write_wav(path: Path, seconds: float = 3.0, rate: int = 48000, level: float = 0.3) -> Path:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"".join(struct.pack("<hh", *[int(32767 * level * math.sin(2 * math.pi * 220 * i / rate))] * 2)
                                 for i in range(int(seconds * rate))))
    return path


def load_worker(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "src" / "assetforge" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        homes = {"ASSETFORGE_AUDIO_HOME": str(self.dir / "audio home"), "ASSETFORGE_MOTION_HOME": str(self.dir / "motion home"),
                 "ASSETFORGE_GPU_LOCK": str(self.dir / "gpu.lock"), "ASSETFORGE_TOOLS_DIR": str(self.dir / "tools")}
        patch = mock.patch.dict(os.environ, homes)
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("MOTIONBRICKS_ROOT", "ACE_STEP_ROOT", "ACESTEP_CHECKPOINTS_DIR"):
            os.environ.pop(name, None)

    def execute(self, recipe_id: str, inputs: dict, params: dict):
        project = Project.init(self.dir / "project", "T") if not (self.dir / "project").exists() else Project.find(self.dir / "project")
        recipe = recipes.get(recipe_id, project)
        return runner.execute(project, recipe, inputs, recipes.resolve_params(recipe, params))

    @staticmethod
    def checks(asset) -> dict:
        return {check["id"]: check for check in asset.manifest["validation"]}


class Bvh(Tmp):
    def test_positions_follow_the_channels(self):
        clip = bvh.read(write_bvh(self.dir / "walk.bvh"))
        joints, _ends = bvh.positions(clip, 10)
        hips, spine = joints[0], joints[1]
        self.assertAlmostEqual(hips[2], 40.0, places=3)
        self.assertAlmostEqual(spine[1] - hips[1], 50.0, places=3)

    def test_a_file_that_is_no_bvh_says_so(self):
        bad = self.dir / "bad.bvh"
        bad.write_text("not a clip\n", encoding="utf-8")
        with self.assertRaisesRegex(bvh.BvhError, "bad.bvh"):
            bvh.read(bad)

    def test_broken_files_are_told_apart_from_clips(self):
        good = write_bvh(self.dir / "walk.bvh", frames=3).read_text(encoding="utf-8")
        for name, old, new in (("channels", "Zrotation Xrotation Yrotation\n    End", "Zrotation Xspin Yrotation\n    End"),
                               ("offset", "OFFSET 0 50 0", "OFFSET 0 50"), ("count", "Frames: 3", "Frames: inf"),
                               ("value", "\n0 90 ", "\n0 nan "), ("time", "Frame Time: 0.033333", "Frame Time: nan")):
            broken = self.dir / f"{name}.bvh"
            self.assertIn(old, good)
            broken.write_text(good.replace(old, new, 1), encoding="utf-8")
            with self.subTest(name):
                done = run_cli(["look", str(broken), "--json"], self.dir)
                self.assertNotEqual(done.returncode, 0)
                self.assertNotIn("unexpected", done.stdout)
                self.assertIn(f"{name}.bvh", json.loads(done.stdout)["error"]["message"])

    @unittest.skipUnless(PIL, "Pillow draws the sheet")
    def test_a_cut_short_file_says_so(self):
        path = write_bvh(self.dir / "cut.bvh", frames=20)
        path.write_text(path.read_text(encoding="utf-8").replace("Frames: 20", "Frames: 100"), encoding="utf-8")
        with self.assertRaisesRegex(bvh.BvhError, "20 of the 100 frames"):
            bvh.read(path)

    def test_look_shows_a_motion_clip(self):
        clip = write_bvh(self.dir / "walk.bvh")
        self.assertEqual(look.kind_of(clip), "motion")
        done = run_cli(["look", str(clip), "--json"], self.dir)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        payload = json.loads(done.stdout)
        self.assertTrue(Path(payload["pictures"][0]["path"]).is_file())
        self.assertEqual(payload["files"][0]["facts"]["frames"], 40)


FACTS = {"frames": 60, "seconds": 2.0, "generated_frames": 20, "generations": 1, "generated": [[20, 39]], "seam_jump_cm": 4.0,
         "clip_jump_cm": 9.0, "largest_jump_cm": 9.0, "planted_foot_slide_cm_s": 8.0, "readback_error_cm": 0.0001, "end_xz": [0, 2]}


class MotionInbetween(Tmp):
    def setUp(self):
        super().setUp()
        self.clip = write_bvh(self.dir / "walk.bvh")
        self.sent = []

    def make(self, facts=None, inputs=None, **params):
        def worker(_folder, request, _work, _timeout):
            self.sent.append(request)
            shutil.copyfile(request["clips"]["source"], request["out"])
            return {**FACTS, **(facts or {})}

        with mock.patch.object(motionbricks, "problem", return_value=""), mock.patch.object(motionbricks, "_worker", side_effect=worker):
            return self.execute("motion-inbetween", inputs or {"source": self.clip}, params)

    def test_one_clip_closes_into_a_loop_and_is_drawn(self):
        job, asset, _ = self.make()
        self.assertEqual(job.data["status"], "SUCCEEDED")
        self.assertEqual(self.sent[0]["mode"], "loop")
        checks = self.checks(asset)
        self.assertEqual({name: checks[name]["status"] for name in ("MOTION-SEAM", "MOTION-FEET", "MOTION-READBACK", "MOTION-VISUAL")},
                         {"MOTION-SEAM": "PASS", "MOTION-FEET": "PASS", "MOTION-READBACK": "PASS", "MOTION-VISUAL": "NOT_TESTED"})
        roles = [record["role"] for record in asset.manifest["artifacts"]]
        self.assertIn("motion-bvh", roles)
        if PIL:
            self.assertIn("preview", roles)

    def test_a_second_clip_joins(self):
        self.make(inputs={"source": self.clip, "to": write_bvh(self.dir / "run.bvh", step=9)}, end="1.0", to_start="0.2")
        self.assertEqual(self.sent[0]["mode"], "join")
        self.assertEqual((self.sent[0]["end"], self.sent[0]["to_start"]), (1.0, 0.2))
        self.assertEqual(set(self.sent[0]["clips"]), {"source", "to"})

    def test_a_jolt_and_sliding_feet_are_warned_about(self):
        _, asset, _ = self.make(facts={"seam_jump_cm": 14.0, "planted_foot_slide_cm_s": 40.0})
        checks = self.checks(asset)
        self.assertEqual((checks["MOTION-SEAM"]["status"], checks["MOTION-FEET"]["status"]), ("WARNING", "WARNING"))

    def test_mistakes_are_told_before_the_model_loads(self):
        for params, words in (({"mode": "join"}, "--input to="), ({"mode": "path", "path": "0,0"}, "two or more ground points"),
                              ({"path": "0,0 a,b"}, "two or more ground points"), ({"keys": "{"}, "JSON"),
                              ({"keys": '[{"time": 1}, {"when": 2}]'}, "keys\\[1\\] has when"),
                              ({"keys": '[{"time": 1}, {"clip": "to", "time": 2}]'}, "--input to="),
                              ({"keys": '[{"time": 1}, {"time": 2, "at": [1]}]'}, "ground point"),
                              ({"seconds": "soon"}, "seconds"), ({"start": "-1"}, "0 or more"),
                              ({"seconds": "30"}, "one gap lasts 0.57 to 1.90 s"), ({"start": "1", "end": "0.5"}, "must be after start"),
                              ({"path": "0,0 0,0"}, "same point"), ({"keys": '[{"time": 1}, {"clip": "foo"}]'}, "source or to"),
                              ({"keys": '[{"time": 1}, {"time": 1, "seconds": 30}]'}, "one gap lasts"),
                              ({"keys": '[{"time": 1}, {"time": NaN}]'}, "0 or more"), ({"keys": '[{"time": 1}, {"time": -1}]'}, "0 or more"),
                              ({"keys": '[{"time": 1}, {"time": 1, "until": 0.5}]'}, "until"),
                              ({"keys": '[{"time": 1}, {"time": 1, "poses": 9}]'}, "1 to 4")):
            with self.subTest(params), self.assertRaisesRegex(recipes.RecipeError, words):
                self.make(**params)
        self.assertEqual(self.sent, [])

    def test_a_stretch_the_clip_does_not_have_is_told_before_the_model_loads(self):
        for params in ({"start": "500"}, {"start": "1.3"}, {"keys": '[{"time": 0}, {"time": 9}]'}):
            with self.subTest(params), self.assertRaisesRegex(runner.RunFailed, "the clip lasts 1.30 s"):
                self.make(**params)
        self.assertEqual(self.sent, [])

    def test_a_finished_clip_validates_and_export_names_the_next_step(self):
        _, asset, _ = self.make()
        project = Project.find(self.dir / "project")
        report = exporters.validate_asset(project, asset)
        self.assertEqual([check["id"] for check in report["checks"] if check["status"] == "FAIL"], [])
        self.assertIn("MOTION-FILE", [check["id"] for check in report["checks"]])
        with self.assertRaisesRegex(exporters.ExportError, "motion-retarget"):
            exporters.export(project, asset, "generic", dry_run=True)

    def test_a_busy_gpu_leaves_the_install_alone(self):
        folder = motionbricks.root()
        for file in (folder / motionbricks.MODEL, checkouts.venv_python(folder)):
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"x")
        checkouts.write_marker(folder, motionbricks.CHECKOUT)
        self.assertEqual(motionbricks.problem(), "")
        with mock.patch.object(motionbricks.audio, "_gpu_present", return_value=True), \
             mock.patch.object(motionbricks.audio, "uv_path", return_value="uv"), mock.patch.object(checkouts, "step"), \
             mock.patch.object(motionbricks, "_worker", side_effect=motionbricks.audio.AudioError("the GPU is taken")):
            entry = motionbricks.setup(log=lambda _text: None)
        self.assertFalse(entry["ok"])
        self.assertIn("the GPU is taken", entry["error"])
        self.assertEqual(motionbricks.problem(), "")
        checkouts.venv_python(folder).unlink()
        self.assertIn("motion-setup motionbricks", motionbricks.problem(), "no environment, not installed")

    def test_missing_runtime_names_the_setup_command(self):
        state = motionbricks.runtime_state()
        self.assertFalse(state["available"])
        self.assertIn("motion-setup motionbricks", state["reason"])
        os.environ["MOTIONBRICKS_ROOT"] = str(self.dir / "nowhere")
        self.assertIn("MOTIONBRICKS_ROOT points at", motionbricks.runtime_state()["reason"])

    def test_a_large_file_pointer_is_not_the_model(self):
        folder = motionbricks.root()
        (folder / motionbricks.MODEL).parent.mkdir(parents=True)
        (folder / motionbricks.MODEL).write_text("version https://git-lfs.github.com/spec/v1\n", encoding="utf-8")
        checkouts.venv_python(folder).parent.mkdir(parents=True)
        checkouts.venv_python(folder).write_bytes(b"")
        checkouts.write_marker(folder, motionbricks.CHECKOUT)
        self.assertIn("motion-setup motionbricks` again", motionbricks.problem())

    @unittest.skipUnless(np, "numpy")
    def test_worker_names_the_generated_ranges(self):
        worker = load_worker("motionbricks_worker")
        self.assertEqual(worker.ranges(np.array([True, True, False, False, True, False, True])), [[0, 1], [4, 4], [6, 6]])


@unittest.skipUnless(FFMPEG, "FFmpeg converts and finishes the music")
class MusicEdit(Tmp):
    def setUp(self):
        super().setUp()
        self.track = write_wav(self.dir / "theme.wav")
        self.sent = []

    def make(self, facts=None, take=None, source=None, **params):
        def worker(request, _work, _timeout):
            self.sent.append(request)
            items = []
            for number, seed in enumerate(request["seeds"], 1):
                path = Path(request["out"]) / f"take{number}.wav"
                if take is None:
                    shutil.copyfile(request["source"], path)
                else:
                    take(Path(request["source"]), path)
                items.append({"path": str(path), "seed": seed, "seconds": 3.0, **(facts or {})})
            return {"ok": True, "items": items, "gpu": "stub"}

        with mock.patch.object(acestep, "problem", return_value=""), mock.patch.object(acestep, "models", return_value=[acestep.MODEL]), \
             mock.patch.object(acestep, "_worker", side_effect=worker):
            return self.execute("audio-music-edit", {"source": source or self.track}, {"check": "false", **params})

    KEPT = {"kept": [[0, 48000, 0], [96000, 144000, 96000]], "gain_db": -4.0}

    def test_repaint_keeps_the_level_and_proves_the_rest_untouched(self):
        job, asset, _ = self.make(self.KEPT, tags="lute", start="1", end="2")
        self.assertEqual(self.sent[0]["task"], "repaint", "a stretch without a task is repainted")
        self.assertEqual(job.data["status"], "SUCCEEDED")
        self.assertEqual(self.checks(asset)["MUSIC-KEPT"]["status"], "PASS", self.checks(asset)["MUSIC-KEPT"]["detail"])
        report = json.loads(asset.path("outputs", "audio.json").read_text(encoding="utf-8"))
        self.assertEqual((report["items"][0]["gain_db"], report["items"][0]["mode"]), (0.0, "level kept"))

    def test_a_changed_rest_fails(self):
        def quieter(source, path):
            subprocess.run([providers.get("ffmpeg")["path"], "-loglevel", "error", "-i", str(source), "-af", "volume=-0.5dB",
                            "-c:a", "pcm_f32le", str(path)], check=True)

        _, asset, _ = self.make(self.KEPT, take=quieter, tags="lute", start="1", end="2")
        self.assertEqual(self.checks(asset)["MUSIC-KEPT"]["status"], "FAIL")

    def test_a_mono_track_keeps_its_level(self):
        mono = self.dir / "mono.wav"
        subprocess.run([providers.get("ffmpeg")["path"], "-loglevel", "error", "-i", str(self.track), "-af", "pan=mono|c0=c0", str(mono)], check=True)
        _, asset, _ = self.make(self.KEPT, source=mono, tags="lute", start="1", end="2", format="wav")
        made = next(record for record in asset.manifest["artifacts"] if record["role"] == "audio")
        with wave.open(str(self.dir / "project" / made["path"])) as out, wave.open(str(mono)) as source:
            left = struct.unpack("<2000h", out.readframes(1000))[::2]
            self.assertLessEqual(max(abs(a - b) for a, b in zip(left, struct.unpack("<1000h", source.readframes(1000)))), 1)

    def test_one_channel_keeps_the_level_too(self):
        """FFmpeg's own way from two equal channels to one adds 3 dB."""
        _, asset, _ = self.make(self.KEPT, tags="lute", start="1", end="2", format="wav", channels="1", sample_rate="48000")
        kept = self.checks(asset)["MUSIC-KEPT"]
        self.assertEqual(kept["status"], "PASS", kept["detail"])
        made = next(record for record in asset.manifest["artifacts"] if record["role"] == "audio")
        with wave.open(str(self.dir / "project" / made["path"])) as out, wave.open(str(self.track)) as source:
            self.assertEqual(out.getnchannels(), 1)
            left = struct.unpack("<2000h", source.readframes(1000))[::2]
            self.assertLessEqual(max(abs(a - b) for a, b in zip(struct.unpack("<1000h", out.readframes(1000)), left)), 1)

    def test_any_number_of_channels_keeps_its_level(self):
        ffmpeg = providers.get("ffmpeg")["path"]
        for layout, count in (("mono", 1), ("stereo", 2), ("5.1", 6)):
            source = self.dir / f"{layout}.wav"
            subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i", "aevalsrc=" + "|".join(["0.2*sin(440*2*PI*t)"] * count)
                            + f":s=48000:d=1:c={layout}", "-c:a", "pcm_f32le", str(source)], check=True)
            for channels in (1, 2):
                with self.subTest(layout=layout, channels=channels):
                    made = self.dir / "made.wav"
                    audio.finish(ffmpeg, source, made, fmt="wav", loudness="keep", channels=channels, sample_rate=48000)
                    self.assertAlmostEqual(audio.measure(ffmpeg, made)["true_peak"], -13.98, delta=0.1)

    def test_the_kept_check_sees_a_louder_mono_file(self):
        """The check does not trust the mixer it checks."""
        with mock.patch.object(audio, "mix_to", side_effect=lambda _ffmpeg, _source, channels: [f"aformat=channel_layouts={'mono' if channels == 1 else 'stereo'}"]):
            _, asset, _ = self.make(self.KEPT, tags="lute", start="1", end="2", channels="1")
        self.assertEqual(self.checks(asset)["MUSIC-KEPT"]["status"], "FAIL")

    def test_a_loud_track_is_turned_down_whole(self):
        loud = write_wav(self.dir / "loud.wav", level=0.99)
        _, asset, _ = self.make(self.KEPT, source=loud, tags="lute", start="1", end="2")
        kept = self.checks(asset)["MUSIC-KEPT"]
        self.assertEqual(kept["status"], "PASS", kept["detail"])
        self.assertIn("the whole track turned -", kept["detail"])

    def test_a_loop_keeps_every_sample_at_its_ends(self):
        _, asset, _ = self.make({"kept": [[96000, 144000, 96000]], "used": [0, 3], "bars": 0, "seam_step": 0.01, "near_step": 0.02},
                                tags="lute", format="wav")
        self.assertEqual(self.sent[0]["task"], "loop", "nothing named: the track is closed into a loop")
        self.assertEqual({name: self.checks(asset)[name]["status"] for name in ("MUSIC-LOOP", "MUSIC-KEPT")},
                         {"MUSIC-LOOP": "PASS", "MUSIC-KEPT": "PASS"})
        made = next(record for record in asset.manifest["artifacts"] if record["role"] == "audio")
        with wave.open(str(self.dir / "project" / made["path"])) as out, wave.open(str(self.track)) as source:
            self.assertEqual(out.getnframes(), source.getnframes())
            first, last = out.readframes(200), None
            out.setpos(out.getnframes() - 200)
            last = out.readframes(200)
            source_first = source.readframes(200)
            source.setpos(source.getnframes() - 200)
            source_last = source.readframes(200)
        for got, want in ((first, source_first), (last, source_last)):
            pairs = zip(struct.unpack("<400h", got), struct.unpack("<400h", want))
            self.assertLessEqual(max(abs(a - b) for a, b in pairs), 1, "no fade at a loop's ends")

    def test_a_click_at_the_seam_warns(self):
        _, asset, _ = self.make({"kept": [], "used": [0, 3], "bars": 0, "seam_step": 0.9, "near_step": 0.02}, task="loop", tags="lute")
        self.assertEqual(self.checks(asset)["MUSIC-LOOP"]["status"], "WARNING")

    def test_a_tempo_too_slow_for_the_track_warns(self):
        _, asset, _ = self.make({"kept": [], "used": [0, 3], "bars": 0, "seam_step": 0.01, "near_step": 0.02}, task="loop", tags="lute", bpm="60")
        found = self.checks(asset)["MUSIC-LOOP"]
        self.assertEqual(found["status"], "WARNING")
        self.assertIn("60 bpm", found["detail"])

    def test_large_file_pointers_are_not_weights(self):
        folder = self.dir / "acestep-x"
        folder.mkdir()
        (folder / "model.safetensors").write_text("version https://git-lfs.github.com/spec/v1\n", encoding="utf-8")
        self.assertFalse(acestep._weights_in(folder))
        (folder / "model.safetensors").write_bytes(b"\0" * 64)
        self.assertTrue(acestep._weights_in(folder))

    def test_a_stretch_past_the_end_is_refused(self):
        for params in ({"start": "500"}, {"start": "500", "end": "510"}, {"start": "1", "end": "9"}, {"task": "extend", "start": "4"},
                       {"task": "lego", "tracks": "drums", "start": "7"}):
            with self.subTest(params), self.assertRaisesRegex(runner.RunFailed, "past the end of the track, which lasts 3.00 s"):
                self.make(tags="lute", **params)
        self.assertEqual(self.sent, [])

    def test_zero_is_a_strength(self):
        self.make(self.KEPT, tags="lute", start="1", end="2", strength="0", cfg="0")
        self.assertEqual((self.sent[0]["strength"], self.sent[0]["cfg"]), (0.0, 0.0))

    def test_mistakes_are_told_before_the_model_loads(self):
        for params, words in (({"task": "repaint", "tags": "lute"}, "start=15"), ({"tags": "lute", "start": "5", "end": "4"}, "after start"),
                              ({"task": "lego", "tags": "x", "tracks": "drums", "start": "8", "end": "2"}, "after start"),
                              ({"tags": "x", "tracks": "drums"}, "task=extract"), ({"tags": "x", "loudness": "abc"}, "loudness must be"),
                              ({"tags": "x", "start": "1", "strength": "7"}, "0 to 1"), ({"tags": "x", "time_signature": "5"}, "time_signature"),
                              ({"start": "1", "end": "2"}, "describe the music"), ({"task": "extract"}, "one instrument"),
                              ({"task": "lego", "tags": "x", "tracks": "drums,bass"}, "one instrument"),
                              ({"task": "complete", "tags": "x"}, "instruments to add"),
                              ({"task": "loop", "tags": "x", "extra": "[1]"}, "JSON object")):
            with self.subTest(params), self.assertRaisesRegex(recipes.RecipeError, words):
                self.make(**params)
        self.assertEqual(self.sent, [])

    def test_the_worker_error_reaches_the_job(self):
        with mock.patch.object(acestep, "problem", return_value=""), mock.patch.object(acestep, "models", return_value=[acestep.MODEL]), \
             mock.patch.object(acestep, "_worker", side_effect=acestep.AceStepError("ValueError: the source is silent")):
            with self.assertRaisesRegex(runner.RunFailed, "the source is silent"):
                self.execute("audio-music-edit", {"source": self.track}, {"task": "loop", "tags": "lute"})


@unittest.skipUnless(np, "numpy")
class MusicWorker(unittest.TestCase):
    """The arithmetic around the model: what stays, how loud the new part is, where a loop may be cut."""

    def setUp(self):
        self.worker = load_worker("acestep_worker")
        self.rate = self.worker.RATE
        self.noise = np.random.default_rng(1).normal(0, 0.1, (self.rate * 20, 2)).astype("float32")

    def test_splice_leaves_the_rest_alone(self):
        out = self.worker.splice(self.noise, np.zeros_like(self.noise), 5.0, 8.0)
        first, last = 5 * self.rate, 8 * self.rate
        self.assertTrue(np.array_equal(out[:first], self.noise[:first]))
        self.assertTrue(np.array_equal(out[last:], self.noise[last:]))
        self.assertEqual(float(np.abs(out[first + self.rate:last - self.rate]).max()), 0.0)

    def fake(self, answer):
        """The worker's own `make` with ACE-Step stood in for: `answer(source samples, params)` is what the model returns."""
        fields = ("task_type caption lyrics instrumental vocal_language bpm keyscale timesignature thinking use_cot_metas use_cot_caption "
                  "use_cot_language enable_normalization inference_steps shift guidance_scale reference_audio instruction src_audio "
                  "repainting_start repainting_end chunk_mask_mode repaint_mode repaint_strength audio_cover_strength duration").split()
        params = dataclasses.make_dataclass("GenerationParams", [(name, object, None) for name in fields])
        self.asked = []

        class Tensor:
            def __init__(self, samples):
                self.samples = samples

            detach = cpu = float = lambda self: self

            def numpy(self):
                return self.samples.T

        def generate(_handler, _llm, given, _config, save_dir=None):
            self.asked.append(given)
            samples, _rate = self.sounds.read(given.src_audio)
            return types.SimpleNamespace(success=True, audios=[{"tensor": Tensor(answer(samples, given)), "sample_rate": self.rate}])

        inference = types.SimpleNamespace(GenerationParams=params, GenerationConfig=lambda **_: None, generate_music=generate)
        files = {}
        self.sounds = types.SimpleNamespace(write=lambda path, samples, _rate, subtype=None: files.__setitem__(path, np.array(samples, "float32")),
                                            read=lambda path, **_: (files[path].copy(), self.rate))
        patch = mock.patch.dict(sys.modules, {"acestep": types.SimpleNamespace(), "acestep.inference": inference, "soundfile": self.sounds})
        patch.start()
        self.addCleanup(patch.stop)
        self.files = files

    def take(self, source, **request):
        handler = types.SimpleNamespace(generate_instruction=lambda *_: "")
        out = Path("take.wav")
        row = self.worker.make(handler, {"model": "acestep-v15-base", "match_level": False, **request}, source, 1, out)
        return self.files[str(out)], row

    def check_kept(self, made, source, row):
        for first, end, origin in row["kept"]:
            self.assertGreater(end, first)
            self.assertTrue(np.array_equal(made[first:end], source[origin:origin + end - first]))

    def test_extend_has_no_hole_where_it_goes_on(self):
        ones = np.full((self.rate * 5, 2), 0.5, "float32")
        self.fake(lambda _samples, given: np.full((round(given.repainting_end * self.rate), 2), 0.5, "float32"))
        made, row = self.take(ones, task="extend", start=5.0, seconds=3.0)
        self.assertEqual(len(made), 8 * self.rate)
        self.assertAlmostEqual(float(made[:-1000].min()), 0.5, places=3)
        self.assertEqual(float(np.abs(made[-1]).max()), 0.0, "the new end stops without a click")
        self.check_kept(made, ones, row)

    def test_repaint_to_the_end_and_from_the_start(self):
        self.fake(lambda samples, _given: np.zeros_like(samples))
        for start, end in ((0.0, 5.0), (15.0, 20.0), (5.0, 8.0)):
            with self.subTest(start=start):
                made, row = self.take(self.noise, task="repaint", start=start, end=end)
                self.assertEqual(len(made), len(self.noise))
                self.check_kept(made, self.noise, row)
                self.assertEqual(sum(b - a for a, b, _ in row["kept"]), len(self.noise) - round((end - start) * self.rate))

    def test_a_loop_is_whole_bars_of_the_source_with_a_new_seam(self):
        self.fake(lambda samples, _given: samples)
        source = self.noise[:round(19.7 * self.rate)]
        made, row = self.take(source, task="loop", bpm=100, seconds=4.0)
        self.assertEqual((row["bars"], len(made)), (8, round(19.2 * self.rate)))
        self.check_kept(made, source, row)
        self.assertEqual(sum(b - a for a, b, _ in row["kept"]), round(15.2 * self.rate))
        _made, row = self.take(source, task="loop", seconds=4.0)
        self.assertEqual(row["used"], [0.0, 19.7], "without a tempo nothing is cut, the last part of a second included")

    def test_a_strength_of_zero_reaches_the_model(self):
        self.fake(lambda samples, _given: samples)
        self.take(self.noise, task="repaint", start=1.0, end=2.0, strength=0.0)
        self.take(self.noise, task="cover", strength=0.0)
        self.assertEqual((self.asked[0].repaint_strength, self.asked[1].audio_cover_strength), (0.0, 0.0))

    def test_the_seam_is_not_its_own_measure(self):
        track = np.zeros((self.rate, 2), "float32")
        track[-10:] = 0.9
        track[-10:-1] = np.linspace(0, 0.9, 9, dtype="float32")[:, None]
        step, near = self.worker.seam(track)
        self.assertAlmostEqual(step, 0.9, places=4)
        self.assertLess(near, 0.2)

    def test_new_music_takes_the_level_around_it(self):
        made, gain = self.worker.at_level(self.noise * 2, self.noise, 5.0, 8.0)
        self.assertAlmostEqual(gain, -6.02, delta=0.2)
        self.assertAlmostEqual(float(np.abs(made).mean() / np.abs(self.noise).mean()), 1.0, delta=0.03)

    def test_a_loop_drops_the_fade(self):
        faded = self.noise.copy()
        faded[-4 * self.rate:] *= np.linspace(1, 0, 4 * self.rate, dtype="float32")[:, None] ** 2
        part, first, last = self.worker.without_fades(faded)
        self.assertEqual(first, 0.0)
        self.assertTrue(16.0 <= last <= 18.0, last)
        self.assertEqual(len(part), round(last * self.rate))
        with self.assertRaisesRegex(ValueError, "silent"):
            self.worker.without_fades(np.zeros_like(self.noise))


@unittest.skipUnless(shutil.which("git"), "git")
class Checkouts(Tmp):
    def repo(self) -> tuple[str, str]:
        folder = self.dir / "upstream"
        folder.mkdir()
        (folder / "proof.txt").write_text("one\n", encoding="utf-8")
        git = ["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        for args in (["init", "-q"], ["config", "uploadpack.allowAnySHA1InWant", "true"], ["add", "."], ["commit", "-q", "--no-verify", "-m", "one"]):
            subprocess.run([*git, *args], check=True, capture_output=True)
        commit = subprocess.run([*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        (folder / "proof.txt").write_text("two\n", encoding="utf-8")
        subprocess.run([*git, "commit", "-q", "--no-verify", "-am", "two"], check=True, capture_output=True)
        return folder.as_uri(), commit

    def test_the_pinned_commit_is_placed_and_kept(self):
        url, commit = self.repo()
        pin = checkouts.Checkout("thing", "Thing", "1", url, commit, "proof.txt", "MIT", 0.1, ())
        said = []
        folder = checkouts.place(pin, self.dir / "home", said.append)
        self.assertEqual((folder / "proof.txt").read_text(encoding="utf-8"), "one\n", "the pin, not the newest commit")
        self.assertFalse((folder / ".git").exists())
        self.assertFalse((self.dir / "home" / "fetching").exists())
        (folder / "kept").write_text("x", encoding="utf-8")
        said.clear()
        checkouts.place(pin, self.dir / "home", said.append)
        self.assertTrue((folder / "kept").is_file())
        self.assertEqual(said, [])

    def test_a_second_setup_waits_and_finds_the_work_done(self):
        order, inside = [], threading.Event()

        def first():
            with checkouts.one_setup(self.dir / "home" / "setup.lock", lambda _text: None):
                inside.set()
                time.sleep(0.4)
                order.append("first done")

        thread = threading.Thread(target=first)
        thread.start()
        self.assertTrue(inside.wait(30))
        said = []
        with checkouts.one_setup(self.dir / "home" / "setup.lock", said.append):
            order.append("second in")
        thread.join()
        self.assertEqual(order, ["first done", "second in"])
        self.assertEqual(len(said), 1)
        for tool in (motionbricks, acestep):  # both setups go through it
            with mock.patch.object(tool, "override", return_value=None), mock.patch.object(tool.audio, "_gpu_present", return_value=True), \
                 mock.patch.object(checkouts, "one_setup", side_effect=checkouts.CheckoutError("held")):
                self.assertEqual(tool.setup(log=said.append)["error"], "held")

    def test_a_full_card_is_no_broken_install(self):
        self.assertTrue(checkouts.card_full("CUDA out of memory. Tried to allocate 2 GiB"))
        self.assertFalse(checkouts.card_full("No module named 'torch'"))

    def test_a_commit_that_is_not_there_is_an_error(self):
        url, _ = self.repo()
        with self.assertRaises(checkouts.CheckoutError):
            checkouts.fetch(url, "0" * 40, self.dir / "x", lambda _text: None)

    def test_pins_are_whole_commits(self):
        for pin in (checkouts.GODOT_MCP, motionbricks.CHECKOUT, acestep.CHECKOUT):
            self.assertRegex(pin.commit, r"^[0-9a-f]{40}$")
        for _repo, revision, _files, _folder in acestep.WEIGHTS:
            self.assertRegex(revision, r"^[0-9a-f]{40}$")


class GodotMcpRoute(Tmp):
    """engines names the built commit when it is there, and says what is wrong with npm's release when it is not."""

    def route(self, built):
        with mock.patch.object(checkouts, "installed", return_value=built):
            provider = {"path": str(self.dir / "godot"), "details": {}}
            return engines.route("godot", provider), engines.snippets_for("godot", provider)

    def test_npm_release_carries_the_warning(self):
        route, snippets = self.route(None)
        self.assertEqual(route["command"], "npx")
        self.assertIn("tool-setup godot-mcp", route["warning"])
        self.assertIn("[mcp_servers.godot-mcp.env]", snippets["codex_toml"])

    def test_the_built_commit_runs_with_node_and_no_warning(self):
        built = self.dir / "with space" / "index.js"
        route, snippets = self.route(built)
        self.assertEqual((route["command"], route["args"]), ("node", [str(built)]))
        self.assertNotIn("warning", route)
        self.assertIn(f'"{built}"', snippets["claude_cli"])
        self.assertIn("-e ", snippets["claude_cli"])

    @unittest.skipUnless(os.name == "nt", "launchers with .cmd are a Windows matter")
    def test_a_launcher_is_resolved_to_the_program(self):
        real = self.dir / "Godot.exe"
        real.write_bytes(b"")
        shim = self.dir / "godot.cmd"
        shim.write_text(f"@echo ASSETFORGE_EXE={real}\n", encoding="utf-8")
        self.assertEqual(engines.real_godot(str(shim)), str(real))
        self.assertEqual(engines.real_godot(str(real)), str(real))


class AssetListOddities(unittest.TestCase):
    def route(self, **fields):
        return assetspec.route({"id": "ASSET-1", "name": fields.pop("name", "Thing"), "sections": {}, "fields": fields})

    def test_polycounts(self):
        for text, count in (("LOD0: 5000", 5000), ("12k tris", 12000), ("8,500", 8500), ("N/A (2D)", 0), ("0", 0), ("—", 0), ("none", 0),
                            ("3D, 2 LODs, 900", 900), ("N/A (128x128 px)", 0), ("2D sprite, 64px", 0), ("8 bones, 1200 tris", 1200),
                            ("512px texture, 900 tris", 900), ("128 x 128", 0), ("800-1200 tris", 1200), ("< 1,500 triangles", 1500),
                            ("LOD0 5k / LOD1 2k", 5000), ("5000 max", 5000), ("1.2M triangles", 1200000), ("2K texture", 0),
                            ("low-poly, 500 polygons", 500)):
            with self.subTest(text):
                self.assertEqual(assetspec.triangles(text), count)
        self.assertEqual(self.route(category="UI icon", polycount="N/A (2D)")["recipe"], "sprite-generate")
        self.assertEqual(self.route(category="VFX", polycount="N/A (128x128 px)")["recipe"], "sprite-generate")
        self.assertEqual(self.route(category="Texture", polycount="0", name="Seamless grass")["recipe"], "texture-generate")

    def test_headings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "LIST.md"
            path.write_text("## ASSET-001\n\n| Field | Value |\n|---|---|\n| Category | VFX |\n", encoding="utf-8")
            self.assertEqual([item["name"] for item in assetspec.read(path)], ["ASSET-001"])
            path.write_text("## TODO-1\n\n**Note:** call the plumber\n", encoding="utf-8")
            self.assertIsNone(assetspec.read(path))


SPEC = """# Frost tower assets

## ASSET-001 — Frost bolt impact

| Field | Value |
|-------|-------|
| Category | VFX |
| Dimensions | 256x256px, 4-frame sprite sheet |
| Format | PNG |
| Naming | vfx_frost_hit_01.png |

**Visual Description:**
A burst of ice.

**Generation Prompt:**
ice burst, "sharp" shards; $(calc) `x`, top light

**Status:** Needed

## ASSET-002 — Tower base

| Field | Value |
|-------|-------|
| Category | 3D |
| Polycount | <4.5k tris |

**Visual Description:**
A round stone tower.

**Status:** Needed

## ASSET-003 — Wall

| Field | Value |
|---|---|
| Category | Environment |
| Dimensions | 1024 px, seamless tile |

**Generation Prompt:** mossy stone wall

**Status:** Needed

## ASSET-004 — Battle theme

| Field | Value |
|---|---|
| Category | Audio |
| Format | OGG |

**Generation Prompt:** fast drums, brass

## ASSET-005 — Coin

| Field | Value |
|---|---|
| Category | Sprite |

**Generation Prompt:** a coin

**Status:** Done
"""


class AssetList(Tmp):
    """A studio's written asset list (claude-code-game-studios' /asset-spec and anything of that shape) becomes recipe runs."""

    def probe(self, text: str) -> dict:
        path = self.dir / "frost-assets.md"
        path.write_text(text, encoding="utf-8")
        done = run_cli(["probe", str(path), "--json"], self.dir)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def test_each_open_asset_gets_its_recipe(self):
        report = self.probe(SPEC)
        self.assertEqual((report["kind"], report["facts"]["assets"], report["facts"]["open"]), ("asset-list", 5, 4))
        self.assertEqual([row["recipe"] for row in report["recommend"]],
                         ["sprite-generate", "comfy-generate", "texture-generate", "audio-music"])
        self.assertEqual(report["recommend"][0]["set"]["name"], "vfx_frost_hit_01")
        self.assertIn("tris=4500", report["recommend"][1]["then"])
        for row in report["recommend"]:
            recipe = recipes.get(row["recipe"])
            self.assertLessEqual(set(row["set"]), set(recipe["params"]))

    def test_the_text_of_a_spec_never_enters_a_command(self):
        first = self.probe(SPEC)["recommend"][0]
        self.assertIn("$(calc)", first["set"]["prompt"])
        self.assertNotIn("calc", first["command"])

    def test_other_markdown_is_not_an_asset_list(self):
        self.assertEqual(self.probe("# Notes\n\n## Setup\n\ntext\n")["kind"], "unknown")


if __name__ == "__main__":
    unittest.main()
