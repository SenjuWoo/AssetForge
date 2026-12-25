import contextlib
import importlib.util
import io
import json
import os
import struct
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT, make_glb, make_textured_glb, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import adapters, cli, mcp, providers  # noqa: E402

GODOT = providers.get("godot")
UNREAL = providers.get("unreal")
UNITY = providers.get("unity")
needs_numpy = unittest.skipUnless(importlib.util.find_spec("numpy"), "numpy is not installed")
QUARTER = [0.70710678, 0, 0, 0.70710678]  # a quarter turn about X


def write_glb(path: Path, doc: dict, binary: bytes) -> Path:
    text = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    binary += b"\x00" * (-len(binary) % 4)
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(binary))
                     + struct.pack("<II", len(text), 0x4E4F534A) + text + struct.pack("<II", len(binary), 0x004E4942) + binary)
    return path


def edit_glb(path: Path, change) -> Path:
    """Rewrite a GLB: `change(doc, binary)` edits both in place."""
    data = path.read_bytes()
    length = struct.unpack_from("<I", data, 12)[0]
    doc, binary = json.loads(data[20:20 + length]), bytearray(data[28 + length:])
    change(doc, binary)
    doc["buffers"][0]["byteLength"] = len(binary)
    return write_glb(path, doc, bytes(binary))


def add_accessor(doc: dict, binary: bytearray, layout: str, rows: list, **fields) -> int:
    binary.extend(b"\x00" * (-len(binary) % 4))
    data = b"".join(struct.pack(layout, *row) for row in rows)
    doc["bufferViews"].append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(data)})
    binary.extend(data)
    doc["accessors"].append({"bufferView": len(doc["bufferViews"]) - 1, "count": len(rows), **fields})
    return len(doc["accessors"]) - 1


def add_indices(doc: dict, binary: bytearray, values: list[int]) -> int:
    return add_accessor(doc, binary, "<H", [(value,) for value in values], componentType=5123, type="SCALAR")


# The index list of the block `make_blocks` writes.
BLOCK = [4 * face + step for face in range(6) for step in (0, 1, 2, 0, 2, 3)]


def make_blocks(path: Path, *, skinned: bool = False, nodes: list[dict] | None = None, pose: dict | None = None,
                unit: float = 1) -> Path:
    """A 1 x 2 x 3 m block of twelve triangles. `skinned` binds it to two bones and adds a clip; `pose` moves the upper one, and
    `unit` = 100 stores the model in centimetres under a bone scaled to a hundredth, as many exported characters are."""
    corners = [(x * unit, y * unit, z * unit) for x in (-0.5, 0.5) for y in (0.0, 2.0) for z in (-1.5, 1.5)]
    quads = ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))
    normals = ((-1, 0, 0), (1, 0, 0), (0, -1, 0), (0, 1, 0), (0, 0, -1), (0, 0, 1))
    points = [corners[index] for quad in quads for index in quad]
    parts = [b"".join(struct.pack("<3f", *point) for point in points),
             b"".join(struct.pack("<3f", *normal) for normal in normals for _ in range(4)),
             b"".join(struct.pack("<6H", *(4 * face + step for step in (0, 1, 2, 0, 2, 3))) for face in range(6))]
    accessors = [{"bufferView": 0, "componentType": 5126, "count": 24, "type": "VEC3",
                  "min": [-0.5 * unit, 0, -1.5 * unit], "max": [0.5 * unit, 2 * unit, 1.5 * unit]},
                 {"bufferView": 1, "componentType": 5126, "count": 24, "type": "VEC3"},
                 {"bufferView": 2, "componentType": 5123, "count": 36, "type": "SCALAR"}]
    primitive = {"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2, "material": 0}
    doc = {"asset": {"version": "2.0"}, "scene": 0, "materials": [{"name": "Clay", "pbrMetallicRoughness": {"metallicFactor": 0}}],
           "meshes": [{"name": "Block", "primitives": [primitive]}]}
    if skinned:
        turn = 0.38268343
        still, bent = (0.0, 0.0, 0.0, 1.0), (turn, 0.0, 0.0, 0.92387953)
        upper = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
        lower = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, -unit, 0, 1)
        parts += [b"".join(struct.pack("<4B", 1 if point[1] > unit else 0, 0, 0, 0) for point in points),
                  struct.pack("<4f", 1, 0, 0, 0) * 24, struct.pack("<32f", *upper, *lower),
                  struct.pack("<3f", 0.0, 0.5, 1.0), struct.pack("<12f", *still, *bent, *still)]
        accessors += [{"bufferView": 3, "componentType": 5121, "count": 24, "type": "VEC4"},
                      {"bufferView": 4, "componentType": 5126, "count": 24, "type": "VEC4"},
                      {"bufferView": 5, "componentType": 5126, "count": 2, "type": "MAT4"},
                      {"bufferView": 6, "componentType": 5126, "count": 3, "type": "SCALAR", "min": [0.0], "max": [1.0]},
                      {"bufferView": 7, "componentType": 5126, "count": 3, "type": "VEC4"}]
        primitive["attributes"].update(JOINTS_0=3, WEIGHTS_0=4)
        doc["skins"] = [{"joints": [1, 2], "inverseBindMatrices": 5}]
        doc["animations"] = [{"name": "Bend", "samplers": [{"input": 6, "output": 7}],
                              "channels": [{"sampler": 0, "target": {"node": 2, "path": "rotation"}}]}]
        nodes = [{"name": "Body", "mesh": 0, "skin": 0}, {"name": "Hips", "children": [2], "scale": [1 / unit] * 3},
                 {"name": "Head", "translation": [0, unit, 0], **(pose or {})}]
        doc["scenes"] = [{"nodes": [0, 1]}]
    else:
        nodes = nodes or [{"name": "Block", "mesh": 0}]
        doc["scenes"] = [{"nodes": list(range(len(nodes)))}]
    views, offset, binary = [], 0, b""
    for part in parts:
        part += b"\x00" * (-len(part) % 4)
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(part)})
        offset, binary = offset + len(part), binary + part
    doc.update(nodes=nodes, accessors=accessors, bufferViews=views, buffers=[{"byteLength": len(binary)}])
    return write_glb(path, doc, binary)


def check_cli(argv: list[str], provider: dict | None = None) -> tuple[int, dict]:
    """`engine-check ... --json` in this process, with a stand-in provider."""
    out, err = io.StringIO(), io.StringIO()
    found = mock.patch.object(providers, "get", lambda provider_id, project=None: provider) if provider else contextlib.nullcontext()
    with found, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(["engine-check", *argv, "--json"])
    if err.getvalue():
        raise AssertionError(err.getvalue())
    return code, json.loads(out.getvalue())


