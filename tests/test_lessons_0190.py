"""0.19.0: loose-file validate, GPU tenant reading, the audio stall watchdog, the SDF sculpt,
print-QA, clay-sheet and flatten routes."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from helpers import ROOT, make_glb, make_png, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import gpuwatch, providers, recipes, runner  # noqa: E402
from assetforge.recipes import RecipeError  # noqa: E402
from assetforge.store import Project  # noqa: E402

BLENDER_DIR = ROOT / "src" / "assetforge" / "data" / "blender"


class LooseValidateTests(unittest.TestCase):
    def test_glb_outside_a_project_is_validated(self):
        with tempfile.TemporaryDirectory() as tmp:
            glb = make_glb(Path(tmp) / "loose.glb")
            ran = run_cli(["validate", str(glb), "--json"], Path(tmp))
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            self.assertEqual(ran.stderr, "")
            report = json.loads(ran.stdout)
            self.assertEqual(report["mode"], "file")
            self.assertEqual(report["status"], "PASS")
            self.assertTrue(all(item["artifact"] == "loose.glb" for item in report["checks"]))

    def test_other_file_types_name_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            picture = make_png(Path(tmp) / "a.png")
            ran = run_cli(["validate", str(picture), "--json"], Path(tmp))
            self.assertEqual(ran.returncode, 2)
            error = json.loads(ran.stdout)["error"]
            self.assertIn("probe", error["hint"])

    def test_text_gltf_points_to_mesh_convert(self):
        with tempfile.TemporaryDirectory() as tmp:
            gltf = Path(tmp) / "scene.gltf"
            gltf.write_text('{"asset": {"version": "2.0"}}', encoding="utf-8")
            ran = run_cli(["validate", str(gltf), "--json"], Path(tmp))
            self.assertEqual(ran.returncode, 2)
            self.assertIn("mesh-convert", json.loads(ran.stdout)["error"]["hint"])

    def test_asset_id_without_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            ran = run_cli(["validate", "some-asset", "--json"], Path(tmp))
            self.assertEqual(ran.returncode, 3)
            self.assertIn("loose model file", json.loads(ran.stdout)["error"]["message"])


class GpuWatchTests(unittest.TestCase):
    APPS = textwrap.dedent("""\
        13136, C:\\Windows\\explorer.exe, [N/A]
        2784, C:\\llm\\llama-server.exe, [N/A]
        4000, C:\\Python\\python.exe, 5120
        4100, C:\\Program Files\\Blender\\blender.exe, [N/A]
        """)

    def test_parse_gpu_and_apps(self):
        gpu = gpuwatch.parse_gpu("41, 14071, 16376\n")
        self.assertEqual(gpu, {"util": 41, "used_mib": 14071, "total_mib": 16376, "free_mib": 2305})
        self.assertIsNone(gpuwatch.parse_gpu("garbage"))
        tenants = gpuwatch.parse_apps(self.APPS, own={4100})
        self.assertEqual([t["name"] for t in tenants], ["llama-server.exe", "python.exe"])
        self.assertEqual(tenants[1]["used_mib"], 5120)

    def test_label_names_the_script_or_model(self):
        self.assertEqual(gpuwatch.label(r"C:\py\python.exe -s C:\ComfyUI\main.py --port 8188"), "ComfyUI\\main.py")
        self.assertEqual(gpuwatch.label(r"llama-server.exe -m C:\models\big-model.gguf -c 8192"), "-m big-model.gguf")
        self.assertEqual(gpuwatch.label("python -m llama_cpp.server"), "-m llama_cpp.server")
        self.assertEqual(gpuwatch.label("explorer.exe"), "")

    def test_verdict(self):
        self.assertEqual(gpuwatch.verdict(None)[0], "NOT_TESTED")
        idle = {"util": 3, "used_mib": 1000, "total_mib": 16000, "free_mib": 15000, "tenants": []}
        self.assertEqual(gpuwatch.verdict(idle)[0], "PASS")
        busy = dict(idle, util=90, used_mib=15000, free_mib=1000,
                    tenants=[{"pid": 1, "name": "python.exe", "what": "ComfyUI\\main.py"}])
        status, detail = gpuwatch.verdict(busy)
        self.assertEqual(status, "WARNING")
        self.assertIn("python.exe (ComfyUI\\main.py)", detail)
        self.assertIn("little memory left", detail)

    def test_note_is_off_by_variable_and_taken_once(self):
        old = os.environ.get("ASSETFORGE_GPU_PREFLIGHT")
        try:
            os.environ["ASSETFORGE_GPU_PREFLIGHT"] = "0"
            self.assertIsNone(gpuwatch.note())
            os.environ["ASSETFORGE_GPU_PREFLIGHT"] = "1"
            gpuwatch._CACHE = (time.monotonic(), {"util": 1, "used_mib": 1, "total_mib": 100, "free_mib": 99, "tenants": []})
            self.assertEqual(gpuwatch.note()["status"], "PASS")
            self.assertIsNotNone(gpuwatch.take())
            self.assertIsNone(gpuwatch.take())
        finally:
            gpuwatch._CACHE = None
            gpuwatch._NOTED = None
            if old is None:
                os.environ.pop("ASSETFORGE_GPU_PREFLIGHT", None)
            else:
                os.environ["ASSETFORGE_GPU_PREFLIGHT"] = old

    def test_runner_records_one_check_per_job(self):
        asset = SimpleNamespace(manifest={})
        ctx = SimpleNamespace(validation=[], asset=asset)
        snap = {"util": 50, "used_mib": 9000, "total_mib": 16000, "free_mib": 7000,
                "tenants": [{"pid": 9, "name": "python.exe"}]}
        for _ in range(2):
            gpuwatch._NOTED = {"snapshot": snap, "status": "WARNING", "detail": "busy"}
            runner._gpu_tenants(ctx)
        self.assertEqual([item["id"] for item in ctx.validation], ["GPU-TENANTS"])
        self.assertEqual(asset.manifest["provenance"]["gpu"]["used_mib"], 9000)


class GpuWaitTests(unittest.TestCase):
    def test_json_mode_waits_quietly_and_records_the_wait(self):
        import contextlib
        import io

        from assetforge import audio

        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, ASSETFORGE_AUDIO_HOME=tmp, PYTHONPATH=str(ROOT / "src"))
            holder = subprocess.Popen([sys.executable, "-c", (
                "import time\nfrom assetforge import audio\n"
                "with audio.gpu_lock(wait=5):\n    print('held', flush=True)\n    time.sleep(2.5)\n")],
                env=env, stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(holder.stdout.readline().strip(), "held")
                saved = {k: os.environ.get(k) for k in ("ASSETFORGE_AUDIO_HOME", "ASSETFORGE_JSON", "ASSETFORGE_GPU_PREFLIGHT")}
                os.environ.update(ASSETFORGE_AUDIO_HOME=tmp, ASSETFORGE_JSON="1", ASSETFORGE_GPU_PREFLIGHT="0")
                err = io.StringIO()
                try:
                    with contextlib.redirect_stderr(err), audio.gpu_lock(wait=30):
                        noted = gpuwatch.take()
                finally:
                    for key, value in saved.items():
                        if value is None:
                            os.environ.pop(key, None)
                        else:
                            os.environ[key] = value
                self.assertEqual(err.getvalue(), "")
                self.assertIn("waited", noted["detail"])
            finally:
                holder.wait(timeout=30)
                holder.stdout.close()


class AudioWatchdogTests(unittest.TestCase):
    def test_stalled_worker_fails_with_a_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            result_path = Path(tmp) / "result.json"
            code = textwrap.dedent(f"""
                import sys, time
                sys.path.insert(0, {str(ROOT / 'src' / 'assetforge')!r})
                import audio_worker as w
                from pathlib import Path
                result = {{"ok": False, "items": []}}
                w.WATCH = w.Watchdog(result, Path({str(result_path)!r}))
                w.beat("making boom take 1", 1.0)
                time.sleep(30)
                print("not stopped")
            """)
            started = time.monotonic()
            done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
            self.assertLess(time.monotonic() - started, 25)
            result = json.loads(result_path.read_text(encoding="utf-8"))
            self.assertEqual(result["stalled"]["stage"], "making boom take 1")
            self.assertIn("no progress", result["error"])

    def test_vram_check_warns_then_stops(self):
        sys.path.insert(0, str(ROOT / "src" / "assetforge"))
        import audio_worker as w

        old = (w.vram_free_mib, os.environ.get("ASSETFORGE_AUDIO_MIN_FREE_MIB"))
        try:
            os.environ.pop("ASSETFORGE_AUDIO_MIN_FREE_MIB", None)
            w.vram_free_mib = lambda: (8000, 16000)
            result = {}
            said = io.StringIO()
            with contextlib.redirect_stderr(said):
                w.check_vram(result, "MOSS", 10500)
                self.assertIn("8000 of 16000", result["warnings"][0])
                w.vram_free_mib = lambda: (2000, 16000)
                with self.assertRaises(RuntimeError):
                    w.check_vram({}, "MOSS", 10500)
                os.environ["ASSETFORGE_AUDIO_MIN_FREE_MIB"] = "0"
                w.check_vram({}, "MOSS", 10500)
            self.assertIn("warning: MOSS needs about 10500 MiB", said.getvalue())
            os.environ["ASSETFORGE_AUDIO_STALL_SECONDS"] = "12"
            self.assertEqual(w.stall_limit(300.0), 12.0)
            os.environ["ASSETFORGE_AUDIO_STALL_SECONDS"] = "nonsense"
            self.assertEqual(w.stall_limit(300.0), 300.0)
        finally:
            w.vram_free_mib = old[0]
            os.environ.pop("ASSETFORGE_AUDIO_STALL_SECONDS", None)
            if old[1] is None:
                os.environ.pop("ASSETFORGE_AUDIO_MIN_FREE_MIB", None)
            else:
                os.environ["ASSETFORGE_AUDIO_MIN_FREE_MIB"] = old[1]


class WhisperLongTakeTests(unittest.TestCase):
    def test_long_take_uses_timestamps_and_failures_stay_on_the_take(self):
        sys.path.insert(0, str(ROOT / "src" / "assetforge"))
        import audio_worker as w

        calls = []

        def pipe(data, **options):
            calls.append(options)
            return {"text": " hello there "}

        asr = w.Whisper.__new__(w.Whisper)
        asr.pipe = pipe
        record = {}
        w.listen(asr, record, [0.0] * (16000 * 31), 16000, "english", "hello there")
        self.assertTrue(calls[-1].get("return_timestamps"))
        self.assertEqual(record["asr_similarity"], 1.0)
        w.listen(asr, {}, [0.0] * 16000, 16000, "english", "hello")
        self.assertNotIn("return_timestamps", calls[-1])

        class Broken:
            def hear(self, *args):
                raise ValueError("more than 3000 mel input features")

        record = {}
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            w.listen(Broken(), record, [0.0] * 16000, 16000, "english", "hello")
        self.assertIn("transcript check failed", said.getvalue())
        self.assertEqual(record["asr_text"], "")
        self.assertIn("3000 mel", record["asr_error"])
        self.assertEqual(record["asr_similarity"], 0.0)


class NewRecipeTests(unittest.TestCase):
    def test_recipes_load_and_steps_are_registered(self):
        for rid, step in (("sdf-sculpt", "blender.sdf_sculpt"), ("print-qa", "blender.print_qa"),
                          ("blender-clay-sheet", "blender.clay_sheet"), ("blender-flatten", "blender.flatten")):
            recipe = recipes.get(rid)
            self.assertIn(step, recipe["steps"])
            self.assertIn(step, recipes.STEP_NAMES)
            self.assertIn(step, runner.HANDLERS)
            self.assertIn(step, runner.STEP_PROVIDERS)
        self.assertEqual(recipes.get("blender-qa")["steps"], ["blender.skills.qa", "blender.print_qa", "asset.record"])
        self.assertEqual(runner.needs(recipes.get("blender-qa"), {"profile": "game"})[0], ["blender-skills", "blender"])

    def test_bad_parameters_are_usage_errors(self):
        sculpt = recipes.get("sdf-sculpt")
        for params in ({"voxel": "-1"}, {"voxel": "x"}, {"views": "front,nope"}, {"decimate_glb": "0"}):
            with self.assertRaises(RecipeError):
                runner._check_params(sculpt, params)
        runner._check_params(sculpt, {"voxel": "0.004", "views": "front,side"})
        with self.assertRaises(RecipeError):
            runner._check_params(recipes.get("blender-clay-sheet"), {"closeup": "2"})
        with self.assertRaises(RecipeError):
            runner._check_params(recipes.get("blender-flatten"), {"decimate": "-1"})


class ProbeRouteTests(unittest.TestCase):
    def test_sculpt_documents_and_print_meshes_route(self):
        from assetforge import probe

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            spec = tmp_path / "bust.json"
            spec.write_text(json.dumps({"root": {"sphere": {"c": [0, 0, 0], "r": 0.05}}, "hollow": {"wall": 0.01}}),
                            encoding="utf-8")
            other = tmp_path / "settings.json"
            other.write_text('{"a": 1}', encoding="utf-8")
            stl = tmp_path / "part.stl"
            stl.write_text("solid x\nendsolid x\n", encoding="utf-8")
            report = probe.probe(spec)
            self.assertEqual(report["kind"], "sculpt")
            self.assertIn("open_below", report["findings"][0]["detail"])
            self.assertEqual({item["recipe"] for item in report["recommend"]}, {"sdf-sculpt"})
            self.assertEqual(probe.probe(other)["kind"], "unknown")
            self.assertIn("print-qa", [item["recipe"] for item in probe.probe(stl)["recommend"]])


class SculptDocTests(unittest.TestCase):
    def test_the_documented_sample_opens_through_its_crop(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("numpy is not installed")
        import re

        sys.path.insert(0, str(BLENDER_DIR))
        import sdf_field

        text = (ROOT / "docs" / "SCULPT.md").read_text(encoding="utf-8")
        doc = json.loads(re.search(r"```json\n(\{\n  \"name\": \"Sample\".*?\n\})\n```", text, re.S).group(1))
        root, settings = sdf_field.build_spec(doc)
        self.assertEqual(settings["hollow"]["inner"], "root.intersect[0] (uncropped body)")
        # Just above the cut, inside the body: the cavity must be open (outside the solid) there.
        inside = sdf_field.evaluate(root, np.array([[0.0, 0.0, 0.002]]))[0]
        self.assertGreater(inside, 0)
        # The wall itself is solid.
        wall = sdf_field.evaluate(root, np.array([[0.047, 0.0, 0.01]]))[0]
        self.assertLess(wall, 0)


def _blender():
    blender = providers.get("blender")
    return blender if blender.get("available") else None


FIELD_PROBE = textwrap.dedent("""
    import json, sys
    sys.path.insert(0, sys.argv[-1])
    import numpy as np
    import sdf_field as S
    out = {}
    root, _ = S.build_spec({"root": {"sphere": {"c": [0, 0, 0], "r": 0.05}}})
    s = S.sample_blocks(root, 0.002, 0.01)
    co, quads = S.mesh_arrays(s, 0.002)
    r = np.linalg.norm(co, axis=1)
    out["sphere"] = [float(r.min()), float(r.max())]
    shell = S.build({"shell": {"sphere": {"c": [0, 0, 0], "r": 0.05}}, "out": 0.0, "in": -0.006})
    co, _ = S.mesh_arrays(S.sample_blocks(shell, 0.002, 0.01), 0.002)
    r = np.sort(np.linalg.norm(co, axis=1))
    out["shell"] = [float(r[0]), float(r[-1])]
    step = S.Prim(lambda P: np.where(P[:, 0] < 0, -0.05, 0.05).astype(np.float32),
                  (np.array([-0.05] * 3, np.float32), np.array([0.05] * 3, np.float32)))
    out["cliff"] = S.sample_blocks(step, 0.002, 0.004)["stats"]["cliff_pairs"]
    mirrored = S.build({"mirror": {"sphere": {"c": [0.04, 0, 0], "r": 0.01}}, "axis": "x"})
    out["mirror"] = [float(v) for v in S.evaluate(mirrored, np.array([[-0.04, 0, 0], [0.04, 0, 0]]))]
    errors = []
    for bad in ({"root": {"subtract": [{"sphere": {"c": [0, 0, 0], "r": 1}}, {"plane": {"point": [0, 0, 0], "normal": [0, 0, 1]}}]}},
                {"root": {"sphere": {"c": [0, 0], "r": 1}}},
                {"root": {"union": [{"sphere": {"c": [0, 0, 0], "r": 1}}, {"cube": {}}]}}):
        try:
            S.build_spec(bad)
        except S.SpecError as exc:
            errors.append(str(exc))
    out["errors"] = errors
    print("FIELD " + json.dumps(out))
