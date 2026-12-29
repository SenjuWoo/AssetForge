"""Budget math always runs. The Blender pass runs only when Blender is installed."""

import json
import struct
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from helpers import ROOT, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import providers  # noqa: E402
from assetforge.gameready import bake_mode, fit_size, reject_over_cap, resolve_budget, shape_check  # noqa: E402
from assetforge.glb import _parse, _read_accessor, _read_indices, inspect_glb  # noqa: E402
from assetforge.store import Project  # noqa: E402


def _open_edges(path: Path, eps: float = 1e-4) -> int:
    """Count boundary edges after welding coincident vertices at `eps`.

    This is the field-report metric: a closed mesh has 0, a surface torn along
    UV seams has one open edge per crack. Welding is position-only, so it reads
    the exported GLB the way an engine sees the surface, not the seam splits.
    """
    doc, binary, _ = _parse(path)
    weld: dict = {}
    open_count = 0
    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            if prim.get("mode", 4) != 4:
                continue
            pos = _read_accessor(doc, binary, (prim.get("attributes") or {}).get("POSITION"))
            idx = _read_indices(doc, binary, prim.get("indices")) if prim.get("indices") is not None else None
            if pos is None or idx is None:
                continue
            welded = []
            for row in pos:
                key = (int(round(row[0] / eps)), int(round(row[1] / eps)), int(round(row[2] / eps)))
                welded.append(weld.setdefault(key, len(weld)))
            edges: dict = {}
            for i in range(0, len(idx) - 2, 3):
                a, b, c = welded[idx[i]], welded[idx[i + 1]], welded[idx[i + 2]]
                if a == b or b == c or a == c:
                    continue
                for u, v in ((a, b), (b, c), (c, a)):
                    edge = (u, v) if u < v else (v, u)
                    edges[edge] = edges.get(edge, 0) + 1
            open_count += sum(1 for count in edges.values() if count == 1)
    return open_count


METAL = """
import json, sys
sys.path.insert(0, sys.argv[-2])
import bpy
import afblender, bakekit
bpy.ops.wm.read_factory_settings(use_empty=True)
afblender.cycles_gpu = lambda scene, samples: (setattr(scene.render, "engine", "CYCLES"), setattr(scene.cycles, "device", "CPU"), "CPU")[2]
bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12)
ball = bpy.context.object
mat = bpy.data.materials.new("gold"); mat.use_nodes = True
bsdf = afblender.principled(mat)
bsdf.inputs["Base Color"].default_value = (1.0, 0.766, 0.336, 1.0)
bsdf.inputs["Metallic"].default_value = 1.0
bsdf.inputs["Coat Weight"].default_value = 0.5
ball.data.materials.append(mat)
bakekit.bake_objects([ball], sys.argv[-1], "t", 64, 0, samples=1)
image = next(i for i in bpy.data.images if i.name.endswith("_BaseColor"))
pixels = list(image.pixels)
used = [pixels[i:i + 3] for i in range(0, len(pixels), 4) if sum(pixels[i:i + 3]) > 0]
print("METAL " + json.dumps([sum(row[c] for row in used) / max(1, len(used)) for c in range(3)] + [mat.node_tree.nodes.active is not None and len(mat.node_tree.nodes)]))
"""