class ToolDetection(unittest.TestCase):
    """Godot, FFmpeg and ImageMagick are found by their own version output."""

    def _shim(self, folder: Path, name: str, line: str) -> Path:
        shim = folder / f"{name}.cmd"
        shim.write_text(f"@echo off\r\necho {line}\r\n", encoding="utf-8")
        return shim

    def _with_env(self, name: str, value: str, provider_id: str) -> dict:
        saved = os.environ.get(name)
        os.environ[name] = value
        try:
            return providers.get(provider_id)
        finally:
            if saved is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = saved

    @unittest.skipUnless(os.name == "nt", "Windows .cmd shim")
    def test_each_tool_is_selected_by_its_variable_and_reports_its_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            godot = self._with_env("GODOT_EXE", str(self._shim(folder, "godot", "4.9.1.stable.official.abcdef")), "godot")
            self.assertTrue(godot["available"])
            self.assertEqual(godot["version"], "4.9.1")
            ffmpeg = self._with_env("FFMPEG_EXE", str(self._shim(folder, "ffmpeg", "ffmpeg version 9.9-test Copyright")), "ffmpeg")
            self.assertEqual((ffmpeg["available"], ffmpeg["version"]), (True, "9.9-test"))
            magick = self._with_env("MAGICK_EXE", str(self._shim(folder, "magick", "Version: ImageMagick 7.9.9-12 Q16")), "imagemagick")
            self.assertEqual((magick["available"], magick["version"]), (True, "7.9.9-12"))

    @unittest.skipUnless(os.name == "nt", "Windows .cmd shim")
    def test_a_program_that_names_no_version_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            impostor = self._shim(Path(tmp), "godot", "hello from something else")
            item = self._with_env("GODOT_EXE", str(impostor), "godot")
            # A set variable is a decision: the wrong file is reported, and no
            # other Godot is picked behind the user's back.
            self.assertFalse(item["available"])
            self.assertIsNone(item["path"])
            self.assertIn("GODOT_EXE points at", item["reason"])
            self.assertIn("hello from something else", item["reason"])

    def test_every_provider_says_what_it_is_for(self):
        for provider_id in ("godot", "ffmpeg", "imagemagick"):
            item = providers.get(provider_id)
            self.assertTrue(item["capabilities"], provider_id)
            self.assertTrue(item["use"], provider_id)
            if not item["available"]:
                self.assertIn("EXE", item["reason"], "a missing tool names the variable that selects it")


