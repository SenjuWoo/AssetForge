"""Regression tests for the 0.10.x core upgrade (exit codes, JSON errors,
input checks, validation of failed jobs, schemas, table sync, self-check)."""

import hashlib
import json
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from helpers import ROOT, make_glb, make_png, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import exporters, recipes, runner, store  # noqa: E402
from assetforge.store import Project  # noqa: E402

try:
    import jsonschema
except ImportError:
    jsonschema = None


def _rewrite_glb_json(path: Path, text: str) -> Path:
    data = path.read_bytes()
    length = struct.unpack("<I", data[12:16])[0]
    rest = data[20 + length:]
    chunk = text.encode("utf-8")
    while len(chunk) % 4:
        chunk += b" "
    total = 12 + 8 + len(chunk) + len(rest)
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(chunk), 0x4E4F534A) + chunk + rest)
    return path


def broken_glb(path: Path) -> Path:
    """A GLB that loads and inspects but fails GLB-016 (non-finite transform)."""
    make_glb(path)
    data = path.read_bytes()
    length = struct.unpack("<I", data[12:16])[0]
    doc = json.loads(data[20:20 + length])
    doc["nodes"][0]["translation"] = [0, 0, 0]
    text = json.dumps(doc).replace('"translation": [0, 0, 0]', '"translation": [1e400, 0, 0]')
    return _rewrite_glb_json(path, text)


def write_wav(path: Path, seconds: float = 0.3) -> Path:
    import math

    rate = 22050
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(rate)
        frames = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(int(rate * seconds)))
        fh.writeframes(frames)
    return path


class Temp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def project(self, name="Upgrade"):
        return Project.init(self.tmp / "project", name)


class FailedJobIsNotValid(Temp):
    """Item 1: a FAILED job's output must not validate PASS or export."""

    def test_failed_run_keeps_its_checks_and_blocks_export(self):
        project = self.project()
        recipe = recipes.get("glb-inspect", project)

        def failing(ctx):
            ctx.validation.append({"artifact": "m.glb", "id": "GLB-099", "status": "FAIL", "detail": "made up"})
            return {"status": "FAIL", "detail": "made up"}

        with mock.patch.dict(runner.HANDLERS, {"glb.validate": failing}):
            with self.assertRaises(runner.RunFailed):
                runner.execute(project, recipe, {"mesh": make_glb(self.tmp / "m.glb")}, {})
        asset = project.assets()[0]
        self.assertEqual(asset.manifest["status"], "FAILED")
        self.assertTrue(any(item["id"] == "GLB-099" for item in asset.manifest["validation"]))
        report = exporters.validate_asset(project, asset)
        self.assertEqual(report["status"], "FAIL")
        self.assertTrue(any(item["id"] == "ASSET-003" and item["status"] == "FAIL" for item in report["checks"]))
        with self.assertRaises(exporters.ExportError):
            exporters.export(project, asset, "generic")


class AtomicAssetFolder(Temp):
    """Item 2: two creators can never share one asset id."""

    def test_a_folder_that_appears_between_check_and_create_is_skipped(self):
        project = self.project()
        stamp = "2026-12-03T10:00:00+00:00"
        with mock.patch.object(store, "now_iso", return_value=stamp):
            first = project.create_asset("Race")
            real_exists = Path.exists
            # Pretend the existence check misses the folder another process just made.
            with mock.patch.object(Path, "exists", autospec=True,
                                   side_effect=lambda self, *a, **k: False if self == first.folder else real_exists(self, *a, **k)):
                second = project.create_asset("Race")
        self.assertNotEqual(first.id, second.id)


class InputNames(Temp):
    """Item 3: an undeclared input name is an error with a suggestion."""

    def test_misspelled_input_name_is_rejected_with_a_suggestion(self):
        project = self.project()
        image = make_png(self.tmp / "hero.png")
        palette = self.tmp / "pal.hex"
        palette.write_text("000000\nffffff\n", encoding="ascii")
        result = run_cli(["run", "pixel-art", "--input", str(image), "--input", f"pallete={palette}"], project.root)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("palette", result.stderr)
        self.assertFalse(any(project.assets_dir.iterdir()))

    def test_named_only_recipe_needs_a_name(self):
        project = self.project()
        image = make_png(self.tmp / "pic.png")
        result = run_cli(["run", "comfy-generate", "--input", str(image), "--set", "prompt=x", "--dry-run"], project.root)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("init=", result.stderr)

    def test_unnamed_main_input_with_a_named_extra(self):
        image = make_png(self.tmp / "hero.png")
        palette = self.tmp / "pal.hex"
        palette.write_text("000000\n", encoding="ascii")
        from assetforge import cli

        parsed = cli._parse_inputs([str(image), f"palette={palette}"], recipes.get("pixel-art"))
        self.assertEqual(set(parsed), {"image", "palette"})


class ValidationFailureExitCode(Temp):
    """Item 4: a FAIL outcome inside a run exits 5, not 6."""

    def test_structural_fail_in_a_run_is_exit_5_and_names_the_check(self):
        project = self.project()
        glb = broken_glb(self.tmp / "bad.glb")
        result = run_cli(["run", "glb-inspect", "--input", str(glb)], project.root)
        self.assertEqual(result.returncode, 5, result.stdout + result.stderr)
        self.assertIn("GLB-016", result.stderr)


