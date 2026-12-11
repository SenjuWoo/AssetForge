"""0.20.0 lessons: morph/animation/genus GLB checks, Blender isolation, shape keys through
game-ready, procedural bakes, profile/noise/mask SDF nodes, silhouette fidelity, render
exposure, the organic-hero recipe and the PATH launchers. Blender passes run only when
Blender is installed."""

import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, run_cli

sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "src" / "assetforge" / "data" / "blender"))

import numpy as np  # noqa: E402

from assetforge import fidelity, providers, recipes, renderqa, runner, util  # noqa: E402
from assetforge.glb import validate_glb  # noqa: E402

import sdf_field  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


# ------------------------------------------------------------------ a small GLB writer
def _pad(data: bytes, filler: bytes) -> bytes:
    while len(data) % 4:
        data += filler
    return data


class Glb:
    """Accessors appended to one buffer; write() lays out the GLB."""

    def __init__(self):
        self.blob = b""
        self.views, self.accessors = [], []

    def add(self, values, kind: str, component: int = 5126, target: int | None = 34962) -> int:
        fmt = {5126: "f", 5125: "I"}[component]
        flat = [float(v) if fmt == "f" else int(v) for row in values for v in (row if isinstance(row, (list, tuple)) else [row])]
        data = struct.pack(f"<{len(flat)}{fmt}", *flat)
        offset = len(self.blob)
        self.blob = _pad(self.blob + data, b"\x00")
        view = {"buffer": 0, "byteOffset": offset, "byteLength": len(data)}
        if target:
            view["target"] = target
        self.views.append(view)
        accessor = {"bufferView": len(self.views) - 1, "componentType": component, "count": len(values), "type": kind}
        if kind == "VEC3" and component == 5126:
            arr = np.asarray(values, dtype=float)
            accessor["min"], accessor["max"] = arr.min(axis=0).tolist(), arr.max(axis=0).tolist()
        if kind == "SCALAR" and target is None:
            accessor["min"], accessor["max"] = [float(min(values))], [float(max(values))]
        self.accessors.append(accessor)
        return len(self.accessors) - 1

    def write(self, path: Path, doc: dict) -> Path:
        doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], **doc,
               "accessors": self.accessors, "bufferViews": self.views, "buffers": [{"byteLength": len(self.blob)}]}
        chunk = _pad(json.dumps(doc).encode(), b" ")
        total = 12 + 8 + len(chunk) + 8 + len(self.blob)
        with open(path, "wb") as fh:
            fh.write(struct.pack("<III", 0x46546C67, 2, total))
            fh.write(struct.pack("<II", len(chunk), 0x4E4F534A) + chunk)
            fh.write(struct.pack("<II", len(self.blob), 0x004E4942) + self.blob)
        return path


def _box(split: bool):
    """A unit cube: 8 shared corners, or 24 vertices split per face (UV-seam style)."""
    corners = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    if not split:
        return corners, [i for a, b, c, d in quads for i in (a, b, c, a, c, d)]
    pos, idx = [], []
    for quad in quads:
        base = len(pos)
        pos += [corners[i] for i in quad]
        idx += [base, base + 1, base + 2, base, base + 2, base + 3]
    return pos, idx


def _torus(major=1.0, minor=0.3, n=24, m=12):
    pos = []
    for i in range(n):
        for j in range(m):
            u, v = 2 * math.pi * i / n, 2 * math.pi * j / m
            pos.append(((major + minor * math.cos(v)) * math.cos(u), minor * math.sin(v), (major + minor * math.cos(v)) * math.sin(u)))
    idx = []
    for i in range(n):
        for j in range(m):
            a, b = i * m + j, ((i + 1) % n) * m + j
            c, d = ((i + 1) % n) * m + (j + 1) % m, i * m + (j + 1) % m
            idx += [a, b, c, a, c, d]
    return pos, idx


