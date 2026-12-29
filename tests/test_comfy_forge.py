"""What AssetForge asks of comfy-forge: optional `generate` arguments checked
against the installed script, image to 3D through `TOOLS/model3d.py`, and the
comfy-3d recipe built on it. comfy-forge itself is a stand-in here."""

import contextlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT, make_glb, make_png

sys.path.insert(0, str(ROOT / "src"))

from assetforge import adapters, exporters, lattice, providers, recipes, runner  # noqa: E402
from assetforge.runner import ProviderMissing  # noqa: E402
from assetforge.store import Job, Project  # noqa: E402

OLD_PARAMS = '''[CmdletBinding()]
param(
  [Parameter(Position = 0)]
  [string]$Verb = 'status',
  [string]$Preset = 'x',
  [string]$Prompt = 'y',
  [int]$Steps = 0,
  [double]$Cfg = 0,
  [int]$Port = 0
)
$ErrorActionPreference = 'Stop'
[string]$Negative = 'not a parameter: it is below the block'
'''
NEW_PARAMS = OLD_PARAMS.replace("  [int]$Port = 0\n", '''  [string]$Negative = '',
  [string]$InitImage = '',
  [double]$Creativity = -1,
  [string[]]$Lora = @(),
  [switch]$Transparent,
  [switch]$Tileable,
  [double]$Upscale = 0,
  [int]$Port = 0
''')

# Stands in for comfy-forge's TOOLS/model3d.py generate: same arguments, same
# closing JSON line, and a real GLB copied into the folder it was given.
STUB_MODEL3D = r'''
import argparse, json, os, shutil, sys
parser = argparse.ArgumentParser()
sub = parser.add_subparsers(dest="verb")
g = sub.add_parser("generate")
g.add_argument("--variant"); g.add_argument("--image"); g.add_argument("--url"); g.add_argument("--no-start", action="store_true")
g.add_argument("--out"); g.add_argument("--timeout"); g.add_argument("--name", default="model"); g.add_argument("--seed")
v = sub.add_parser("variants"); v.add_argument("--json", action="store_true")
args = parser.parse_args()
if args.verb == "variants":
    print(json.dumps({"next-model": {"title": "newer than AssetForge"}, "pixal3d": {"title": "t"}}))
    sys.exit(0)
args.variant = args.variant or "next-model"  # the tool's own default
mode = os.environ.get("STUB_MODE", "ok")
print(f"..   variant {args.variant} seed {args.seed} url {args.url} no_start {args.no_start}")
if mode == "fail":
    print("FAIL missing model file pixal3d_int8_convrot.safetensors (Install-3DModels.ps1 -Set pixal3d)")
    sys.exit(1)
if mode == "nojson":
    print("ok   rendered")
    sys.exit(0)
folder = os.environ["STUB_ELSEWHERE"] if mode == "outside" else args.out
os.makedirs(folder, exist_ok=True)
model = os.path.join(folder, args.name + ".glb")
shutil.copyfile(os.environ["STUB_GLB"], model)
with open(os.path.join(args.out, "args.json"), "w", encoding="utf-8") as fh:
    json.dump(vars(args), fh)
print("ok   rendered    in 1s")
print(json.dumps({"variant": args.variant, "name": args.name, "files": [model], "model": model, "splat": None,
                  "game_ready": None, "triangles": 699878, "image": args.image}))
'''


# Stands in for comfy-forge's TOOLS/workflow.py run: writes one file per suffix in STUB_FILES, each with its sidecar.
STUB_WORKFLOW = r'''
import argparse, json, os, shutil, sys
parser = argparse.ArgumentParser()
run = parser.add_subparsers(dest="verb").add_parser("run")
run.add_argument("workflow"); run.add_argument("--set", action="append", default=[]); run.add_argument("--input", nargs="+", default=[])
run.add_argument("--no-start", action="store_true"); run.add_argument("--json", action="store_true")
for name in ("prompt", "url", "out", "count", "timeout", "seed", "name"):
    run.add_argument("--" + name)
args = parser.parse_args()
if args.workflow == "nope":
    print("FAIL no template nope; closest: image_z")
    sys.exit(1)
files = []
for suffix in filter(None, os.environ["STUB_FILES"].split(",")):
    path = os.path.join(os.environ.get("STUB_ELSEWHERE") or args.out, args.name + suffix)
    shutil.copyfile(os.environ["STUB_" + suffix[1:].upper()], path)
    open(path + ".json", "w").write("{}")
    files.append(path)
print("ok   queued")
print(json.dumps({"ok": True, "workflow": args.workflow, "files": files, "texts": ["a red axe"] if args.prompt == "say" else [],
                  "seeds": [7], "prompt_ids": ["x"], "warnings": [json.dumps(vars(args))]}))
'''