class InputKinds(Temp):
    """Item 6: a file of the wrong kind is refused before anything is made."""

    def test_sound_for_an_image_recipe_is_a_usage_error(self):
        project = self.project()
        tone = write_wav(self.tmp / "tone.wav")
        result = run_cli(["run", "image-cutout", "--input", str(tone)], project.root)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn(".png", result.stderr)
        self.assertFalse(any(project.assets_dir.iterdir()))
        self.assertFalse(any(project.jobs_dir.iterdir()))


@unittest.skipUnless(jsonschema, "jsonschema is required")
class SchemasAcceptOwnOutput(Temp):
    """Item 7: the published schemas accept what AssetForge writes."""

    def schema(self, name):
        return json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))

    def test_validation_job_and_audio_export_records(self):
        project = self.project()
        empty = project.create_asset("Empty")
        report = exporters.validate_asset(project, empty)
        jsonschema.validate(report, self.schema("validation.schema.json"))

        job, asset, _ = runner.execute(project, recipes.get("glb-inspect", project), {"mesh": make_glb(self.tmp / "m.glb")}, {})
        jsonschema.validate(job.data, self.schema("job.schema.json"))
        jsonschema.validate(exporters.validate_asset(project, asset), self.schema("validation.schema.json"))

        sound = project.create_asset("Beep")
        wav = write_wav(sound.path("outputs", "beep.wav"))
        sound.add_artifact(wav, "audio", "beep")
        sound.manifest["status"] = "COMPLETE"
        sound.save()
        result = exporters.export(project, sound, "generic")
        record = json.loads((Path(result["out_dir"]) / "export.json").read_text(encoding="utf-8"))
        self.assertEqual(record["kind"], "audio")
        jsonschema.validate(record, self.schema("export.schema.json"))


class JsonErrors(Temp):
    """Item 8: with --json every error is one JSON object on stdout."""

    def error(self, result, code):
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["schema"], 1)
        self.assertEqual(payload["error"]["code"], code)
        # --json: the envelope is the whole answer; stderr stays empty.
        self.assertEqual(result.stderr, "")
        self.assertTrue(payload["fix"])
        self.assertTrue(payload["next"].startswith("assetforge "), payload["next"])
        return payload["error"]

    def test_unknown_recipe(self):
        project = self.project()
        error = self.error(run_cli(["run", "nope", "--json"], project.root), 2)
        self.assertEqual(error["kind"], "usage")

    def test_argparse_error_with_json(self):
        error = self.error(run_cli(["run", "--json"], self.tmp), 2)
        self.assertEqual(error["kind"], "usage")

    def test_init_json_and_init_on_a_file(self):
        target = self.tmp / "fresh"
        result = run_cli(["init", str(target), "--json"], self.tmp)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["root"], str(target.resolve()))
        self.assertEqual(payload["project"], "fresh")
        file = self.tmp / "afile.txt"
        file.write_text("x", encoding="ascii")
        self.error(run_cli(["init", str(file), "--json"], self.tmp), 2)

    def test_corrupt_project_file(self):
        root = self.tmp / "broken"
        root.mkdir()
        (root / "assetforge.json").write_text("{not json", encoding="utf-8")
        error = self.error(run_cli(["status", "--json"], root), 3)
        self.assertEqual(error["kind"], "not_found")
        # Item 9: commands that need no project still work beneath it.
        doctor = run_cli(["doctor", "--json"], root)
        report = json.loads(doctor.stdout)
        project_check = next(item for item in report["checks"] if item["id"] == "project")
        self.assertEqual(project_check["status"], "FAIL")
        self.assertIn("assetforge.json", project_check["detail"])
        self.assertEqual(run_cli(["recipes", "--json"], root).returncode, 0)

    def test_audio_and_video_ops_take_json(self):
        result = run_cli(["audio", "info", str(self.tmp / "missing.wav"), "--json"], self.tmp)
        self.assertIn(result.returncode, (3, 4))
        json.loads(result.stdout)


class DryRunExportWritesNothing(Temp):
    """Item 10: export --dry-run leaves the asset untouched."""

    def test_manifest_and_validation_file_unchanged(self):
        project = self.project()
        job, asset, _ = runner.execute(project, recipes.get("glb-inspect", project), {"mesh": make_glb(self.tmp / "m.glb")}, {})
        validation = asset.path("outputs", "validation.json")
        self.assertFalse(validation.exists())
        before = hashlib.sha256(asset.manifest_path.read_bytes()).hexdigest()
        exporters.export(project, asset, "godot", dry_run=True)
        self.assertEqual(hashlib.sha256(asset.manifest_path.read_bytes()).hexdigest(), before)
        self.assertFalse(validation.exists())