def _mesh_glb(path, pos, idx, targets=None, names=None, weights_anim=None, static_anim=False, node_weights=None):
    g = Glb()
    p = g.add(pos, "VEC3")
    i = g.add(idx, "SCALAR", 5125, 34963)
    primitive = {"attributes": {"POSITION": p}, "indices": i}
    mesh = {"name": "Body", "primitives": [primitive]}
    if targets is not None:
        primitive["targets"] = [{"POSITION": g.add(t, "VEC3")} for t in targets]
    if names is not None:
        mesh["extras"] = {"targetNames": names}
    node = {"mesh": 0, "name": "Body"}
    if node_weights is not None:
        node["weights"] = node_weights
    doc = {"nodes": [node], "meshes": [mesh]}
    if weights_anim is not None:
        keys, values = weights_anim
        t = g.add(keys, "SCALAR", 5126, None)
        o = g.add(values, "SCALAR", 5126, None)
        doc["animations"] = [{"name": "Pulse", "samplers": [{"input": t, "output": o}],
                              "channels": [{"sampler": 0, "target": {"node": 0, "path": "weights"}}]}]
    if static_anim:
        t = g.add([0.0, 1.0], "SCALAR", 5126, None)
        o = g.add([(0, 0, 0), (0, 0, 0)], "VEC3", 5126, None)
        doc["animations"] = [{"name": "Idle", "samplers": [{"input": t, "output": o}],
                              "channels": [{"sampler": 0, "target": {"node": 0, "path": "translation"}}]}]
    return g.write(Path(path), doc)


def _check(report, check_id):
    return next(c for c in report["checks"] if c["id"] == check_id)


