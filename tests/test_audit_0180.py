"""0.18.0 owner-audit regressions: child process environments, the cmd.exe
shim, Kimodo's view of the Hugging Face cache, setup commands under --json,
the shared owner-folder walk, GLB-011's extension list and GIMP's timeout
message. Each test reproduces a defect found in the audit (PLAN.md 0.18.0)."""
import contextlib
import io
import json
import math
import os
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT, make_glb

sys.path.insert(0, str(ROOT / "src"))
from assetforge import blenderskills, cli, comfybackend, gimp, glb, motion, providers, util  # noqa: E402
from test_motion import Env, make_runtime  # noqa: E402


class Temp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)


class ChildEnvironment(unittest.TestCase):
    """A1: a caller's PYTHONPATH once put a foreign PIL ahead of the Kimodo runtime's."""

    def test_none_removes_a_variable_case_insensitively(self):
        with mock.patch.dict(os.environ, {"AF_PROBE_VAR": "x"}):
            env = util.child_env({"af_probe_var": None, "AF_NEW": 3})
        self.assertNotIn("AF_PROBE_VAR", {key.upper() for key in env})
        self.assertEqual(env["AF_NEW"], "3")

    def test_isolate_python_strips_every_leak_variable(self):
        poisoned = {name: "C:/foreign" for name in util.PYTHON_LEAK_VARS}
        with mock.patch.dict(os.environ, poisoned):
            env = util.child_env(isolate_python=True)
            kept = util.child_env()
        self.assertFalse(set(util.PYTHON_LEAK_VARS) & {key.upper() for key in env})
        self.assertEqual(kept["PYTHONPATH"], "C:/foreign")

    def test_a_real_child_does_not_see_the_callers_pythonpath(self):
        probe = [sys.executable, "-c", "import os; print(os.environ.get('PYTHONPATH', '<unset>'))"]
        with mock.patch.dict(os.environ, {"PYTHONPATH": "C:/foreign-site"}):
            isolated = util.run(probe, timeout=60, isolate_python=True)
            inherited = util.run(probe, timeout=60)
        self.assertEqual(isolated["stdout"].strip(), "<unset>")
        self.assertEqual(inherited["stdout"].strip(), "C:/foreign-site")


@unittest.skipUnless(os.name == "nt", "Windows .bat shim")
class BatchDelimiters(Temp):
    """F2: `--port=8080` reached a .bat as %1=--port, %2=8080."""

    def test_equals_and_comma_stay_one_argument(self):
        script = self.tmp / "args.bat"
        script.write_text("@echo off\r\necho one=[%~1] two=[%~2]\r\n", encoding="utf-8")
        for value in ("--port=8080", "a,b", "x;y"):
            result = util.run([script, value], timeout=30)
            self.assertEqual(result["stdout"].strip(), f"one=[{value}] two=[]", value)


class KimodoChild(Env):
    """A1/A2: the generation child is isolated and reads what detection counted."""

    def test_child_is_isolated_and_runs_in_the_output_folder(self):
        make_runtime(self.home)
        self.seed_dropin()
        out = self.root / "work"
        with mock.patch.dict(os.environ, {"PYTHONPATH": str(self.root / "foreign")}):
            motion.generate("a person walks", out_dir=out, timeout=120)
        call = json.loads((out / "motion.call.json").read_text(encoding="utf-8"))
        self.assertIsNone(call["PYTHONPATH"])
        self.assertEqual(call["isolated"], 1)
        self.assertEqual(Path(call["cwd"]).resolve(), out.resolve())

    def test_saved_token_reaches_the_child(self):
        make_runtime(self.home)
        token = self.fake_user / ".cache" / "huggingface" / "token"
        token.parent.mkdir(parents=True)
        token.write_text("not-a-real-token", encoding="utf-8")
        out = self.root / "work"
        motion.generate("a person walks", out_dir=out, timeout=120)
        call = json.loads((out / "motion.call.json").read_text(encoding="utf-8"))
        self.assertEqual(Path(call["HF_TOKEN_PATH"]), token)

    def test_incomplete_text_encoder_folder_is_not_passed(self):
        make_runtime(self.home)
        token = self.home / "hf" / "token"
        token.parent.mkdir(parents=True)
        token.write_text("x", encoding="utf-8")
        os.environ["TEXT_ENCODERS_DIR"] = str(self.root / "half-filled")
        out = self.root / "work"
        motion.generate("a person walks", out_dir=out, timeout=120)
        call = json.loads((out / "motion.call.json").read_text(encoding="utf-8"))
        self.assertIsNone(call["TEXT_ENCODERS_DIR"])

    def _seed_weights(self, hub: Path):
        snap = hub / ("models--" + motion.LLAMA_REPO.replace("/", "--")) / "snapshots" / "abc"
        snap.mkdir(parents=True)
        (snap / "config.json").write_text("{}", encoding="utf-8")
        (snap / "model-00001.safetensors").write_text("stub", encoding="utf-8")

    def test_weights_elsewhere_are_used_only_while_the_motion_hub_is_empty(self):
        user_hub = self.fake_user / ".cache" / "huggingface" / "hub"
        self._seed_weights(user_hub)
        hub, counted = motion.child_hub_cache()
        self.assertEqual((hub, counted), (user_hub, True))
        # Once the motion hub holds the Kimodo checkpoint, redirecting would hide it.
        self.seed_cache(motion.MODELS[0])
        hub, counted = motion.child_hub_cache()
        self.assertEqual((hub, counted), (self.home / "hf" / "hub", False))
        self.assertFalse(motion.llama_weights_cached())

    def test_failed_setup_removes_the_old_ready_marker(self):
        folder = make_runtime(self.home)
        failing = {"returncode": 1, "stdout": "", "stderr": "torch wheel not found"}
        with mock.patch.object(motion.audio, "uv_path", return_value="uv"), \
             mock.patch.object(motion.audio, "uv_environment", return_value={}), \
             mock.patch.object(motion, "run", return_value=failing):
            result = motion.setup(device="cpu", log=lambda *_: None)
        self.assertFalse(result[0]["ok"])
        self.assertFalse((folder / motion.MARKER).exists())


