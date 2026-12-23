"""motion-retarget: argument checks always run; the Blender transfer runs with
Blender and blender-skills.

The Blender fixture is a T-pose BVH that uses SOMA's limb names (`LeftLeg`
is the thigh, `LeftShin` the shin) retargeted onto an A-pose rig with
Mixamo names (`LeftUpLeg` thigh, `LeftLeg` shin): name matching alone maps
the Mixamo shin to the SOMA thigh, and rest-delta transfer alone leaves the
arms at the rig's A-pose.
"""

import ast
import json
import struct
import subprocess
import sys
import tempfile
import types
import textwrap
import unittest
from pathlib import Path

from helpers import ROOT, make_png, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import adapters, blenderskills, probe, providers  # noqa: E402
from assetforge.runner import RunFailed, _retarget_frames  # noqa: E402
from assetforge.store import Project  # noqa: E402


class RetargetArgumentTests(unittest.TestCase):
    def test_frames_parse(self):
        self.assertIsNone(_retarget_frames(""))
        self.assertEqual(_retarget_frames("1-120"), (1, 120))
        self.assertEqual(_retarget_frames(" 5 , 40 "), (5, 40))
        for bad in ("40-5", "a-b", "1-2-3", "-3"):
            with self.assertRaises(RunFailed, msg=bad):
                _retarget_frames(bad)

    def test_adapter_refuses_before_starting_blender(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake = {"path": str(tmp_path / "no-blender.exe")}
            with self.assertRaises(adapters.AdapterError) as caught:
                adapters.blender_retarget(fake, tmp_path / "rig.txt", tmp_path / "walk.bvh", tmp_path,
                                          tmp_path / "out.glb")
            self.assertIn(".txt", str(caught.exception))
            with self.assertRaises(adapters.AdapterError) as caught:
                adapters.blender_retarget(fake, tmp_path / "rig.glb", tmp_path / "walk.fbx", tmp_path,
                                          tmp_path / "out.glb")
            self.assertIn(".bvh", str(caught.exception))

    def test_dry_run_names_both_providers(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "rig.glb").write_bytes(b"glTF")
            (tmp_path / "walk.bvh").write_text("HIERARCHY\n", encoding="utf-8")
            project = Project.init(tmp_path / "project", "Retarget")
            ran = run_cli(["run", "motion-retarget", "--input", f"target={tmp_path / 'rig.glb'}",
                           "--input", f"bvh={tmp_path / 'walk.bvh'}", "--dry-run", "--json"], project.root)
            self.assertEqual(ran.returncode, 0, ran.stdout[-800:] + ran.stderr[-800:])
            plan = json.loads(ran.stdout)
            self.assertEqual(plan["steps"], ["blender.retarget", "glb.validate", "asset.record"])
            self.assertIn("blender", plan["providers"])
            self.assertIn("blender-skills", plan["providers"])

    def test_bad_frames_and_scale_are_usage_errors(self):
        # Checked with the other parameters, before a job exists or Blender starts: exit 2, kind usage.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "rig.glb").write_bytes(b"glTF")
            (tmp_path / "walk.bvh").write_text("HIERARCHY\n", encoding="utf-8")
            project = Project.init(tmp_path / "project", "Retarget")
            for setting in ("frames=abc", "frames=10-5", "frames=5", "bvh_scale=x", "bvh_scale=5000"):
                ran = run_cli(["run", "motion-retarget", "--input", f"target={tmp_path / 'rig.glb'}",
                               "--input", f"bvh={tmp_path / 'walk.bvh'}", "--set", setting, "--json"],
                              project.root)
                self.assertEqual(ran.returncode, 2, setting + ": " + ran.stdout[-600:])
                self.assertEqual(json.loads(ran.stdout)["error"]["kind"], "usage", setting)
            self.assertFalse(list((project.root / ".assetforge" / "jobs").glob("*")), "no job may start")

    def test_bad_map_and_scale_fail_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "rig.glb").write_bytes(b"glTF")
            (tmp_path / "walk.bvh").write_text("HIERARCHY\n", encoding="utf-8")
            project = Project.init(tmp_path / "project", "Retarget")
            for setting, words in (("bvh_scale=0", "bvh_scale"), ("map=missing.json", "map must be")):
                ran = run_cli(["run", "motion-retarget", "--input", f"target={tmp_path / 'rig.glb'}",
                               "--input", f"bvh={tmp_path / 'walk.bvh'}", "--set", setting, "--json"],
                              project.root)
                if ran.returncode == 4:
                    self.skipTest("Blender or blender-skills is not available")
                self.assertNotEqual(ran.returncode, 0, ran.stdout[-600:])
                self.assertIn(words, ran.stdout + ran.stderr)