def forge(folder: Path, params: str = NEW_PARAMS, model3d: bool = True) -> Path:
    root = folder / "comfy-forge"
    (root / "TOOLS").mkdir(parents=True, exist_ok=True)
    (root / "presets").mkdir(exist_ok=True)
    (root / "presets" / "presets.json").write_text("{}", encoding="utf-8")
    (root / "TOOLS" / "image-stack.ps1").write_text(params, encoding="utf-8")
    if model3d:
        (root / "TOOLS" / "model3d.py").write_text(STUB_MODEL3D, encoding="utf-8")
    return root


class GenerateOptionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def command(self, root, params, init_image=None):
        with mock.patch("assetforge.adapters.shutil.which", return_value="powershell"), \
             mock.patch("assetforge.adapters.run", return_value={"returncode": 0, "stdout": "", "stderr": ""}) as run:
            result = adapters.comfykit_generate(root, {"prompt": "x", **params}, self.dir / "out", init_image=init_image)
            return run.call_args[0][0], result

    def refused(self, root, params, init_image=None):
        with mock.patch("assetforge.adapters.shutil.which", return_value="powershell"), \
             mock.patch("assetforge.adapters.run") as run:
            with self.assertRaises(adapters.AdapterError) as caught:
                adapters.comfykit_generate(root, {"prompt": "x", **params}, self.dir / "out", init_image=init_image)
            run.assert_not_called()
        return str(caught.exception)

    def test_only_the_declared_parameters_are_read(self):
        old, new = forge(self.dir / "old", OLD_PARAMS), forge(self.dir / "new")
        self.assertEqual(adapters.comfy_generate_flags(old), {"Verb", "Preset", "Prompt", "Steps", "Cfg", "Port"})
        self.assertLessEqual({"Negative", "InitImage", "Creativity", "Lora", "Transparent", "Tileable", "Upscale"},
                             adapters.comfy_generate_flags(new))
        self.assertEqual(adapters.comfy_generate_flags(self.dir / "nowhere"), set())

    def test_options_are_passed_to_a_comfy_forge_that_has_them(self):
        root = forge(self.dir)
        picture = make_png(self.dir / "guide.png")
        command, result = self.command(root, {"negative": "blurry, text", "creativity": "0.45", "lora": "ink:0.8,grain",
                                              "transparent": True, "upscale": "1.5", "seamless": True}, init_image=picture)
        for flag, value in (("-Negative", "blurry, text"), ("-InitImage", str(picture)), ("-Creativity", "0.45"),
                            ("-Lora", "ink:0.8,grain"), ("-Upscale", "1.5")):
            self.assertEqual(command[command.index(flag) + 1], value)
        self.assertIn("-Transparent", command)
        self.assertIn("-Tileable", command)
        self.assertTrue(result["seamless"])

    def test_an_older_comfy_forge_is_told_what_it_lacks_before_anything_runs(self):
        root = forge(self.dir, OLD_PARAMS)
        message = self.refused(root, {"negative": "blurry", "transparent": True})
        self.assertIn("-Negative", message)
        self.assertIn("-Transparent", message)
        self.assertIn("0.11.0", message)

    def test_seamless_is_asked_for_only_when_set(self):
        old, new = forge(self.dir / "old", OLD_PARAMS), forge(self.dir / "new")
        command, result = self.command(new, {"seamless": False})
        self.assertNotIn("-Tileable", command)
        self.assertFalse(result["seamless"])
        command, result = self.command(new, {"seamless": True})
        self.assertIn("-Tileable", command)
        self.assertIn("-Tileable", self.refused(old, {"seamless": True}))

    def test_plain_renders_never_read_the_script(self):
        with mock.patch("assetforge.adapters.comfy_generate_flags") as probe:
            command, _ = self.command(self.dir / "nowhere", {"seamless": False, "transparent": False, "negative": ""})
            probe.assert_not_called()
        self.assertNotIn("-Negative", command)

    def test_bad_values_are_refused(self):
        root = forge(self.dir)
        picture = make_png(self.dir / "guide.png")
        self.assertIn("init", self.refused(root, {"creativity": "0.5"}))
        self.assertIn("creativity", self.refused(root, {"creativity": "2"}, init_image=picture))
        self.assertIn("creativity", self.refused(root, {"creativity": "lots"}, init_image=picture))
        self.assertIn("upscale", self.refused(root, {"upscale": "0.5"}))