class GlbMorphAnimationGenus(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="af-0200-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.pos, self.idx = _box(split=False)
        self.grow = [(0.1 * x, 0.1 * y, 0.1 * z) for x, y, z in self.pos]

    def test_named_driven_morphs_pass(self):
        path = _mesh_glb(self.tmp / "ok.glb", self.pos, self.idx, targets=[self.grow, [(0, 0.2, 0)] * 8],
                         names=["Swell", "Lift"], weights_anim=([0.0, 1.0, 2.0], [0, 0, 1, 0.5, 0, 0]))
        check = _check(validate_glb(path), "GLB-017")
        self.assertEqual(check["status"], "PASS", check)
        self.assertIn("Swell, Lift", check["detail"])
        self.assertEqual(_check(validate_glb(path), "GLB-018")["status"], "PASS")

    def test_target_with_wrong_row_count_fails(self):
        path = _mesh_glb(self.tmp / "bad.glb", self.pos, self.idx, targets=[self.grow[:5]], names=["Swell"])
        check = _check(validate_glb(path), "GLB-017")
        self.assertEqual(check["status"], "FAIL")
        self.assertIn("5 row(s) for 8 vertices", check["detail"])

    def test_name_count_mismatch_and_weight_keys_fail(self):
        path = _mesh_glb(self.tmp / "names.glb", self.pos, self.idx, targets=[self.grow, self.grow], names=["Only"])
        self.assertEqual(_check(validate_glb(path), "GLB-017")["status"], "FAIL")
        path = _mesh_glb(self.tmp / "keys.glb", self.pos, self.idx, targets=[self.grow, self.grow], names=["A", "B"],
                         weights_anim=([0.0, 1.0], [0, 1, 0]))
        check = _check(validate_glb(path), "GLB-017")
        self.assertEqual(check["status"], "FAIL")
        self.assertIn("2 key(s) x 2 weight(s)", check["detail"])

    def test_unnamed_undriven_and_empty_morphs_warn(self):
        path = _mesh_glb(self.tmp / "warn.glb", self.pos, self.idx, targets=[self.grow, [(0, 0, 0)] * 8])
        check = _check(validate_glb(path), "GLB-017")
        self.assertEqual(check["status"], "WARNING")
        self.assertIn("without extras.targetNames", check["detail"])
        self.assertIn("move no vertex", check["detail"])
        self.assertIn("no animation drives", check["detail"])

    def test_no_morphs_is_not_tested(self):
        path = _mesh_glb(self.tmp / "plain.glb", self.pos, self.idx)
        self.assertEqual(_check(validate_glb(path), "GLB-017")["status"], "NOT_TESTED")

    def test_static_animation_warns(self):
        path = _mesh_glb(self.tmp / "static.glb", self.pos, self.idx, static_anim=True)
        check = _check(validate_glb(path), "GLB-018")
        self.assertEqual(check["status"], "WARNING")
        self.assertIn("Idle", check["detail"])
        flat = _mesh_glb(self.tmp / "flatw.glb", self.pos, self.idx, targets=[self.grow, self.grow], names=["A", "B"],
                         weights_anim=([0.0, 1.0], [0.3, 0.7, 0.3, 0.7]))
        self.assertEqual(_check(validate_glb(flat), "GLB-018")["status"], "WARNING")

    def test_genus_welds_seams_and_counts_handles(self):
        pos, idx = _box(split=True)
        report = validate_glb(_mesh_glb(self.tmp / "cube.glb", pos, idx))
        check = _check(report, "GLB-019")
        self.assertEqual(check["status"], "PASS", check)
        self.assertIn("1 closed (genus 0)", check["detail"])
        pos, idx = _torus()
        torus = _mesh_glb(self.tmp / "torus.glb", pos, idx)
        self.assertIn("genus 1", _check(validate_glb(torus), "GLB-019")["detail"])
        check = _check(validate_glb(torus, expect_genus=0), "GLB-019")
        self.assertEqual(check["status"], "FAIL")
        self.assertIn("see-through", check["detail"])
        self.assertEqual(_check(validate_glb(torus, expect_genus=1), "GLB-019")["status"], "PASS")

    def test_open_surface_is_reported_open(self):
        pos, idx = _box(split=False)
        report = validate_glb(_mesh_glb(self.tmp / "open.glb", pos, idx[:-6]))
        self.assertIn("1 open", _check(report, "GLB-019")["detail"])

    def test_cli_expect_genus(self):
        pos, idx = _torus()
        torus = _mesh_glb(self.tmp / "t.glb", pos, idx)
        result = run_cli(["validate", str(torus), "--expect-genus", "0", "--json"], cwd=self.tmp)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("GLB-019", result.stdout)
        result = run_cli(["validate", str(torus), "--expect-genus", "1", "--json"], cwd=self.tmp)
        genus = next(c for c in json.loads(result.stdout)["checks"] if c["id"] == "GLB-019")
        self.assertEqual(genus["status"], "PASS")

    def test_genus_param_parsing(self):
        self.assertIsNone(runner._genus_param({}))
        self.assertIsNone(runner._genus_param({"expect_genus": ""}))
        self.assertEqual(runner._genus_param({"expect_genus": "1"}), 1)
        with self.assertRaises(runner.RunFailed):
            runner._genus_param({"expect_genus": "one"})
        with self.assertRaises(runner.RunFailed):
            runner._genus_param({"expect_genus": "-1"})


class BlenderIsolation(unittest.TestCase):
    def test_blender_env_redirects_user_extensions(self):
        old = os.environ.pop("ASSETFORGE_BLENDER_ISOLATE", None)
        try:
            env = util.blender_env({"X": "1"})
            self.assertEqual(env["X"], "1")
            self.assertIn("assetforge-blender-user-extensions", env["BLENDER_USER_EXTENSIONS"])
            self.assertEqual(util.blender_env({"BLENDER_USER_EXTENSIONS": "mine"})["BLENDER_USER_EXTENSIONS"], "mine")
            os.environ["ASSETFORGE_BLENDER_ISOLATE"] = "0"
            self.assertNotIn("BLENDER_USER_EXTENSIONS", util.blender_env({}))
        finally:
            os.environ.pop("ASSETFORGE_BLENDER_ISOLATE", None)
            if old is not None:
                os.environ["ASSETFORGE_BLENDER_ISOLATE"] = old

    def test_is_blender(self):
        self.assertTrue(util.is_blender(r"C:\Program Files\Blender\blender.exe"))
        self.assertTrue(util.is_blender("/usr/bin/blender"))
        self.assertFalse(util.is_blender("blender-launcher.exe"))
        self.assertFalse(util.is_blender("python"))

    def test_no_script_resets_preferences_or_assigns_a_lone_eevee_id(self):
        sources = list((ROOT / "src" / "assetforge" / "data" / "blender").glob("*.py"))
        sources += [ROOT / "src" / "assetforge" / "blender_sample.py", *sorted((ROOT / "examples").glob("*.py"))]
        offenders = []
        for path in sources:
            text = path.read_text(encoding="utf-8")
            code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
            if "read_factory_settings(" in code:
                offenders.append(f"{path.name}: read_factory_settings resets preferences (extension wheel sync)")
            if path.name != "afblender.py" and re.search(r"engine\s*=\s*[\"']BLENDER_EEVEE(_NEXT)?[\"']", code):
                offenders.append(f"{path.name}: assigns one EEVEE id; use afblender.eevee_engine(scene)")
        self.assertEqual(offenders, [])


class SdfNodes(unittest.TestCase):
    ROWS = [[0.0, 0.05, 0.05], [0.2, 0.35, 0.33], [0.5, 0.45, 0.47], [0.8, 0.35, 0.36], [1.0, 0.04, 0.04]]

    def test_polygon_sdf_sign_and_distance(self):
        square = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=float)
        d = sdf_field.polygon_sdf(np.array([[0.5, 0.5], [2.0, 0.5], [0.5, -0.25]]), square)
        np.testing.assert_allclose(d, [-0.5, 1.0, 0.25], atol=1e-9)

    def test_profile_extrusion(self):
        node = sdf_field.build({"profile": {"rows": self.ROWS, "plane": "xz", "depth": 0.3}})
        d = sdf_field.evaluate(node, np.array([[0, 0, 0.5], [0.0, 0.0, 1.5], [0, 0.5, 0.5], [0.44, 0, 0.5]]))
        self.assertLess(d[0], -0.1)
        self.assertGreater(d[1], 0.4)
        self.assertAlmostEqual(float(d[2]), 0.35, delta=0.01)
        self.assertLess(abs(float(d[3])), 0.03)
        self.assertTrue(np.all(node.bounds[0] <= np.array([-0.47, -0.15, 0.0])))

    def test_rings_follow_the_outline(self):
        node = sdf_field.build({"rings": {"profile": {"rows": self.ROWS}, "offsets": [-0.06], "width": 0.03,
                                          "height": 0.02, "at": -0.2}})
        on_ring = sdf_field.evaluate(node, np.array([[0.41, -0.2, 0.5]]))[0]
        centre = sdf_field.evaluate(node, np.array([[0.0, -0.2, 0.5]]))[0]
        self.assertLess(on_ring, 0)
        self.assertGreater(centre, 0.3)

    def test_noise_is_deterministic_and_bounded(self):
        base = {"sphere": {"c": [0, 0, 0], "r": 0.5}}
        a = sdf_field.build({"noise": base, "amp": 0.02, "freq": 8, "seed": 3})
        b = sdf_field.build({"noise": base, "amp": 0.02, "freq": 8, "seed": 3})
        plain = sdf_field.build(base)
        P = np.random.default_rng(1).uniform(-0.6, 0.6, (2000, 3)).astype(np.float32)
        da, db, dp = (sdf_field.evaluate(n, P) for n in (a, b, plain))
        np.testing.assert_array_equal(da, db)
        self.assertLessEqual(float(np.max(np.abs(da - dp))), 0.0201)
        self.assertGreater(float(np.std(da - dp)), 0.001)

    def test_masks_are_collected_and_validated(self):
        _, settings = sdf_field.build_spec(json.loads((FIXTURES / "profile-portal.json").read_text(encoding="utf-8")))
        self.assertEqual([name for name, _, _ in settings["masks"]], ["skin", "rim"])
        with self.assertRaises(sdf_field.SpecError):
            sdf_field.build_spec({"root": {"union": [{"sphere": {"c": [0, 0, 0], "r": 1}, "mask": "a"},
                                                     {"sphere": {"c": [1, 0, 0], "r": 1}, "mask": "a"}]}})
        with self.assertRaises(sdf_field.SpecError):
            sdf_field.build_spec({"root": {"sphere": {"c": [0, 0, 0], "r": 1}, "mask": "bad name"}})
        with self.assertRaises(sdf_field.SpecError):
            sdf_field.build({"profile": {"rows": [[0, 1, 1]]}})


