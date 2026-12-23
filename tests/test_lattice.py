"""Lattice bands and warp math always run; the Blender pass runs with Blender."""

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from helpers import ROOT, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import lattice, providers  # noqa: E402
from assetforge.lattice import LatticeError, bands_2d, bands_3d, displace_point, validate_params  # noqa: E402
from assetforge.store import Project  # noqa: E402


class ParamTests(unittest.TestCase):
    def test_defaults_are_the_preset_not_zero(self):
        clean = validate_params({}, three_dimensional=True)
        self.assertEqual(clean["region"], "hourglass")
        self.assertEqual(clean["front"], "-y")
        bands = bands_3d(clean["region"], clean["amount"], clean["depth"], clean["falloff"])
        self.assertEqual([band["x"] for band in bands], [30.0, 24.0, -8.0])

    def test_old_region_names_are_aliases(self):
        self.assertEqual(validate_params({"region": "hourglass"}, three_dimensional=True)["region"], "hourglass")
        self.assertEqual(validate_params({"region": "Butt"}, three_dimensional=False)["region"], "glutes")
        self.assertEqual(bands_3d("thicc", 0, 0, 1.0), bands_3d("hourglass", 0, 0, 1.0))
        self.assertEqual(lattice.validate_mask_params({"mask_region": "butt"})["region"], "glutes")
        from assetforge import recipes

        for rid in ("mesh-lattice", "image-lattice"):
            recipe = recipes.get(rid)
            self.assertEqual(recipes.resolve_params(recipe, {"region": "hourglass"})["region"], "hourglass")
            self.assertNotIn("thicc", recipe["params"]["region"]["choices"])

    def test_explicit_amount_keeps_band_shares(self):
        bands = bands_3d("hourglass", 40, 0, 1.0)
        self.assertEqual([band["x"] for band in bands], [40.0, 32.0, -12.0])
        chest = bands_3d("chest", 0, 0, 1.0)[0]
        self.assertGreater(chest["x"], 14)  # front-readable, not wide-for-its-height
        self.assertGreater(chest["y"], chest["x"])

    def test_custom_needs_a_centre_and_ranges_hold(self):
        with self.assertRaises(LatticeError):
            validate_params({"region": "custom"}, three_dimensional=True)
        with self.assertRaises(LatticeError):
            validate_params({"amount": 9999}, three_dimensional=True)
        with self.assertRaises(LatticeError):
            validate_params({"falloff": 1}, three_dimensional=False)
        with self.assertRaises(LatticeError):
            validate_params({"front": "sideways"}, three_dimensional=True)
        clean = validate_params({"region": "custom", "center": "0.5,0.6"}, three_dimensional=False)
        self.assertEqual(clean["center"], (0.5, 0.6))

    def test_picture_kinds_match_the_recipes(self):
        self.assertEqual([band["x"] for band in bands_2d("hips", 0, 0, 1.0)], [14.0])
        self.assertLess(bands_2d("waist", 0, 0, 1.0)[0]["x"], 0)


class DisplaceTests(unittest.TestCase):
    LOW = (-0.5, -0.25, 0.0)
    HIGH = (0.5, 0.25, 2.0)
    CENTRE = (0.0, 0.0, 1.0)

    def test_hips_widen_and_the_head_stays(self):
        bands = bands_3d("hips", 0, 0, 1.0)
        hip = displace_point((0.20, 0.0, 1.06), self.LOW, self.HIGH, bands, self.CENTRE)
        head = displace_point((0.10, 0.0, 1.90), self.LOW, self.HIGH, bands, self.CENTRE)
        self.assertGreater(hip[0], 0.20 * 1.15)
        self.assertAlmostEqual(head[0], 0.10, places=3)

    def test_waist_cinches(self):
        bands = bands_3d("waist", 0, 0, 1.0)
        waist = displace_point((0.18, 0.0, 1.20), self.LOW, self.HIGH, bands, self.CENTRE)
        self.assertLess(waist[0], 0.18)

    def test_depth_pushes_the_front_more_than_the_back(self):
        bands = bands_3d("chest", 0, 0, 1.0)
        front = displace_point((0.0, -0.15, 1.44), self.LOW, self.HIGH, bands, self.CENTRE)
        back = displace_point((0.0, 0.15, 1.44), self.LOW, self.HIGH, bands, self.CENTRE)
        self.assertLess(front[1], -0.15)
        self.assertGreater(abs(front[1] + 0.15), abs(back[1] - 0.15) * 1.8)
        flipped = displace_point((0.0, 0.15, 1.44), self.LOW, self.HIGH, bands, self.CENTRE, front="+y")
        self.assertGreater(flipped[1], 0.15)


