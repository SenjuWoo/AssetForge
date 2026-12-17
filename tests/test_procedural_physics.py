"""texture-procedural (Material Maker), mesh-collision and physics-check (Godot with Jolt Physics).

Unit tests run everywhere; the live tests run Material Maker, Blender and Godot
when they are installed and skip otherwise (say which ran)."""

import json
import os
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from helpers import ROOT, _pad, make_glb

sys.path.insert(0, str(ROOT / "src"))

from assetforge import matmaker, providers, recipes, runner  # noqa: E402
from assetforge.steps import material, physics  # noqa: E402
from assetforge.store import Project  # noqa: E402


def make_box_glb(path: Path, size: float = 0.5) -> Path:
    """A closed box (8 corners, 12 triangles): a solid that can rest on a floor."""
    h = size / 2
    corners = [(x, y, z) for x in (-h, h) for y in (-h, h) for z in (-h, h)]
    faces = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
             (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    positions = b"".join(struct.pack("<3f", *c) for c in corners)
    indices = b"".join(struct.pack("<3I", *f) for f in faces)
    binary = _pad(positions + indices, b"\x00")
    doc = {
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "Box"}],
        "meshes": [{"name": "Box", "primitives": [{"attributes": {"POSITION": 0}, "indices": 1, "mode": 4}]}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 8, "type": "VEC3", "min": [-h] * 3, "max": [h] * 3},
            {"bufferView": 1, "componentType": 5125, "count": 36, "type": "SCALAR"},
        ],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(positions), "target": 34962},
                        {"buffer": 0, "byteOffset": len(positions), "byteLength": len(indices), "target": 34963}],
        "buffers": [{"byteLength": len(binary)}],
    }
    chunk = _pad(json.dumps(doc, separators=(",", ":")).encode(), b" ")
    with open(path, "wb") as fh:
        fh.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(chunk) + 8 + len(binary)))
        fh.write(struct.pack("<II", len(chunk), 0x4E4F534A) + chunk)
        fh.write(struct.pack("<II", len(binary), 0x004E4942) + binary)
    return path


def fake_install(root: Path, version: str = "1_8") -> Path:
    folder = root / f"material-maker-{version.replace('_', '.')}" / f"material_maker_{version}_windows"
    (folder / "nodes").mkdir(parents=True)
    (folder / "examples").mkdir()
    exe = folder / matmaker.EXE_NAME
    exe.write_bytes(b"MZ")
    (folder / "nodes" / "material.mmg").write_text(json.dumps(
        {"shader_model": {"exports": {"Blender": {}, "Godot/Godot 4 Standard": {}, "Unreal/Unreal Engine 5": {}}}}))
    (folder / "examples" / "bricks.ptex").write_text(json.dumps({"nodes": [{"name": "Material", "type": "material"}]}))
    return exe


class MaterialMakerUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {matmaker.VARIABLE: ""})
        self.env.start()
        os.environ.pop(matmaker.VARIABLE, None)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_version_from_the_release_folder_name(self):
        self.assertEqual(matmaker.version_of(Path("x/material_maker_1_8_windows/material_maker.exe")), "1.8")
        self.assertEqual(matmaker.version_of(Path("x/material_maker_1_7_1_windows/material_maker.exe")), "1.7.1")
        self.assertIsNone(matmaker.version_of(Path("x/tools/mm.exe")))

    def test_owned_install_is_available_and_gets_the_fix_written(self):
        exe = fake_install(self.root)
        state = matmaker.state(self.root)
        self.assertTrue(state["available"], state["reason"])
        self.assertEqual(state["version"], "1.8")
        self.assertFalse(matmaker.workaround_present(exe))
        matmaker.place_workaround(exe)
        self.assertTrue(matmaker.workaround_present(exe))
        override = (exe.parent / "override.cfg").read_text(encoding="utf-8")
        self.assertIn("[autoload]", override)
        self.assertIn(f'mm_wait_device="*{(exe.parent / matmaker.WAIT_SCRIPT).resolve().as_posix()}"', override)
        self.assertIn("rendering_device", (exe.parent / matmaker.WAIT_SCRIPT).read_text(encoding="utf-8"))

    def test_external_install_without_the_fix_is_unavailable_and_never_written(self):
        exe = fake_install(self.root / "elsewhere")
        with mock.patch.dict(os.environ, {matmaker.VARIABLE: str(exe)}):
            state = matmaker.state(self.root / "tools")
        self.assertFalse(state["available"])
        self.assertIn("1506", state["reason"])
        self.assertFalse((exe.parent / "override.cfg").exists())
        with self.assertRaises(matmaker.MaterialMakerError):
            matmaker.export(exe, exe.parent / "examples" / "bricks.ptex", "Blender", self.root / "out")

    def test_a_moved_install_has_a_stale_fix(self):
        exe = fake_install(self.root)
        matmaker.place_workaround(exe)
        (exe.parent / "override.cfg").write_text('[autoload]\n\nmm_wait_device="*C:/old/place/mm_wait_device.gd"\n',
                                                 encoding="utf-8")
        self.assertFalse(matmaker.workaround_present(exe))

    def test_setup_checks_a_given_archive_even_when_installed(self):
        fake_install(self.root)
        archive = self.root / "other.zip"
        archive.write_bytes(b"not the release")
        with self.assertRaises(matmaker.MaterialMakerError):
            matmaker.setup(root=self.root, archive=archive, log=lambda *_: None)

    def test_a_wrong_variable_is_a_decision(self):
        with mock.patch.dict(os.environ, {matmaker.VARIABLE: str(self.root / "nope.exe")}):
            state = matmaker.state(self.root)
        self.assertFalse(state["available"])
        self.assertIn("no such file", state["reason"])

    def test_export_names_come_from_the_installed_material_node(self):
        exe = fake_install(self.root)
        self.assertIn("Godot/Godot 4 Standard", matmaker.install_targets(exe))
        self.assertEqual(matmaker.install_targets(exe, "material_unknown"), [])
        for key, name in matmaker.TARGETS.items():
            self.assertTrue(name, key)

    def test_graph_info(self):
        good = self.root / "g.ptex"
        good.write_text(json.dumps({"nodes": [{"type": "uniform"}, {"type": "material_dynamic"}]}))
        self.assertEqual(matmaker.graph_info(good), {"material_type": "material_dynamic", "nodes": 2})
        for text in ("not json", json.dumps({"nodes": [{"type": "uniform"}]}), json.dumps([1, 2])):
            bad = self.root / "bad.ptex"
            bad.write_text(text)
            with self.assertRaises(matmaker.MaterialMakerError):
                matmaker.graph_info(bad)

    def test_setup_refuses_an_archive_with_the_wrong_hash(self):
        archive = self.root / matmaker.ZIP_NAME
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.writestr("material_maker_1_8_windows/material_maker.exe", b"MZ")
        with self.assertRaises(matmaker.MaterialMakerError) as caught:
            matmaker.setup(root=self.root / "tools", archive=archive, log=lambda *_: None)
        self.assertIn("does not match", str(caught.exception))
        self.assertFalse((self.root / "tools" / f"material-maker-{matmaker.VERSION}").exists())

    def test_setup_keeps_an_existing_install_and_adds_the_fix(self):
        exe = fake_install(self.root)
        result = matmaker.setup(root=self.root, log=lambda *_: None)
        self.assertFalse(result["installed"])
        self.assertTrue(matmaker.workaround_present(exe))


class MapCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _png(self, name, size, colour=None, noise=False):
        from PIL import Image

        image = Image.new("RGB", size, colour or (128, 128, 255))
        if noise:
            image = Image.effect_noise(size, 60).convert("RGB")
        path = self.root / name
        image.save(path)
        return path

    def test_kind_from_the_exported_name(self):
        self.assertEqual(material._kind(Path("bricks_albedo.png"), "bricks"), "albedo")
        self.assertEqual(material._kind(Path("bricks_orm.png"), "bricks"), "orm")
        self.assertEqual(material._kind(Path("other.png"), "bricks"), "other")

    def test_flat_or_odd_maps_fail(self):
        self.assertEqual(material._map_check(self._png("a.png", (64, 64), noise=True), "albedo")["status"], "PASS")
        self.assertEqual(material._map_check(self._png("b.png", (64, 64), (200, 10, 10)), "albedo")["status"], "FAIL")
        self.assertEqual(material._map_check(self._png("c.png", (64, 48), noise=True), "albedo")["status"], "FAIL")
        self.assertEqual(material._map_check(self._png("d.png", (64, 64), (0, 0, 0)), "metal")["status"], "PASS")

    def test_a_normal_map_must_point_outwards(self):
        from PIL import Image

        good = Image.effect_noise((64, 64), 20).convert("L")
        Image.merge("RGB", (good, good, Image.new("L", (64, 64), 250))).save(self.root / "n.png")
        self.assertEqual(material._map_check(self.root / "n.png", "normal")["status"], "PASS")
        Image.merge("RGB", (good, good, Image.new("L", (64, 64), 40))).save(self.root / "m.png")
        self.assertEqual(material._map_check(self.root / "m.png", "normal")["status"], "FAIL")


class PhysicsVerdictTests(unittest.TestCase):
    GOOD = {"physics_server": "JoltPhysicsServer3D", "physics_engine_setting": "Jolt Physics", "jolt_registered": True,
            "extent": 0.5, "max_speed": 4.3, "nan": False, "final_lowest": -0.001, "settled_frame": 64,
            "settled_seconds": 1.07, "frames": 600, "collision_source": "convex hull per mesh", "shapes": 1, "points": 8}

    def _status(self, result, drop=1.0):
        return {check["id"]: check["status"] for check in physics.physics_verdict(result, drop)}

    def test_a_good_drop_passes_every_check(self):
        self.assertEqual(set(self._status(self.GOOD).values()), {"PASS"})

    def test_failures(self):
        self.assertEqual(self._status({**self.GOOD, "nan": True})["PHYS-STABLE"], "FAIL")
        self.assertEqual(self._status({**self.GOOD, "max_speed": 40.0})["PHYS-STABLE"], "FAIL")
        self.assertEqual(self._status({**self.GOOD, "final_lowest": -3.0})["PHYS-TUNNEL"], "FAIL")
        self.assertEqual(self._status({**self.GOOD, "settled_frame": -1, "settled_seconds": -1})["PHYS-SETTLE"], "WARNING")
        self.assertEqual(self._status({**self.GOOD, "jolt_registered": False})["PHYS-ENGINE"], "WARNING")
        self.assertEqual(self._status({**self.GOOD, "physics_engine_setting": "DEFAULT"})["PHYS-ENGINE"], "WARNING")


