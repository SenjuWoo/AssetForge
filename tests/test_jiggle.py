"""Jiggle parameter validation always runs; the Blender bake runs with Blender."""

import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from helpers import ROOT, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import providers  # noqa: E402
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
            validate_jiggle_params({"stiffness": 99999})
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
                ["run", "mesh-jiggle", "--input", str(source), "--set", "stiffness=99999", "--json"],
                project.root,
            )
            self.assertEqual(ran.returncode, 2, ran.stdout[-1200:] + ran.stderr[-1200:])


def _breast_fixture(blender_path: str, tmp_path: Path, left: str, right: str) -> Path:
    """A swaying body with one breast bone per side named in a given rig
    convention, each skinning the verts on its side of the chest."""
    source = tmp_path / f"chest-{left}.blend"
    script = tmp_path / f"make_chest_{left}.py"
    script.write_text(textwrap.dedent(f"""
        import bpy, math
        from mathutils import Quaternion
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=24, radius=1.0, location=(0, 0, 1.0))
        body = bpy.context.active_object
        body.name = "Body"
        body.scale = (0.30, 0.20, 1.0)
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        spine = body.vertex_groups.new(name="spine")
        groups = {{"L": body.vertex_groups.new(name="{left}"), "R": body.vertex_groups.new(name="{right}")}}
        for v in body.data.vertices:
            co = v.co
            chest = co.z > 1.2 and co.z < 1.6 and co.y < -0.05
            if chest:
                side = "L" if co.x > 0 else "R"
                groups[side].add([v.index], 1.0, "REPLACE")
            else:
                spine.add([v.index], 1.0, "REPLACE")
        arm_data = bpy.data.armatures.new("Rig")
        arm = bpy.data.objects.new("Rig", arm_data)
        bpy.context.collection.objects.link(arm)
        bpy.context.view_layer.objects.active = arm
        bpy.ops.object.mode_set(mode="EDIT")
        root = arm_data.edit_bones.new("spine")
        root.head = (0, 0, 0.2)
        root.tail = (0, 0, 1.8)
        for name, x in (("{left}", 0.12), ("{right}", -0.12)):
            b = arm_data.edit_bones.new(name)
            b.head = (x, -0.10, 1.40)
            b.tail = (x, -0.25, 1.40)
            b.parent = root
        bpy.ops.object.mode_set(mode="OBJECT")
        mod = body.modifiers.new("Armature", "ARMATURE")
        mod.object = arm
        arm.animation_data_create()
        arm.animation_data.action = bpy.data.actions.new("Sway")
        pb = arm.pose.bones["spine"]
        pb.rotation_mode = "QUATERNION"
        sc = bpy.context.scene
        sc.frame_start = 1
        sc.frame_end = 24
        for frame, deg in ((1, 0), (8, 20), (16, -15), (24, 0)):
            pb.rotation_quaternion = Quaternion((1, 0, 0), math.radians(deg))
            pb.keyframe_insert("rotation_quaternion", frame=frame)
        bpy.ops.wm.save_as_mainfile(filepath=r"{source.as_posix()}")
    """).strip(), encoding="utf-8")
    made = subprocess.run([blender_path, "-b", "--factory-startup", "--python", str(script)],
                          capture_output=True, text=True, errors="replace", timeout=180)
    if made.returncode != 0 or not source.is_file():
        raise AssertionError(f"fixture build failed: {(made.stderr or made.stdout)[-1200:]}")
    return source