class Model3dAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.root = forge(self.dir)
        self.glb = make_glb(self.dir / "sculpt.glb")
        self.picture = make_png(self.dir / "axe.png")
        self.env = {"STUB_GLB": str(self.glb), "STUB_ELSEWHERE": str(self.dir / "elsewhere")}

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, mode="ok", **options):
        with mock.patch.dict(os.environ, {**self.env, "STUB_MODE": mode}):
            return adapters.comfy_model3d(self.root, "http://127.0.0.1:8188", self.picture, self.dir / "out", **options)

    def test_the_model_comes_back_from_the_assigned_folder(self):
        result = self.call(name="rune-axe", seed=7, variant="pixal3d-multi")
        self.assertEqual(result["model"], self.dir / "out" / "rune-axe.glb")
        self.assertEqual(result["triangles"], 699878)
        sent = json.loads((self.dir / "out" / "args.json").read_text(encoding="utf-8"))
        self.assertEqual((sent["variant"], sent["seed"], sent["url"], sent["no_start"]), ("pixal3d-multi", "7", "http://127.0.0.1:8188", True))
        self.assertEqual(sent["image"], str(self.picture))

    def test_the_tools_own_reason_is_passed_on(self):
        with self.assertRaises(adapters.AdapterError) as caught:
            self.call("fail")
        self.assertIn("pixal3d_int8_convrot.safetensors", str(caught.exception))

    def test_success_without_a_result_line_is_refused(self):
        with self.assertRaises(adapters.AdapterError) as caught:
            self.call("nojson")
        self.assertIn("no result line", str(caught.exception))

    def test_a_model_written_elsewhere_is_refused(self):
        with self.assertRaises(adapters.AdapterError) as caught:
            self.call("outside")
        self.assertIn("not in the assigned folder", str(caught.exception))

    def test_variants_are_the_installed_tools_own(self):
        root = forge(self.dir / "asked")
        self.assertEqual(adapters.check_variant(root, "model3d", "next-model"), "next-model")
        self.assertEqual(adapters.check_variant(root, "model3d", ""), "")
        with self.assertRaisesRegex(adapters.AdapterError, "it has next-model, pixal3d"):
            adapters.check_variant(root, "model3d", "gone")
        # A release that cannot list them decides for itself when it runs.
        self.assertEqual(adapters.check_variant(self.dir / "nowhere", "model3d", "x"), "x")