class Fidelity(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="af-fid-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _photo(self):
        from PIL import Image, ImageDraw

        img = Image.new("RGB", (400, 300), (200, 200, 200))
        ImageDraw.Draw(img).rectangle([100, 50, 299, 249], fill=(200, 40, 40))
        path = self.tmp / "ref.png"
        img.save(path)
        return path

    def test_measure_profile_of_a_rectangle(self):
        table = fidelity.measure_profile(self._photo(), scale=0.005, center=200, step=10)
        self.assertAlmostEqual(table["height_m"], 0.95, delta=0.06)
        widths = {round(r[1] + r[2], 3) for r in table["rows"]}
        self.assertEqual(widths, {1.0})
        result = run_cli(["measure-profile", str(self.tmp / "ref.png"), "--scale", "0.005", "--out",
                          str(self.tmp / "p.json"), "--json"], cwd=self.tmp)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.tmp / "p.json").is_file())

    def test_compare_cube_with_matching_and_wrong_profiles(self):
        pos, idx = _box(split=True)
        glb = _mesh_glb(self.tmp / "cube.glb", [(x - 0.5, y, z) for x, y, z in pos], idx)
        good = fidelity.compare(glb, {"plane": "xz", "rows": [[0, 0.5, 0.5], [1, 0.5, 0.5]], "smooth": 1},
                                cell=0.01, overlay=self.tmp / "o.png")
        self.assertEqual(good["status"], "PASS")
        self.assertGreater(good["iou"], 0.95)
        self.assertLess(good["mean_edge_error_m"], 0.015)
        self.assertTrue((self.tmp / "o.png").is_file())
        bad = fidelity.compare(glb, {"plane": "xz", "rows": [[0, 0.2, 0.2], [1, 0.2, 0.2]], "smooth": 1}, cell=0.01)
        self.assertEqual(bad["status"], "FAIL")
        (self.tmp / "bad.json").write_text(json.dumps({"rows": [[0, 0.2, 0.2], [1, 0.2, 0.2]]}), encoding="utf-8")
        result = run_cli(["fidelity", str(glb), "--profile", str(self.tmp / "bad.json")], cwd=self.tmp)
        self.assertEqual(result.returncode, 5)