class RecipeWiringTests(unittest.TestCase):
    def test_recipes_load_and_name_their_providers(self):
        for recipe_id, step, provider in (("texture-procedural", "material.export", "material-maker"),
                                          ("mesh-collision", "blender.collision", "blender"),
                                          ("mesh-collision", "godot.physics", "godot"),
                                          ("physics-check", "godot.physics", "godot")):
            recipe = recipes.get(recipe_id)
            self.assertIn(step, recipe["steps"])
            self.assertIn(step, runner.HANDLERS)
            self.assertIn(provider, runner.STEP_PROVIDERS[step])

    def test_target_choices_match_the_export_table(self):
        self.assertEqual(recipes.get("texture-procedural")["params"]["target"]["choices"], list(matmaker.TARGETS))

    def test_the_wait_script_ships_with_the_package(self):
        self.assertTrue((ROOT / "src" / "assetforge" / "data" / "material_maker" / matmaker.WAIT_SCRIPT).is_file())
        self.assertIn("data/material_maker/*.gd", (ROOT / "pyproject.toml").read_text(encoding="utf-8"))


class LiveTests(unittest.TestCase):
    """Real runs. Each skips when its tool is not installed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Project.init(Path(self.tmp.name) / "project", "Procedural Physics Test")

    def tearDown(self):
        self.tmp.cleanup()

    def _need(self, provider_id):
        item = providers.get(provider_id, self.project)
        if not item.get("available"):
            self.skipTest(f"{provider_id} not installed: {item.get('reason')}")

    def test_material_maker_exports_a_downscaled_godot_set(self):
        self._need("material-maker")
        recipe = recipes.get("texture-procedural", self.project)
        params = recipes.resolve_params(recipe, {"example": "bricks", "target": "godot", "size": 512})
        job, asset, _ = runner.execute(self.project, recipe, {}, params)
        self.assertEqual(job.data["status"], "SUCCEEDED", job.data.get("error"))
        validation = asset.manifest["validation"]
        checks = {c["id"]: c["status"] for c in validation}
        self.assertEqual(checks.get("MM-EXPORT"), "PASS")
        self.assertEqual(checks.get("TEX-VISUAL"), "NOT_TESTED")
        maps = [c for c in validation if c["id"] == "TEX-MAP"]
        self.assertGreaterEqual(len(maps), 3)
        self.assertTrue(all(c["status"] == "PASS" and "512x512" in c["detail"] for c in maps), maps)

    def test_box_gets_a_hull_and_rests_under_jolt(self):
        self._need("blender")
        self._need("godot")
        box = make_box_glb(Path(self.tmp.name) / "box.glb")
        recipe = recipes.get("mesh-collision", self.project)
        job, asset, _ = runner.execute(self.project, recipe, {"mesh": box}, recipes.resolve_params(recipe, {}))
        self.assertEqual(job.data["status"], "SUCCEEDED", job.data.get("error"))
        checks = {c["id"]: c for c in asset.manifest["validation"]}
        for key in ("COLLISION-HULL", "PHYS-ENGINE", "PHYS-STABLE", "PHYS-TUNNEL", "PHYS-SETTLE"):
            self.assertEqual(checks[key]["status"], "PASS", checks[key]["detail"])
        self.assertIn("collision nodes", checks["PHYS-SETTLE"]["detail"])

    def test_without_collision_nodes_each_mesh_gets_a_hull(self):
        # A flat card has no volume; Godot's create_convex_shape still gives it a thin hull
        # (14 points for this triangle), so planes and decals drop and rest instead of failing.
        self._need("godot")
        tri = make_glb(Path(self.tmp.name) / "tri.glb")
        recipe = recipes.get("physics-check", self.project)
        job, asset, ctx = runner.execute(self.project, recipe, {"mesh": tri}, recipes.resolve_params(recipe, {}))
        self.assertEqual(job.data["status"], "SUCCEEDED", job.data.get("error"))
        self.assertEqual(ctx.outputs["physics"]["collision_source"], "convex hull per mesh")
        checks = {c["id"]: c["status"] for c in asset.manifest["validation"]}
        self.assertEqual(checks["PHYS-TUNNEL"], "PASS")
        self.assertEqual(checks["PHYS-STABLE"], "PASS")

if __name__ == "__main__":
    unittest.main()