# Joint: (name, offset in cm, Y up, character facing +Z, children).
def _limb(side, sign):
    return [
        (f"{side}Shoulder", (sign * 3, 10, 0), [
            (f"{side}Arm", (sign * 14, 0, 0), [
                (f"{side}ForeArm", (sign * 28, 0, 0), [
                    (f"{side}Hand", (sign * 25, 0, 0), []),
                ]),
            ]),
        ]),
    ]


def _leg(side, sign):
    return [
        (f"{side}Leg", (sign * 10, -2, 0), [
            (f"{side}Shin", (0, -43, 0), [
                (f"{side}Foot", (0, -42, 0), [
                    (f"{side}ToeBase", (0, -6, 12), []),
                ]),
            ]),
        ]),
    ]


SOMA_STYLE = ("Hips", (0, 95, 0), [
    ("Spine1", (0, 10, 0), [
        ("Spine2", (0, 13, 0), [
            ("Chest", (0, 12, 0), [
                ("Neck1", (0, 15, 0), [("Head", (0, 10, 0), [])]),
                *_limb("Left", 1), *_limb("Right", -1),
            ]),
        ]),
    ]),
    *_leg("Left", 1), *_leg("Right", -1),
])

FRAMES = 24
KNEE_DEG = 60.0


def _write_bvh(path: Path) -> None:
    lines, order = ["HIERARCHY"], []

    def joint(node, depth, root=False):
        name, offset, children = node
        pad = "  " * depth
        lines.append(f"{pad}{'ROOT' if root else 'JOINT'} {name}")
        lines.append(pad + "{")
        lines.append(f"{pad}  OFFSET {offset[0]:.4f} {offset[1]:.4f} {offset[2]:.4f}")
        if root:
            lines.append(f"{pad}  CHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation")
        else:
            lines.append(f"{pad}  CHANNELS 3 Zrotation Xrotation Yrotation")
        order.append((name, root))
        for child in children:
            joint(child, depth + 1)
        if not children:
            lines.append(f"{pad}  End Site")
            lines.append(pad + "  {")
            lines.append(f"{pad}    OFFSET 0.0000 -5.0000 0.0000" if "Toe" not in name and "Hand" not in name
                         else f"{pad}    OFFSET {'5.0000' if 'Left' in name else '-5.0000'} 0.0000 0.0000"
                         if "Hand" in name else f"{pad}    OFFSET 0.0000 0.0000 6.0000")
            lines.append(pad + "  }")
        lines.append(pad + "}")

    joint(SOMA_STYLE, 0, root=True)
    lines += ["MOTION", f"Frames: {FRAMES}", "Frame Time: 0.0416667"]
    for frame in range(FRAMES):
        t = frame / (FRAMES - 1)
        values = []
        for name, root in order:
            if root:
                values += [0.0, 95.0, 48.0 * t, 0.0, 0.0, 0.0]
            elif name == "LeftShin":
                values += [0.0, KNEE_DEG * t, 0.0]
            else:
                values += [0.0, 0.0, 0.0]
        lines.append(" ".join(f"{value:.4f}" for value in values))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