class EngineCheckCommand(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def test_usage_errors_have_their_own_exit_codes(self):
        self.assertEqual(run_cli(["engine-check", "missing.glb"], self.dir).returncode, cli.EXIT_NOT_FOUND)
        (self.dir / "notes.txt").write_text("x", encoding="utf-8")
        wrong = run_cli(["engine-check", "notes.txt"], self.dir)
        self.assertEqual(wrong.returncode, cli.EXIT_USAGE)
        self.assertIn("mesh-convert", wrong.stderr)

    def test_a_missing_engine_is_a_provider_error_not_a_pass(self):
        glb = make_glb(self.dir / "triangle.glb")
        for engine in ("godot", "unreal", "unity"):
            with self.subTest(engine=engine):
                missing = {"id": engine, "available": False, "reason": f"{engine} was not found"}
                code, report = check_cli([str(glb), "--engine", engine], missing)
                self.assertEqual(code, cli.EXIT_PROVIDER)
                self.assertIn("was not found", report["error"]["message"])

    def test_every_engine_gets_a_time_limit_that_fits_it_unless_the_caller_names_one(self):
        glb = make_glb(self.dir / "triangle.glb")
        seen = {}

        def check(engine):
            def stand_in(provider, source, timeout):
                seen[engine] = timeout
                return {"engine": engine, "engine_version": "1", "meshes": 1, "skeletons": 0, "animations": [], "engine_errors": []}
            return stand_in

        with mock.patch.dict(adapters.ENGINE_CHECKS, {name: check(name) for name in adapters.ENGINE_CHECKS}):
            for engine in ("godot", "unreal", "unity"):
                code, report = check_cli([str(glb), "--engine", engine], {"id": engine, "available": True, "version": "1"})
                self.assertEqual((code, report["status"], report["engine"]), (0, "PASS", engine))
                self.assertGreaterEqual(report["seconds"], 0)
            self.assertEqual(seen, adapters.ENGINE_TIMEOUTS)
            self.assertLess(seen["godot"], seen["unity"], "Unity compiles packages into an empty project first")
            check_cli([str(glb), "--engine", "unity", "--timeout", "77"], {"id": "unity", "available": True, "version": "1"})
        self.assertEqual(seen["unity"], 77)

    def test_an_engine_that_never_judged_the_file_is_not_tested_and_never_a_fail(self):
        glb = make_glb(self.dir / "triangle.glb")
        for engine in ("godot", "unreal", "unity"):
            for unavailable, expected, kind in ((False, cli.EXIT_RUN, "run"), (True, cli.EXIT_PROVIDER, "provider")):
                with self.subTest(engine=engine, unavailable=unavailable):
                    def stopped(provider, source, timeout, unavailable=unavailable):
                        raise adapters.EngineNotTested("the engine stopped", "do this", unavailable=unavailable)

                    with mock.patch.dict(adapters.ENGINE_CHECKS, {engine: stopped}):
                        code, report = check_cli([str(glb), "--engine", engine], {"id": engine, "available": True, "version": "9.1"})
                    self.assertEqual(code, expected)
                    self.assertEqual((report["status"], report["engine"], report["engine_version"]), ("NOT_TESTED", engine, "9.1"))
                    self.assertEqual(report["error"]["kind"], kind)
                    self.assertIn("the engine stopped", report["error"]["message"])
                    self.assertEqual(report["error"]["hint"], "do this")

    def test_a_difference_from_the_source_is_a_warning(self):
        glb = make_glb(self.dir / "triangle.glb")
        result = {"engine": "unreal", "engine_version": "1", "meshes": 1, "skeletons": 0, "animations": [], "engine_errors": [],
                  "warnings": ["size differs: ..."]}
        with mock.patch.dict(adapters.ENGINE_CHECKS, {"unreal": lambda provider, source, timeout: dict(result)}):
            code, report = check_cli([str(glb), "--engine", "unreal"], {"id": "unreal", "available": True, "version": "1"})
        self.assertEqual((code, report["status"]), (0, "WARNING"))
        self.assertEqual(report["warnings"], ["size differs: ..."])

    def test_a_damaged_picture_in_the_model_is_a_warning_of_every_engine(self):
        """Unity and Unreal load the model without it and say nothing."""
        glb = make_textured_glb(self.dir / "scene.glb")
        result = {"engine_version": "1", "meshes": 1, "skeletons": 0, "animations": [], "engine_errors": []}
        for damaged in (False, True):
            if damaged:
                data = glb.read_bytes()
                start = data.index(b"\x89PNG") + 40
                glb.write_bytes(data[:start] + b"\x5a" * 60 + data[start + 60:])
            for engine in ("godot", "unreal", "unity"):
                with self.subTest(engine=engine, damaged=damaged):
                    with mock.patch.dict(adapters.ENGINE_CHECKS, {engine: lambda provider, source, timeout: dict(result)}):
                        code, report = check_cli([str(glb), "--engine", engine], {"id": engine, "available": True, "version": "1"})
                    self.assertEqual((code, report["status"], ["picture 0" in line for line in report["warnings"]]),
                                     (0, "WARNING", [True]) if damaged else (0, "PASS", []))


class SourceGeometry(unittest.TestCase):
    """The GLB's own numbers, which an engine's are compared with."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def block(self, change=None, **options) -> Path:
        glb = make_blocks(self.dir / "block.glb", **options)
        return edit_glb(glb, change) if change else glb

    @needs_numpy
    def test_every_placement_of_a_mesh_counts(self):
        own = adapters.placed_geometry(self.block(nodes=[{"mesh": 0}, {"mesh": 0, "translation": [4, 0, 0], "scale": [2, 1, 1]}]))
        self.assertEqual(own["triangles"], 24)
        self.assertEqual([round(side, 3) for side in own["size_m"]], [5.5, 2.0, 3.0])

    def test_only_a_hull_unreal_gives_to_a_mesh_is_left_out(self):
        for hull, mesh, taken in (("UCX_Block", "Block", True), ("UBX_Block_01", "Block", True), ("USP_45", "Table", False),
                                  ("UCX_Other", "Crate", False), ("Block-convcolonly", "Block", False)):
            with self.subTest(hull=hull, mesh=mesh):
                glb = self.block(nodes=[{"name": mesh, "mesh": 0}, {"name": hull, "mesh": 0}])
                self.assertEqual(adapters.placed_geometry(glb)["triangles"], 24)
                self.assertEqual(adapters.placed_geometry(glb, unreal=True)["triangles"], 12 if taken else 24)

    @needs_numpy
    def test_unreal_imports_every_scene_and_unity_the_default_one(self):
        glb = self.block(lambda doc, _: doc.update(scenes=[{"nodes": [0]}, {"nodes": [1]}]),
                         nodes=[{"mesh": 0}, {"mesh": 0, "scale": [5, 5, 5]}])
        for unreal, triangles, size in ((False, 12, [1.0, 2.0, 3.0]), (True, 24, [5.0, 10.0, 15.0])):
            own = adapters.placed_geometry(glb, unreal=unreal)
            self.assertEqual((own["triangles"], own["size_m"]), (triangles, size))

    @needs_numpy
    def test_a_file_without_scenes_places_a_child_under_its_parent(self):
        def change(doc, _):
            del doc["scenes"], doc["scene"]

        own = adapters.placed_geometry(self.block(change, nodes=[{"scale": [2, 2, 2], "children": [1]}, {"mesh": 0}]))
        self.assertEqual((own["triangles"], own["size_m"]), (12, [2.0, 4.0, 6.0]))

    @needs_numpy
    def test_vertices_that_no_triangle_uses_do_not_count(self):
        def change(doc, binary):
            doc["meshes"][0]["primitives"][0]["indices"] = add_indices(doc, binary, [0, 1, 2])  # one side, half a metre from the middle

        own = adapters.placed_geometry(self.block(change))
        self.assertEqual((own["triangles"], own["size_m"], own["loose"]), (1, [0.0, 2.0, 3.0], False))

    @needs_numpy
    def test_sparse_and_quantised_vertices_are_read(self):
        def change(doc, binary):
            corners = [struct.unpack_from("<3f", binary, 12 * row) for row in range(24)]
            packed = [tuple(round(value / 3 * 32767) for value in corner) for corner in corners]
            top = [row for row in range(24) if corners[row][1] > 1]
            rows = [(x, 0 if row in top else y, z, 0) for row, (x, y, z) in enumerate(packed)]  # the sparse entries put the top back
            position = add_accessor(doc, binary, "<4h", rows, componentType=5122, type="VEC3", normalized=True,
                                    min=[min(row[axis] for row in packed) for axis in range(3)],
                                    max=[max(row[axis] for row in packed) for axis in range(3)])
            doc["bufferViews"][-1]["byteStride"] = 8
            parts = [add_accessor(doc, binary, layout, values) for layout, values in
                     (("<H", [(row,) for row in top]), ("<3h", [packed[row] for row in top]))]
            views = [doc["accessors"][part]["bufferView"] for part in parts]
            del doc["accessors"][-2:]
            doc["accessors"][position]["sparse"] = {"count": len(top), "indices": {"bufferView": views[0], "componentType": 5123},
                                                    "values": {"bufferView": views[1]}}
            doc["meshes"][0]["primitives"][0]["attributes"]["POSITION"] = position
            doc["nodes"][0]["scale"] = [3, 3, 3]

        glb = self.block(change)
        own = adapters.placed_geometry(glb)
        self.assertEqual(([round(side, 3) for side in own["size_m"]], own["loose"]), ([1.0, 2.0, 3.0], False))
        with mock.patch("assetforge.glb._float_rows", return_value=None):
            own = adapters.placed_geometry(glb)
        self.assertEqual(([round(side, 3) for side in own["size_m"]], own["loose"]), ([1.0, 2.0, 3.0], True), "its stored box is quantised too")

    def test_triangles_with_a_repeated_corner_may_be_dropped(self):
        def extra(doc, binary):
            doc["meshes"][0]["primitives"][0]["indices"] = add_indices(doc, binary, [*BLOCK, 0, 0, 1, 2, 2, 2])

        own = adapters.placed_geometry(self.block(extra))
        self.assertEqual((own["triangles"], own["degenerate_triangles"]), (14, 2))
        for held, same in ((14, True), (13, True), (12, True), (11, False), (15, False)):
            self.assertEqual(adapters.differences(own, held, None) == [], same, held)

        def strip(doc, binary):
            doc["meshes"][0]["primitives"][0].update(mode=5, indices=add_indices(doc, binary, [0, 1, 3, 2, 2, 4, 4, 5, 7, 6]))

        own = adapters.placed_geometry(self.block(strip))
        self.assertEqual((own["triangles"], own["degenerate_triangles"]), (8, 4), "the joints of a stitched strip")

        def fan(doc, binary):
            doc["meshes"][0]["primitives"][0].update(mode=6, indices=add_indices(doc, binary, [0, 1, 2, 2, 3]))

        own = adapters.placed_geometry(self.block(fan))
        self.assertEqual((own["triangles"], own["degenerate_triangles"]), (3, 1))

    @needs_numpy
    def test_a_turned_model_is_measured_by_its_vertices(self):
        # A diamond's vertices: a triangle turned 45 degrees about Z, whose turned box would be larger than itself.
        turned = edit_glb(make_glb(self.dir / "turned.glb", depth=0.0),
                          lambda doc, _: doc["nodes"][0].update(rotation=[0, 0, 0.38268343, 0.92387953]))
        own = adapters.placed_geometry(turned)
        self.assertEqual([round(side, 3) for side in own["size_m"]], [1.414, 0.707, 0.0])
        self.assertFalse(own["loose"])
        with mock.patch("assetforge.glb._float_rows", return_value=None):
            loose = adapters.placed_geometry(turned)
        self.assertTrue(loose["loose"])
        self.assertEqual(adapters.differences(loose, 1, own["size_m"]), [], "a turned box may be larger than the model in it")
        self.assertIn("size differs", adapters.differences(loose, 1, [0.014, 0.007, 0.0])[0])

    @needs_numpy
    def test_a_skinned_model_is_measured_in_the_pose_of_its_joints(self):
        raised = self.block(skinned=True, pose={"translation": [0, 2.5, 0]})
        with mock.patch("assetforge.glb._float_rows", return_value=None):
            blind = adapters.placed_geometry(raised)
        self.assertEqual((blind["triangles"], blind["size_m"]), (12, None), "its stored box says nothing about the pose")
        own = adapters.placed_geometry(raised)
        self.assertEqual((own["size_m"], own["loose"]), ([1.0, 3.5, 3.0], False))
        self.assertIn("size differs", adapters.differences(own, 12, [1.0, 2.0, 3.0])[0])
        self.assertEqual(adapters.placed_geometry(raised, unreal=True)["size_m"], [1.0, 2.0, 3.0], "Unreal keeps it as it was bound")

    @needs_numpy
    def test_unreal_keeps_a_skinned_mesh_as_it_was_bound(self):
        def hips(**place):
            return lambda doc, _: doc["nodes"][1].update(place)

        def armature(**place):
            def change(doc, _):
                del doc["nodes"][1]["scale"]
                doc["nodes"].append({"name": "Armature", "children": [1], **place})
                doc["scenes"][0]["nodes"] = [0, 3]
            return change

        cases = {"the root joint is turned": (hips(rotation=QUARTER), 1, [1, 2, 3]),
                 "the root joint stands elsewhere": (hips(translation=[4, 0, 0]), 1, [1, 2, 3]),
                 "the root joint makes it larger": (hips(scale=[2, 2, 2]), 1, [2, 4, 6]),
                 "what holds the joints is turned": (armature(rotation=QUARTER, translation=[4, 0, 0]), 1, [1, 3, 2]),
                 "what holds the joints makes metres of centimetres": (armature(scale=[0.01] * 3), 100, [1, 2, 3])}
        for what, (change, unit, size) in cases.items():
            with self.subTest(what):
                own = adapters.placed_geometry(self.block(change, skinned=True, unit=unit), unreal=True)
                self.assertEqual([round(side, 3) for side in own["size_m"]], size)

    @needs_numpy
    def test_a_rig_and_a_prop_apart_are_measured_where_unreal_stores_them(self):
        def change(doc, _):
            doc["nodes"][1]["translation"] = [4, 0, 0]
            doc["meshes"].append({"primitives": [{**doc["meshes"][0]["primitives"][0], "attributes": {"POSITION": 0, "NORMAL": 1}}]})
            doc["nodes"].append({"name": "Crate", "mesh": 1, "scale": [0.5, 0.5, 0.5]})
            doc["scenes"][0]["nodes"].append(3)

        glb = self.block(change, skinned=True)
        self.assertEqual(adapters.placed_geometry(glb)["size_m"], [4.75, 2.0, 3.0])
        self.assertEqual(adapters.placed_geometry(glb, unreal=True)["size_m"], [1.0, 2.0, 3.0])

    @needs_numpy
    def test_a_rig_in_centimetres_under_a_scaled_root_is_measured_in_metres(self):
        glb = self.block(skinned=True, unit=100)
        for unreal in (False, True):
            own = adapters.placed_geometry(glb, unreal=unreal)
            self.assertEqual(own["size_m"], [1.0, 2.0, 3.0])
        self.assertIn("size differs", adapters.differences(own, 12, [100.0, 200.0, 300.0])[0])

    def test_differences_name_both_numbers(self):
        own = {"triangles": 12, "degenerate_triangles": 0, "size_m": [1.0, 2.0, 3.0], "loose": False}
        self.assertEqual(adapters.differences(own, 12, [1.0, 2.001, 3.0]), [])
        self.assertIn("12", adapters.differences(own, 10, [1, 2, 3])[0])
        self.assertIn("size differs", adapters.differences(own, 12, [100, 200, 300])[0])
        self.assertIn("size differs", adapters.differences(own, 12, [3, 2, 1])[0], "a model lying on its side is not the same model")
        self.assertEqual(adapters.differences({**own, "triangles": None, "size_m": None, "loose": True}, 5, [1, 1, 1]), [])


class WorkFolders(unittest.TestCase):
    def test_a_day_old_project_of_a_killed_check_is_removed_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(tempfile, "tempdir", tmp):
            old = time.time() - 2 * 86400
            left = {name: Path(tmp) / name for name in ("assetforge-unity-5l6dplv0", "assetforge-godot-ab_12xyz", "assetforge-unreal-om0wtv5k",
                                                        "assetforge-look", "assetforge-blender-user-extensions", "assetforge-unity-mine",
                                                        "other-unity-5l6dplv0")}
            for folder in left.values():
                (folder / "Library").mkdir(parents=True)
                os.utime(folder, (old, old))
            fresh = Path(tmp) / "assetforge-unity-abcdefgh"
            fresh.mkdir()
            file = Path(tmp) / "assetforge-unity-ijklmnop"
            file.write_text("not a folder", encoding="utf-8")
            os.utime(file, (old, old))
            with adapters.GodotProject({"path": "godot-not-run"}, "Any") as project:
                self.assertEqual(project.work.parent, Path(tmp))
            self.assertEqual(sorted(path.name for path in Path(tmp).iterdir()),
                             sorted(["assetforge-look", "assetforge-blender-user-extensions", "assetforge-unity-mine", "other-unity-5l6dplv0",
                                     fresh.name, file.name]))


class McpEngineCheck(unittest.TestCase):
    """The run tool ends a command at its time limit, and a killed engine-check could neither clean up nor say NOT_TESTED."""

    def call(self, args: list[str], **options) -> tuple[list[str], float]:
        seen = {}

        def stand_in(argv, cwd=None, timeout=0, extra_env=None):
            seen.update(argv=argv, timeout=timeout)
            return {"ok": True, "exit_code": 0}

        with mock.patch.object(mcp, "run_cli", stand_in):
            mcp.tool_run({"args": args, **options})
        return seen["argv"], seen["timeout"]

    def limits(self, *args, **options) -> tuple[float, float]:
        argv, timeout = self.call(["engine-check", "a.glb", *args], **options)
        self.assertEqual((argv[:2], argv[-2]), (["engine-check", "a.glb"], "--timeout"))
        return float(argv[-1]), timeout

    def test_a_call_lasts_as_long_as_both_engine_starts_may(self):
        for args, engine in (((), "godot"), (("--engine", "unreal"), "unreal"), (("--engine=unity", "--json"), "unity")):
            each, whole = self.limits(*args)
            self.assertEqual(each, adapters.ENGINE_TIMEOUTS[engine])
            self.assertGreater(whole, 2 * each)
        each, whole = self.limits("--engine", "unity", "--timeout", "3000")
        self.assertEqual(each, 3000)
        self.assertGreater(whole, 6000)

    def test_a_shorter_call_makes_the_engine_starts_shorter(self):
        for limit in (25, 900):
            each, whole = self.limits("--engine", "unity", timeout_s=limit)
            self.assertEqual(whole, limit)
            self.assertLess(2 * each, limit)
            self.assertGreater(2 * each, limit / 2)
        each, _ = self.limits("--engine", "unity", "--timeout=30", timeout_s=900)
        self.assertEqual(each, 30, "a limit that fits stays")

    def test_other_commands_keep_their_limit(self):
        self.assertEqual(self.call(["doctor"]), (["doctor"], 900))


class FakeGodot:
    """Stands in for util.run: the first call imports, the second one prints `result`."""

    def __init__(self, result: str = "", code: int | None = 0, imported: int | None = 0, scene: bool = True, error: str = ""):
        self.result, self.code, self.imported, self.scene, self.error = result, code, imported, scene, error

    def __call__(self, command, timeout=0, cwd=None, env=None, **_):
        said = {"stderr": self.error, "stdout": "", "timed_out": False}
        if "--import" not in command:
            return {**said, "returncode": self.code, "stdout": self.result}
        if self.scene:
            folder = Path(command[command.index("--path") + 1]) / ".godot" / "imported"
            folder.mkdir(parents=True)
            (folder / "asset.glb-0.scn").write_bytes(b"scene")
        return {**said, "returncode": self.imported, **({"error": "[WinError 193] not a program"} if self.imported is None else {})}


class GodotEngineCheck(unittest.TestCase):
    PROVIDER = {"id": "godot", "available": True, "version": "4.8", "path": "godot.exe"}
    ANSWER = {"ok": True, "nodes": {"MeshInstance3D": 1, "Skeleton3D": 1}, "animations": ["Bend"]}

    def check(self, **engine):
        engine.setdefault("result", "AF_RESULT " + json.dumps(self.ANSWER) + "\n")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(adapters, "run", FakeGodot(**engine)):
            return check_cli([str(make_blocks(Path(tmp) / "block.glb", skinned=True))], self.PROVIDER)

    def test_a_pass_names_what_is_not_compared(self):
        code, report = self.check()
        self.assertEqual((code, report["status"], report["warnings"]), (0, "PASS", []), report)
        for name in ("triangles against the GLB", "size against the GLB"):
            self.assertIn(name, report["not_tested"])

    def test_an_engine_that_gave_no_answer_is_not_tested(self):
        for expected, engine in {"WinError 193": {"imported": None, "scene": False}, "reported no result": {"result": "", "code": 3221225477},
                                 "stopped with exit": {"imported": 3221225477, "scene": False}}.items():
            with self.subTest(expected):
                code, report = self.check(**engine)
                self.assertEqual((code, report["status"]), (cli.EXIT_RUN, "NOT_TESTED"))
                self.assertIn(expected, report["error"]["message"])

    def test_a_file_it_did_not_import_fails(self):
        code, report = self.check(scene=False, error="ERROR: glTF: Failed to parse the file\n")
        self.assertEqual((code, report["status"]), (cli.EXIT_VALIDATION, "FAIL"))
        self.assertIn("Failed to parse", report["error"])
        code, report = self.check(result='AF_RESULT {"ok": false, "error": "could not be instantiated"}\n', code=1)
        self.assertEqual((code, report["status"]), (cli.EXIT_VALIDATION, "FAIL"))

    def test_a_lost_clip_and_a_crash_after_the_answer_are_warnings(self):
        code, report = self.check(result='AF_RESULT {"ok": true, "nodes": {"MeshInstance3D": 1}, "animations": []}\n')
        self.assertEqual((code, report["status"], report["in_glb"]["animations"]), (0, "WARNING", 1))
        self.assertIn("the GLB holds 1, the engine 0", report["warnings"][0])
        code, report = self.check(code=3221225477)
        self.assertEqual((code, report["status"]), (0, "WARNING"))
        self.assertIn("3221225477", report["warnings"][0])


class FakeUnity:
    """Stands in for util.run: leaves the log a batch-mode editor would, and looks at the project it was given."""

    def __init__(self, *runs):
        self.runs = list(runs)
        self.commands, self.projects, self.files = [], [], []

    def __call__(self, command, timeout=0, cwd=None, env=None, isolate_python=False, end_tree=False):
        self.commands.append([str(part) for part in command])
        work = Path(command[command.index("-projectPath") + 1])
        self.projects.append(work)
        self.manifest = json.loads((work / "Packages" / "manifest.json").read_text(encoding="utf-8"))
        self.version = (work / "ProjectSettings" / "ProjectVersion.txt").read_text(encoding="utf-8")
        self.files = sorted(str(path.relative_to(work)).replace("\\", "/") for path in (work / "Assets").rglob("*") if path.is_file())
        log, code, *said = self.runs.pop(0)
        if log is not None:
            Path(command[command.index("-logFile") + 1]).write_text(log, encoding="utf-8")
        if code == "timeout":
            return {"returncode": None, "stdout": "", "stderr": "", "timed_out": True, "error": "timed out"}
        return {"returncode": code, "stdout": "".join(said), "stderr": "", "timed_out": False}


class FakeRegistry(types.ModuleType):
    """Stands in for winreg: one key of the user's editor settings."""

    HKEY_CURRENT_USER, KEY_READ, KEY_WRITE = 1, 2, 4

    def __init__(self, values: dict, broken: bool = False):
        super().__init__("winreg")
        self.values, self.broken = dict(values), broken

    def OpenKey(self, root, path, reserved=0, access=0):
        if self.broken:
            raise FileNotFoundError(path)
        return contextlib.nullcontext(self)

    def EnumValue(self, key, index):
        try:
            name = list(self.values)[index]
        except IndexError:
            raise OSError("no more data") from None
        return name, *self.values[name]

    def SetValueEx(self, key, name, reserved, kind, data):
        self.values[name] = (data, kind)

    def DeleteValue(self, key, name):
        del self.values[name]


# An editor with a working licence logs this line too.
CALM = "[Licensing::Module] Error: Access token is unavailable; failed to update\nExiting batchmode successfully now!\n"
LOADED = {"ok": True, "error": "", "importer": "GLTFast.Editor.GltfImporter",
          "nodes": [{"name": "Animator", "count": 1}, {"name": "SkinnedMeshRenderer", "count": 1}], "meshes": 1, "skeletons": 1,
          "animations": ["Bend"], "triangles": 12, "material_slots": 1, "empty_material_slots": 0,
          "shaders": ["glTF/PbrMetallicRoughness"], "measured": True, "size_m": [1.0, 2.0, 3.0], "import_log": []}


def loaded(**changes) -> str:
    return CALM + "AF_RESULT " + json.dumps({**LOADED, **changes}) + "\n"


class UnityEngineCheck(unittest.TestCase):
    PROVIDER = {"id": "unity", "available": True, "version": "6000.7.0f1", "path": "Unity.exe"}

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.glb = make_blocks(self.dir / "block.glb", skinned=True)
        os.environ.pop("ASSETFORGE_GLTFAST", None)

    def check(self, *runs, **provider):
        self.fake = FakeUnity(*runs)
        with mock.patch.object(adapters, "run", self.fake):
            return check_cli([str(self.glb), "--engine", "unity"], {**self.PROVIDER, **provider})

    def test_one_process_imports_and_a_second_one_loads(self):
        before = self.glb.read_bytes()
        code, report = self.check((CALM, 0), (loaded(), 0))
        self.assertEqual((code, report["status"]), (0, "PASS"), report)
        self.assertEqual((report["engine"], report["engine_version"]), ("unity", "6000.7.0f1"))
        self.assertEqual((report["meshes"], report["skeletons"], report["animations"]), (1, 1, ["Bend"]))
        self.assertEqual((report["triangles"], report["size_m"], report["warnings"]), (12, [1.0, 2.0, 3.0], []))
        self.assertEqual(report["nodes"], {"Animator": 1, "SkinnedMeshRenderer": 1})
        self.assertEqual(report["importer"], "glTFast 6.22.0")
        self.assertIn("rendering", report["not_tested"])
        first, second = self.fake.commands
        for command in (first, second):
            self.assertIn("-batchmode", command)
            self.assertIn("-nographics", command)
        self.assertIn("-quit", first)
        self.assertNotIn("-quit", second, "the check method ends the editor itself")
        self.assertIn("-executeMethod", second)
        self.assertEqual(self.fake.files, ["Assets/Editor/AssetForgeImportCheck.cs", "Assets/asset.glb"])
        self.assertEqual(set(self.fake.manifest["dependencies"]), {
            "com.unity.cloud.gltfast", "com.unity.modules.animation", "com.unity.modules.imageconversion"})
        self.assertIn("6000.7.0f1", self.fake.version)
        self.assertFalse(self.fake.projects[0].exists(), "its project is removed")
        self.assertEqual(self.glb.read_bytes(), before)

    def test_the_project_holds_the_packages_the_file_needs(self):
        packed = {"KHR_draco_mesh_compression": "com.unity.cloud.draco", "EXT_meshopt_compression": "com.unity.meshopt.decompress",
                  "KHR_texture_basisu": "com.unity.cloud.ktx"}
        edit_glb(self.glb, lambda doc, _: doc.update(extensionsUsed=list(packed), extensionsRequired=list(packed)[:2]))
        releases = set()
        for editor in ("6000.7.0f1", "2022.3.67f2", "2021.3.46f1"):
            code, report = self.check((CALM, 0), (loaded(), 0), version=editor)
            self.assertEqual((code, report["status"]), (0, "PASS"), report)
            held = self.fake.manifest["dependencies"]
            self.assertTrue(set(packed.values()) <= set(held), held)
            self.assertEqual(report["packages"], {name: held[name] for name in packed.values()})
            releases.add(tuple(report["packages"].values()))
        self.assertEqual(len(releases), 3, "each editor gets releases made for it")
        with mock.patch.dict(os.environ, {"ASSETFORGE_GLTFAST": "7.0.0-exp.2"}):
            self.check((CALM, 0), (loaded(), 0))
        self.assertIn("com.unity.cloud.draco", self.fake.manifest["dependencies"])

    def test_a_package_unity_still_misses_is_not_tested(self):
        for ok in (False, True):
            code, report = self.check((CALM, 0), (loaded(ok=ok, import_log=["PackageMissing Draco for Unity KHR_draco_mesh_compression"]), 1 - ok))
            self.assertEqual((code, report["status"]), (cli.EXIT_RUN, "NOT_TESTED"))
            self.assertIn("Draco for Unity KHR_draco_mesh_compression", report["error"]["message"])

    def test_the_users_last_project_is_put_back(self):
        for failing in (False, True):
            with self.subTest(failing=failing):
                registry = FakeRegistry({"LastUsedProjectPath_h1": (b"C:/Games/Mine\0", 3), "kProjectBasePath_h2": (b"C:/Games\0", 3),
                                         "kWorkspacePath_h4": (b"C:/Games/\0", 3), "ProjectBrowserAssets_h3": (1, 4)})
                before = dict(registry.values)
                runs = [("", "timeout")] if failing else [(CALM, 0), (loaded(), 0)]

                def editor(command, **options):
                    work = command[command.index("-projectPath") + 1]
                    registry.values.update({"LastUsedProjectPath_h1": (work.encode() + b"\0", 3), "kProjectBasePath_h2": (work.encode() + b"\0", 3),
                                            "kProjectBasePath_h9": (work.encode() + b"\0", 3), "ProjectBrowserAssets_h3": (0, 4),
                                            "kWorkspacePath_h4": (Path(work).parent.as_posix().encode() + b"/\0", 3)})
                    return self.fake(command, **options)

                self.fake = FakeUnity(*runs)
                with mock.patch.dict(sys.modules, {"winreg": registry}), mock.patch.object(adapters, "run", editor):
                    check_cli([str(self.glb), "--engine", "unity"], self.PROVIDER)
                self.assertEqual(registry.values, {**before, "ProjectBrowserAssets_h3": (0, 4)}, "and nothing else is touched")
                # A project the user opened meanwhile stays the last one.
                with mock.patch.dict(sys.modules, {"winreg": registry}), adapters._unity_last_project(Path("assetforge-unity-12345678")):
                    registry.values.update({"LastUsedProjectPath_h1": (b"C:/Games/Other\0", 3), "kWorkspacePath_h4": (b"C:/Else/\0", 3)})
                self.assertEqual(registry.values["LastUsedProjectPath_h1"], (b"C:/Games/Other\0", 3))
                self.assertEqual(registry.values["kWorkspacePath_h4"], (b"C:/Else/\0", 3))

    def test_settings_that_cannot_be_read_never_fail_a_check(self):
        for registry in (None, FakeRegistry({}, broken=True)):
            with mock.patch.dict(sys.modules, {"winreg": registry}):
                code, report = self.check((CALM, 0), (loaded(), 0))
            self.assertEqual((code, report["status"]), (0, "PASS"), report)

    def test_a_lost_clip_and_a_crash_after_the_answer_are_warnings(self):
        code, report = self.check((CALM, 0), (loaded(animations=[]), 0))
        self.assertEqual((code, report["status"], report["in_glb"]["animations"]), (0, "WARNING", 1))
        self.assertIn("the GLB holds 1, the engine 0", report["warnings"][0])
        code, report = self.check((CALM, 0), (loaded(), 3221225477))
        self.assertEqual((code, report["status"]), (0, "WARNING"))
        self.assertIn("3221225477", report["warnings"][0])

    def test_a_file_without_a_mesh_is_a_warning_that_says_so(self):
        edit_glb(self.glb, lambda doc, _: [node.pop("mesh", None) for node in doc["nodes"]] and [node.pop("skin", None) for node in doc["nodes"]])
        code, report = self.check((CALM, 0), (loaded(meshes=0, triangles=0, measured=False), 0))
        self.assertEqual((code, report["status"]), (0, "WARNING"))
        self.assertIn("no mesh was imported", report["warnings"][0])

    def test_no_licence_is_not_tested_and_never_a_fail(self):
        for log, code in (("No valid Unity Editor license found. Please activate your license.\n", 1),
                          ("To use Unity, you must have an active license. Please download the Unity Hub\n", 1),
                          ("[Licensing::Client] Error: the license has expired\n", 1), ("", 198)):
            with self.subTest(log=log, code=code):
                exit_code, report = self.check((log, code))
                self.assertEqual((exit_code, report["status"]), (cli.EXIT_PROVIDER, "NOT_TESTED"))
                self.assertIn("licence", report["error"]["message"])
                self.assertIn("Unity Hub", report["error"]["hint"])

    def test_each_reason_an_editor_stops_has_its_own_message(self):
        cases = {
            "did not compile": ("Assets/X.cs(1,5): error CS1525: Invalid expression term ';'\nScripts have compiler errors.\n", 1),
            # This one is on the standard output only, not in the log.
            "another Unity process": (CALM, 1, "Aborting batchmode due to fatal error:\r\nIt looks like another Unity instance is running "
                                               "with this project open.\r\n"),
            "could not get its packages": ("An error occurred while resolving packages:\n  Project has invalid dependencies:\n    "
                                           "com.unity.cloud.gltfast: Package [com.unity.cloud.gltfast@99.0.0] cannot be found\nShut down.\n", 1),
            "timed out": ("", "timeout"),
            "did not start": (None, None),
        }
        messages = set()
        for expected, run in cases.items():
            with self.subTest(expected):
                code, report = self.check(run)
                self.assertEqual((code, report["status"]), (cli.EXIT_RUN, "NOT_TESTED"))
                self.assertIn(expected, report["error"]["message"])
                messages.add(report["error"]["message"])
                self.assertFalse(self.fake.projects[0].exists(), "its project is removed")
        self.assertEqual(len(messages), len(cases))
        code, report = self.check((cases["did not compile"][0], 1))
        self.assertIn("error CS1525", report["error"]["message"])
        code, report = self.check((cases["could not get its packages"][0], 1))
        self.assertTrue(report["error"]["message"].endswith("packages: Project has invalid dependencies: com.unity.cloud.gltfast: "
                                                            "Package [com.unity.cloud.gltfast@99.0.0] cannot be found"), report["error"]["message"])
        self.assertTrue(report["next"].endswith("--engine unity --json"), "the same check again, once that is settled")
        code, report = self.check(("", "timeout"))
        self.assertIn("--timeout", report["error"]["hint"])
        self.assertIn("--timeout 3600", report["next"])

    def test_a_file_unity_cannot_import_fails_with_the_importers_words(self):
        code, report = self.check((CALM, 0), (loaded(ok=False, error="the import produced no scene object",
                                                     import_log=["Failed to import Assets/asset.glb"]), 1))
        self.assertEqual((code, report["status"]), (cli.EXIT_VALIDATION, "FAIL"))
        self.assertIn("no scene object", report["error"])
        self.assertIn("Failed to import", report["error"])

    def test_an_editor_that_finished_is_believed_over_words_in_its_log(self):
        noise = "Imported Assets/license expired error CS1234.png\n"
        code, report = self.check((CALM + noise, 0), (noise + loaded(), 0))
        self.assertEqual((code, report["status"]), (0, "PASS"), report)

    def test_meshes_without_a_triangle_are_a_failed_import(self):
        code, report = self.check((CALM, 0), (loaded(triangles=0, size_m=[0, 0, 0]), 0))
        self.assertEqual((code, report["status"]), (cli.EXIT_VALIDATION, "FAIL"))
        self.assertIn("none of the 12 triangles", report["error"])

    def test_a_size_that_could_not_be_compared_is_not_tested(self):
        with mock.patch("assetforge.glb._float_rows", return_value=None):
            code, report = self.check((CALM, 0), (loaded(), 0))
        self.assertEqual((code, report["status"], report["in_glb"]["size_m"]), (0, "PASS", None))
        self.assertIn("size against the GLB", report["not_tested"])

    def test_what_differs_or_is_missing_is_a_warning(self):
        code, report = self.check((CALM, 0), (loaded(triangles=8, empty_material_slots=1, size_m=[1.0, 2.0, 0.03]), 0))
        self.assertEqual((code, report["status"]), (0, "WARNING"))
        self.assertEqual(len(report["warnings"]), 3, report["warnings"])
        self.assertEqual(report["in_glb"], {"triangles": 12, "degenerate_triangles": 0, "size_m": [1.0, 2.0, 3.0], "animations": 1})
        self.assertEqual(report["source"], str(self.glb), "still the file that was checked")

    def test_the_package_follows_the_editor_and_a_variable_wins(self):
        self.assertEqual(adapters.gltfast_for("6000.7.0f1"), "6.22.0")
        self.assertEqual(adapters.gltfast_for("7000.0.0b2"), "6.22.0")
        self.assertEqual(adapters.gltfast_for("2022.3.62f1"), "6.18.0")
        with self.assertRaisesRegex(adapters.EngineNotTested, "older than"):
            adapters.gltfast_for("2019.4.1f1")
        with mock.patch.dict(os.environ, {"ASSETFORGE_GLTFAST": "7.0.0-exp.2"}):
            self.assertEqual(adapters.gltfast_for("6000.7.0f1"), "7.0.0-exp.2")

    def test_the_engine_scripts_ship_with_the_package(self):
        text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        for folder in ("unity", "unreal", "godot"):
            files = [path for path in (ROOT / "src" / "assetforge" / "data" / folder).iterdir() if path.is_file()]
            self.assertTrue(files, folder)
            for path in files:
                self.assertIn(f'"data/{folder}/*{path.suffix}"', text)


class LiveEngines(unittest.TestCase):
    """The installed engines on a block, a skinned block with a clip, and a file no engine can read."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def engine(self, engine: str, glb: Path, code: int = 0) -> dict:
        before, beside = glb.read_bytes(), sorted(path.name for path in glb.parent.iterdir())
        # Its own temp folder: another run on this machine may hold a project in the shared one.
        with tempfile.TemporaryDirectory() as own:
            done = run_cli(["engine-check", str(glb), "--engine", engine, "--timeout", "1700", "--json"], self.dir,
                           {"TEMP": own, "TMP": own, "TMPDIR": own})
            self.assertEqual(list(Path(own).glob("assetforge-*")), [], "its project is removed")
        report = json.loads(done.stdout)
        if done.returncode == cli.EXIT_PROVIDER and engine == "unity":
            self.skipTest(report["error"]["message"])
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        self.assertEqual(glb.read_bytes(), before, "the source file is never modified")
        self.assertEqual(sorted(path.name for path in glb.parent.iterdir()), beside, "nothing is left beside it")
        return report

    @unittest.skipUnless(GODOT["available"], "Godot 4 is not installed")
    def test_godot_imports_and_loads_a_real_glb(self):
        report = self.engine("godot", make_glb(self.dir / "triangle.glb"))
        self.assertEqual((report["status"], report["engine"], report["meshes"]), ("PASS", "godot", 1))
        self.assertIn("rendering", report["not_tested"])

    @unittest.skipUnless(GODOT["available"], "Godot 4 is not installed")
    def test_a_file_godot_cannot_import_fails(self):
        broken = self.dir / "broken.glb"
        broken.write_bytes(b"this is not a glb at all" * 8)
        report = self.engine("godot", broken, cli.EXIT_VALIDATION)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("Godot was not started", report["error"])
        with self.assertRaises(adapters.AdapterError):
            adapters.godot_import_check(GODOT, broken)

    def rigged(self, engine: str, size: list[float]) -> dict:
        def change(doc, binary):
            # The root joint is turned, a morph target is switched on, and a second mesh uses one side of the same vertices.
            body = doc["meshes"][0]["primitives"][0]
            corners = [struct.unpack_from("<3f", binary, 12 * row) for row in range(24)]
            grown = [(0.0, 1.0 if corner[1] > 1 else 0.0, 0.0) for corner in corners]
            body["targets"] = [{"POSITION": add_accessor(doc, binary, "<3f", grown, componentType=5126, type="VEC3", min=[0, 0, 0], max=[0, 1, 0])}]
            side = {"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": add_indices(doc, binary, [0, 1, 2]), "material": 0}
            doc["meshes"][0]["weights"] = [1.0]
            doc["meshes"].append({"name": "Side", "primitives": [side]})
            doc["nodes"][1]["rotation"] = QUARTER
            doc["nodes"].append({"name": "Side", "mesh": 1, "translation": [3, 0, 0]})
            doc["scenes"][0]["nodes"].append(3)

        report = self.engine(engine, edit_glb(make_blocks(self.dir / "rigged.glb", skinned=True), change))
        self.assertEqual((report["status"], report["warnings"], report["engine_errors"]), ("PASS", [], []), report)
        self.assertEqual((report["meshes"], report["skeletons"], len(report["animations"])), (2, 1, 1))
        self.assertEqual((report["triangles"], report["material_slots"]), (13, 2))
        self.assertEqual([round(side, 2) for side in report["size_m"]], size)
        return report

    @unittest.skipUnless(UNREAL["available"], "Unreal Engine is not installed")
    def test_unreal_loads_a_rigged_model_it_saved(self):
        report = self.rigged("unreal", [3.0, 2.0, 3.0])  # the skinned mesh as it was bound
        self.assertIn("SkeletalMesh", report["classes"])
        self.assertIn("AnimSequence", report["classes"])

    @unittest.skipUnless(UNITY["available"], "Unity is not installed")
    def test_unity_loads_a_rigged_model_it_imported(self):
        report = self.rigged("unity", [3.0, 3.5, 3.5])  # the skinned mesh in its pose
        self.assertIn("SkinnedMeshRenderer", report["nodes"])


if __name__ == "__main__":
    unittest.main()
