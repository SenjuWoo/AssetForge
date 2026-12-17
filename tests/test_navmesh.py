"""navmesh-check: pure maths (no Godot) and live bakes in headless Godot."""

from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from helpers import _pad, run_cli  # noqa: E402

from assetforge import glb, providers, recipes, runner  # noqa: E402
from assetforge.steps import navigation as nav  # noqa: E402
from assetforge.steps.base import RunFailed, ValidationFailed  # noqa: E402
from assetforge.store import Project  # noqa: E402


def make_boxes_glb(path: Path, boxes: list[tuple]) -> Path:
    """One mesh node per box (cx, cy, cz, sx, sy, sz): 24 vertices, outward normals."""
    faces = [((1, 0, 0), (0, 1, 0), (0, 0, 1)), ((-1, 0, 0), (0, 0, 1), (0, 1, 0)),
             ((0, 1, 0), (0, 0, 1), (1, 0, 0)), ((0, -1, 0), (1, 0, 0), (0, 0, 1)),
             ((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (0, 1, 0), (1, 0, 0))]
    positions, normals, indices = [], [], []
    for n, u, v in faces:
        base = len(positions)
        for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            positions.append(tuple(0.5 * (n[i] + su * u[i] + sv * v[i]) for i in range(3)))
            normals.append(n)
        indices += [base, base + 1, base + 2, base, base + 2, base + 3]
    pos_bytes = b"".join(struct.pack("<3f", *p) for p in positions)
    nrm_bytes = b"".join(struct.pack("<3f", *p) for p in normals)
    idx_bytes = struct.pack(f"<{len(indices)}I", *indices)
    binary = _pad(pos_bytes + nrm_bytes + idx_bytes, b"\x00")
    nodes = [{"mesh": 0, "name": f"Box{i}", "translation": list(box[:3]), "scale": list(box[3:])}
             for i, box in enumerate(boxes)]
    doc = {
        "asset": {"version": "2.0", "generator": "AssetForge test fixture"},
        "scene": 0, "scenes": [{"nodes": list(range(len(nodes)))}], "nodes": nodes,
        "meshes": [{"name": "Box", "primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2, "mode": 4}]}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 24, "type": "VEC3", "min": [-0.5] * 3, "max": [0.5] * 3},
            {"bufferView": 1, "componentType": 5126, "count": 24, "type": "VEC3"},
            {"bufferView": 2, "componentType": 5125, "count": 36, "type": "SCALAR"},
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 288, "target": 34962},
            {"buffer": 0, "byteOffset": 288, "byteLength": 288, "target": 34962},
            {"buffer": 0, "byteOffset": 576, "byteLength": 144, "target": 34963},
        ],
        "buffers": [{"byteLength": len(binary)}],
    }
    js = _pad(json.dumps(doc, separators=(",", ":")).encode(), b" ")
    with open(path, "wb") as fh:
        fh.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(binary)))
        fh.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        fh.write(struct.pack("<II", len(binary), 0x004E4942) + binary)
    return path


SQUARE = {"nav_vertices": [0, 0, 0, 2, 0, 0, 2, 0, 2, 0, 0, 2, 4, 0, 0, 4, 0, 2, 10, 0, 0, 11, 0, 0, 11, 0, 1, 10, 0, 1],
          "polygons": [[0, 1, 2, 3], [1, 4, 5, 2], [6, 7, 8, 9]],
          # one flat 12 m2 floor (front face up in Godot's winding), its 12 m2 underside, and a wall
          "source_vertices": [0, 0, 0, 4, 0, 0, 4, 0, 3, 0, 0, 3, 0, 0, 0, 0, 5, 0, 4, 5, 0],
          "source_indices": [0, 2, 1, 0, 3, 2, 0, 1, 2, 0, 2, 3, 4, 5, 6]}