RIG_SCRIPT = textwrap.dedent("""
    import sys
    import bmesh, bpy
    from mathutils import Matrix, Vector
    out = sys.argv[sys.argv.index("--") + 1]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    drop = -0.6  # A-pose: arms about 31 degrees down
    B = {"Hips": ((0, 0, 0.95), (0, 0, 1.05), None), "Spine": ((0, 0, 1.05), (0, 0, 1.18), "Hips"),
         "Spine1": ((0, 0, 1.18), (0, 0, 1.30), "Spine"), "Spine2": ((0, 0, 1.30), (0, 0, 1.42), "Spine1"),
         "Neck": ((0, 0, 1.45), (0, 0, 1.55), "Spine2"), "Head": ((0, 0, 1.55), (0, 0, 1.75), "Neck")}
    for side, s in (("Left", 1), ("Right", -1)):
        B[side + "Shoulder"] = ((s * 0.03, 0, 1.40), (s * 0.17, 0, 1.40), "Spine2")
        B[side + "Arm"] = ((s * 0.17, 0, 1.40), (s * 0.45, 0, 1.40 + drop * 0.28), side + "Shoulder")
        B[side + "ForeArm"] = ((s * 0.45, 0, 1.40 + drop * 0.28), (s * 0.70, 0, 1.40 + drop * 0.53), side + "Arm")
        B[side + "Hand"] = ((s * 0.70, 0, 1.40 + drop * 0.53), (s * 0.80, 0, 1.40 + drop * 0.63), side + "ForeArm")
        B[side + "UpLeg"] = ((s * 0.10, 0, 0.93), (s * 0.10, 0, 0.50), "Hips")
        B[side + "Leg"] = ((s * 0.10, 0, 0.50), (s * 0.10, 0.02, 0.08), side + "UpLeg")
        B[side + "Foot"] = ((s * 0.10, 0.02, 0.08), (s * 0.10, -0.12, 0.02), side + "Leg")
        B[side + "ToeBase"] = ((s * 0.10, -0.12, 0.02), (s * 0.10, -0.20, 0.02), side + "Foot")
    P = "mixamorig:"
    data = bpy.data.armatures.new("Rig")
    rig = bpy.data.objects.new("Rig", data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    for name, (head, tail, parent) in B.items():
        eb = data.edit_bones.new(P + name)
        eb.head, eb.tail = head, tail
    for name, (_, _, parent) in B.items():
        if parent:
            data.edit_bones[P + name].parent = data.edit_bones[P + parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    mesh = bpy.data.meshes.new("Body")
    bm = bmesh.new()
    for name, (head, tail, _) in B.items():
        h, t = Vector(head), Vector(tail)
        made = bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=0.04, radius2=0.035,
                                     depth=(t - h).length)
        turn = Vector((0, 0, 1)).rotation_difference((t - h).normalized()).to_matrix().to_4x4()
        bmesh.ops.transform(bm, matrix=Matrix.Translation((h + t) / 2) @ turn, verts=made["verts"])
    bm.to_mesh(mesh)
    bm.free()
    body = bpy.data.objects.new("Body", mesh)
    bpy.context.scene.collection.objects.link(body)
    body.parent = rig
    body.modifiers.new("Armature", "ARMATURE").object = rig
    def dist(p, a, b):
        ab = b - a
        k = max(0.0, min(1.0, (p - a).dot(ab) / max(ab.length_squared, 1e-12)))
        return (a + ab * k - p).length
    groups = {n: body.vertex_groups.new(name=P + n) for n in B}
    for v in mesh.vertices:
        near = min(B, key=lambda n: dist(v.co, Vector(B[n][0]), Vector(B[n][1])))
        groups[near].add([v.index], 1.0, "REPLACE")
    bpy.ops.wm.save_as_mainfile(filepath=out)
""").strip()

PROBE = textwrap.dedent("""
    import bpy, math
    rig = bpy.data.objects["Rig"]
    sc = bpy.context.scene
    def direction(name):
        pb = rig.pose.bones["mixamorig:" + name]
        return ((rig.matrix_world @ pb.tail) - (rig.matrix_world @ pb.head)).normalized()
    sc.frame_set(sc.frame_start)
    arm = direction("LeftArm")
    sc.frame_set(sc.frame_end)
    thigh, shin = direction("LeftUpLeg"), direction("LeftLeg")
    right = math.degrees(direction("RightUpLeg").angle(direction("RightLeg")))
    print("PROBE", arm.x, arm.z, thigh.z, math.degrees(thigh.angle(shin)), right,
          len(bpy.data.actions), sum(1 for o in bpy.data.objects if o.type == "ARMATURE"))
""").strip()