class Exposure(unittest.TestCase):
    def test_exposure_check(self):
        from PIL import Image

        tmp = Path(tempfile.mkdtemp(prefix="af-exp-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        good = np.full((100, 100, 3), 20, np.uint8)
        good[20:80, 20:80] = 130
        dark = np.full((100, 100, 3), 5, np.uint8)
        dark[20:80, 20:80] = 30
        blown = np.full((100, 100, 3), 20, np.uint8)
        blown[10:90, 10:90] = 255
        for name, arr in (("good", good), ("dark", dark), ("blown", blown)):
            Image.fromarray(arr).save(tmp / f"{name}.png")
        self.assertEqual(renderqa.exposure_check([tmp / "good.png"])["status"], "PASS")
        self.assertEqual(renderqa.exposure_check([tmp / "dark.png"])["status"], "WARNING")
        self.assertIn("blown.png", renderqa.exposure_check([tmp / "good.png", tmp / "blown.png"])["detail"])


class RecipesAndLaunchers(unittest.TestCase):
    def test_new_params_and_recipe(self):
        hero = recipes.get("organic-hero")
        self.assertEqual(hero["steps"], ["blender.sdf_sculpt", "blender.flatten", "glb.validate", "asset.record"])
        self.assertEqual(hero["params"]["bake"]["default"], "2048")
        self.assertIn("bake", recipes.get("blender-flatten")["params"])
        self.assertIn("animations", recipes.get("mesh-gameready")["params"])
        self.assertIn("tier", recipes.get("sdf-sculpt")["params"])
        for rid in ("glb-inspect", "mesh-gameready", "print-qa", "sdf-sculpt"):
            self.assertIn("expect_genus", recipes.get(rid)["params"], rid)

    def test_bin_launchers_exist_and_ship(self):
        self.assertTrue((ROOT / "bin" / "assetforge").is_file())
        self.assertTrue((ROOT / "bin" / "assetforge.cmd").is_file())
        self.assertIn(b"\r\n", (ROOT / "bin" / "assetforge.cmd").read_bytes())
        self.assertNotIn(b"\r\n", (ROOT / "bin" / "assetforge").read_bytes())
        self.assertIn('"bin"', (ROOT / "scripts" / "build_release.py").read_text(encoding="utf-8"))
        install = (ROOT / "Install.ps1").read_text(encoding="utf-8")
        self.assertIn("[switch]$AddToPath", install)
        self.assertIn("on_path", install)

    @unittest.skipUnless(shutil.which("bash"), "needs bash")
    def test_bash_launcher_runs(self):
        # Forward slashes: Git Bash reads C:/x paths, not C:\\x ones. WSL's bash cannot run a Windows venv.
        bash = shutil.which("bash")
        if os.name == "nt" and "system32" in str(bash).lower():
            self.skipTest("only WSL bash on PATH")
        result = subprocess.run([bash, (ROOT / "bin" / "assetforge").as_posix(), "--version"], capture_output=True,
                                text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r"\d+\.\d+\.\d+")


def _blender():
    blender = providers.get("blender")
    return blender if blender.get("available") else None


@unittest.skipUnless(_blender(), "Blender is not installed")
class BlenderLessons(unittest.TestCase):
    """Real Blender runs: shape keys through game-ready, a procedural bake, the organic-hero preview."""

    @classmethod
    def setUpClass(cls):
        cls.blender = _blender()
        cls.tmp = Path(tempfile.mkdtemp(prefix="af-0200-blender-"))
        result = run_cli(["init", "proj"], cwd=cls.tmp)
        assert result.returncode == 0, result.stderr
        cls.proj = cls.tmp / "proj"

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _fixture(self, script, out):
        result = subprocess.run([self.blender["path"], "-b", "--python", str(FIXTURES / script), "--", str(out)],
                                capture_output=True, text=True, timeout=300, env=util.blender_env(dict(os.environ)))
        self.assertTrue(out.is_file(), result.stdout[-2000:] + result.stderr[-2000:])
        return out

    def _run(self, *args):
        result = run_cli(["run", *args, "--json"], cwd=self.proj)
        self.assertEqual(result.returncode, 0, result.stdout[-3000:] + result.stderr[-3000:])
        return json.loads(result.stdout)

    def test_gameready_keeps_shape_keys_and_animation(self):
        source = self._fixture("make_morph_glb.py", self.tmp / "blob.glb")
        payload = self._run("mesh-gameready", "--input", str(source), "--set", "tris=1200")
        out = next(self.proj.glob("assets/*/outputs/blob-gameready.glb"))
        report = validate_glb(out)
        morph = _check(report, "GLB-017")
        self.assertEqual(morph["status"], "PASS", morph)
        self.assertIn("Swell, Lean", morph["detail"])
        self.assertEqual(_check(report, "GLB-018")["status"], "PASS")
        step = next(s for s in payload["job"]["steps"] if s["name"] == "blender.gameready")
        self.assertIn("shape keys kept: Blob 2", step["detail"])

    def test_flatten_bake_keeps_the_procedural_look(self):
        source = self._fixture("make_bake_blend.py", self.tmp / "orb.blend")
        self._run("blender-flatten", "--input", str(source), "--set", "bake=512", "--set", "bake_tris=1500")
        out = next(self.proj.glob("assets/orb-*/outputs/orb-baked.glb"))
        maps = sorted(p.name for p in out.parent.glob("orb-baked-textures/*.png"))
        self.assertEqual(len(maps), 5, maps)
        from PIL import Image

        base = np.asarray(Image.open(out.parent / "orb-baked-textures" / "orb-baked_Orb_BaseColor.png").convert("RGB"))
        self.assertGreater(float(base.std()), 10.0, "a baked noise graph is not a flat colour")
        report = validate_glb(out)
        self.assertEqual(_check(report, "GLB-015")["status"], "PASS")
        self.assertEqual(_check(report, "GLB-017")["status"], "PASS")
        doc_names = {m.get("name") for m in json.loads(out.read_bytes()[20:20 + struct.unpack_from("<I", out.read_bytes(), 12)[0]])["meshes"]}
        self.assertFalse(any("__af_" in str(n) for n in doc_names), doc_names)

    def test_organic_hero_preview(self):
        spec = self.tmp / "portal.json"
        shutil.copy(FIXTURES / "profile-portal.json", spec)
        self._run("organic-hero", "--input", str(spec), "--set", "tier=preview", "--set", "bake=512",
                  "--set", "bake_tris=3000", "--set", "expect_genus=0", "--set", "previews=false")
        out = next(self.proj.glob("assets/portal-organic-hero*/outputs/portal-baked.glb"))
        self.assertEqual(_check(validate_glb(out, expect_genus=0), "GLB-019")["status"], "PASS")
        profile = {"plane": "xz", "rows": SdfNodes.ROWS}
        self.assertGreaterEqual(fidelity.compare(out, profile, cell=0.01)["iou"], 0.8)


if __name__ == "__main__":
    unittest.main()