def _body_picture(path: Path) -> Path:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (200, 260), (10, 10, 10))
    draw = ImageDraw.Draw(image)
    draw.ellipse((60, 30, 140, 90), fill=(220, 180, 160))      # head
    draw.ellipse((55, 95, 145, 225), fill=(220, 180, 160))     # torso/hips block
    image.save(path)
    return path


class ImageWarpTests(unittest.TestCase):
    def test_hips_widen_only_the_hip_band(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            source = _body_picture(Path(tmp) / "body.png")
            target = Path(tmp) / "out.png"
            info = lattice.reshaped_picture(source, target, {"region": "hips"})
            self.assertGreater(info["bands"][0]["width_after"], info["bands"][0]["width_before"])
            head_before = lattice._extent(Image.open(source), 35, 60)
            head_after = lattice._extent(Image.open(target), 35, 60)
            # A B-spline cage bleeds a little past its band by construction
            # (four control rows of support); the head may breathe by a
            # pixel or two, never by anything like the hip band's move.
            self.assertLessEqual(abs(head_after - head_before), max(2, head_before // 20))

    def test_zero_bands_are_the_identity(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            source = _body_picture(Path(tmp) / "body.png")
            image = Image.open(source)
            warped = lattice.warp_image(image, [{"cy": 0.6, "sigma_y": 0.1, "x": 0.0, "y": 0.0}], None, 1.0)
            self.assertEqual(image.tobytes(), warped.tobytes())

    def test_supersampled_warp_is_smoother_than_native(self):
        """Affine mesh quads leave derivative steps at their seams; the 2x
        supersampled path must measurably smooth them (the pixelation fix)."""
        from PIL import Image

        image = Image.new("RGB", (400, 300))
        pixels = image.load()
        for x in range(400):
            for y in range(300):
                pixels[x, y] = (x * 255 // 399, 120, 200 - x * 100 // 399)
        bands = [{"cy": 0.55, "sigma_y": 0.12, "x": 60.0, "y": 0.0}]

        def roughness(picture):
            row = [picture.getpixel((x, 150))[0] for x in range(400)]
            return sum(abs(row[i + 1] - 2 * row[i] + row[i - 1]) for i in range(1, 399))

        smooth = lattice.warp_image(image, bands, None, 1.0)
        native = lattice._warp_native(image, bands, None, 1.0)
        self.assertLess(roughness(smooth), roughness(native))

    def test_bicubic_warp_has_no_mesh_combing(self):
        """A hard diagonal edge warped through a band: the per-pixel bicubic
        path must keep the edge path smoother than the affine mesh path,
        whose quad seams comb every hard edge (measured on real art)."""
        import importlib.util

        if importlib.util.find_spec("numpy") is None:
            self.skipTest("numpy not installed (mesh fallback path)")
        from PIL import Image, ImageDraw

        image = Image.new("RGB", (300, 300), (0, 0, 0))
        ImageDraw.Draw(image).polygon([(0, 300), (300, 300), (300, 120)], fill=(240, 240, 240))
        bands = [{"cy": 0.55, "sigma_y": 0.16, "x": 45.0, "y": 0.0}]

        def edge_jitter(picture):
            gray = picture.convert("L")
            path = []
            for y in range(120, 280):
                row = [gray.getpixel((x, y)) > 128 for x in range(300)]
                hits = [x for x, hit in enumerate(row) if hit]
                path.append(hits[0] if hits else 0)
            return sum(abs(path[i + 1] - 2 * path[i] + path[i - 1]) for i in range(1, len(path) - 1))

        bicubic = lattice.warp_image(image, bands, None, 1.0)
        mesh = lattice._warp_native(image, bands, None, 1.0)
        self.assertLess(edge_jitter(bicubic), edge_jitter(mesh))

    def test_region_mask_is_solid_at_the_band_and_black_outside(self):
        mask = lattice.region_mask(200, 260, "hips")
        self.assertEqual(mask.size, (200, 260))
        self.assertGreater(mask.getpixel((100, 156)), 200)  # cy 0.60 * 260
        self.assertEqual(mask.getpixel((2, 2)), 0)
        self.assertEqual(mask.getpixel((100, 10)), 0)

    def test_alpha_survives_the_warp(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "body.png"
            image = Image.new("RGBA", (200, 260), (0, 0, 0, 0))
            from PIL import ImageDraw
            ImageDraw.Draw(image).ellipse((55, 95, 145, 225), fill=(220, 180, 160, 255))
            image.save(source)
            target = Path(tmp) / "out.png"
            lattice.reshaped_picture(source, target, {"region": "hourglass"})
            out = Image.open(target)
            self.assertEqual(out.getpixel((2, 2))[3], 0)
            self.assertEqual(out.getpixel((100, 160))[3], 255)

    def test_cli_recipe_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = _body_picture(tmp_path / "body.png")
            project = Project.init(tmp_path / "project", "Lattice picture")
            ran = run_cli(
                ["run", "image-lattice", "--input", str(source), "--set", "region=hips", "--json"],
                project.root,
            )
            self.assertEqual(ran.returncode, 0, ran.stdout[-1200:] + ran.stderr[-1200:])
            report = json.loads(ran.stdout)
            self.assertEqual(report["job"]["status"], "SUCCEEDED", report)
            self.assertTrue(list(project.root.rglob("*-lattice-compare.png")))
            checks = {item["id"]: item["status"] for item in report["asset"]["validation"]}
            self.assertEqual(checks["LATTICE-2D"], "PASS", checks)

    def test_cli_rejects_out_of_range_amount_before_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = _body_picture(tmp_path / "body.png")
            project = Project.init(tmp_path / "project", "Lattice picture")
            ran = run_cli(
                ["run", "image-lattice", "--input", str(source), "--set", "amount=9999", "--json"],
                project.root,
            )
            self.assertEqual(ran.returncode, 2, ran.stdout[-1200:] + ran.stderr[-1200:])


def _rigged_fixture(blender_path: str, tmp_path: Path) -> Path:
    source = tmp_path / "body.blend"
    script = tmp_path / "make_body.py"
    script.write_text(textwrap.dedent(f"""
        import bpy
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=24, radius=1.0, location=(0, 0, 1.0))
        body = bpy.context.active_object
        body.name = "Body"
        body.scale = (0.30, 0.20, 1.0)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        group = body.vertex_groups.new(name="spine")
        group.add(list(range(len(body.data.vertices))), 1.0, "REPLACE")
        arm_data = bpy.data.armatures.new("Rig")
        arm = bpy.data.objects.new("Rig", arm_data)
        bpy.context.collection.objects.link(arm)
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        bone = arm_data.edit_bones.new("spine")
        bone.head = (0, 0, 0.2)
        bone.tail = (0, 0, 1.8)
        bpy.ops.object.mode_set(mode="OBJECT")
        mod = body.modifiers.new("Armature", "ARMATURE")
        mod.object = arm
        gp_data = bpy.data.grease_pencils.new("Strokes")
        gp = bpy.data.objects.new("Strokes", gp_data)
        bpy.context.collection.objects.link(gp)
        gp.location = (0.8, 0, 1.0)
        mat = bpy.data.materials.new("M")
        mat.use_nodes = True
        body.data.materials.append(mat)
        world = bpy.data.worlds.new("UserWorld")
        world.color = (0.9, 0.2, 0.1)
        world.use_nodes = True
        world.node_tree.nodes["Background"].inputs[0].default_value = (0.9, 0.2, 0.1, 1)
        bpy.context.scene.world = world
        bpy.ops.wm.save_as_mainfile(filepath=r"{source.as_posix()}")
    """).strip(), encoding="utf-8")
    made = subprocess.run(
        [blender_path, "-b", "--factory-startup", "--python", str(script)],
        capture_output=True, text=True, errors="replace", timeout=180,
    )
    if made.returncode != 0 or not source.is_file():
        raise AssertionError(f"fixture build failed: {(made.stderr or made.stdout)[-1200:]}")
    return source


class BlenderLatticeTests(unittest.TestCase):
    def test_mesh_lattice_reshapes_and_keeps_the_rig_order(self):
        blender = providers.get("blender")
        if not blender.get("available"):
            self.skipTest("Blender is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = _rigged_fixture(blender["path"], tmp_path)
            before_hash = source.read_bytes()
            project = Project.init(tmp_path / "project", "Lattice body")
            ran = run_cli(
                ["run", "mesh-lattice", "--input", str(source),
                 "--set", "region=hips", "--set", "amount=40", "--set", "preview_size=320", "--json"],
                project.root,
            )
            self.assertEqual(ran.returncode, 0, ran.stdout[-1500:] + ran.stderr[-1500:])
            report = json.loads(ran.stdout)
            self.assertEqual(report["job"]["status"], "SUCCEEDED", report)
            produced = list(project.root.rglob("*-lattice.json"))
            self.assertTrue(produced, "no lattice report")
            detail = json.loads(produced[0].read_text(encoding="utf-8"))
            self.assertIn("Body", detail["targets"])
            self.assertIn("Strokes", detail["targets"])
            self.assertGreater(detail["band_after"]["x_rms"], detail["band_before"]["x_rms"] * 1.08, detail)
            self.assertEqual(source.read_bytes(), before_hash, "source .blend was modified")
            shaped = list(project.root.rglob("*-lattice.blend"))
            self.assertTrue(shaped)
            self.assertTrue(list(project.root.rglob("*-lattice-compare.png")))

            probe = tmp_path / "probe_out.py"
            probe.write_text(textwrap.dedent("""
                import bpy
                body = bpy.data.objects["Body"]
                print("MODORDER", [(m.name, m.type) for m in body.modifiers])
                gp = bpy.data.objects["Strokes"]
                print("GPMODS", [(m.name, m.type) for m in gp.modifiers])
                print("CAGE", bpy.data.objects.get("AF_Lattice") is not None)
                world = bpy.context.scene.world
                bg = world.node_tree.nodes["Background"].inputs[0].default_value
                print("WORLD", world.name, [round(c, 2) for c in world.color],
                      [round(c, 2) for c in bg[:3]], sorted(w.name for w in bpy.data.worlds))
            """).strip(), encoding="utf-8")
            checked = subprocess.run(
                [blender["path"], "-b", str(shaped[0]), "--python", str(probe)],
                capture_output=True, text=True, errors="replace", timeout=180,
            )
            out = checked.stdout + checked.stderr
            self.assertIn("MODORDER", out, out[-1200:])
            order_line = next(line for line in out.splitlines() if line.startswith("MODORDER"))
            self.assertLess(order_line.index("LATTICE"), order_line.index("ARMATURE"), order_line)
            self.assertIn("GREASE_PENCIL_LATTICE", out, out[-1200:])
            self.assertIn("CAGE True", out, out[-1200:])
            # The preview renders on a temporary World: the user's own one is
            # still the scene's, untinted, and no preview World is left behind.
            world_line = next(line for line in out.splitlines() if line.startswith("WORLD"))
            self.assertEqual(world_line, "WORLD UserWorld [0.9, 0.2, 0.1] [0.9, 0.2, 0.1] ['UserWorld']")

    def test_stroke_only_file_gets_a_cage(self):
        blender = providers.get("blender")
        if not blender.get("available"):
            self.skipTest("Blender is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = tmp_path / "strokes.blend"
            script = tmp_path / "make_strokes.py"
            script.write_text(textwrap.dedent(f"""
                import bpy, math
                bpy.ops.wm.read_factory_settings(use_empty=True)
                gp_data = bpy.data.grease_pencils.new("Strokes")
                gp = bpy.data.objects.new("Strokes", gp_data)
                bpy.context.collection.objects.link(gp)
                drawing = gp_data.layers.new("Lines").frames.new(1).drawing
                drawing.add_strokes([40, 40])
                position = drawing.attributes["position"]
                for i in range(80):
                    side = -1 if i < 40 else 1
                    z = 0.2 + 1.6 * (i % 40) / 39
                    position.data[i].vector = (side * (0.15 + 0.12 * math.sin(z * 2.0)), 0.0, z)
                bpy.ops.wm.save_as_mainfile(filepath=r"{source.as_posix()}")
            """).strip(), encoding="utf-8")
            made = subprocess.run([blender["path"], "-b", "--factory-startup", "--python", str(script)],
                                  capture_output=True, text=True, errors="replace", timeout=180)
            self.assertTrue(source.is_file(), (made.stderr or made.stdout)[-1200:])
            project = Project.init(tmp_path / "project", "Strokes")
            ran = run_cli(["run", "mesh-lattice", "--input", str(source), "--set", "region=hips",
                           "--set", "objects=Strokes", "--set", "preview_size=200", "--json"], project.root)
            self.assertEqual(ran.returncode, 0, ran.stdout[-1500:] + ran.stderr[-1500:])
            detail = json.loads(next(project.root.rglob("*-lattice.json")).read_text(encoding="utf-8"))
            self.assertEqual(detail["targets"], ["Strokes"], detail)


    def test_bone_anchor_uses_the_skeleton(self):
        blender = providers.get("blender")
        if not blender.get("available"):
            self.skipTest("Blender is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = tmp_path / "vrm-body.blend"
            script = tmp_path / "make_vrm.py"
            script.write_text(textwrap.dedent(f"""
                import bpy
                bpy.ops.wm.read_factory_settings(use_empty=True)
                bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=24, radius=1.0, location=(0, 0, 1.0))
                body = bpy.context.active_object
                body.name = "Body"
                body.scale = (0.30, 0.20, 1.0)
                bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
                group = body.vertex_groups.new(name="hips")
                group.add(list(range(len(body.data.vertices))), 1.0, "REPLACE")
                arm_data = bpy.data.armatures.new("Rig")
                arm = bpy.data.objects.new("Rig", arm_data)
                bpy.context.collection.objects.link(arm)
                bpy.context.view_layer.objects.active = arm
                bpy.ops.object.mode_set(mode="EDIT")
                layout = {{"hips": ((0, 0, 0.95), (0, 0, 1.12)), "spine": ((0, 0, 1.12), (0, 0, 1.30)),
                          "chest": ((0, 0, 1.30), (0, 0, 1.52)),
                          "upperLeg.L": ((0.10, 0, 0.92), (0.10, 0, 0.48)),
                          "upperLeg.R": ((-0.10, 0, 0.92), (-0.10, 0, 0.48))}}
                made = {{}}
                for bone_name, (head, tail) in layout.items():
                    created = arm_data.edit_bones.new(bone_name)
                    created.head = head
                    created.tail = tail
                    made[bone_name] = created
                made["spine"].parent = made["hips"]
                made["chest"].parent = made["spine"]
                made["upperLeg.L"].parent = made["hips"]
                made["upperLeg.R"].parent = made["hips"]
                bpy.ops.object.mode_set(mode="OBJECT")
                mod = body.modifiers.new("Armature", "ARMATURE")
                mod.object = arm
                mat = bpy.data.materials.new("M")
                mat.use_nodes = True
                body.data.materials.append(mat)
                bpy.ops.wm.save_as_mainfile(filepath=r"{source.as_posix()}")
            """).strip(), encoding="utf-8")
            made = subprocess.run(
                [blender["path"], "-b", "--factory-startup", "--python", str(script)],
                capture_output=True, text=True, errors="replace", timeout=180,
            )
            self.assertEqual(made.returncode, 0, (made.stderr or made.stdout)[-1200:])
            project = Project.init(tmp_path / "project", "Anchored body")
            ran = run_cli(
                ["run", "mesh-lattice", "--input", str(source),
                 "--set", "region=chest", "--set", "anchor=bones", "--set", "amount=40",
                 "--set", "preview_size=240", "--json"],
                project.root,
            )
            self.assertEqual(ran.returncode, 0, ran.stdout[-1500:] + ran.stderr[-1500:])
            produced = list(project.root.rglob("*-lattice.json"))
            detail = json.loads(produced[0].read_text(encoding="utf-8"))
            self.assertEqual(detail["anchor"]["mode"], "bones", detail)
            self.assertIn("chest", detail["anchor"]["bones"], detail)
            self.assertGreater(detail["band_after"]["x_rms"], detail["band_before"]["x_rms"] * 1.08, detail)


if __name__ == "__main__":
    unittest.main()