class BakeTests(unittest.TestCase):
    def test_bake_words(self):
        self.assertEqual([bake_mode(v) for v in (None, "", "auto", "off", False, "2k", 4096)], ["auto", "auto", "auto", "0", "0", "2048", "4096"])
        with self.assertRaises(ValueError):
            bake_mode("300")

    def test_lost_detail_is_a_warning_with_a_way_out(self):
        lost = {"median_deg": 32.0, "p90_deg": 80.0, "over_20_pct": 68.0}
        self.assertEqual(shape_check(lost, False, "bake=off")["status"], "WARNING")
        self.assertIn("set bake=2048", shape_check(lost, False, "bake=off")["detail"])
        self.assertIn("raise tris", shape_check(lost, False, "the mesh is rigged or animated")["detail"])
        self.assertEqual(shape_check({"median_deg": 4.2, "p90_deg": 38.0, "over_20_pct": 16.0}, True, "")["status"], "PASS")
        self.assertIsNone(shape_check(None, False, ""))

    def test_metal_keeps_its_colour_in_the_bake(self):
        blender = providers.get("blender")
        if not blender["available"]:
            self.skipTest("Blender is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "metal.py"
            script.write_text(METAL, encoding="utf-8")
            done = subprocess.run([blender["path"], "-b", "--factory-startup", "--python", str(script), "--",
                                   str(ROOT / "src/assetforge/data/blender"), str(Path(tmp) / "maps")],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        line = next((row for row in done.stdout.splitlines() if row.startswith("METAL ")), None)
        self.assertIsNotNone(line, done.stdout[-1500:] + done.stderr[-1500:])
        red, green, blue, nodes = json.loads(line[6:])
        # An 8-bit sRGB image reads back in its own encoding or linear: the order and the red tell.
        self.assertGreater(red, 0.9)
        self.assertTrue(0.6 < green < 0.95 and 0.25 < blue < 0.7, (red, green, blue))
        self.assertEqual(nodes, 2, "the source material was not put back")


class BudgetTests(unittest.TestCase):
    def test_named_budgets_leave_headroom_under_their_cap(self):
        self.assertEqual(resolve_budget("game", 0, 0), (17000, 2048, 20000))
        self.assertEqual(resolve_budget("accessory", 0, 0), (3400, 1024, 4000))

    def test_an_explicit_number_is_the_callers_budget(self):
        # The recipe once refused 150,000 triangles for Unreal and clamped a 4096 texture to 1024.
        self.assertEqual(resolve_budget("game", 400, 128), (400, 128, 20000))
        self.assertEqual(resolve_budget("character", 150000, 8192), (150000, 8192, 0))
        self.assertEqual(resolve_budget("game", 250000, 0), (250000, 0, 0))
        self.assertEqual(resolve_budget("full", 0, 0), (0, 0, 0))
        reject_over_cap(700000, 0, "full")

    def test_written_mesh_over_the_cap_is_rejected(self):
        with self.assertRaises(ValueError):
            reject_over_cap(700000, 20000, "game")
        with self.assertRaises(ValueError):
            reject_over_cap(20001, 20000, "game")
        reject_over_cap(20000, 20000, "game")

    def test_every_recipe_offers_only_real_budgets(self):
        for name in ("mesh-gameready", "comfy-3d", "character-generate"):
            recipe = json.loads((ROOT / "src" / "assetforge" / "data" / "recipes" / f"{name}.json").read_text(encoding="utf-8"))
            for budget in recipe["params"]["budget"]["choices"]:
                resolve_budget(budget, 0, 0)

    def test_bad_budget_and_tiny_target_are_rejected(self):
        with self.assertRaises(ValueError):
            resolve_budget("switch", 0, 0)
        with self.assertRaises(ValueError):
            resolve_budget("game", 10, 1024)

    def test_fit_size_snaps_the_long_edge_down(self):
        self.assertEqual(fit_size(4096, 4096, 2048), (2048, 2048))
        self.assertEqual(fit_size(4096, 2048, 2048), (2048, 1024))
        self.assertEqual(fit_size(1024, 1024, 2048), (1024, 1024))


def _png_sizes(data: bytes) -> list[tuple[int, int]]:
    sizes = []
    sig = b"\x89PNG\r\n\x1a\n"
    start = 0
    while True:
        index = data.find(sig, start)
        if index < 0 or index + 24 > len(data):
            break
        sizes.append(struct.unpack(">II", data[index + 16:index + 24]))
        start = index + 8
    return sizes


def _textured_sphere(blender: str, folder: Path, subdivisions: int, texture: int) -> Path:
    """Write an ico sphere (20 * 4^(subdivisions - 1) triangles) with a square PNG base colour."""
    source = folder / "dense.glb"
    script = folder / "make_dense.py"
    script.write_text(textwrap.dedent(f"""
        import bpy
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.mesh.primitive_ico_sphere_add(subdivisions={subdivisions}, radius=1)
        obj = bpy.context.active_object
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.uv.smart_project()
        bpy.ops.object.mode_set(mode="OBJECT")
        image = bpy.data.images.new("T_Test", {texture}, {texture})
        image.generated_color = (0.8, 0.2, 0.1, 1)
        image.filepath_raw = r"{(folder / "T_Test.png").as_posix()}"
        image.file_format = "PNG"
        image.save()
        image.pack()
        mat = bpy.data.materials.new("M_Test")
        mat.use_nodes = True
        tree = mat.node_tree
        tex = tree.nodes.new("ShaderNodeTexImage")
        tex.image = image
        tree.links.new(tex.outputs["Color"], tree.nodes["Principled BSDF"].inputs["Base Color"])
        obj.data.materials.append(mat)
        bpy.ops.export_scene.gltf(filepath=r"{source.as_posix()}", export_format="GLB", export_apply=True)
    """).strip(), encoding="utf-8")
    made = subprocess.run(
        [blender, "-b", "--factory-startup", "--python", str(script)],
        capture_output=True, text=True, errors="replace", timeout=180,
    )
    if made.returncode or not source.is_file():
        raise AssertionError(made.stderr[-800:] or made.stdout[-800:])
    return source


class BlenderGameReadyTests(unittest.TestCase):
    def test_dense_mesh_and_texture_come_down(self):
        blender = providers.get("blender")
        if not blender.get("available"):
            self.skipTest("Blender is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = _textured_sphere(blender["path"], tmp_path, subdivisions=4, texture=512)
            before = inspect_glb(source)
            self.assertGreater(before["triangles"], 1000)

            project = Project.init(tmp_path / "project", "Game ready")
            ran = run_cli(
                ["run", "mesh-gameready", "--input", str(source), "--set", "tris=400", "--set", "texture=128", "--json"],
                project.root,
            )
            self.assertEqual(ran.returncode, 0, ran.stdout[-1500:] + ran.stderr[-1500:])
            report = json.loads(ran.stdout)
            self.assertEqual(report["job"]["status"], "SUCCEEDED", report)
            primary = project.root / report["asset"]["primary"]["mesh"]
            after = inspect_glb(primary)
            self.assertLessEqual(after["triangles"], 900)
            self.assertLess(after["triangles"], before["triangles"])
            sizes = _png_sizes(primary.read_bytes())
            self.assertTrue(sizes, "exported GLB has no PNG to prove the texture cap")
            self.assertTrue(all(max(w, h) <= 128 for w, h in sizes), sizes)

    def test_no_limit_keeps_every_triangle_and_texel(self):
        """`full`, and a number above the source, must reach Blender as "keep it all".

        A target of 0 read as a real target collapses the mesh to one triangle and the job
        still succeeds, so the written file is what has to be measured.
        """
        blender = providers.get("blender")
        if not blender.get("available"):
            self.skipTest("Blender is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = _textured_sphere(blender["path"], tmp_path, subdivisions=6, texture=4096)
            before = inspect_glb(source)
            self.assertEqual((before["triangles"], before["max_texture_size"]), (20480, 4096))
            project = Project.init(tmp_path / "project", "Uncapped")
            for setting in ("budget=full", "tris=30000"):
                with self.subTest(setting):
                    ran = run_cli(["run", "mesh-gameready", "--input", str(source), "--set", setting, "--json"], project.root)
                    self.assertEqual(ran.returncode, 0, ran.stdout[-1500:] + ran.stderr[-1500:])
                    after = inspect_glb(project.root / json.loads(ran.stdout)["asset"]["primary"]["mesh"])
                    self.assertEqual((after["triangles"], after["max_texture_size"]), (20480, 4096))

    def test_collapse_keeps_a_uv_seamed_mesh_closed(self):
        """A closed, UV-seamed source must stay closed after the collapse.

        glTF splits a vertex per UV seam; without a weld the collapse moves each
        side of a seam independently and the surface tears into shards (the
        field report's 9,186 open edges). The weld closes the surface while
        every loop keeps its UV, so the output has zero boundary edges.
        """
        blender = providers.get("blender")
        if not blender.get("available"):
            self.skipTest("Blender is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = tmp_path / "seamed.glb"
            script = tmp_path / "make_seamed.py"
            script.write_text(textwrap.dedent(f"""
                import bpy
                bpy.ops.wm.read_factory_settings(use_empty=True)
                bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=5, radius=1)
                obj = bpy.context.active_object
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action="SELECT")
                bpy.ops.uv.smart_project()
                bpy.ops.object.mode_set(mode="OBJECT")
                bpy.ops.export_scene.gltf(filepath=r"{source.as_posix()}", export_format="GLB", export_apply=True)
            """).strip(), encoding="utf-8")
            made = subprocess.run(
                [blender["path"], "-b", "--factory-startup", "--python", str(script)],
                capture_output=True, text=True, errors="replace", timeout=180,
            )
            self.assertEqual(made.returncode, 0, made.stderr[-800:] or made.stdout[-800:])
            # The source is closed once its seam splits are welded.
            self.assertEqual(_open_edges(source), 0)

            project = Project.init(tmp_path / "project", "Seam collapse")
            ran = run_cli(
                ["run", "mesh-gameready", "--input", str(source), "--set", "tris=1500", "--set", "texture=128", "--json"],
                project.root,
            )
            self.assertEqual(ran.returncode, 0, ran.stdout[-1500:] + ran.stderr[-1500:])
            report = json.loads(ran.stdout)
            self.assertEqual(report["job"]["status"], "SUCCEEDED", report)
            primary = project.root / report["asset"]["primary"]["mesh"]
            after = inspect_glb(primary)
            self.assertLess(after["triangles"], 10000)
            # The collapse must not crack the surface: zero open edges.
            self.assertEqual(_open_edges(primary), 0)