class BrokenProjectRecipe(Temp):
    """Item 13: one bad project recipe does not block the others."""

    def test_other_recipes_still_work(self):
        project = self.project()
        (project.root / "recipes" / "broken-one.json").write_text("{nope", encoding="utf-8")
        listed = run_cli(["recipes", "--json"], project.root)
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIsInstance(json.loads(listed.stdout), list)
        image = make_png(self.tmp / "a.png")
        dry = run_cli(["run", "image-prep", "--input", str(image), "--dry-run", "--json"], project.root)
        self.assertEqual(dry.returncode, 0, dry.stderr)
        broken = run_cli(["run", "broken-one"], project.root)
        self.assertEqual(broken.returncode, 2)
        self.assertIn("broken-one.json", broken.stderr)


class ProviderPreflight(Temp):
    """Item 5: a missing required provider stops the run before anything exists."""

    def test_nothing_is_created(self):
        from assetforge import providers

        project = self.project()
        real = providers.get
        missing = lambda pid, project=None: {"id": pid, "available": False, "reason": "not here"} if pid == "blender" else real(pid, project)  # noqa: E731
        with mock.patch("assetforge.runner.providers.get", side_effect=missing):
            with self.assertRaises(runner.ProviderMissing):
                runner.execute(project, recipes.get("blender-sample", project), {}, {})
        self.assertFalse(any(project.assets_dir.iterdir()))
        self.assertFalse(any(project.jobs_dir.iterdir()))


class ValidationReuse(Temp):
    """Item 17: export reuses a validation that still matches the files."""

    def test_reuse_and_invalidate(self):
        project = self.project()
        _, asset, _ = runner.execute(project, recipes.get("glb-inspect", project), {"mesh": make_glb(self.tmp / "m.glb")}, {})
        exporters.validate_asset(project, asset)
        with mock.patch.object(exporters, "validate_asset", side_effect=AssertionError("validated again")):
            exporters.export(project, asset, "generic", dry_run=True)
            exporters.export(project, asset, "generic")
        mesh = project.root / asset.manifest["primary"]["mesh"]
        mesh.write_bytes(mesh.read_bytes() + b"    ")
        with mock.patch.object(exporters, "validate_asset", side_effect=AssertionError("validated again")):
            with self.assertRaises(AssertionError):
                exporters.export(project, asset, "generic", dry_run=True)


class OggCodec(Temp):
    """Item 14: Godot and Minecraft need Ogg Vorbis, not Opus in an .ogg."""

    def test_opus_in_ogg_fails_for_godot(self):

        import subprocess

        from assetforge import audio, providers

        ffmpeg = providers.get("ffmpeg").get("path")
        if not ffmpeg or not audio.ffprobe_for(ffmpeg):
            self.skipTest("FFmpeg and ffprobe are required")
        project = self.project()
        sound = project.create_asset("Opus")
        target = sound.path("outputs", "beep.ogg")
        made = subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-i", str(write_wav(self.tmp / "b.wav")), "-c:a", "libopus", str(target)],
                              capture_output=True, text=True)
        if made.returncode != 0:
            self.skipTest(f"this FFmpeg cannot write Opus: {made.stderr[-200:]}")
        sound.add_artifact(target, "audio", "beep")
        sound.manifest["status"] = "COMPLETE"
        sound.save()
        plan = exporters.export(project, sound, "godot", dry_run=True)
        codec = [item for item in plan["checks"] if item["id"] == "AUDIO-CODEC"]
        self.assertEqual([item["status"] for item in codec], ["FAIL"])
        with self.assertRaises(exporters.ExportBlocked):
            exporters.export(project, sound, "godot")



class TablesInSync(unittest.TestCase):
    """Item 26: handlers, step names, the schema enum and provider table agree."""

    def test_tables(self):
        self.assertEqual(set(runner.HANDLERS), set(recipes.STEP_NAMES))
        schema = json.loads((ROOT / "schemas" / "recipe.schema.json").read_text(encoding="utf-8"))
        self.assertEqual(set(schema["properties"]["steps"]["items"]["enum"]), set(recipes.STEP_NAMES))
        self.assertLessEqual(set(runner.STEP_PROVIDERS), set(recipes.STEP_NAMES))


class SelfCheck(Temp):
    """Item 19: `assetforge verify`."""

    def test_quick_verify_passes_on_this_checkout(self):
        result = run_cli(["verify", "--quick", "--json"], self.tmp)
        self.assertEqual(result.returncode, 0, result.stdout[-3000:] + result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["mode"], "quick")
        self.assertEqual(payload["failures"], [])
        self.assertTrue(payload["checks"])

    def test_table_mismatch_and_broken_recipe_are_failures(self):
        from assetforge import selfcheck

        project = self.project()
        (project.root / "recipes" / "bad.json").write_text("{nope", encoding="utf-8")
        with mock.patch.dict(runner.HANDLERS, {"made.up": lambda ctx: {}}):
            payload = selfcheck.run(quick=True, project=project)
        causes = " ".join(item["cause"] for item in payload["failures"])
        self.assertIn("made.up", causes)
        self.assertTrue(any("bad.json" in str(item.get("file")) for item in payload["failures"]), payload["failures"])


if __name__ == "__main__":
    unittest.main()