class Comfy3dRecipeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.project = Project.init(self.dir / "project", "3D Test")
        self.glb = make_glb(self.dir / "sculpt.glb")
        self.picture = make_png(self.dir / "axe.png")
        self.env = {"STUB_GLB": str(self.glb), "STUB_ELSEWHERE": str(self.dir / "elsewhere"), "STUB_MODE": "ok"}

    def tearDown(self):
        self.tmp.cleanup()

    def run_recipe(self, root, **overrides):
        recipe = recipes.get("comfy-3d", self.project)
        params = recipes.resolve_params(recipe, {key: str(value) for key, value in overrides.items()})
        fake = {
            "comfy-forge": {"id": "comfy-forge", "available": True, "version": "0.11.0", "path": str(root), "details": {"presets": 1}},
            "blender": {"id": "blender", "available": True, "version": "9.9", "path": "blender"},
        }
        real_get = providers.get

        def collapse(provider, source, target, tris, texture, timeout=900, animations=True, **_more):
            shutil.copyfile(source, target)
            return {"report": {"textures": []}}

        with mock.patch.dict(os.environ, self.env), \
             mock.patch("assetforge.runner.providers.get", side_effect=lambda pid, project=None: fake.get(pid) or real_get(pid, project)), \
             mock.patch("assetforge.runner.comfybackend.backend", return_value=contextlib.nullcontext(("http://127.0.0.1:8188", "test ComfyUI"))), \
             mock.patch("assetforge.adapters.blender_gameready", side_effect=collapse) as collapsed:
            result = runner.execute(self.project, recipe, {"image": self.picture}, params)
        return result, collapsed

    def test_the_picture_becomes_a_game_ready_mesh_with_the_sculpt_kept(self):
        (job, asset, _), collapsed = self.run_recipe(forge(self.dir), seed=11)
        self.assertEqual(job.data["status"], "SUCCEEDED")
        meshes = {item["label"]: Path(item["path"]).name for item in asset.manifest["artifacts"] if item["role"] == "mesh"}
        self.assertEqual(meshes, {"source": "axe.glb", "gameready": "axe-gameready.glb"})
        self.assertTrue(asset.manifest["primary"]["mesh"].endswith("axe-gameready.glb"))
        self.assertEqual(collapsed.call_args[0][1].name, "axe.glb")      # the sculpt is what gets collapsed
        report = json.loads(next(self.project.root.rglob("model3d-generation.json")).read_text(encoding="utf-8"))
        self.assertEqual((report["seed"], report["variant"], report["image"]), (11, "next-model", "axe.png"))
        state = {item["id"]: item["status"] for item in asset.manifest["validation"]}
        self.assertEqual(state["GEN-VISUAL"], "NOT_TESTED")
        exported = exporters.export(self.project, asset, "generic")
        self.assertTrue(exported["source"].endswith("axe-gameready.glb"))

    def test_a_seed_is_chosen_and_recorded_when_none_is_given(self):
        (_, asset, _), _ = self.run_recipe(forge(self.dir))
        self.assertGreaterEqual(asset.manifest["provenance"]["seed"], 0)

    def test_a_comfy_forge_without_the_tool_is_a_missing_provider(self):
        with self.assertRaises(ProviderMissing) as caught:
            self.run_recipe(forge(self.dir, model3d=False))
        self.assertIn("0.11.0", str(caught.exception))
        self.assertEqual(Job.latest(self.project).data["status"], "FAILED")

    def test_the_tools_failure_fails_the_job_with_its_reason(self):
        self.env["STUB_MODE"] = "fail"
        with self.assertRaises(adapters.AdapterError):
            self.run_recipe(forge(self.dir))
        self.assertIn("pixal3d_int8_convrot", Job.latest(self.project).data["error"])


