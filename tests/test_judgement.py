"""look, review, blender-script, project export profiles, open limits, the GPU queue message and the installer's
handling of a folder in use (0.31.0)."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

from helpers import ROOT, make_glb, make_png, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import audio, exporters, look, mcp, providers, recipes, review, runner  # noqa: E402
from assetforge.recipes import RecipeError  # noqa: E402
from assetforge.store import Job, Project  # noqa: E402

try:
    import PIL  # noqa: F401
    PIL_OK = True
except ImportError:
    PIL_OK = False

BLENDER = providers.get("blender").get("available")
FFMPEG = providers.get("ffmpeg").get("available")


class Tmp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.project = Project.init(self.dir / "project", "Judged")

    def judged_asset(self, check="THING-VISUAL"):
        """An asset with one GLB and one open look check, as a generating recipe leaves it."""
        asset = self.project.create_asset("thing", "mesh")
        glb = make_glb(asset.path("outputs", "thing.glb"))
        asset.add_artifact(glb, "mesh", "thing")
        asset.set_primary("mesh", glb)
        asset.manifest["validation"] = [{"artifact": "thing.glb", "id": check, "status": "NOT_TESTED", "detail": "open it"},
                                        {"artifact": "thing.glb", "id": "MEASURED", "status": "WARNING", "detail": "thin"}]
        asset.manifest["status"] = "COMPLETE"
        asset.save()
        return asset, glb


def status_of(report, check):
    return next(item["status"] for item in report["checks"] if item["id"] == check)


class ReviewTests(Tmp):
    def test_a_pass_answers_the_look_and_nothing_else(self):
        asset, _ = self.judged_asset()
        done = review.record(self.project, asset, "pass", "a model", "reads as a triangle")
        self.assertEqual([item["id"] for item in done["answered"]], ["THING-VISUAL"])
        report = exporters.validate_asset(self.project, self.project.asset(asset.id))
        self.assertEqual(status_of(report, "THING-VISUAL"), "PASS")
        self.assertEqual(status_of(report, "MEASURED"), "WARNING")
        kept = self.project.asset(asset.id).manifest["reviews"][0]
        self.assertEqual((kept["by"], kept["verdict"]), ("a model", "pass"))
        self.assertRegex(next(iter(kept["files"].values())), r"^[0-9a-f]{64}$")

    def test_a_changed_file_opens_the_check_again(self):
        asset, glb = self.judged_asset()
        review.record(self.project, asset, "pass", "me", "fine")
        make_glb(glb, node_name="Edited")
        report = exporters.validate_asset(self.project, self.project.asset(asset.id))
        self.assertEqual(status_of(report, "THING-VISUAL"), "NOT_TESTED")
        detail = next(item["detail"] for item in report["checks"] if item["id"] == "THING-VISUAL")
        self.assertIn("changed since", detail)
        self.assertEqual(len(review.open_checks(self.project.asset(asset.id))), 1)
        # Judged again, the newest verdict counts and the history keeps both.
        review.record(self.project, self.project.asset(asset.id), "pass", "me", "still fine")
        again = self.project.asset(asset.id)
        self.assertEqual(status_of(exporters.validate_asset(self.project, again), "THING-VISUAL"), "PASS")
        self.assertEqual(len(again.manifest["reviews"]), 2)

    def test_a_verdict_covers_every_file_that_was_shown(self):
        asset, _ = self.judged_asset()
        second = make_glb(asset.path("outputs", "second.glb"))
        third = make_glb(asset.path("outputs", "third.glb"))
        asset.add_artifact(second, "mesh", "second")
        asset.add_artifact(third, "mesh", "third")
        # third.glb has a check of its own, so the first verdict does not depend on it.
        asset.manifest["validation"].append({"artifact": "third.glb", "id": "THING-VISUAL", "status": "NOT_TESTED", "detail": "open it"})
        asset.save()
        review.record(self.project, asset, "pass", "me", "all three")
        judged = [sorted(Path(name).name for name in item["files"]) for item in self.project.asset(asset.id).manifest["reviews"]]
        self.assertEqual(judged, [["second.glb", "thing.glb"], ["second.glb", "third.glb"]])
        make_glb(second, node_name="Edited")
        self.assertIn("thing.glb", [check["artifact"] for check in review.open_checks(self.project.asset(asset.id))])

    def test_a_fail_blocks_export_until_a_new_verdict(self):
        asset, _ = self.judged_asset()
        review.record(self.project, asset, "fail", "me", "inside out")
        with self.assertRaises(Exception) as caught:
            exporters.export(self.project, self.project.asset(asset.id), "generic")
        self.assertIn("THING-VISUAL", str(caught.exception))
        review.record(self.project, self.project.asset(asset.id), "pass", "me", "fixed the camera, it was my view")
        self.assertTrue(exporters.export(self.project, self.project.asset(asset.id), "generic")["source"])

    def test_a_measurement_cannot_be_overruled(self):
        asset, _ = self.judged_asset()
        with self.assertRaisesRegex(review.ReviewError, "measure"):
            review.record(self.project, asset, "pass", "me", "looks thick to me", only=["measured"])
        with self.assertRaisesRegex(review.ReviewError, "no check NOPE"):
            review.record(self.project, asset, "pass", "me", "x", only=["NOPE"])
        for by, note in (("", "x"), ("me", " ")):
            with self.assertRaises(review.ReviewError):
                review.record(self.project, asset, "pass", by, note)
        with self.assertRaises(review.ReviewError):
            review.record(self.project, asset, "maybe", "me", "x")

    def test_cli_exit_codes(self):
        asset, _ = self.judged_asset()
        root = self.project.root
        base = ["review", asset.id, "--by", "me", "--note", "seen", "--json", "--verdict"]
        self.assertEqual(run_cli([*base, "fail"], root).returncode, 5)
        passed = run_cli([*base, "pass"], root)
        self.assertEqual(passed.returncode, 0, passed.stdout)
        self.assertEqual(run_cli(["review", "nothing-here", *base[2:], "pass"], root).returncode, 3)


@unittest.skipUnless(PIL_OK, "Pillow is not installed")
class LookTests(Tmp):
    def test_pictures_and_errors(self):
        done = run_cli(["look", str(make_png(self.dir / "p.png")), "--json"], self.project.root)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        shown = json.loads(done.stdout)["pictures"]
        self.assertTrue(shown and Path(shown[0]["path"]).is_file())
        self.assertFalse(list(self.dir.glob("*look*")), "pictures must not land beside the source")
        self.assertEqual(run_cli(["look", str(self.dir / "none.png"), "--json"], self.project.root).returncode, 3)
        (self.dir / "x.xyz").write_text("?", encoding="utf-8")
        self.assertIn(run_cli(["look", str(self.dir / "x.xyz"), "--json"], self.project.root).returncode, (2, 5, 6))

    def test_two_files_of_one_name_are_both_shown(self):
        from PIL import Image

        asset = self.project.create_asset("icons", "texture")
        for folder, colour in (("red", (255, 0, 0, 200)), ("blue", (0, 0, 255, 200))):
            path = asset.path("outputs", folder, "icon.png")
            path.parent.mkdir(parents=True)
            Image.new("RGBA", (64, 64), colour).save(path)
            asset.add_artifact(path, "image", folder)
        asset.save()
        shown = [picture["path"] for item in look.asset(self.project, asset)["looked"] for picture in item["pictures"]]
        self.assertEqual(len(set(shown)), 2)
        found = set()
        for path in shown:
            with Image.open(path) as picture:
                red, _green, blue = picture.convert("RGB").getpixel((3, 3))
            found.add("red" if red > blue else "blue")
        self.assertEqual(found, {"red", "blue"})

    def test_a_missing_file_is_called_missing_and_a_size_has_a_reason(self):
        gone = run_cli(["look", "nowhere/thing.glb", "--json"], self.project.root)
        self.assertEqual(gone.returncode, 3)
        self.assertIn("no such file", gone.stdout)
        self.assertEqual(run_cli(["look", "--last", "--size", "100000", "--json"], self.project.root).returncode, 2)

    @unittest.skipUnless(FFMPEG, "FFmpeg is not installed")
    def test_a_sound_becomes_a_picture(self):
        tone = self.dir / "tone.wav"
        with wave.open(str(tone), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(8000)
            out.writeframes(bytes(range(256)) * 60)
        pictures, facts = look.sound(self.project, tone, self.dir / "out", 512, "tone.wav")
        self.assertTrue(all(Path(item["path"]).is_file() for item in pictures))
        self.assertTrue(facts)

    @unittest.skipUnless(BLENDER, "Blender is not installed")
    def test_a_model_is_rendered_from_the_asked_views(self):
        asset, _ = self.judged_asset()
        done = run_cli(["look", asset.id, "--views", "q34,30:15,wire", "--size", "256", "--json"], self.project.root)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        data = json.loads(done.stdout)
        self.assertEqual(data["to_review"], ["THING-VISUAL"])
        from PIL import Image

        with Image.open(data["pictures"][0]["path"]) as sheet:
            colours = sheet.convert("RGB").getcolors(1 << 24)
        self.assertGreater(len(colours), 20, "the sheet is blank")
        bad = run_cli(["look", asset.id, "--views", "sideways", "--json"], self.project.root)
        self.assertEqual(bad.returncode, 2, bad.stdout)
        self.assertIn("sideways", bad.stdout)

    @unittest.skipUnless(BLENDER, "Blender is not installed")
    def test_a_mesh_without_a_material_shows_its_form(self):
        rows = ["solid s"]
        for z, y in ((0, 0), (1, 1)):  # two steps, lit differently from the front and the top
            for a, b, c in (((0, y, z), (2, y, z), (2, y, z + 1)), ((0, y, z), (2, y, z + 1), (0, y, z + 1)),
                            ((0, y, z + 1), (2, y, z + 1), (2, y + 1, z + 1)), ((0, y, z + 1), (2, y + 1, z + 1), (0, y + 1, z + 1))):
                rows += ["facet normal 0 0 0", "outer loop", *(f"vertex {p[0]} {p[1]} {p[2]}" for p in (a, b, c)), "endloop", "endfacet"]
        path = self.dir / "steps.stl"
        path.write_text("\n".join([*rows, "endsolid s"]), encoding="ascii")
        done = run_cli(["look", str(path), "--views", "q34", "--size", "300", "--out", str(self.dir / "out"), "--json"], self.project.root)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        from PIL import Image

        with Image.open(json.loads(done.stdout)["pictures"][0]["path"]) as sheet:
            pixels = sheet.convert("L").tobytes()
        self.assertLess(sum(value >= 250 for value in pixels) / len(pixels), 0.02, "blown out: no form can be judged")

    def test_a_plan_always_names_the_open_routes(self):
        for request in ("zzz qqq", "make a video of my character turning around", "a red sword"):
            answer = json.loads(run_cli(["plan", request], self.project.root).stdout)
            self.assertEqual([recipes.get(name)["id"] for name in answer["open"]], ["comfy-workflow", "blender-script"])
        answer = json.loads(run_cli(["plan", "make a short video clip from this picture"], self.project.root).stdout)
        self.assertIn("comfy-workflow", [match["id"] for match in answer["matches"]])

    def test_the_view_names_are_the_renderers_own(self):
        scripts = ROOT / "src" / "assetforge" / "data" / "blender"
        angles = {}  # both tables: look's ANGLES extends the clay kit's VIEWS; bpy cannot be imported here
        for file, table in (("claykit.py", "VIEWS"), ("look.py", "ANGLES")):
            found = re.search(table + r" = \{(.*?)\}$", (scripts / file).read_text(encoding="utf-8"), re.S | re.M)
            angles.update({name: (float(a), float(e)) for name, a, e in
                           re.findall(r'"(\w+)":\s*\((-?[\d.]+), (-?[\d.]+)\)', found.group(1))})
        self.assertEqual(angles, look.ANGLES)
        drawn = {view for name in look.VIEW_NAMES for _, view in look.expand(name)}
        self.assertEqual({view for view in drawn if ":" not in view}, {*angles, "closeup", "wire"})
        self.assertEqual([look.bad_view(v) for v in ("q34,-30:15,45.5:0", "q34, nope", "")], ["", "nope", ""])


class ScriptTests(Tmp):
    def script(self, text):
        path = self.dir / "made.py"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_switched_off_or_badly_called_it_never_starts(self):
        recipe = recipes.get("blender-script")
        with mock.patch.dict(os.environ, {"ASSETFORGE_ALLOW_SCRIPTS": "0"}):
            with self.assertRaisesRegex(RecipeError, "ASSETFORGE_ALLOW_SCRIPTS"):
                runner._check_params(recipe, {})
        for args in ("[1]", "{"):
            with self.assertRaises(RecipeError):
                runner._check_params(recipe, {"args": args})

    def test_a_recipe_file_cannot_carry_a_script(self):
        # The step reads its code only from the caller's own --input, never from a parameter or the recipe.
        self.assertEqual({k: recipes.get("blender-script")["input"][k] for k in ("name", "required")}, {"name": "script", "required": True})
        self.assertNotIn("script", recipes.get("blender-script")["params"])

    @unittest.skipUnless(BLENDER, "Blender is not installed")
    def test_a_script_makes_a_checked_asset_and_its_error_names_its_line(self):
        good = self.script("import bpy\nbpy.ops.mesh.primitive_cone_add(vertices=AF.params['n'])\nAF.report['made'] = AF.params['n']\n")
        done = run_cli(["run", "blender-script", "--input", good, "--set", 'args={"n": 7}', "--json"], self.project.root)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        asset = self.project.asset(Job.latest(self.project).data["asset"])
        self.assertTrue(asset.manifest["primary"]["mesh"].endswith(".glb"))
        self.assertIn("SCRIPT-VISUAL", [check["id"] for check in review.open_checks(asset)])
        bad = run_cli(["run", "blender-script", "--input", self.script("a = 1\nb = a / 0\n"), "--json"], self.project.root)
        self.assertEqual(bad.returncode, 6, bad.stdout)
        self.assertIn("ZeroDivisionError", bad.stdout)
        self.assertIn("line 2", bad.stdout)


    @unittest.skipUnless(BLENDER, "Blender is not installed")
    def test_a_script_keeps_its_own_files_and_a_blend_opens_with_factory_settings(self):
        code = ("import bpy, json\n"
                "bpy.ops.wm.save_as_mainfile(filepath=AF.path('cube.blend')) if not AF.source else None\n"
                "json.dump({'factory': bpy.app.factory_startup}, open(AF.path('script.json'), 'w'))\n"
                "AF.role('script.json', 'data')\n"
                "bpy.ops.mesh.primitive_cube_add()\n")
        first = run_cli(["run", "blender-script", "--input", self.script(code), "--json"], self.project.root)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        blend = self.project.asset(Job.latest(self.project).data["asset"]).path("outputs", "cube.blend")
        again = run_cli(["run", "blender-script", "--input", self.script(code), "--input", f"model={blend}", "--json"], self.project.root)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        asset = self.project.asset(Job.latest(self.project).data["asset"])
        self.assertEqual(json.loads(asset.path("outputs", "script.json").read_text(encoding="utf-8")), {"factory": True})
        roles = {Path(item["path"]).name: item["role"] for item in asset.manifest["artifacts"]}
        self.assertEqual((roles["script.json"], roles["assetforge-script.json"]), ("data", "report"))


@unittest.skipUnless(PIL_OK, "Pillow is not installed")
class McpProjectFolder(Tmp):
    def test_a_new_folder_becomes_a_project_and_a_typo_does_not(self):
        folder, problem = mcp._project_dir({"project": str(self.dir / "new")}, create=True)
        self.assertIsNone(problem, problem)
        self.assertTrue((folder / "assetforge.json").is_file())
        for create, path in ((True, self.dir / "no" / "such" / "place"), (False, self.dir / "missing")):
            _, problem = mcp._project_dir({"project": str(path)}, create=create)
            self.assertIn("no such folder", problem["error"])
            self.assertFalse(path.exists())


class McpTests(Tmp):
    def exchange(self, *calls):
        lines = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}]
        lines += [{"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": f"assetforge_{name}", "arguments": args}}
                  for i, (name, args) in enumerate(calls, 1)]
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), ASSETFORGE_PROJECT=str(self.project.root))
        done = subprocess.run([sys.executable, "-m", "assetforge", "mcp"], input="".join(json.dumps(x) + "\n" for x in lines),
                              capture_output=True, text=True, encoding="utf-8", env=env, cwd=self.dir, timeout=150)
        return {item["id"]: item["result"] for item in map(json.loads, done.stdout.splitlines()) if "result" in item}

    def test_look_returns_the_picture_and_scripts_have_their_own_tool(self):
        picture = str(make_png(self.dir / "p.png"))
        code = self.dir / "x.py"
        code.write_text("pass\n", encoding="utf-8")
        got = self.exchange(("look", {"target": picture}),
                            ("run_recipe", {"recipe": "blender-script", "inputs": [str(code)]}))
        shown = [item for item in got[1]["content"] if item["type"] == "image"]
        self.assertEqual(shown[0]["mimeType"], "image/png")
        self.assertGreater(len(shown[0]["data"]), 100)
        self.assertTrue(got[2]["isError"])
        self.assertIn("assetforge_blender_script", json.dumps(got[2]))

    def test_a_note_may_start_with_a_dash_and_odd_numbers_fall_back(self):
        asset, _ = self.judged_asset()
        got = self.exchange(("review", {"target": asset.id, "verdict": "pass", "by": "me", "note": "-ok, a triangle"}),
                            ("look", {"target": str(make_png(self.dir / "p.png")), "max_mb": "abc"}),
                            ("job", {"wait_s": "inf"}))
        self.assertFalse(got[1].get("isError"), got[1])
        self.assertTrue([item for item in got[2]["content"] if item["type"] == "image"])
        self.assertNotIn("OverflowError", json.dumps(got[3]))

    def test_the_script_tool_is_marked_as_able_to_change_things(self):
        tool = mcp.TOOLS["blender_script"][1]
        self.assertTrue(tool["annotations"]["destructiveHint"])
        self.assertFalse(tool["annotations"].get("readOnlyHint", False))


class ProjectProfileTests(Tmp):
    def write(self, name, data):
        folder = self.project.root / "profiles"
        folder.mkdir(exist_ok=True)
        (folder / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")

    def test_a_project_adds_and_extends_targets(self):
        self.write("myengine", {"extends": "godot", "title": "My engine"})
        self.assertIn("myengine", exporters.profile_ids(self.project))
        self.assertNotIn("myengine", exporters.profile_ids(None))
        base, mine = exporters.load_profile("godot"), exporters.load_profile("myengine", self.project)
        self.assertEqual(mine["title"], "My engine")
        self.assertEqual({k: v for k, v in mine.items() if k not in ("id", "title", "extends")},
                         {k: v for k, v in base.items() if k not in ("id", "title", "extends")})
        asset, _ = self.judged_asset()
        done = run_cli(["export", asset.id, "--target", "myengine", "--json"], self.project.root)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(run_cli(["export", asset.id, "--target", "nowhere", "--json"], self.project.root).returncode, 2)

    def test_a_projects_own_triangle_budget_counts_on_every_base(self):
        asset, _ = self.judged_asset()
        for base in ("roblox", "godot"):
            self.write("tight", {"extends": base, "budgets": {"triangles": 0.5}})
            done = run_cli(["export", asset.id, "--target", "tight", "--dry-run", "--json"], self.project.root)
            self.assertEqual(done.returncode, 5, f"{base}: {done.stdout}")

    def test_brief_probe_and_plan_agree_with_export_on_the_names(self):
        self.write("MyGame", {"extends": "roblox"})
        self.write("own", {"extends": "godot"})
        self.write("has space", {"extends": "roblox"})
        asset, glb = self.judged_asset()
        root = self.project.root
        targets = json.loads(run_cli(["brief", "--json"], root).stdout)["targets"]
        self.assertEqual(targets, exporters.profile_ids(self.project))
        self.assertIn("MyGame", targets)
        self.assertNotIn("has space", targets)
        self.assertEqual(run_cli(["export", asset.id, "--target", "MyGame", "--dry-run", "--json"], root).returncode, 0)
        fits = json.loads(run_cli(["probe", str(glb), "--json"], root).stdout)["facts"]["budget_fit"]
        self.assertEqual([row["target"] for row in fits], targets)
        self.assertNotIn("finish", json.loads(run_cli(["plan", "make my downtown sword"], root).stdout))
        self.assertIn("--target godot ", json.loads(run_cli(["plan", "a sword for Godot4."], root).stdout)["finish"][0])
        self.write("Roblox", {"extends": "roblox", "title": "Ours"})
        targets = json.loads(run_cli(["brief", "--json"], root).stdout)["targets"]
        self.assertEqual(targets, exporters.profile_ids(self.project))
        self.assertEqual([name for name in targets if name.lower() == "roblox"], ["Roblox"])

    def test_a_malformed_profile_is_refused_before_anything_is_written(self):
        asset, _ = self.judged_asset()
        for wrong in ({"notes": [1]}, {"audio": 5}, {"audio": {"formats": 5}}, {"budgets": {"triangles": "abc"}},
                      {"budgets": []}, {"format": "stl"}, {"audio": {"max_seconds": "long"}}):
            self.write("bad", {"extends": "roblox", **wrong})
            done = run_cli(["export", asset.id, "--target", "bad", "--json"], self.project.root)
            self.assertEqual(done.returncode, 2, f"{wrong}: {done.stdout}")
            self.assertFalse(list(self.project.root.glob("exports/bad*")) + list(self.project.root.glob("assets/*/exports/bad*")), wrong)

    def test_a_loop_of_extends_is_an_error_not_a_hang(self):
        self.write("a", {"extends": "b"})
        self.write("b", {"extends": "a"})
        with self.assertRaises(Exception) as caught:
            exporters.load_profile("a", self.project)
        self.assertNotIsInstance(caught.exception, RecursionError)


class GpuQueueTests(Tmp):
    def test_the_lock_path_can_be_chosen_and_the_queue_names_its_holder(self):
        lock = self.dir / "card2.lock"
        said, inside, leave = [], threading.Event(), threading.Event()

        def hold():
            with audio.gpu_lock(wait=5):
                inside.set()
                leave.wait(20)

        with mock.patch.dict(os.environ, {"ASSETFORGE_GPU_LOCK": str(lock), "ASSETFORGE_JSON": "1"}), \
                mock.patch.object(audio, "gpu_job", "comfy-3d job abc"), mock.patch.object(audio, "on_gpu_wait", said.append):
            self.assertEqual(audio.gpu_lock_path(), lock)
            holder = threading.Thread(target=hold)
            holder.start()
            try:
                self.assertTrue(inside.wait(10))
                self.assertIn("comfy-3d job abc", audio.gpu_holder())
                with self.assertRaisesRegex(audio.AudioError, "comfy-3d job abc"):
                    with audio.gpu_lock(wait=0):
                        pass
                timer = threading.Timer(0.5, leave.set)
                timer.start()
                with audio.gpu_lock(wait=30):
                    pass
            finally:
                leave.set()
                holder.join(20)
        self.assertIn("queued for the GPU behind comfy-3d job abc", said[0])
        self.assertEqual(said[-1], "")
        self.assertEqual(audio.gpu_holder(lock), "")


class OpenLimits(unittest.TestCase):
    """No list of models or sizes in this project decides what a newer model may ask for."""

    def test_model_choices_are_not_fixed_in_recipes(self):
        for recipe, param in (("audio-music", "variant"), ("comfy-3d", "variant"), ("motion-generate", "model")):
            spec = recipes.get(recipe)["params"][param]
            self.assertNotIn("choices", spec, f"{recipe}.{param}")
        self.assertEqual(recipes.get("audio-music")["params"]["variant"]["default"], "")

    @unittest.skipUnless(PIL_OK, "Pillow is not installed")
    def test_image_memory_is_a_setting(self):
        from assetforge import images

        with mock.patch.dict(os.environ, {"ASSETFORGE_IMAGE_MEMORY_GB": "12"}):
            self.assertEqual(images.memory_budget(), 12 * 1024 ** 3)
        with mock.patch.dict(os.environ, {"ASSETFORGE_IMAGE_MEMORY_GB": "inf"}):
            self.assertEqual(images.memory_budget(), float("inf"))
        for wrong in ("lots", "nan", "-1"):
            with mock.patch.dict(os.environ, {"ASSETFORGE_IMAGE_MEMORY_GB": wrong}):
                with self.assertRaisesRegex(images.ImageError, "ASSETFORGE_IMAGE_MEMORY_GB"):
                    images.memory_budget()

    def test_words_about_limits_follow_the_code(self):
        texts = {path.name: path.read_text(encoding="utf-8") for folder, kind in (("docs", "*.md"), ("src/assetforge/data/recipes", "*.json"))
                 for path in (ROOT / folder).glob(kind)}
        for name, text in texts.items():
            for stale in ("-60..150", "30..300", "30-300", "10..400", "at most 8192", "up to 4096 images", "facings (1, 4, 8 or 16", "/10**", "quality bar"):
                self.assertNotIn(stale, text.lower() if stale == "quality bar" else text, name)

    def test_a_workflow_without_a_name_is_refused_before_a_job(self):
        with self.assertRaisesRegex(RecipeError, "name a workflow"):
            runner._check_params(recipes.get("comfy-workflow"), {}, {})
        runner._check_params(recipes.get("comfy-workflow"), {}, {"graph": Path("x.json")})


@unittest.skipUnless(os.name == "nt" and shutil.which("powershell"), "Windows PowerShell only")
class InstallerInUse(Tmp):
    def test_an_environment_in_use_is_moved_aside_not_fatal(self):
        text = (ROOT / "Install.ps1").read_text(encoding="utf-8")
        functions = re.search(r"^function Remove-Environment.*?^}\r?\n.*?^function Remove-OldEnvironments.*?^}", text, re.S | re.M).group(0)
        old = self.dir / ".venv.prev"
        old.mkdir()
        program = old / "sleeper.exe"
        shutil.copyfile(shutil.which("ping"), program)
        running = subprocess.Popen([str(program), "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL, cwd=self.dir)
        script = self.dir / "try.ps1"
        script.write_text(f"$ErrorActionPreference = 'Stop'\n$Root = '{self.dir}'\n{functions}\n"
                          "Remove-Environment (Join-Path $Root '.venv.prev')\nRemove-OldEnvironments\n", encoding="utf-8-sig")
        command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]
        try:
            time.sleep(0.5)
            self.assertIsNone(running.poll(), "the stand-in program must be running")
            first = subprocess.run(command, capture_output=True, text=True, timeout=60)
        finally:
            running.kill()
            running.wait(10)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertFalse(old.exists())
        self.assertIn("next install removes it", first.stdout)
        self.assertTrue(list(self.dir.glob(".venv.old-*")))
        second = subprocess.run(command, capture_output=True, text=True, timeout=60)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(list(self.dir.glob(".venv.old-*")), [])


if __name__ == "__main__":
    unittest.main()