class ProbeRouteTests(unittest.TestCase):
    def test_bvh_is_routed_to_motion_retarget(self):
        with tempfile.TemporaryDirectory() as tmp:
            bvh = Path(tmp) / "walk.bvh"
            _write_bvh(bvh)
            report = probe.probe(bvh)
            self.assertEqual(report["kind"], "motion")
            self.assertEqual(report["facts"]["frames"], FRAMES)
            self.assertEqual(report["facts"]["fps"], 24.0)
            self.assertEqual(report["facts"]["looks_like"], "SOMA skeleton (Kimodo)")
            self.assertEqual([item["recipe"] for item in report["recommend"]], ["motion-retarget"] + ["motion-inbetween"] * 3)

    def test_broken_bvh_fails_and_video_is_routed(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.bvh"
            bad.write_text("not a clip", encoding="utf-8")
            self.assertEqual(probe.probe(bad)["findings"][0]["status"], "FAIL")
            clip = Path(tmp) / "clip.mp4"
            clip.write_bytes(b"\0" * 64)
            report = probe.probe(clip)
            self.assertEqual(report["kind"], "video")
            self.assertIn("video frames", [item["recipe"] for item in report["recommend"]])

    def test_picture_offers_prompt_edit(self):
        with tempfile.TemporaryDirectory() as tmp:
            picture = make_png(Path(tmp) / "photo.png", size=(64, 48), alpha=False)
            self.assertIn("image-edit", [item["recipe"] for item in probe.probe(picture)["recommend"]])


class _Bone:
    def __init__(self, name, parent):
        self.name, self.parent = name, parent


def _rig(*pairs):
    """An armature of (bone, parent name) pairs, as far as the mapping looks at one."""
    bones = {}
    for name, parent in pairs:
        bones[name] = _Bone(name, bones.get(parent))
    return types.SimpleNamespace(data=types.SimpleNamespace(bones=bones))


def _legs(hips):
    return [pair for side in "LR" for pair in ((f"thigh.{side}", hips), (f"shin.{side}", f"thigh.{side}"), (f"foot.{side}", f"shin.{side}"))]


class TrunkTests(unittest.TestCase):
    """complete_trunk adds what names do not say and leaves every map that was right alone."""

    @classmethod
    def setUpClass(cls):
        source = (ROOT / "src/assetforge/data/blender/retarget.py").read_text(encoding="utf-8")
        wanted = ("_ancestors", "structural_hips", "complete_trunk")
        body = [node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef) and node.name in wanted]
        cls.space = {}
        exec(compile(ast.Module(body, []), "retarget.py", "exec"), cls.space)  # the file itself needs Blender

    CLIP = ([("Hips", None), ("Spine1", "Hips"), ("Spine2", "Spine1"), ("Chest", "Spine2"), ("Neck1", "Chest"), ("Head", "Neck1")],
            {("hips", ""): "Hips", ("neck", ""): "Neck1", ("head", ""): "Head"}, ["Spine1", "Spine2", "Chest"])

    def run_on(self, pairs, parts, spine, bone_map):
        source, target = _rig(*self.CLIP[0]), _rig(*pairs)
        given = {id(source): self.CLIP[1:], id(target): (parts, spine)}
        return self.space["complete_trunk"](source, target, bone_map, lambda arm: given[id(arm)])

    def test_a_spine_that_ends_at_the_arms_is_left_alone(self):
        for count in range(2, 8):
            for head in ("head_jnt", "Skull", None):
                spine = [f"spine_{n:02d}" for n in range(1, count + 1)]
                pairs = [("pelvis", None), *zip(spine, ["pelvis", *spine]), ("shoulder.L", spine[-1]), *_legs("pelvis")]
                pairs += [(head, spine[-1])] if head else []
                before = {"pelvis": "Hips", **{name: "Spine1" for name in spine}}
                with self.subTest(count=count, head=head):
                    got, hips, added = self.run_on(pairs, {("hips", ""): "pelvis", ("shoulder", "L"): "shoulder.L"}, spine, before)
                    self.assertEqual((got, hips, added), (before, "pelvis", []))

    def test_a_named_neck_means_the_spine_holds_no_head(self):
        spine = ["spine_01", "spine_02", "spine_03", "spine_04"]
        pairs = [("pelvis", None), *zip(spine, ["pelvis", *spine]), ("shoulder.L", "spine_02"), ("neck_01", "spine_04"), ("skull", "neck_01")]
        before = {"pelvis": "Hips", "neck_01": "Neck1", **{name: "Spine2" for name in spine}}
        got, _, added = self.run_on(pairs, {("hips", ""): "pelvis", ("shoulder", "L"): "shoulder.L", ("neck", ""): "neck_01"}, spine, before)
        self.assertEqual((got, added), (before, []))

    def test_rigify_names_nothing_but_spine(self):
        spine = ["spine", *(f"spine.00{n}" for n in range(1, 7))]
        pairs = [*zip(spine, [None, *spine]), ("shoulder.L", "spine.003"), *_legs("spine")]
        parts = {("shoulder", "L"): "shoulder.L", ("foot", "L"): "foot.L", ("foot", "R"): "foot.R"}
        got, hips, added = self.run_on(pairs, parts, spine, dict.fromkeys(spine, "Spine1"))
        self.assertEqual(hips, "spine")
        self.assertEqual([got[name] for name in spine], ["Hips", "Spine1", "Spine2", "Chest", "Neck1", "Neck1", "Head"])
        self.assertEqual(added, ["hips: spine", "head", "neck"])


