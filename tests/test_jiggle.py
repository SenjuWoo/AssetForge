"""Jiggle parameter validation always runs; the Blender bake runs with Blender."""

import json
import math
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from helpers import ROOT, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import lattice, providers  # noqa: E402
from assetforge.lattice import LatticeError, validate_jiggle_params  # noqa: E402
from assetforge.store import Project  # noqa: E402


class JiggleParamTests(unittest.TestCase):
    def test_defaults(self):
        clean = validate_jiggle_params({})
        self.assertEqual(clean["regions"], ["chest"])
        self.assertEqual(clean["stiffness"], 90)
        self.assertAlmostEqual(clean["damping"], 0.25)
        self.assertAlmostEqual(clean["amplitude"], 0.65)
        self.assertIsNone(clean["frames"])

    def test_all_expands_and_custom_needs_bones(self):
        self.assertEqual(validate_jiggle_params({"regions": "all"})["regions"], ["chest", "hair", "skirt"])
        with self.assertRaises(LatticeError):
            validate_jiggle_params({"regions": "custom"})
        clean = validate_jiggle_params({"regions": "custom", "bones": "spine,chest"})
        self.assertEqual(clean["bones"], ["spine", "chest"])

    def test_ranges_and_frames(self):
        with self.assertRaises(LatticeError):
            validate_jiggle_params({"stiffness": 9999})
        with self.assertRaises(LatticeError):
            validate_jiggle_params({"regions": "elbows"})
        with self.assertRaises(LatticeError):
            validate_jiggle_params({"frames": "96-1"})
        clean = validate_jiggle_params({"frames": "1-96"})
        self.assertEqual(clean["frames"], (1, 96))


def _animated_fixture(blender_path: str, tmp_path: Path) -> Path:
    source = tmp_path / "body.blend"
    script = tmp_path / "make_body.py"
    script.write_text(textwrap.dedent(f"""
        import bpy, math
        from mathutils import Quaternion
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
        mat = bpy.data.materials.new("M")
        mat.use_nodes = True
        body.data.materials.append(mat)
        arm.animation_data_create()
        arm.animation_data.action = bpy.data.actions.new("Sway")
        pb = arm.pose.bones["spine"]
        pb.rotation_mode = "QUATERNION"
        sc = bpy.context.scene
        sc.frame_start = 1
        sc.frame_end = 48
        for frame, deg in ((1, 0), (12, 25), (24, 0), (36, -20), (48, 0)):
            pb.rotation_quaternion = Quaternion((1, 0, 0), math.radians(deg))
            pb.keyframe_insert("rotation_quaternion", frame=frame)
        bpy.ops.wm.save_as_mainfile(filepath=r"{source.as_posix()}")
    """).strip(), encoding="utf-8")
    made = subprocess.run(
        [blender_path, "-b", "--factory-startup", "--python", str(script)],
        capture_output=True, text=True, errors="replace", timeout=180,
    )
    if made.returncode != 0 or not source.is_file():
        raise AssertionError(f"fixture build failed: {(made.stderr or made.stdout)[-1200:]}")
    return source