class SetupJsonContract(unittest.TestCase):
    """A8: --json means one document on stdout and nothing on stderr on success."""

    def test_motion_setup_progress_goes_into_the_document(self):
        def fake_setup(device="auto", log=print):
            log("[kimodo] torch for cpu")
            return [{"runtime": "kimodo", "ok": True}]

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(motion, "setup", side_effect=fake_setup), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["motion-setup", "kimodo", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(json.loads(out.getvalue())["progress"], ["[kimodo] torch for cpu"])


class ComfyInterpreterAnswer(Temp):
    """F7: one PowerShell start per root per process, not one per call."""

    def test_answer_is_kept(self):
        python = self.tmp / "python.exe"
        python.write_text("", encoding="utf-8")
        comfybackend._PYTHON_ANSWERS.clear()
        answer = {"returncode": 0, "stdout": f"{python}\n", "stderr": ""}
        with mock.patch.object(comfybackend.shutil, "which", return_value="powershell"), \
             mock.patch.object(comfybackend, "run", return_value=answer) as run:
            self.assertEqual(comfybackend.comfy_python(self.tmp), python)
            self.assertEqual(comfybackend.comfy_python(self.tmp), python)
        self.assertEqual(run.call_count, 1)
        comfybackend._PYTHON_ANSWERS.clear()


class GitRevision(Temp):
    """F8: inside a git hook GIT_DIR overrides `git -C`."""

    def test_git_location_variables_are_removed(self):
        (self.tmp / ".git").mkdir()
        with mock.patch.object(blenderskills, "run", return_value={"returncode": 0, "stdout": "abc\n"}) as run:
            self.assertEqual(blenderskills.revision(self.tmp), "abc")
        env = run.call_args.kwargs["env"]
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
            self.assertIn(name, env)
            self.assertIsNone(env[name])


class OwnerWalk(Temp):
    """F4: the shared cap starved later roots, nested roots were walked twice."""

    def _tree(self):
        first = self.tmp / "first"
        for index in range(30):
            (first / f"busy{index:02d}").mkdir(parents=True)
        nested = first / "busy00"
        second = self.tmp / "second"
        owner = second / "tools" / "comfy-forge"
        (owner / "TOOLS").mkdir(parents=True)
        (owner / "presets").mkdir()
        (owner / "TOOLS" / "image-stack.ps1").write_text("", encoding="utf-8")
        (owner / "presets" / "presets.json").write_text("{}", encoding="utf-8")
        (first / "node_modules" / "deep").mkdir(parents=True)
        return first, nested, second, owner

    def test_cap_is_per_root(self):
        first, _, second, owner = self._tree()
        self.assertEqual(providers._breadth_first([first, second], "comfy-forge", limit=10), owner)

    def test_nested_root_is_visited_once_and_noise_is_skipped(self):
        first, nested, second, _ = self._tree()
        walked = [os.path.normcase(str(path)) for path in providers._Walk([nested, first, second], 3, 100)]
        self.assertEqual(len(walked), len(set(walked)))
        self.assertNotIn(os.path.normcase(str(nested)), walked)
        self.assertFalse(any("node_modules" in item for item in walked))

    def test_one_walk_is_shared_inside_a_sweep(self):
        first, _, second, owner = self._tree()
        with providers._owner_walks():
            with mock.patch.object(providers._Walk, "_generate", wraps=providers._Walk._generate) as generate:
                providers._breadth_first([first, second], "comfy-forge")
                providers._breadth_first([first, second], "teardown")
        self.assertEqual(generate.call_count, 1)
        self.assertIsNone(providers._WALKS)


class RatifiedExtensions(Temp):
    """F9: a required ratified extension (Draco, Basis) is not 'unknown'."""

    def _required(self, names):
        path = make_glb(self.tmp / "m.glb")
        data = path.read_bytes()
        length = int.from_bytes(data[12:16], "little")
        doc = json.loads(data[20:20 + length])
        doc["extensionsUsed"] = list(names)
        doc["extensionsRequired"] = list(names)
        text = json.dumps(doc).encode()
        text += b" " * ((4 - len(text) % 4) % 4)
        rest = data[20 + length:]
        body = len(text).to_bytes(4, "little") + b"JSON" + text + rest
        path.write_bytes(data[:8] + (12 + len(body)).to_bytes(4, "little") + body)
        return {check["id"]: check for check in glb.validate_glb(path)["checks"]}

    def test_ratified_required_extensions_pass(self):
        checks = self._required(["KHR_draco_mesh_compression", "KHR_texture_basisu", "EXT_mesh_gpu_instancing"])
        self.assertEqual(checks["GLB-011"]["status"], "PASS")

    def test_unknown_required_extension_warns(self):
        checks = self._required(["VENDOR_secret_sauce"])
        self.assertEqual(checks["GLB-011"]["status"], "WARNING")
        self.assertIn("VENDOR_secret_sauce", checks["GLB-011"]["detail"])


class GimpSlowReply(unittest.TestCase):
    """F6: GIMP up and busy was reported as 'not reachable, open GIMP'."""

    def test_a_reply_timeout_says_so(self):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        held = []

        def accept():
            connection, _ = server.accept()
            held.append(connection)

        thread = threading.Thread(target=accept, daemon=True)
        thread.start()
        try:
            with mock.patch.object(gimp, "HOST", "127.0.0.1"):
                with self.assertRaises(gimp.GimpError) as caught:
                    gimp.Client(port=port, timeout=0.5)._exchange({"type": "get_image_metadata"})
        finally:
            thread.join(5)
            for connection in held:
                connection.close()
            server.close()
        self.assertIn("did not finish", str(caught.exception))
        self.assertIn("GIMP_MCP_TIMEOUT", str(caught.exception))


try:
    import numpy  # noqa: F401
    from PIL import Image, ImageDraw
    IMAGES = True
except ImportError:  # pragma: no cover - the images extra is optional
    IMAGES = False

from assetforge import lattice  # noqa: E402


def _stripes(width=400, height=520):
    picture = Image.new("RGB", (width, height), (240, 240, 240))
    draw = ImageDraw.Draw(picture)
    for x in range(150, 251, 10):
        draw.line([(x, 20), (x, height - 20)], fill=(10, 10, 10), width=3)
    return picture


def _count_runs(picture, row):
    import numpy as np

    line = np.asarray(picture.convert("L"))[row] < 128
    return int((line[1:] & ~line[:-1]).sum())


@unittest.skipUnless(IMAGES, "Pillow and numpy are not installed")
class CageInverse(unittest.TestCase):
    """A3: the fixed-point inverse diverged above amount ~50 (65 stripes for 23)."""

    def test_large_amounts_keep_every_stripe_and_converge(self):
        picture = _stripes()
        for amount in (50, 120, 150):
            stats = {}
            out = lattice.warp_image(picture, lattice.bands_2d("hourglass", amount, 0, 1.0), None, 1.0, stats)
            with self.subTest(amount=amount):
                self.assertEqual(_count_runs(out, int(0.6 * 520)), 11)
                self.assertLessEqual(stats["inverse_residual_px"], lattice.INVERSE_TOLERANCE + 1e-6)

    def test_scalar_inverse_round_trips(self):
        cage = lattice._Cage(400, 520, lattice.bands_2d("hourglass", 120, 0, 1.0), 200.0, 1.0)
        for x, y in ((200.0, 312.0), (130.0, 300.0), (260.0, 420.0)):
            sx, sy = cage.inverse(x, y)
            fx, fy = cage.forward(sx, sy)
            self.assertLess(math.hypot(fx - x, fy - y), 0.06)

    def test_clamped_end_holds_the_edge_value(self):
        # An undisplaced cage is the identity; just past the left edge it must
        # hold the edge value, not wrap to the far end of the first cell.
        flat = [{"cy": 0.5, "sigma_y": 0.1, "x": 0.0, "y": 0.0}]
        cage = lattice._Cage(1000, 1000, flat, 500.0, 1.0)
        self.assertAlmostEqual(cage.forward(-0.001, 500.0)[0], 0.0, places=3)
        self.assertAlmostEqual(cage.forward(999.0, 500.0)[0], 999.0, places=3)

    def test_mesh_fallback_reports_its_residual(self):
        stats = {}
        lattice._warp_mesh(_stripes(200, 260), lattice.bands_2d("hips", 60, 0, 1.0), None, 1.0, stats)
        self.assertLessEqual(stats["inverse_residual_px"], lattice.INVERSE_TOLERANCE + 1e-6)


@unittest.skipUnless(IMAGES, "Pillow and numpy are not installed")
class Lattice2dEvidence(unittest.TestCase):
    """A5: alpha decides a cut-out's extent; the change must go the asked way."""

    def test_cutout_extent_reads_alpha(self):
        sprite = Image.new("RGBA", (200, 100), (255, 255, 255, 0))
        ImageDraw.Draw(sprite).rectangle([60, 10, 130, 90], fill=(255, 255, 255, 255))
        self.assertEqual(lattice._extent(sprite, 20, 80), 71)

    def test_verdict_needs_the_right_direction_and_convergence(self):
        widen = {"band_cy_fraction": 0.6, "x_percent": 30.0, "width_before": 100, "width_after": 120}
        shrink = dict(widen, width_after=90)
        self.assertEqual(lattice.lattice_2d_verdict({"bands": [widen], "inverse_residual_px": 0.05})[0], "PASS")
        self.assertEqual(lattice.lattice_2d_verdict({"bands": [shrink], "inverse_residual_px": 0.05})[0], "WARNING")
        status, detail = lattice.lattice_2d_verdict({"bands": [widen], "inverse_residual_px": 3.0})
        self.assertEqual(status, "WARNING")
        self.assertIn("lower amount", detail)


class BoneSides(unittest.TestCase):
    """A4: Breast_L/Breast_R and Daz lPectoral/rPectoral once shared one side."""

    def test_sides_across_rig_conventions(self):
        table = {
            "DEF-breast.L": "L", "DEF-breast.R": "R", "Breast_L": "L", "Breast_R": "R", "breast_l": "L",
            "lPectoral": "L", "rPectoral": "R", "J_Sec_L_Bust1": "L", "J_Sec_R_Bust2": "R",
            "LeftBreast": "L", "RightBreast": "R", "hair.L.001": "L", "J_Bip_C_Chest": "C", "Root": "C",
            "lowerarm": "C", "spine": "C", "Breast": "C", "r_breast": "R",
        }
        for name, side in table.items():
            self.assertEqual(lattice.bone_side(name), side, name)

    def test_vrm_bust_is_a_chest_driver_ahead_of_the_torso(self):
        patterns = lattice.JIGGLE_DRIVER_PATTERNS["chest"]
        self.assertLess(patterns.index("bust"), patterns.index("chest"))


@unittest.skipUnless(IMAGES, "Pillow and numpy are not installed")
class EditMasks(unittest.TestCase):
    """A6: mask controls behind image-edit."""

    def test_centre_moves_a_multi_band_region_without_collapsing_it(self):
        def rows(mask):
            import numpy as np

            filled = np.nonzero(np.asarray(mask).max(axis=1) > 128)[0]
            return int(filled.min()), int(filled.max())

        plain = rows(lattice.region_mask(400, 800, "hourglass", feather=0))
        moved = rows(lattice.region_mask(400, 800, "hourglass", center=(0.5, 0.55), feather=0))
        self.assertAlmostEqual(moved[1] - moved[0], plain[1] - plain[0], delta=4)

    def test_inward_feather_is_zero_outside_the_shape(self):
        hard = lattice.region_mask(300, 400, "hips", feather=0)
        soft = lattice.inward_feather(hard, 12)
        import numpy as np

        h, s = np.asarray(hard), np.asarray(soft)
        self.assertEqual(int(s[h == 0].max()), 0)
        self.assertGreaterEqual(int(s.max()), 250)

    def test_protect_wins_over_the_mask(self):
        mask = Image.new("L", (10, 10), 255)
        keep = Image.new("L", (20, 20), 0)
        ImageDraw.Draw(keep).rectangle([0, 0, 9, 9], fill=255)
        effective = lattice.effective_mask(mask, keep)
        self.assertEqual(effective.getpixel((1, 1)), 0)
        self.assertEqual(effective.getpixel((8, 8)), 255)

    def test_mask_parameters_are_range_checked(self):
        for bad in ({"mask_region": "custom"}, {"mask_falloff": "10"}, {"mask_feather": "9999"},
                    {"mask_edge": "out"}, {"mask_center": "1.5,0.5"}):
            with self.subTest(bad=bad), self.assertRaises(lattice.LatticeError):
                lattice.validate_mask_params(bad)
        clean = lattice.validate_mask_params({"mask_region": "custom", "mask_center": "0.5,0.4", "mask_feather": 0})
        self.assertEqual((clean["feather"], clean["edge"]), (0.0, "inside"))


if __name__ == "__main__":
    unittest.main()
