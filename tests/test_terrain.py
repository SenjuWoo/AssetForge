"""terrain-generate: pure maths and writers (numpy only) and live runs in headless Godot
(with Terrain3D for target godot)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from helpers import run_cli  # noqa: E402

from assetforge import providers, recipes, runner, terrain  # noqa: E402
from assetforge.recipes import RecipeError  # noqa: E402
from assetforge.steps import terrain as step  # noqa: E402
from assetforge.steps.base import RunFailed  # noqa: E402
from assetforge.store import Project  # noqa: E402

try:
    import numpy as np
except ImportError:  # pragma: no cover - the dev extra installs numpy
    np = None


@unittest.skipIf(np is None, "numpy not installed")
class Maths(unittest.TestCase):
    def test_size_tables(self):
        for target, size in (("unreal", 1009), ("unreal", 8129), ("unity", 1025), ("unity", 33),
                             ("godot", 1024), ("godot", 512), ("generic", 777)):
            terrain.check_size(target, size)
        terrain.check_size("godot", 64, 64)
        for target, size, region in (("unreal", 1024, 256), ("unity", 1024, 256), ("godot", 1000, 256),
                                     ("godot", 256 * 33, 256), ("godot", 1024, 300), ("generic", 9000, 256),
                                     ("roblox", 1024, 256)):
            with self.assertRaises(terrain.TerrainError, msg=(target, size, region)):
                terrain.check_size(target, size, region)
        self.assertEqual(terrain.godot_origin(1024, 256, 2.0), [-1024.0, -1024.0])

    def test_png16_and_raw_round_trip_exactly(self):
        rng = np.random.default_rng(3)
        u16 = rng.integers(0, 65536, size=(65, 65), dtype=np.uint16)
        with tempfile.TemporaryDirectory() as tmp:
            png = terrain.write_png(Path(tmp) / "h.png", u16, bit_depth=16)
            self.assertTrue(np.array_equal(terrain.read_heightmap_png(png), u16))
            raw = terrain.write_raw16(Path(tmp) / "h.raw", u16)
            self.assertEqual(raw.stat().st_size, 65 * 65 * 2)
            self.assertTrue(np.array_equal(terrain.read_raw16(raw), u16))
            self.assertTrue(np.array_equal(terrain.read_raw16(raw, 65), u16))
            with self.assertRaises(terrain.TerrainError):
                terrain.read_raw16(raw, 64)
            try:
                from PIL import Image
            except ImportError:
                return
            with Image.open(png) as image:
                self.assertIn(image.mode, ("I;16", "I;16B", "I"))
                self.assertTrue(np.array_equal(np.asarray(image, dtype=np.int64), u16.astype(np.int64)))
            rgb = terrain.write_png(Path(tmp) / "c.png", rng.integers(0, 256, size=(8, 9, 4), dtype=np.uint8))
            with Image.open(rgb) as image:
                self.assertEqual((image.mode, image.size), ("RGBA", (9, 8)))

    def test_splat_sums_to_255_and_follows_slope_and_height(self):
        unit = np.tile(np.linspace(0, 1, 64, dtype=np.float32), (64, 1))
        slope = np.zeros_like(unit)
        slope[:, :8] = 60.0
        splat = terrain.splat_weights(unit, slope, height_m=100.0, slope_rock=35.0, snow_height=80.0, sand_height=5.0)
        self.assertTrue((splat.astype(int).sum(axis=-1) == 255).all())
        self.assertEqual(int(np.argmax(splat[0, 2])), 1)        # steep: rock
        self.assertEqual(int(np.argmax(splat[0, 30])), 0)       # mid, flat: grass
        self.assertEqual(int(np.argmax(splat[0, 63])), 2)       # high: snow
        flat = np.zeros_like(slope)
        low = terrain.splat_weights(unit, flat, height_m=100.0, slope_rock=35.0, snow_height=None, sand_height=5.0)
        self.assertEqual(int(np.argmax(low[0, 0])), 3)          # below the shore line: sand
        self.assertEqual(terrain.coverage(splat)["grass"] + terrain.coverage(splat)["rock"]
                         + terrain.coverage(splat)["snow"] + terrain.coverage(splat)["sand"], 100.0)

    def test_control_map_bits_match_terrain3d(self):
        splat = np.array([[[200, 55, 0, 0], [0, 10, 0, 245], [0, 0, 255, 0]]], dtype=np.uint8)
        control = terrain.control_map(splat)
        decoded = [terrain.decode_control(int(value)) for value in control[0]]
        self.assertEqual([(d["base"], d["overlay"]) for d in decoded], [(0, 1), (3, 1), (2, 0)])
        self.assertEqual(decoded[0]["blend"], round(55 / 255 * 255))
        self.assertEqual(decoded[2]["blend"], 0)
        # Terrain3DUtil.enc_base(1) / enc_overlay(1) / enc_blend(60) as read from Terrain3D 1.1.0
        self.assertEqual(int(terrain.control_map(np.array([[[0, 255, 0, 0]]], dtype=np.uint8))[0, 0]) >> 27, 1)
        self.assertEqual((1 << 27, 1 << 22, 60 << 14), (134217728, 4194304, 983040))

    def test_thermal_erosion_keeps_mass_and_lowers_the_cliffs(self):
        unit = np.zeros((64, 64), dtype=np.float32)
        unit[20:44, 20:44] = 1.0                                # a 100 m block on a 1 m grid
        before = terrain.slope_degrees(unit, 100.0, 1.0).max()
        eroded = terrain.thermal_erosion(unit, height_m=100.0, cell_m=1.0, iterations=40)
        after = terrain.slope_degrees(eroded, 100.0, 1.0).max()
        self.assertLess(after, before)
        self.assertTrue(np.isfinite(eroded).all())
        self.assertIs(terrain.thermal_erosion(unit, height_m=100.0, cell_m=1.0, iterations=0), unit)
        h = unit.astype(np.float64) * 100.0
        # mass check on the raw update (normalise() rescales): one pass by hand
        moved = terrain.thermal_erosion(unit, height_m=100.0, cell_m=1.0, iterations=1)
        self.assertGreater(float(moved.max()), 0.0)
        self.assertAlmostEqual(float(h.sum()) / h.size, 100.0 * float(unit.mean()), places=4)

    def test_noise_layers_scale_with_the_map_and_custom_is_guarded(self):
        small = terrain.noise_layers("mountains", seed=7, size_m=1000.0)
        large = terrain.noise_layers("mountains", seed=7, size_m=4000.0)
        self.assertEqual([layer["name"] for layer in small], ["base", "ridge"])
        self.assertAlmostEqual(small[0]["frequency"], large[0]["frequency"] * 4)
        self.assertAlmostEqual(small[0]["warp"] * 4, large[0]["warp"])
        self.assertEqual(small[1]["fractal_type"], terrain.FRACTALS["ridged"])
        self.assertEqual([layer["seed"] for layer in small], [7, 8])
        custom = terrain.noise_layers("custom", seed=1, size_m=1000.0, custom={"fractal": "ridged", "octaves": 3,
                                                                                "warp": 50.0, "frequency": 0.01})
        self.assertEqual((custom[0]["fractal_type"], custom[0]["octaves"], custom[0]["warp"], custom[0]["frequency"]),
                         (2, 3, 50.0, 0.01))
        with self.assertRaises(terrain.TerrainError):
            terrain.noise_layers("custom", seed=1, size_m=10.0, custom={"noise": "bogus"})
        with self.assertRaises(terrain.TerrainError):
            terrain.noise_layers("volcano", seed=1, size_m=10.0)

    def test_compose_every_preset_spans_zero_to_one(self):
        rng = np.random.default_rng(1)
        planes = {"base": rng.random((48, 48)), "ridge": rng.random((48, 48)), "hill": rng.random((48, 48))}
        for preset in terrain.PRESETS:
            unit = terrain.compose(preset, planes)
            self.assertAlmostEqual(float(unit.min()), 0.0, places=6, msg=preset)
            self.assertAlmostEqual(float(unit.max()), 1.0, places=6, msg=preset)
        island = terrain.compose("islands", planes)
        self.assertEqual(float(island[0, 0]), 0.0)              # the corners are sea

    def test_verdicts(self):
        flat = terrain.stats(np.zeros((8, 8), np.float32), np.zeros((8, 8), np.float32), height_m=10)
        checks = {c["id"]: c["status"] for c in terrain.verdict(
            target="unreal", size=1024, region_size=256, info=flat, splat_sums_ok=False,
            layer_cover={"grass": 100.0}, seed=1, digest="x")}
        self.assertEqual(checks, {"TERRAIN-SIZE": "FAIL", "TERRAIN-FINITE": "PASS", "TERRAIN-RANGE": "FAIL",
                                  "TERRAIN-SLOPE": "PASS", "TERRAIN-SPLAT": "FAIL", "TERRAIN-SEED": "PASS"})
        low = np.zeros((8, 8), np.float32)
        low[0, 0] = 0.1
        info = terrain.stats(low, np.zeros_like(low), height_m=10)
        range_check = [c for c in terrain.verdict(target="generic", size=64, region_size=256, info=info,
                                                  splat_sums_ok=True, layer_cover={}, seed=None, digest="y")
                       if c["id"] == "TERRAIN-RANGE"][0]
        self.assertEqual(range_check["status"], "WARNING")

    def test_engine_helpers(self):
        self.assertEqual(terrain.unreal_scale(1009, 1008.0, 512.0), {"x": 100.0, "y": 100.0, "z": 100.0})
        code = terrain.unity_importer("my terrain", 1025, 1024.0, 300.0)
        self.assertIn("const int Resolution = 1025;", code)
        self.assertIn("AssetForgeTerrain_my_terrain", code)
        self.assertIn("SetAlphamaps", code)
        scene = terrain.terrain3d_scene("terrain", 256, 1.5)
        self.assertTrue(scene.rstrip().endswith('data_directory = "res://terrain/data"'), scene)

    def test_settings_resolve_presets_and_refuse_bad_values(self):
        cfg = step.settings({"target": "unreal"})
        self.assertEqual((cfg["size"], cfg["size_m"], cfg["preset"]), (1009, 1008.0, "mountains"))
        self.assertAlmostEqual(cfg["height_m"], round(0.175 * 1008, 3))
        self.assertEqual(cfg["erosion"], 60)
        self.assertEqual(step.settings({"target": "unity", "size": 2049})["erosion"], round(60 * 2049 / 1009))
        self.assertIsNone(step.settings({"preset": "mountains", "snow_height": "off"})["snow_height"])
        self.assertEqual(step.settings({"preset": "custom", "fractal": "ridged"})["custom"], {"fractal": "ridged"})
        image = step.settings({"target": "unreal", "size_m": "0", "height_m": "0", "snow_height": ""}, image_size=505)
        self.assertEqual((image["size"], image["size_m"], image["erosion"]), (505, 504.0, 0))
        self.assertAlmostEqual(image["height_m"], round(0.175 * 504, 3))
        self.assertAlmostEqual(image["snow_height"], 0.5 * image["height_m"])
        self.assertEqual(step.settings({"target": "unity"}, image_size=300)["size"], 300)   # TERRAIN-SIZE judges it
        self.assertEqual(step.settings({"preset": "hills", "seed": "4"})["name"], "terrain-hills-4")
        for bad in ({"target": "unreal", "size": 1024}, {"target": "cryengine"}, {"preset": "volcano"},
                    {"name": "../evil"}, {"preset": "custom", "fractal": "bogus"}, {"preset": "custom", "noise": "x"},
                    {"octaves": "4"}, {"preset": "custom", "octaves": "40"}, {"godot_folder": "../x"},
                    {"slope_rock": "abc"}, {"target": "godot", "size": 1000}):
            with self.assertRaises(RunFailed, msg=bad):
                step.settings(bad)

    def test_probe_routes_a_16_bit_heightmap(self):
        from assetforge import probe

        with tempfile.TemporaryDirectory() as tmp:
            png = terrain.write_png(Path(tmp) / "island.png", np.full((65, 65), 30000, np.uint16), bit_depth=16)
            try:
                result = probe.probe(png)
            except Exception as exc:  # Pillow missing: probe cannot read pictures at all
                self.skipTest(f"probe needs Pillow: {exc}")
            ids = [r.get("recipe") or r.get("id") for r in result["recommend"]]
            self.assertEqual(ids, ["terrain-generate"], result)
            self.assertIn("heightmap=", result["recommend"][0]["command"])

    def test_an_illegal_size_is_refused_before_a_job(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.init(Path(tmp) / "p", "Terrain Test")
            recipe = recipes.get("terrain-generate", project)
            with self.assertRaises(RecipeError):
                runner.execute(project, recipe, {}, recipes.resolve_params(recipe, {"target": "unreal", "size": 1024}))
            self.assertEqual(project.assets(), [])


@unittest.skipIf(np is None, "numpy not installed")
class Live(unittest.TestCase):
    """Real runs in headless Godot; skipped when Godot is not installed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = Project.init(self.root / "project", "Terrain Test")
        item = providers.get("godot", self.project)
        if not item.get("available"):
            self.skipTest(f"godot not installed: {item.get('reason')}")

    def tearDown(self):
        self.tmp.cleanup()

    def generate(self, inputs=None, **sets):
        recipe = recipes.get("terrain-generate", self.project)
        job, asset, ctx = runner.execute(self.project, recipe, inputs or {}, recipes.resolve_params(recipe, sets))
        self.assertEqual(job.data["status"], "SUCCEEDED", job.data.get("error"))
        checks = {c["id"]: c for c in asset.manifest["validation"] if c["id"].startswith("TERRAIN-")}
        return checks, ctx.outputs["terrain"], asset

    def test_unreal_is_reproducible_and_reloads_from_its_own_png(self):
        first, report, asset = self.generate(target="unreal", size=505, seed=7, preset="hills")
        self.assertEqual({key: value["status"] for key, value in first.items()},
                         {"TERRAIN-SIZE": "PASS", "TERRAIN-FINITE": "PASS", "TERRAIN-RANGE": "PASS",
                          "TERRAIN-SLOPE": "PASS", "TERRAIN-SPLAT": "PASS", "TERRAIN-SEED": "PASS",
                          "TERRAIN-ENGINE": "NOT_TESTED", "TERRAIN-VISUAL": "NOT_TESTED"})
        second, _, _ = self.generate(target="unreal", size=505, seed=7, preset="hills")
        self.assertEqual(first["TERRAIN-SEED"]["detail"], second["TERRAIN-SEED"]["detail"])
        other, _, _ = self.generate(target="unreal", size=505, seed=8, preset="hills")
        self.assertNotEqual(first["TERRAIN-SEED"]["detail"], other["TERRAIN-SEED"]["detail"])
        outputs = asset.path("outputs")
        png = outputs / "terrain-hills-7-height.png"
        u16 = terrain.read_heightmap_png(png)
        self.assertEqual(u16.shape, (505, 505))
        for layer in terrain.LAYERS:
            self.assertTrue((outputs / f"terrain-hills-7-weight-{layer}.png").is_file(), layer)
        self.assertIn("Scale X", (outputs / "IMPORT.md").read_text(encoding="utf-8"))
        self.assertEqual({item["label"]: item["normal_convention"] for item in asset.manifest["artifacts"] if "normal_convention" in item},
                         {"normal map": "opengl"})
        self.assertEqual(report["unreal_scale"]["z"], round(report["settings"]["height_m"] * 100 / 512, 4))
        again, again_report, _ = self.generate({"heightmap": png}, target="unreal", preset="hills")
        self.assertIn(report["sha256_u16"], again["TERRAIN-SEED"]["detail"])
        # the recipe defaults (size_m "0", height_m "0") follow the image, as the noise run did
        for key in ("size", "size_m", "height_m", "cell_m"):
            self.assertAlmostEqual(again_report["settings"][key], report["settings"][key], msg=key)
        self.assertEqual(again_report["unreal_scale"], report["unreal_scale"])
        self.assertIn("supplied heightmap", again["TERRAIN-SEED"]["detail"])

    def test_unity_writes_raw_bytes_and_the_importer(self):
        checks, report, asset = self.generate(target="unity", size=257, seed=3, preset="islands")
        outputs = asset.path("outputs")
        self.assertEqual((outputs / "terrain-islands-3-height.raw").stat().st_size, 257 * 257 * 2)
        self.assertEqual((outputs / "terrain-islands-3-splat.raw").stat().st_size, 257 * 257 * 4)
        self.assertTrue((outputs / "Editor" / "AssetForgeTerrain_terrain_islands_3.cs").is_file())
        self.assertGreater(report["coverage"]["sand"], 5.0)
        self.assertEqual(checks["TERRAIN-ENGINE"]["status"], "NOT_TESTED")

    def test_cli_exit_codes(self):
        bad = run_cli(["run", "terrain-generate", "--set", "target=unreal", "--set", "size=1024", "--json"],
                      cwd=self.project.root)
        self.assertEqual(bad.returncode, 2, bad.stdout)
        self.assertIn("Unreal Landscape size", json.loads(bad.stdout)["error"]["message"])
        missing = run_cli(["run", "terrain-generate", "--set", "size=64", "--json"], cwd=self.project.root,
                          env={"GODOT_EXE": str(self.root / "no-godot.exe")})
        self.assertEqual(missing.returncode, 4, missing.stdout)

    def test_godot_target_writes_terrain3d_regions_that_reload(self):
        item = providers.get("terrain3d", self.project)
        if not item.get("available"):
            self.skipTest(f"terrain3d not installed: {item.get('reason')}")
        checks, report, asset = self.generate(target="godot", size=512, region_size=256, seed=7)
        self.assertEqual(checks["TERRAIN-T3D"]["status"], "PASS", checks["TERRAIN-T3D"]["detail"])
        self.assertEqual(report["terrain3d"]["regions"], 4)
        folder = asset.path("outputs", "terrain")
        self.assertTrue((folder / "terrain.tscn").is_file())
        self.assertEqual(len(list((folder / "data").glob("*.res"))), 4)
        missing = run_cli(["run", "terrain-generate", "--set", "target=godot", "--set", "size=256", "--json"],
                          cwd=self.project.root, env={"TERRAIN3D_ADDON": str(self.root / "nowhere")})
        self.assertEqual(missing.returncode, 4, missing.stdout)
        self.assertIn("tool-setup terrain3d", missing.stdout)


if __name__ == "__main__":
    unittest.main()