class ChestSideJiggleTests(unittest.TestCase):
    """0.18.0 A4: Breast_L/Breast_R and Daz lPectoral/rPectoral once landed in
    one side bucket, so only one breast got a spring."""

    def test_both_sides_get_a_secondary_in_every_naming_convention(self):
        blender = providers.get("blender")
        if not blender.get("available"):
            self.skipTest("Blender is not installed")
        for left, right in (("Breast_L", "Breast_R"), ("lPectoral", "rPectoral")):
            with self.subTest(names=(left, right)), tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                source = _breast_fixture(blender["path"], tmp_path, left, right)
                project = Project.init(tmp_path / "project", "Chest sides")
                ran = run_cli(["run", "mesh-jiggle", "--input", str(source), "--set", "regions=chest",
                               "--set", "preview_size=200", "--json"], project.root)
                self.assertEqual(ran.returncode, 0, ran.stdout[-1500:] + ran.stderr[-1500:])
                detail = json.loads(next(project.root.rglob("*-jiggle.json")).read_text(encoding="utf-8"))
                names = sorted(detail["secondaries"])
                self.assertEqual(names, sorted([f"AF_Jig_{left}", f"AF_Jig_{right}"]), detail["secondaries"])


class HairSkirtJiggleTests(unittest.TestCase):
    """Hair/skirt insertion path on a synthetic rig (Juniper has hair bones
    but no skirt; both share the inserted-link code path)."""

    def test_hair_and_skirt_strands_get_inserted_secondaries(self):
        blender = providers.get("blender")
        if not blender.get("available"):
            self.skipTest("Blender is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = tmp_path / "strands.blend"
            script = tmp_path / "make_strands.py"
            script.write_text(textwrap.dedent(f"""
                import bpy, math
                from mathutils import Quaternion
                bpy.ops.wm.read_factory_settings(use_empty=True)
                bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=24, radius=1.0, location=(0, 0, 1.0))
                body = bpy.context.active_object
                body.name = "Body"
                body.scale = (0.30, 0.20, 1.0)
                bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
                arm_data = bpy.data.armatures.new("Rig")
                arm = bpy.data.objects.new("Rig", arm_data)
                bpy.context.collection.objects.link(arm)
                bpy.context.view_layer.objects.active = arm
                bpy.ops.object.mode_set(mode="EDIT")
                layout = {{"spine": ((0, 0, 0.2), (0, 0, 1.55)),
                          "head": ((0, 0, 1.55), (0, 0, 1.85)),
                          "HairLongRoot": ((0, 0.08, 1.92), (0, 0.10, 1.80)),
                          "HairLongB.L": ((0.10, 0.06, 1.85), (0.14, 0.04, 1.55)),
                          "HairLongB.L.001": ((0.14, 0.04, 1.55), (0.16, 0.02, 1.28)),
                          "HairF.L": ((0.12, 0, 1.80), (0.16, 0, 1.55)),
                          "HairF.L.001": ((0.16, 0, 1.55), (0.18, 0, 1.28)),
                          "Braid.L": ((-0.12, 0, 1.80), (-0.18, 0, 1.55)),
                          "Braid.L.001": ((-0.18, 0, 1.55), (-0.22, 0, 1.28)),
                          "skirt.F": ((0.10, 0, 0.95), (0.16, 0, 0.70)),
                          "skirt.F.001": ((0.16, 0, 0.70), (0.20, 0, 0.42))}}
                made = {{}}
                for bone_name, (head, tail) in layout.items():
                    created = arm_data.edit_bones.new(bone_name)
                    created.head = head
                    created.tail = tail
                    made[bone_name] = created
                made["head"].parent = made["spine"]
                made["HairLongRoot"].parent = made["head"]
                made["HairLongB.L"].parent = made["HairLongRoot"]
                made["HairLongB.L.001"].parent = made["HairLongB.L"]
                made["HairF.L"].parent = made["head"]
                made["HairF.L.001"].parent = made["HairF.L"]
                made["Braid.L"].parent = made["head"]
                made["Braid.L.001"].parent = made["Braid.L"]
                made["skirt.F"].parent = made["head"]
                made["skirt.F.001"].parent = made["skirt.F"]
                bpy.ops.object.mode_set(mode="OBJECT")
                for bone_name in layout:
                    group = body.vertex_groups.new(name=bone_name)
                    chosen = []
                    for vert in body.data.vertices:
                        wz = vert.co.z + body.location.z
                        if bone_name == "HairF.L.001" and wz > 1.45 and vert.co.x > 0.08:
                            chosen.append(vert.index)
                        if bone_name == "HairLongB.L.001" and wz > 1.45:
                            chosen.append(vert.index)
                        elif bone_name == "skirt.F.001" and wz < 0.72:
                            chosen.append(vert.index)
                        elif bone_name == "spine" and wz > 1.45:
                            chosen.append(vert.index)
                        elif bone_name == "head" and 0.72 <= wz <= 1.45:
                            chosen.append(vert.index)
                    if chosen:
                        group.add(chosen, 1.0, "REPLACE")
                mod = body.modifiers.new("Armature", "ARMATURE")
                mod.object = arm
                mat = bpy.data.materials.new("M")
                mat.use_nodes = True
                body.data.materials.append(mat)
                arm.animation_data_create()
                arm.animation_data.action = bpy.data.actions.new("Sway")
                pb = arm.pose.bones["head"]
                pb.rotation_mode = "QUATERNION"
                sc = bpy.context.scene
                sc.frame_start, sc.frame_end = 1, 48
                for frame, deg in ((1, 0), (12, 22), (24, 0), (36, -18), (48, 0)):
                    pb.rotation_quaternion = Quaternion((1, 0, 0), math.radians(deg))
                    pb.keyframe_insert("rotation_quaternion", frame=frame)
                bpy.ops.wm.save_as_mainfile(filepath=r"{source.as_posix()}")
            """).strip(), encoding="utf-8")
            made = subprocess.run(
                [blender["path"], "-b", "--factory-startup", "--python", str(script)],
                capture_output=True, text=True, errors="replace", timeout=180,
            )
            self.assertEqual(made.returncode, 0, (made.stderr or made.stdout)[-1200:])
            project = Project.init(tmp_path / "project", "Strands")
            ran = run_cli(
                ["run", "mesh-jiggle", "--input", str(source),
                 "--set", "regions=hair,skirt", "--set", "preview_size=240", "--json"],
                project.root,
            )
            self.assertEqual(ran.returncode, 0, ran.stdout[-1500:] + ran.stderr[-1500:])
            report = json.loads(ran.stdout)
            self.assertEqual(report["job"]["status"], "SUCCEEDED", report)
            detail = json.loads(list(project.root.rglob("*-jiggle.json"))[0].read_text(encoding="utf-8"))
            self.assertIn("AF_Jig_HairF.L", detail["secondaries"], detail)
            self.assertIn("AF_Jig_HairLongB.L", detail["secondaries"], detail)
            self.assertIn("AF_Jig_Braid.L", detail["secondaries"], detail)
            self.assertIn("AF_Jig_skirt.F", detail["secondaries"], detail)
            self.assertGreater(detail["bakes"][0]["keyed"], 40, detail)
            shaped = list(project.root.rglob("*-jiggle.blend"))
            self.assertTrue(shaped)

            probe = tmp_path / "probe_strands.py"
            probe.write_text(textwrap.dedent("""
                import bpy
                sc = bpy.context.scene
                body = bpy.data.objects["Body"]
                arm = bpy.data.objects["Rig"]
                for tip, secondary, root in (("HairF.L.001", "AF_Jig_HairF.L", "HairF.L"),
                                             ("HairLongB.L.001", "AF_Jig_HairLongB.L", "HairLongB.L"),
                                             ("Braid.L.001", "AF_Jig_Braid.L", "Braid.L"),
                                             ("skirt.F.001", "AF_Jig_skirt.F", "skirt.F")):
                    print(f"PARENT {tip} -> {arm.data.bones[tip].parent.name} (expect {secondary}); {secondary} -> {arm.data.bones[secondary].parent.name} (expect {root})")
                def verts(frame, zero):
                    sc.frame_set(frame)
                    if zero:
                        for name in ("AF_Jig_HairF.L", "AF_Jig_HairLongB.L", "AF_Jig_Braid.L", "AF_Jig_skirt.F"):
                            arm.pose.bones[name].rotation_quaternion = (1, 0, 0, 0)
                        bpy.context.view_layer.update()
                    dg = bpy.context.evaluated_depsgraph_get()
                    ev = body.evaluated_get(dg)
                    mesh = ev.to_mesh()
                    pts = [(ev.matrix_world @ v.co) for v in mesh.vertices]
                    ev.to_mesh_clear()
                    return pts
                a = verts(18, False)
                b = verts(18, True)
                print("LAG_DELTA", round(max((p - q).length for p, q in zip(a, b)), 4))
                group = body.vertex_groups.get("AF_Jig_HairF.L")
                if group:
                    weights = [entry.weight for v in body.data.vertices for entry in v.groups if entry.group == group.index]
                    print("MAXW", round(max(weights), 3) if weights else 0.0)
                    head_idx = body.vertex_groups["head"].index
                    head_jig = []
                    for v in body.data.vertices:
                        if sum(e.weight for e in v.groups if e.group == head_idx) > 0.5:
                            head_jig.append(sum(e.weight for e in v.groups if e.group == group.index))
                    print("HEADMAXW", round(max(head_jig), 3) if head_jig else 0.0)
            """).strip(), encoding="utf-8")
            checked = subprocess.run(
                [blender["path"], "-b", str(shaped[0]), "--python", str(probe)],
                capture_output=True, text=True, errors="replace", timeout=180,
            )
            out = checked.stdout + checked.stderr
            self.assertIn("HairF.L.001 -> AF_Jig_HairF.L (expect AF_Jig_HairF.L)", out, out[-1200:])
            self.assertIn("HairLongB.L.001 -> AF_Jig_HairLongB.L (expect AF_Jig_HairLongB.L)", out, out[-1200:])
            self.assertIn("Braid.L.001 -> AF_Jig_Braid.L (expect AF_Jig_Braid.L)", out, out[-1200:])
            self.assertIn("skirt.F.001 -> AF_Jig_skirt.F (expect AF_Jig_skirt.F)", out, out[-1200:])
            lag_line = next(line for line in out.splitlines() if line.startswith("LAG_DELTA"))
            self.assertGreater(float(lag_line.split()[1]), 0.02, lag_line)
            # Top verts are head-weighted only in this fixture: lag can only
            # come from the strand painting reaching spine-weighted verts.
            maxw_line = next(line for line in out.splitlines() if line.startswith("MAXW"))
            self.assertGreater(float(maxw_line.split()[1]), 0.15, maxw_line)
            # Head-weighted verts must never receive strand painting: that
            # is what made faces wobble in the first painting version.
            headmaxw_line = next(line for line in out.splitlines() if line.startswith("HEADMAXW"))
            self.assertLess(float(headmaxw_line.split()[1]), 0.05, headmaxw_line)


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

    def test_extension_install_folder_is_found_without_the_env(self):
        # Blender 4.2+ extensions install as extensions/user_default/<manifest id>/;
        # the VRM add-on's id is "vrm", not "io_scene_vrm".
        import os
        from unittest import mock

        from assetforge import providers as prov

        with tempfile.TemporaryDirectory() as tmp:
            extensions = Path(tmp) / "extensions" / "user_default"
            package = extensions / "vrm"
            package.mkdir(parents=True)
            (package / "__init__.py").write_text(
                'bl_info = {\n    "name": "VRM format",\n    "version": (4, 10, 6),\n}\n', encoding="utf-8")
            (package / "blender_manifest.toml").write_text(
                'schema_version = "1.0.0"\nid = "vrm"\nversion = "4.10.6"\n', encoding="utf-8")
            env = {key: value for key, value in os.environ.items() if key != "BLENDER_VRM_ADDON_DIR"}
            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(prov, "_blender_mcp_addon_dirs", lambda: [extensions]):
                found = prov.get("blender-vrm-addon")
            self.assertTrue(found["available"], found)
            self.assertEqual(found["version"], "4.10.6")


if __name__ == "__main__":
    unittest.main()