METARIG = """import sys
import addon_utils
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
addon_utils.enable("rigify", default_set=False)
bpy.ops.object.armature_human_metarig_add()
rig = bpy.context.object
bpy.ops.mesh.primitive_cube_add(location=(0, 0, 1))
body = bpy.context.object
body.vertex_groups.new(name="spine").add(range(8), 1.0, "REPLACE")
body.modifiers.new("Armature", "ARMATURE").object = rig
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""


class BlenderRetargetTests(unittest.TestCase):
    def setUp(self):
        self.blender = providers.get("blender")
        if not self.blender.get("available"):
            self.skipTest("Blender is not installed")
        located, _ = blenderskills.locate()
        if located is None:
            self.skipTest("blender-skills is not installed")

    def _probe(self, blend: Path) -> list[float]:
        script = blend.parent / "probe_retarget.py"
        script.write_text(PROBE, encoding="utf-8")
        checked = subprocess.run([self.blender["path"], "-b", str(blend), "--python", str(script)],
                                 capture_output=True, text=True, errors="replace", timeout=180)
        line = next((row for row in checked.stdout.splitlines() if row.startswith("PROBE ")), None)
        self.assertIsNotNone(line, checked.stdout[-1500:] + checked.stderr[-1500:])
        return [float(value) for value in line.split()[1:]]

    def test_a_rigify_metarig_gets_its_hips_and_head(self):
        """Rigify's trunk is spine ... spine.006: no bone is called hips or head."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bvh = tmp_path / "walk.bvh"
            _write_bvh(bvh)
            script = tmp_path / "metarig.py"
            script.write_text(METARIG, encoding="utf-8")
            rig = tmp_path / "rigify.blend"
            subprocess.run([self.blender["path"], "-b", "--factory-startup", "--python", str(script), "--", str(rig)],
                           capture_output=True, timeout=180, check=True)
            project = Project.init(tmp_path / "project", "Rigify")
            ran = run_cli(["run", "motion-retarget", "--input", f"target={rig}", "--input", f"bvh={bvh}", "--set", "bvh_scale=0.01",
                           "--set", "preview_size=120", "--json"], project.root)
            self.assertEqual(ran.returncode, 0, ran.stdout[-2000:] + ran.stderr[-2000:])
            report = json.loads(next(project.root.rglob("*-retarget.json")).read_text(encoding="utf-8"))
            bone_map = json.loads(next(project.root.rglob("*-bonemap.json")).read_text(encoding="utf-8"))
            self.assertEqual((bone_map["spine"], bone_map["thigh.L"], bone_map["shin.R"]), ("Hips", "LeftLeg", "RightShin"))
            self.assertEqual(bone_map["spine.006"], "Head")
            self.assertEqual(report["unmapped_key_parts"], [])
            self.assertGreater(report["travel"], 0.3, "the hips carry the walk")

            # The saved map, handed back, gives the same walk: not one on the spot.
            saved = tmp_path / "map.json"
            saved.write_text(json.dumps(bone_map), encoding="utf-8")
            again = run_cli(["run", "motion-retarget", "--input", f"target={rig}", "--input", f"bvh={bvh}", "--set", f"map={saved}",
                             "--set", "bvh_scale=0.01", "--set", "name=Again", "--set", "preview_size=120", "--json"], project.root)
            self.assertEqual(again.returncode, 0, again.stdout[-2000:] + again.stderr[-2000:])
            newest = max(project.root.rglob("*-retarget.json"), key=lambda path: path.stat().st_mtime_ns)
            second = json.loads(newest.read_text(encoding="utf-8"))
            self.assertAlmostEqual(second["travel"], report["travel"], places=2)

    def test_soma_limb_names_and_a_pose_rig(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bvh = tmp_path / "walk.bvh"
            _write_bvh(bvh)
            rig_script = tmp_path / "make_rig.py"
            rig_script.write_text(RIG_SCRIPT, encoding="utf-8")
            rig = tmp_path / "hero.blend"
            subprocess.run([self.blender["path"], "-b", "--factory-startup", "--python", str(rig_script),
                            "--", str(rig)], capture_output=True, timeout=180, check=True)
            rig_bytes = rig.read_bytes()
            project = Project.init(tmp_path / "project", "Retarget")

            ran = run_cli(["run", "motion-retarget", "--input", f"target={rig}", "--input", f"bvh={bvh}",
                           "--set", "bvh_scale=0.01", "--set", "name=Walk", "--set", "preview_size=200",
                           "--json"], project.root)
            self.assertEqual(ran.returncode, 0, ran.stdout[-2000:] + ran.stderr[-2000:])
            result = json.loads(ran.stdout)
            checks = {item["id"]: item for item in result["asset"]["validation"]}
            self.assertEqual(checks["RETARGET-001"]["status"], "PASS", checks["RETARGET-001"])
            self.assertEqual(checks["RETARGET-VISUAL"]["status"], "NOT_TESTED")
            self.assertNotIn(checks["GLB-005"]["status"], ("FAIL",)) if "GLB-005" in checks else None
            self.assertEqual(rig.read_bytes(), rig_bytes, "the target .blend was modified")

            report = json.loads(next(project.root.rglob("*-retarget.json")).read_text(encoding="utf-8"))
            self.assertTrue(report["limb_repairs"], report)
            self.assertEqual(report["unmapped_key_parts"], [], report)
            self.assertGreater(report["rest_alignment"]["aligned"], 10, report)
            self.assertLess(report["rest_alignment"]["pose_drift"], 1e-3, report)
            self.assertGreater(report["travel"], 0.3, report)
            self.assertEqual(report["glb"]["animations"], 1, report)
            glb = next(project.root.rglob("outputs/*.glb")).read_bytes()
            doc = json.loads(glb[20:20 + struct.unpack_from("<I", glb, 12)[0]])
            self.assertEqual([item.get("name") for item in doc["animations"]], ["Walk"])
            self.assertEqual(len(report["previews"]), 4, report)
            bone_map = json.loads(next(project.root.rglob("*-bonemap.json")).read_text(encoding="utf-8"))
            self.assertEqual(bone_map["mixamorig:LeftUpLeg"], "LeftLeg")
            self.assertEqual(bone_map["mixamorig:LeftLeg"], "LeftShin")
            self.assertEqual(bone_map["mixamorig:RightLeg"], "RightShin")

            arm_x, arm_z, thigh_z, knee, right_knee, actions, armatures = self._probe(
                next(project.root.rglob("outputs/*.blend")))
            # The clip's T-pose arms, not the rig's A-pose.
            self.assertGreater(arm_x, 0.95)
            self.assertLess(abs(arm_z), 0.1)
            # The SOMA shin bend lands on the Mixamo shin; the thigh stays down.
            self.assertLess(thigh_z, -0.95)
            self.assertAlmostEqual(knee, KNEE_DEG, delta=4.0)
            self.assertLess(right_knee, 4.0)
            self.assertEqual((actions, armatures), (1, 1), "source rig or its clip left in the copy")

            ran = run_cli(["run", "motion-retarget", "--input", f"target={rig}", "--input", f"bvh={bvh}",
                           "--set", "bvh_scale=0.01", "--set", "align_rest=false", "--set", "preview_size=160",
                           "--json"], project.root)
            self.assertEqual(ran.returncode, 0, ran.stdout[-2000:] + ran.stderr[-2000:])
            newest = max(project.root.rglob("outputs/*.blend"), key=lambda path: path.stat().st_mtime)
            arm_x, arm_z, *_ = self._probe(newest)
            # Without alignment the rest delta is zero at frame 1: the A-pose stays.
            self.assertLess(arm_z, -0.3)


if __name__ == "__main__":
    unittest.main()