class WorkflowRecipeTests(unittest.TestCase):
    """comfy-workflow: whatever the installed ComfyUI can run, recorded by file type."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.project = Project.init(self.dir / "project", "Workflow Test")
        self.root = forge(self.dir)
        (self.root / "TOOLS" / "workflow.py").write_text(STUB_WORKFLOW, encoding="utf-8")
        self.picture = make_png(self.dir / "axe.png")
        sound = self.dir / "hit.wav"
        sound.write_bytes(b"RIFF")
        self.env = {"STUB_GLB": str(make_glb(self.dir / "m.glb")), "STUB_PNG": str(self.picture), "STUB_WAV": str(sound),
                    "STUB_FILES": ".png", "STUB_ELSEWHERE": ""}

    def tearDown(self):
        self.tmp.cleanup()

    def run_recipe(self, inputs=None, files=".png", **overrides):
        recipe = recipes.get("comfy-workflow", self.project)
        fake = {"id": "comfy-forge", "available": True, "version": "0.20.0", "path": str(self.root), "details": {"presets": 1}}
        real_get = providers.get
        with mock.patch.dict(os.environ, {**self.env, "STUB_FILES": files}), \
             mock.patch("assetforge.runner.providers.get", side_effect=lambda pid, project=None: fake if pid == "comfy-forge" else real_get(pid, project)), \
             mock.patch("assetforge.runner.comfybackend.backend", return_value=contextlib.nullcontext(("http://127.0.0.1:8188", "test ComfyUI"))):
            return runner.execute(self.project, recipe, inputs or {}, recipes.resolve_params(recipe, overrides))

    def record(self, result):
        _job, asset, _ctx = result
        checks = {check["id"]: check["status"] for check in asset.manifest["validation"]}
        return asset, checks, {Path(item["path"]).suffix: item["role"] for item in asset.manifest["artifacts"]}

    def test_every_option_reaches_comfy_forge_and_the_picture_is_the_result(self):
        result = self.run_recipe({"media": self.picture}, workflow="image_z", prompt="--a red axe", seed="7", count="2",
                                 set='{"duration": 5, "57.text": "a=b", "on": true}')
        asset, checks, roles = self.record(result)
        sent = json.loads(json.loads((asset.path("outputs") / "workflow.json").read_text(encoding="utf-8"))["warnings"][0])
        self.assertEqual((sent["workflow"], sent["prompt"], sent["seed"], sent["count"], sent["no_start"]), ("image_z", "--a red axe", "7", "2", True))
        self.assertEqual(sent["set"], ["duration=5", "57.text=a=b", "on=true"])
        self.assertTrue(Path(sent["input"][0]).is_relative_to(self.project.root), "the project's own copy is sent")
        self.assertEqual((roles[".png"], checks["GEN-VISUAL"]), ("image", "NOT_TESTED"))
        self.assertTrue(asset.manifest["primary"]["image"].endswith(".png"))

    def test_a_model_is_checked_and_a_sound_waits_for_a_listen(self):
        asset, checks, roles = self.record(self.run_recipe(files=".glb,.png", workflow="to3d"))
        self.assertEqual((roles[".glb"], roles[".png"], "GLB-001" in checks), ("mesh", "preview", True))
        self.assertTrue(asset.manifest["primary"]["mesh"].endswith(".glb"))
        _asset, checks, roles = self.record(self.run_recipe(files=".wav", workflow="speech"))
        self.assertEqual((roles[".wav"], checks["AUDIO-LISTEN"], "GEN-VISUAL" in checks), ("audio", "NOT_TESTED", False))

    def test_a_workflow_that_only_writes_text_keeps_the_text(self):
        asset, _checks, roles = self.record(self.run_recipe(files="", workflow="caption", prompt="say"))
        self.assertEqual(roles[".txt"], "data")
        self.assertIn("a red axe", (asset.path("outputs", "workflow") / "texts.txt").read_text(encoding="utf-8"))

    def test_mistakes_are_named(self):
        for bad in ("[1]", "{oops", '{"a": {"b": 1}}', '{"a=b": 1}'):
            with self.assertRaisesRegex(recipes.RecipeError, "set must be"):
                self.run_recipe(workflow="x", set=bad)
        with self.assertRaisesRegex(recipes.RecipeError, "count"):
            self.run_recipe(workflow="x", count="0")
        with self.assertRaisesRegex(Exception, "closest: image_z"):
            self.run_recipe(workflow="nope")
        self.env["STUB_ELSEWHERE"] = str(self.dir)
        with self.assertRaisesRegex(Exception, "not in the assigned folder"):
            self.run_recipe(workflow="x")
        (self.root / "TOOLS" / "workflow.py").unlink()
        with self.assertRaisesRegex(ProviderMissing, "0.20.0"):
            self.run_recipe(workflow="x")


class ImageEditRecipeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.project = Project.init(self.dir / "project", "Edit Test")
        self.picture = make_png(self.dir / "char.png")

    def tearDown(self):
        self.tmp.cleanup()

    def run_recipe(self, inputs=None, **overrides):
        recipe = recipes.get("image-edit", self.project)
        params = recipes.resolve_params(recipe, {key: str(value) for key, value in overrides.items()})
        fake = {"comfy-forge": {"id": "comfy-forge", "available": True, "version": "0.14.1",
                                "path": str(forge(self.dir)), "details": {"presets": 42}}}
        real_get = providers.get
        seen = {}

        def stub_generate(root, gen_params, out_dir, timeout=900, port=0, init_image=None, mask_image=None, edit_image=None):
            seen["edit"] = edit_image
            if edit_image is not None and getattr(self, "no_edit_model", False):
                raise adapters.AdapterError("comfy-forge generate exited 1: no instruction-edit model is installed")
            seen["params"] = dict(gen_params)
            seen["init"] = init_image
            seen["mask"] = mask_image
            out_dir.mkdir(parents=True, exist_ok=True)
            if getattr(self, "paint", None) is not None:
                # A backend that repaints everything: the worst case paste-back must undo.
                from PIL import Image

                with Image.open(self.picture) as source:
                    Image.new("RGB", source.size, self.paint).save(out_dir / "edited-raw.png")
            else:
                shutil.copyfile(self.picture, out_dir / "edited-raw.png")
            return {"prompt": gen_params.get("prompt")}

        with mock.patch("assetforge.runner.providers.get",
                        side_effect=lambda pid, project=None: fake.get(pid) or real_get(pid, project)), \
             mock.patch("assetforge.runner.comfybackend.swarm",
                        return_value=contextlib.nullcontext((7831, "test SwarmUI"))), \
             mock.patch("assetforge.adapters.comfykit_generate", side_effect=stub_generate):
            result = runner.execute(self.project, recipe, inputs or {"image": self.picture}, params)
        return result, seen

    def test_a_plain_instruction_goes_to_the_edit_model(self):
        (job, _asset, _), seen = self.run_recipe(prompt="make the jacket red")
        self.assertEqual((job.data["status"], seen["edit"].name, seen["init"]), ("SUCCEEDED", "char.png", None))
        self.assertFalse(seen["params"]["preset"] or seen["params"]["creativity"])
        self.assertEqual(self._report()["mode"], "instruct")
        self.no_edit_model = True
        (job, _asset, _), seen = self.run_recipe(prompt="make the jacket red")
        self.assertEqual((job.data["status"], seen["edit"], seen["init"].name), ("SUCCEEDED", None, "char.png"))
        with self.assertRaisesRegex(Exception, "no instruction-edit model"):
            self.run_recipe(prompt="make the jacket red", mode="instruct")

    def test_the_picture_is_edited_at_its_own_size(self):
        (job, asset, _), seen = self.run_recipe(prompt="widen her hips, keep everything else", mode="img2img")
        self.assertEqual(job.data["status"], "SUCCEEDED")
        self.assertEqual(seen["params"]["width"], 128)
        self.assertEqual(seen["params"]["height"], 96)
        self.assertEqual(seen["init"].name, "char.png")
        self.assertEqual(seen["params"]["creativity"], "0.45")
        self.assertTrue(list(self.project.root.rglob("*-edit-compare.png")))
        state = {item["id"]: item["status"] for item in asset.manifest["validation"]}
        self.assertEqual(state["IMAGE-EDIT"], "PASS", state)
        self.assertEqual(state["EDIT-VISUAL"], "NOT_TESTED", state)
        report = json.loads(next(self.project.root.rglob("image-edit.json")).read_text(encoding="utf-8"))
        self.assertEqual(report["source_size"], [128, 96])
        self.assertEqual(report["creativity"], "0.45")

    def test_a_prompt_is_required(self):
        recipe = recipes.get("image-edit", self.project)
        with self.assertRaises(recipes.RecipeError):
            recipes.resolve_params(recipe, {})

    def test_mask_region_builds_a_feathered_mask_at_source_size(self):
        from PIL import Image

        (job, _asset, _), seen = self.run_recipe(prompt="repaint shading", mask_region="hips")
        self.assertEqual(job.data["status"], "SUCCEEDED")
        self.assertIsNotNone(seen["mask"], seen)
        mask = Image.open(seen["mask"])
        self.assertEqual(mask.size, (128, 96))
        self.assertGreater(mask.getpixel((64, 58)), 200)   # hip band centre: solid edit area
        self.assertEqual(mask.getpixel((2, 2)), 0)          # corner: untouched
        report = json.loads(next(self.project.root.rglob("image-edit.json")).read_text(encoding="utf-8"))
        self.assertEqual(report["mask"], "region:hips")

    def test_an_explicit_mask_input_wins(self):
        mask = make_png(self.dir / "mask.png")
        (job, _asset, _), seen = self.run_recipe(
            inputs={"image": self.picture, "mask": mask}, prompt="repaint shading", mask_region="hips")
        self.assertEqual(job.data["status"], "SUCCEEDED")
        self.assertTrue(seen["mask"].name.endswith("-edit-mask.png"), seen["mask"])
        report = json.loads(next(self.project.root.rglob("image-edit.json")).read_text(encoding="utf-8"))
        self.assertEqual(report["mask"], "mask.png")

    def _report(self):
        return json.loads(next(self.project.root.rglob("image-edit.json")).read_text(encoding="utf-8"))

    def test_paste_back_restores_what_the_mask_excluded(self):
        from PIL import Image

        self.paint = (255, 0, 0)
        (job, asset, _), seen = self.run_recipe(prompt="repaint shading", mask_region="hips")
        self.assertEqual(job.data["status"], "SUCCEEDED")
        state = {item["id"]: item for item in asset.manifest["validation"]}
        self.assertEqual(state["EDIT-OUTSIDE"]["status"], "PASS", state["EDIT-OUTSIDE"])
        diffs = self._report()["differences"]
        self.assertGreater(diffs["raw"]["outside"], 50)       # the backend repainted the corners
        self.assertEqual(diffs["final"]["outside"], 0.0)      # the delivered picture did not
        edited = next(self.project.root.rglob("outputs/generated/edited.png"))
        with Image.open(edited) as out, Image.open(self.picture) as src:
            self.assertEqual(out.convert("RGB").getpixel((2, 2)), src.convert("RGB").getpixel((2, 2)))
            self.assertGreater(out.convert("RGB").getpixel((64, 58))[0], 240)   # the edit, at the band centre
        self.assertTrue(list(self.project.root.rglob("work/edited-raw.png")))

    def test_without_paste_back_the_drift_is_a_warning(self):
        self.paint = (255, 0, 0)
        (job, asset, _), _ = self.run_recipe(prompt="repaint", mask_region="hips", mask_paste="false")
        state = {item["id"]: item for item in asset.manifest["validation"]}
        self.assertEqual(state["EDIT-OUTSIDE"]["status"], "WARNING", state["EDIT-OUTSIDE"])

    def test_inside_edge_keeps_the_feather_within_the_region(self):
        from PIL import Image

        (_, _, _), seen = self.run_recipe(prompt="repaint", mask_region="hips", mask_feather="8")
        hard = lattice.region_mask(128, 96, "hips", feather=0)
        mask = Image.open(seen["mask"]).convert("L")
        outside = [mask.getpixel((x, y)) for x in range(128) for y in range(96) if hard.getpixel((x, y)) == 0]
        self.assertEqual(max(outside), 0)
        (_, _, _), seen = self.run_recipe(prompt="repaint", mask_region="hips", mask_feather="8", mask_edge="center")
        mask = Image.open(seen["mask"]).convert("L")
        outside = [mask.getpixel((x, y)) for x in range(128) for y in range(96) if hard.getpixel((x, y)) == 0]
        self.assertGreater(max(outside), 0)                  # the 0.17 centred blur crosses the edge

    def test_protected_pixels_are_kept(self):
        from PIL import Image, ImageDraw

        protect = Image.new("L", (128, 96), 0)
        ImageDraw.Draw(protect).ellipse([54, 50, 74, 66], fill=255)
        protect_path = self.dir / "keep.png"
        protect.save(protect_path)
        self.paint = (0, 0, 255)
        (job, asset, _), seen = self.run_recipe(inputs={"image": self.picture, "protect": protect_path},
                                                prompt="repaint", mask_region="hips")
        sent = Image.open(seen["mask"]).convert("L")
        self.assertEqual(sent.getpixel((64, 58)), 0)          # protected spot is not sent for editing
        state = {item["id"]: item for item in asset.manifest["validation"]}
        self.assertEqual(state["EDIT-PROTECT"]["status"], "PASS", state["EDIT-PROTECT"])
        diffs = self._report()["differences"]
        self.assertGreater(diffs["raw"]["protected"], 50)
        self.assertEqual(diffs["final"]["protected"], 0.0)

    def test_bad_mask_and_creativity_values_are_refused_before_a_job(self):
        for overrides in ({"mask_region": "custom"}, {"mask_falloff": "2"}, {"mask_edge": "outside"},
                          {"creativity": "lots"}, {"creativity": "1.5"}, {"mask_center": "0.5"}):
            recipe = recipes.get("image-edit", self.project)
            with self.subTest(overrides=overrides):
                with self.assertRaises((recipes.RecipeError, ValueError)):
                    params = recipes.resolve_params(recipe, {"prompt": "x", **overrides})
                    runner.execute(self.project, recipe, {"image": self.picture}, params, dry_run=True)


class ProviderDetailTests(unittest.TestCase):
    def test_comfy_forge_reports_whether_it_has_image_to_3d(self):
        with tempfile.TemporaryDirectory() as tmp:
            for has in (True, False):
                root = forge(Path(tmp) / str(has), model3d=has)
                with mock.patch.dict(os.environ, {"COMFY_FORGE_ROOT": str(root)}):
                    item = providers.get("comfy-forge")
                self.assertTrue(item["available"])
                self.assertEqual(item["details"]["model3d"], has)
                self.assertEqual("model3d.generate.delegated" in item["capabilities"], has)


if __name__ == "__main__":
    unittest.main()