class BlenderJiggleTests(unittest.TestCase):
    def test_jiggle_bakes_lagging_secondaries(self):
        blender = providers.get("blender")
        if not blender.get("available"):
            self.skipTest("Blender is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = _animated_fixture(blender["path"], tmp_path)
            before_hash = source.read_bytes()
            project = Project.init(tmp_path / "project", "Jiggle body")
            ran = run_cli(
                ["run", "mesh-jiggle", "--input", str(source),
                 "--set", "bones=spine", "--set", "stiffness=60", "--set", "preview_size=240", "--json"],
                project.root,
            )
            self.assertEqual(ran.returncode, 0, ran.stdout[-1500:] + ran.stderr[-1500:])
            report = json.loads(ran.stdout)
            self.assertEqual(report["job"]["status"], "SUCCEEDED", report)
            checks = {item["id"]: item["status"] for item in report["asset"]["validation"]}
            self.assertEqual(checks["JIGGLE-001"], "PASS", checks)
            produced = list(project.root.rglob("*-jiggle.json"))
            self.assertTrue(produced, "no jiggle report")
            detail = json.loads(produced[0].read_text(encoding="utf-8"))
            self.assertTrue(detail["secondaries"], detail)
            self.assertGreater(detail["bakes"][0]["keyed"], 40, detail)
            self.assertGreater(detail["bakes"][0]["max_angle_deg"], 3.0, detail)
            self.assertEqual(source.read_bytes(), before_hash, "source .blend was modified")
            shaped = list(project.root.rglob("*-jiggle.blend"))
            self.assertTrue(shaped)
            self.assertTrue(list(project.root.rglob("*-jiggle-strip.png")))

            probe = tmp_path / "probe_out.py"
            probe.write_text(textwrap.dedent("""
                import bpy
                sc = bpy.context.scene
                body = bpy.data.objects["Body"]
                arm = bpy.data.objects["Rig"]
                names = [b.name for b in arm.data.bones if b.name.startswith("AF_Jig_")]
                print("SECONDARIES", names)
                print("GROUPS", [g.name for g in body.vertex_groups])
                def verts(frame, mute):
                    for name in names:
                        arm.data.bones[name].use_deform = not mute
                    sc.frame_set(frame)
                    dg = bpy.context.evaluated_depsgraph_get()
                    ev = body.evaluated_get(dg)
                    mesh = ev.to_mesh()
                    pts = [(ev.matrix_world @ v.co) for v in mesh.vertices]
                    ev.to_mesh_clear()
                    return pts
                a = verts(18, False)
                b = verts(18, True)
                delta = max((p - q).length for p, q in zip(a, b))
                print("LAG_DELTA", round(delta, 4))
            """).strip(), encoding="utf-8")
            checked = subprocess.run(
                [blender["path"], "-b", str(shaped[0]), "--python", str(probe)],
                capture_output=True, text=True, errors="replace", timeout=180,
            )
            out = checked.stdout + checked.stderr
            self.assertIn("SECONDARIES", out, out[-1200:])
            self.assertIn("AF_Jig_spine.L", out, out[-1200:])
            self.assertIn("AF_Jig_spine.L", next(line for line in out.splitlines() if line.startswith("GROUPS")), out[-1200:])
            lag_line = next(line for line in out.splitlines() if line.startswith("LAG_DELTA"))
            self.assertGreater(float(lag_line.split()[1]), 0.05, lag_line)

    def test_cli_rejects_out_of_range_stiffness(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = tmp_path / "body.blend"
            source.write_bytes(b"not a blend")
            project = Project.init(tmp_path / "project", "Jiggle body")
            ran = run_cli(
                ["run", "mesh-jiggle", "--input", str(source), "--set", "stiffness=9999", "--json"],
                project.root,
            )
            self.assertEqual(ran.returncode, 2, ran.stdout[-1200:] + ran.stderr[-1200:])


class VrmDetectorTests(unittest.TestCase):
    def test_fake_addon_is_found_via_env_decision(self):
        import os
        from unittest import mock

        from assetforge import providers as prov

        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "io_scene_vrm"
            package.mkdir()
            (package / "__init__.py").write_text(
                'bl_info = {\n    "name": "VRM format",\n    "version": (2, 20, 1),\n}\n', encoding="utf-8")
            with mock.patch.dict(os.environ, {"BLENDER_VRM_ADDON_DIR": tmp}):
                found = prov.get("blender-vrm-addon")
            self.assertTrue(found["available"], found)
            self.assertEqual(found["version"], "2.20.1")

    def test_env_decision_to_wrong_folder_reports_it(self):
        import os
        from unittest import mock

        from assetforge import providers as prov

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"BLENDER_VRM_ADDON_DIR": tmp}):
                found = prov.get("blender-vrm-addon")
            self.assertFalse(found["available"])
            self.assertIn("BLENDER_VRM_ADDON_DIR", found["reason"])


if __name__ == "__main__":
    unittest.main()