""")

BUST = {"name": "Bust", "voxel": 0.004,
        "root": {"intersect": [
            {"union": [{"ellipsoid": {"c": [0, 0, 0.09], "r": [0.06, 0.045, 0.1]}},
                       {"sphere": {"c": [0, 0, 0.22], "r": 0.045}}], "k": 0.02},
            {"box": {"c": [0, 0, 0.2], "half": [0.3, 0.3, 0.2]}}]},
        "hollow": {"wall": 0.01, "open_below": 0.0}}

MIX_CUBE = textwrap.dedent("""
    import sys, bpy
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.mesh.primitive_cube_add()
    cube = bpy.context.active_object
    mat = bpy.data.materials.new("Paint")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs[0].default_value = 0.25
    mix.inputs[6].default_value = (0.8, 0.1, 0.1, 1.0)
    mix.inputs[7].default_value = (0.1, 0.1, 0.8, 1.0)
    nt.links.new(mix.outputs[2], bsdf.inputs["Base Color"])
    cube.data.materials.append(mat)
    bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
""")


def _glb_json(path: Path) -> dict:
    data = path.read_bytes()
    length = int.from_bytes(data[12:16], "little")
    return json.loads(data[20:20 + length])


class BlenderSculptTests(unittest.TestCase):
    def setUp(self):
        self.blender = _blender()
        if self.blender is None:
            self.skipTest("Blender is not installed")

    def test_field_primitives_and_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            probe = Path(tmp) / "probe.py"
            probe.write_text(FIELD_PROBE, encoding="utf-8")
            done = subprocess.run([self.blender["path"], "-b", "--factory-startup", "--python", str(probe), "--",
                                   str(BLENDER_DIR)], capture_output=True, text=True, errors="replace", timeout=300)
            line = next((ln for ln in done.stdout.splitlines() if ln.startswith("FIELD ")), None)
            self.assertIsNotNone(line, done.stdout[-2000:] + done.stderr[-2000:])
            out = json.loads(line[6:])
            low, high = out["sphere"]
            self.assertAlmostEqual(low, 0.05, delta=0.002)
            self.assertAlmostEqual(high, 0.05, delta=0.002)
            self.assertAlmostEqual(out["shell"][0], 0.044, delta=0.002)  # inner radius r + t_in
            self.assertGreater(out["cliff"], 0)
            self.assertLess(out["mirror"][0], 0)
            self.assertAlmostEqual(out["mirror"][0], out["mirror"][1], places=5)
            self.assertEqual(len(out["errors"]), 3)
            self.assertIn("cutter must be bounded", out["errors"][0])
            self.assertIn("root.sphere.c", out["errors"][1])

    def test_sculpt_open_shell_then_print_qa(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            spec = tmp_path / "bust.json"
            spec.write_text(json.dumps(BUST), encoding="utf-8")
            project = Project.init(tmp_path / "project", "Sculpt")
            ran = run_cli(["run", "sdf-sculpt", "--input", str(spec), "--set", "previews=false", "--json"], project.root)
            self.assertEqual(ran.returncode, 0, ran.stdout[-3000:] + ran.stderr[-2000:])
            asset_id = json.loads(ran.stdout)["asset"]["id"]
            manifest = json.loads((project.root / "assets" / asset_id / "asset.json").read_text(encoding="utf-8"))
            checks = {item["id"]: item["status"] for item in manifest["validation"]}
            for name in ("SDF-CLIFF", "PRINT-WATERTIGHT", "PRINT-VOIDS", "PRINT-WALL-HOLES", "PRINT-ISLANDS", "GLB-001"):
                self.assertEqual(checks.get(name), "PASS", (name, manifest["validation"]))
            roles = {item["role"] for item in manifest["artifacts"]}
            self.assertTrue({"source", "mesh", "print"} <= roles)
            stl = next(project.root / item["path"] for item in manifest["artifacts"] if item["role"] == "print")
            blend = next(project.root / item["path"] for item in manifest["artifacts"] if item["role"] == "source")
            # The .blend carries the open rim, so print-qa needs no flags; the STL has no inner_wall tag.
            for source, wall in ((blend, "PASS"), (stl, "NOT_TESTED")):
                qa = run_cli(["run", "print-qa", "--input", str(source), "--json"], project.root)
                self.assertEqual(qa.returncode, 0, qa.stdout[-3000:])
                qa_id = json.loads(qa.stdout)["asset"]["id"]
                qa_manifest = json.loads((project.root / "assets" / qa_id / "asset.json").read_text(encoding="utf-8"))
                qa_checks = {item["id"]: item["status"] for item in qa_manifest["validation"]}
                self.assertEqual(qa_checks["PRINT-WALL-HOLES"], wall)
                self.assertEqual(qa_checks["PRINT-VOIDS"], "PASS")

    def test_sealed_hollow_fails_as_a_void_naming_the_cause(self):
        no_opening = json.loads(json.dumps(BUST))
        del no_opening["hollow"]["open_below"]
        no_crop = json.loads(json.dumps(BUST))
        no_crop["root"] = no_crop["root"]["intersect"][0]
        uncut = json.loads(json.dumps(BUST))
        uncut["root"]["intersect"][0]["union"][0]["ellipsoid"]["c"] = [0, 0, 0.12]
        cases = ((no_opening, "no opening"), (no_crop, "not intersect[body, crop]"), (uncut, "does not cut through"))
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            project = Project.init(tmp_path / "project", "Sealed")
            for index, (doc, cause) in enumerate(cases):
                spec = tmp_path / f"sealed{index}.json"
                spec.write_text(json.dumps(doc), encoding="utf-8")
                ran = run_cli(["run", "sdf-sculpt", "--input", str(spec), "--set", "previews=false", "--json"],
                              project.root)
                self.assertEqual(ran.returncode, 5, ran.stdout[-2000:])
                asset_id = json.loads(ran.stdout)["job"]["asset"]
                manifest = json.loads((project.root / "assets" / asset_id / "asset.json").read_text(encoding="utf-8"))
                voids = next(item for item in manifest["validation"] if item["id"] == "PRINT-VOIDS")
                self.assertEqual(voids["status"], "FAIL")
                self.assertIn(cause, voids["detail"])

    def test_spec_error_names_the_node(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            spec = tmp_path / "bad.json"
            spec.write_text(json.dumps({"root": {"sphere": {"c": [0, 0, 0], "r": "big"}}}), encoding="utf-8")
            project = Project.init(tmp_path / "project", "Bad")
            ran = run_cli(["run", "sdf-sculpt", "--input", str(spec), "--set", "previews=false", "--json"], project.root)
            self.assertNotEqual(ran.returncode, 0)
            self.assertIn("root.sphere.r", ran.stdout)

    def test_flatten_keeps_mix_colour_and_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            maker = tmp_path / "make.py"
            maker.write_text(MIX_CUBE, encoding="utf-8")
            blend = tmp_path / "mix.blend"
            subprocess.run([self.blender["path"], "-b", "--factory-startup", "--python", str(maker), "--", str(blend)],
                           capture_output=True, timeout=300)
            self.assertTrue(blend.is_file())
            before = blend.read_bytes()
            project = Project.init(tmp_path / "project", "Flat")
            ran = run_cli(["run", "blender-flatten", "--input", str(blend), "--json"], project.root)
            self.assertEqual(ran.returncode, 0, ran.stdout[-3000:])
            asset_id = json.loads(ran.stdout)["asset"]["id"]
            glb = next((project.root / "assets" / asset_id / "outputs").glob("*.glb"))
            material = _glb_json(glb)["materials"][0]
            self.assertEqual(material["name"], "Paint")
            colour = material["pbrMetallicRoughness"]["baseColorFactor"]
            self.assertAlmostEqual(colour[0], 0.625, places=3)
            self.assertAlmostEqual(colour[2], 0.275, places=3)
            self.assertEqual(blend.read_bytes(), before)

    def test_clay_sheet_with_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            glb = make_glb(tmp_path / "tri.glb")
            reference = make_png(tmp_path / "ref.png")
            project = Project.init(tmp_path / "project", "Clay")
            ran = run_cli(["run", "blender-clay-sheet", "--input", str(glb), "--input", f"reference={reference}",
                           "--set", "views=front,closeup", "--set", "samples=4", "--set", "width=160",
                           "--set", "height=200", "--json"], project.root)
            self.assertEqual(ran.returncode, 0, ran.stdout[-3000:] + ran.stderr[-1000:])
            asset_id = json.loads(ran.stdout)["asset"]["id"]
            previews = project.root / "assets" / asset_id / "previews"
            self.assertTrue((previews / "tri-clay-sheet.png").is_file())
            self.assertEqual(sorted(p.name for p in (previews / "tri-clay").glob("*.png")),
                             ["clay-closeup.png", "clay-front.png"])


if __name__ == "__main__":
    unittest.main()