class Maths(unittest.TestCase):
    def test_area_islands_coverage(self):
        stats = nav.navmesh_stats(SQUARE, max_slope=45, agent_height=1.8, spawns=[])
        self.assertEqual(stats["polygons"], 3)
        self.assertAlmostEqual(stats["area"], 9.0)
        self.assertEqual(stats["islands"], 2)
        self.assertEqual(stats["island_areas"], [8.0, 1.0])
        self.assertAlmostEqual(stats["walkable_floor_area"], 12.0)
        self.assertAlmostEqual(stats["coverage"], 75.0)
        self.assertAlmostEqual(stats["largest_share"], 88.9)

    def test_spawns_on_main_island_off_mesh_and_stranded(self):
        spawns = [(1, 0.5, 1), (30, 0, 30), (10.5, 0, 0.5)]
        stats = nav.navmesh_stats(SQUARE, max_slope=45, agent_height=1.8, spawns=spawns)
        rows = stats["spawns"]
        self.assertTrue(rows[0]["main_island"])
        self.assertAlmostEqual(rows[0]["distance"], 0.5)
        self.assertGreater(rows[1]["distance"], 20)
        self.assertFalse(rows[2]["main_island"])
        checks = nav.navmesh_verdict(stats, min_coverage=0, min_connected=95, tolerance=0.5)
        by = [(c["id"], c["status"]) for c in checks]
        self.assertEqual(by, [("NAV-BAKE", "PASS"), ("NAV-COVERAGE", "PASS"), ("NAV-CONNECTED", "WARNING"),
                              ("NAV-SPAWN", "PASS"), ("NAV-SPAWN", "FAIL"), ("NAV-SPAWN", "FAIL")])
        self.assertIn("island 1", checks[-1]["detail"])

    def test_empty_bake_fails_and_coverage_floor_warns(self):
        empty = nav.navmesh_stats({"nav_vertices": [], "polygons": []}, max_slope=45, agent_height=1.8, spawns=[])
        self.assertEqual(nav.navmesh_verdict(empty, min_coverage=0, min_connected=95, tolerance=1)[0]["status"], "FAIL")
        stats = nav.navmesh_stats(SQUARE, max_slope=45, agent_height=1.8, spawns=[])
        checks = nav.navmesh_verdict(stats, min_coverage=80, min_connected=80, tolerance=1)
        self.assertEqual({c["id"]: c["status"] for c in checks}, {"NAV-BAKE": "PASS", "NAV-COVERAGE": "WARNING",
                                                                  "NAV-CONNECTED": "PASS"})

    def test_parse_spawns(self):
        self.assertEqual(nav.parse_spawns("1,2,3; 4,5,6"), [(1, 2, 3), (4, 5, 6)])
        self.assertEqual(nav.parse_spawns('[[1,2,3],{"x":4,"y":5,"z":6}]'), [(1, 2, 3), (4, 5, 6)])
        self.assertEqual(nav.parse_spawns('{"spawns": [[0,0,0]]}'), [(0, 0, 0)])
        self.assertEqual(nav.parse_spawns(""), [])
        with self.assertRaises(RunFailed):
            nav.parse_spawns("1,2")
        with self.assertRaises(RunFailed):
            nav.parse_spawns("[1,2")
        for bad in ("nan,0,0", "0,inf,0", "[[0, 0, NaN]]"):
            with self.assertRaises(RunFailed, msg=bad):
                nav.parse_spawns(bad)
        with self.assertRaisesRegex(RunFailed, "not valid JSON"):
            nav.parse_spawns("not json {", from_file=True)
        with self.assertRaisesRegex(RunFailed, "list of points"):
            nav.parse_spawns('{"spawns": 3}')


class SceneBox(unittest.TestCase):
    """glb._scene_bbox: accessor box corners through each node's full world transform."""

    def doc(self, nodes, roots, scene=0, scenes=None):
        return {"accessors": [{"min": [-0.5, -0.5, -0.5], "max": [0.5, 0.5, 0.5]}],
                "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
                "nodes": nodes, "scene": scene, "scenes": scenes or [{"nodes": roots}]}

    def size(self, box):
        return [round(v, 4) for v in box["size"]]

    def test_rotation_swaps_axes(self):
        half = 0.5 ** 0.5   # 90 degrees about Y
        box = glb._scene_bbox(self.doc([{"mesh": 0, "scale": [4, 1, 1], "rotation": [0, half, 0, half]}], [0]))
        self.assertEqual(self.size(box), [1.0, 1.0, 4.0])

    def test_matrix_and_parent_chain(self):
        matrix = [2, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 10, 0, 0, 1]   # scale x2, move +10 x
        nodes = [{"matrix": matrix, "children": [1]}, {"mesh": 0, "translation": [0, 3, 0], "scale": [1, 1, 6]}]
        box = glb._scene_bbox(self.doc(nodes, [0]))
        self.assertEqual([round(v, 4) for v in box["min"]], [9.0, 2.5, -3.0])
        self.assertEqual([round(v, 4) for v in box["max"]], [11.0, 3.5, 3.0])

    def test_default_scene_only_and_no_mesh(self):
        nodes = [{"mesh": 0, "scale": [2, 2, 2]}, {"mesh": 0, "scale": [50, 1, 50]}]
        box = glb._scene_bbox(self.doc(nodes, [], scene=1, scenes=[{"nodes": [1]}, {"nodes": [0]}]))
        self.assertEqual(self.size(box), [2.0, 2.0, 2.0])
        self.assertIsNone(glb._scene_bbox({"nodes": [{}], "scenes": [{"nodes": [0]}], "meshes": []}))


class ProbeRoute(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_probe_recommends_it_for_a_level_but_not_a_prop(self):
        from assetforge import probe
        level = make_boxes_glb(self.root / "level.glb", [(0, -0.5, 0, 20, 1, 20)])
        prop = make_boxes_glb(self.root / "crate.glb", [(0, 0.5, 0, 1, 1, 1)])
        ids = lambda p: [r["recipe"] if "recipe" in r else r.get("id") for r in probe.probe(p)["recommend"]]  # noqa: E731
        self.assertIn("navmesh-check", ids(level))
        self.assertNotIn("navmesh-check", ids(prop))

class LiveBake(unittest.TestCase):
    """Real bakes in headless Godot; skipped when Godot is not installed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = Project.init(self.root / "project", "Navmesh Test")
        item = providers.get("godot", self.project)
        if not item.get("available"):
            self.skipTest(f"godot not installed: {item.get('reason')}")

    def tearDown(self):
        self.tmp.cleanup()

    def bake(self, glb: Path, inputs=None, **sets):
        recipe = recipes.get("navmesh-check", self.project)
        job, asset, ctx = runner.execute(self.project, recipe, {"mesh": glb, **(inputs or {})},
                                         recipes.resolve_params(recipe, sets))
        self.assertEqual(job.data["status"], "SUCCEEDED", job.data.get("error"))
        return [(c["id"], c["status"]) for c in asset.manifest["validation"] if c["id"].startswith("NAV-")], ctx, asset

    def bake_failing(self, glb: Path, inputs=None, **sets):
        """A FAIL check stops the job (exit 5); the asset keeps what was measured."""
        recipe = recipes.get("navmesh-check", self.project)
        with self.assertRaises(ValidationFailed) as caught:
            runner.execute(self.project, recipe, {"mesh": glb, **(inputs or {})}, recipes.resolve_params(recipe, sets))
        asset = self.project.assets()[-1]
        return [(c["id"], c["status"]) for c in asset.manifest["validation"] if c["id"].startswith("NAV-")], str(caught.exception), asset

    def test_one_slab_is_connected_and_the_spawns_are_on_it(self):
        glb = make_boxes_glb(self.root / "slab.glb", [(0, -0.5, 0, 20, 1, 20)])
        checks, ctx, asset = self.bake(glb, spawns="0,0,0;3,0,-4", save_navmesh="true")
        self.assertEqual(checks, [("NAV-BAKE", "PASS"), ("NAV-COVERAGE", "PASS"), ("NAV-CONNECTED", "PASS"),
                                  ("NAV-SPAWN", "PASS"), ("NAV-SPAWN", "PASS"), ("NAV-SAVED", "PASS")], checks)
        report = ctx.outputs["navmesh"]
        self.assertEqual(report["islands"], 1)
        # 20 x 20 m top shrunk by the 0.5 m agent radius on each side: about 19 x 19 m
        self.assertAlmostEqual(report["area"], 361, delta=36.1)
        roles = {a.get("role") for a in asset.manifest.get("artifacts") or []}
        self.assertIn("navmesh", roles)

    def test_two_slabs_warn_and_stranded_or_off_mesh_spawns_fail(self):
        # 3 m gap between the slabs: wider than max_climb, so two islands
        glb = make_boxes_glb(self.root / "two.glb", [(0, -0.5, 0, 20, 1, 20), (16, -0.5, 0, 6, 1, 6)])
        spawns = self.root / "spawns.json"
        spawns.write_text(json.dumps({"spawns": [[0, 0, 0], [16, 0, 0], [0, 0, 60]]}), encoding="utf-8")
        checks, message, asset = self.bake_failing(glb, inputs={"spawns": spawns})
        self.assertIn(("NAV-CONNECTED", "WARNING"), checks)
        self.assertIn(("NAV-COVERAGE", "PASS"), checks)
        self.assertEqual([s for i, s in checks if i == "NAV-SPAWN"], ["PASS", "FAIL", "FAIL"])
        self.assertIn("FAIL: NAV-SPAWN", message)
        svg = next(asset.folder.glob("outputs/*-navmesh-islands.svg")).read_text(encoding="utf-8")
        self.assertIn("#4caf50", svg)
        self.assertIn("#f44336", svg)


    def test_missing_godot_exits_4(self):
        glb = make_boxes_glb(self.root / "nogodot.glb", [(0, -0.5, 0, 4, 1, 4)])
        done = run_cli(["run", "navmesh-check", "--input", str(glb), "--json"],
                       cwd=self.root / "project", env={"GODOT_EXE": str(self.root / "missing" / "godot.exe")})
        self.assertIn("GODOT_EXE", done.stdout)
        self.assertEqual(done.returncode, 4, done.stdout[-1500:])

if __name__ == "__main__":
    unittest.main()
