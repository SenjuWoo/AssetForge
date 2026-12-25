"""Regression tests for the process, detection and GLB hardening pass.

Each class names the defect it pins: a subprocess timeout that waited for
grandchildren, cmd.exe re-reading shim arguments, atomic writes failing under
a reader, GLB readers trusting negative or huge numbers, image URIs that left
the GLB's folder, Blender errors hidden by a missing-file message, detection
that crashed or quietly replaced a tool a variable pointed at, and comfy
backends that ignored the GPU lock.
"""

import base64
import json
import os
import shutil
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT, make_glb, make_png

sys.path.insert(0, str(ROOT / "src"))

from assetforge import adapters, audio, comfybackend, gimp, glb, probe, providers, util  # noqa: E402

PYTHON = sys.executable


class Temp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)


def write_glb(path: Path, doc: dict, binary: bytes = b"") -> Path:
    """A GLB from a glTF dict and a BIN payload, padded as the format wants."""
    js = json.dumps(doc).encode("utf-8")
    js += b" " * (-len(js) % 4)
    binary += b"\x00" * (-len(binary) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js
    if binary:
        body += struct.pack("<II", len(binary), 0x004E4942) + binary
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body)
    return path


def triangle_doc(**accessor_extra) -> tuple[dict, bytes]:
    positions = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    indices = struct.pack("<3I", 0, 1, 2)
    doc = {
        "asset": {"version": "2.0"},
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]},
            {"bufferView": 1, "componentType": 5125, "count": 3, "type": "SCALAR", **accessor_extra},
        ],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 36}, {"buffer": 0, "byteOffset": 36, "byteLength": 12}],
        "buffers": [{"byteLength": 48}],
    }
    return doc, positions + indices


def check(report: dict, check_id: str) -> dict:
    return next(item for item in report["checks"] if item["id"] == check_id)


# ----------------------------------------------------------------- util.run
class RunKillsTheWholeTree(Temp):
    """Item 1: a timeout ends grandchildren holding the pipes, at once."""

    def _child(self) -> Path:
        script = self.tmp / "child.py"
        script.write_text(
            "import subprocess, sys, time\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
            "print('child up', flush=True)\n"
            "time.sleep(30)\n", encoding="utf-8")
        return script

    def test_a_grandchild_holding_the_pipes_does_not_stretch_the_timeout(self):
        started = time.monotonic()
        result = util.run([PYTHON, str(self._child())], timeout=2)
        elapsed = time.monotonic() - started
        self.assertTrue(result["timed_out"])
        self.assertIsNone(result["returncode"])
        self.assertLess(elapsed, 8, f"run() waited {elapsed:.1f}s for a 2s timeout")
        self.assertIn("child up", result["stdout"], "output written before the timeout is kept")

    @unittest.skipUnless(os.name == "nt", "Windows .cmd shim")
    def test_the_same_through_a_cmd_shim(self):
        shim = self.tmp / "child.cmd"
        shim.write_text(f'@echo off\r\n"{PYTHON}" "{self._child()}"\r\n', encoding="utf-8")
        started = time.monotonic()
        result = util.run([str(shim)], timeout=2)
        self.assertTrue(result["timed_out"])
        self.assertLess(time.monotonic() - started, 8)

    def test_output_is_utf8_whatever_the_code_page(self):
        result = util.run([PYTHON, "-c", "import sys; sys.stdout.buffer.write('h\\u00e9llo \\u2192\\r\\n'.encode('utf-8'))"])
        self.assertEqual(result["returncode"], 0)
        self.assertEqual(result["stdout"], "h\u00e9llo \u2192\n")
        self.assertEqual(set(result), {"cmd", "returncode", "stdout", "stderr", "timed_out"})

    def test_a_missing_program_is_an_error_not_an_exception(self):
        result = util.run([str(self.tmp / "no-such-program.exe")])
        self.assertIsNone(result["returncode"])
        self.assertTrue(result["error"])
        self.assertFalse(result["timed_out"])


@unittest.skipUnless(os.name == "nt", "cmd.exe quoting")
class ShimArgumentsArriveIntact(Temp):
    """Item 2: inside `cmd /s /c` every argument reaches the script unchanged."""

    AWKWARD = ["x&y", "a|b", "caret^", "pct %TEMP% end", "%PATH%", "100%", "bang!", "(paren)", "with space",
               'q"uote', 'a"b&c', '""&calc', "\u00fcn\u00ef\u20acode", "back\\", 'tr\\"ick', "", "<in>out", "plain-flag=1"]

    def _forwarder(self) -> Path:
        folder = self.tmp / "sh im (1)!"
        folder.mkdir()
        (folder / "argv.py").write_text(
            "import json, sys\nsys.stdout.buffer.write(json.dumps(sys.argv[1:]).encode())\n", encoding="utf-8")
        # Forwards %* the way npm shims and launcher scripts do.
        shim = folder / "fwd.cmd"
        shim.write_text(f'@echo off\r\n"{PYTHON}" "%~dp0argv.py" %*\r\n', encoding="utf-8")
        return shim

    def test_metacharacters_quotes_and_percent_are_inert(self):
        result = util.run([str(self._forwarder()), *self.AWKWARD], timeout=60)
        self.assertEqual(result["returncode"], 0, result)
        self.assertEqual(json.loads(result["stdout"]), self.AWKWARD)

    def test_a_line_break_is_refused_with_its_argument_named(self):
        result = util.run([str(self._forwarder()), "one\ntwo"], timeout=60)
        self.assertIsNone(result["returncode"])
        self.assertIn("line break", result["error"])
        self.assertIn("one\\ntwo", result["error"])

    @unittest.skipUnless(shutil.which("node"), "Node.js is not on PATH")
    def test_an_npm_shim_runs_its_script_without_cmd(self):
        folder = self.tmp / "npm"
        (folder / "node_modules" / "tool").mkdir(parents=True)
        (folder / "node_modules" / "tool" / "cli.js").write_text(
            "process.stdout.write(JSON.stringify(process.argv.slice(2)))\n", encoding="utf-8")
        shim = folder / "tool.cmd"
        shim.write_text(
            '@ECHO off\r\nGOTO start\r\n:find_dp0\r\nSET dp0=%~dp0\r\nEXIT /b\r\n:start\r\nSETLOCAL\r\nCALL :find_dp0\r\n'
            'IF EXIST "%dp0%\\node.exe" (\r\n  SET "_prog=%dp0%\\node.exe"\r\n) ELSE (\r\n  SET "_prog=node"\r\n)\r\n'
            'endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\\node_modules\\tool\\cli.js" %*\r\n',
            encoding="utf-8")
        result = util.run([str(shim), "a&b", "50%"], timeout=60)
        self.assertEqual(result["returncode"], 0, result)
        self.assertEqual(json.loads(result["stdout"]), ["a&b", "50%"])
        self.assertTrue(str(result["cmd"][1]).endswith("cli.js"), "node runs the script directly")


# --------------------------------------------------------------- write_json
class AtomicWritesSurviveAReader(Temp):
    """Item 3: os.replace on Windows fails while any process reads the target."""

    def test_writes_succeed_while_another_thread_polls_the_file(self):
        target = self.tmp / "status.json"
        util.write_json(target, {"n": -1})
        stop = threading.Event()

        def poll():
            while not stop.is_set():
                try:
                    with open(target, "rb") as handle:
                        handle.read()
                except OSError:
                    pass

        reader = threading.Thread(target=poll, daemon=True)
        reader.start()
        try:
            for n in range(300):
                util.write_json(target, {"n": n})
                util.write_text(self.tmp / "note.txt", str(n))
        finally:
            stop.set()
            reader.join(5)
        self.assertEqual(util.read_json(target), {"n": 299})
        self.assertEqual([item.name for item in self.tmp.iterdir() if item.suffix == ".tmp"], [])

    def test_a_target_that_stays_locked_raises_and_leaves_no_temp_file(self):
        target = self.tmp / "locked.json"
        with mock.patch.object(util, "REPLACE_RETRY_SECONDS", 0.05), \
             mock.patch("assetforge.util.os.replace", side_effect=PermissionError("in use")):
            with self.assertRaises(PermissionError):
                util.write_json(target, {"a": 1})
        self.assertEqual(list(self.tmp.iterdir()), [])


# ---------------------------------------------------------------------- GLB
class UntrustedGlbNeverRaises(Temp):
    """Item 4: validate_glb (and probe) report a FAIL instead of raising."""

    def test_huge_count_deep_nesting_and_negative_stride(self):
        doc, binary = triangle_doc(count=1e400)
        huge = write_glb(self.tmp / "huge.glb", doc, binary)
        deep_json = b'{"asset":{"version":"2.0"},"x":' + b"[" * 100_000 + b"]" * 100_000 + b"}"
        deep = self.tmp / "deep.glb"
        deep_json += b" " * (-len(deep_json) % 4)
        deep.write_bytes(struct.pack("<III", 0x46546C67, 2, 20 + len(deep_json)) + struct.pack("<II", len(deep_json), 0x4E4F534A) + deep_json)
        doc, binary = triangle_doc()
        doc["bufferViews"][1]["byteStride"] = -4
        stride = write_glb(self.tmp / "stride.glb", doc, binary)
        for path in (huge, deep, stride):
            report = glb.validate_glb(path)
            self.assertEqual(report["status"], "FAIL", path.name)
        # probe reads the same files through inspect_glb and validate_glb.
        self.assertEqual(probe.probe(stride)["kind"], "glb")
        self.assertTrue(probe.probe(huge)["findings"])


class AccessorLayoutMustBeNonNegative(Temp):
    """Item 5: Python's negative indexing made GLB-005 pass broken files."""

    def _bounds(self, mutate) -> dict:
        doc, binary = triangle_doc()
        mutate(doc)
        return check(glb.validate_glb(write_glb(self.tmp / "case.glb", doc, binary)), "GLB-005")

    def test_each_negative_or_malformed_field_fails(self):
        cases = {
            "accessor byteOffset -4": lambda d: d["accessors"][1].update(byteOffset=-4),
            "byteStride -4": lambda d: d["bufferViews"][1].update(byteStride=-4),
            "byteStride 6": lambda d: d["bufferViews"][1].update(byteStride=6),
            "byteStride 256": lambda d: d["bufferViews"][1].update(byteStride=256),
            "buffer -1": lambda d: d["bufferViews"][1].update(buffer=-1),
            "bufferView -1": lambda d: d["accessors"][1].update(bufferView=-1),
            "count -3": lambda d: d["accessors"][1].update(count=-3),
            "count true": lambda d: d["accessors"][1].update(count=True),
        }
        for name, mutate in cases.items():
            self.assertEqual(self._bounds(mutate)["status"], "FAIL", name)

    def test_a_valid_file_still_passes_and_readers_refuse_negatives(self):
        self.assertEqual(self._bounds(lambda d: None)["status"], "PASS")
        doc, binary = triangle_doc(byteOffset=-4)
        self.assertIsNone(glb._read_indices(doc, binary, 1))
        self.assertIsNone(glb._read_accessor(doc, binary, 1))
        self.assertEqual(glb._read_indices(*triangle_doc(), 1, limit=2), [0, 1])


class PicturesOfAModelAreRead(Temp):
    """A GLB whose picture data is damaged passed `validate` and the Unity check: only its place was looked at."""

    def setUp(self):
        super().setUp()
        from PIL import Image

        noise = Image.frombytes("RGB", (32, 32), bytes((n * 73 + n // 7) % 256 for n in range(32 * 32 * 3)))
        self.good = {}
        for kind in ("png", "jpeg", "webp"):
            noise.save(self.tmp / f"a.{kind}")
            self.good[kind] = (self.tmp / f"a.{kind}").read_bytes()

    def model(self, data: bytes, how: str = "embedded") -> Path:
        doc, binary = triangle_doc()
        image = {"name": "skin", "mimeType": "image/png"}
        if how == "embedded":
            binary += b"\0" * (-len(binary) % 4)
            doc["bufferViews"].append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(data)})
            image["bufferView"] = len(doc["bufferViews"]) - 1
            binary += data
            doc["buffers"] = [{"byteLength": len(binary)}]
        elif how == "data-uri":
            image["uri"] = "data:image/png;base64," + base64.b64encode(data).decode()
        else:
            (self.tmp / "beside.png").write_bytes(data)
            image["uri"] = "beside.png"
        doc["images"] = [image]
        return write_glb(self.tmp / "m.glb", doc, binary)

    def verdict(self, data: bytes, how: str = "embedded") -> dict:
        return check(glb.validate_glb(self.model(data, how)), "GLB-012")

    def test_a_sound_picture_passes_wherever_it_is(self):
        for kind, data in self.good.items():
            for how in ("embedded", "data-uri", "beside"):
                with self.subTest(kind=kind, how=how):
                    found = self.verdict(data, how)
                    self.assertEqual((found["status"], found["detail"]), ("PASS", "image references resolve, 1 picture(s) read"))

    def test_a_damaged_picture_fails_and_is_named(self):
        for kind, data in self.good.items():
            damaged = {"cut": data[:len(data) // 2], "junk": b"\x5a" * 200, "empty": b"", "header only": data[:40]}
            for name, body in damaged.items():
                for how in ("embedded", "data-uri", "beside"):
                    with self.subTest(kind=kind, damage=name, how=how):
                        found = self.verdict(body, how)
                        self.assertEqual(found["status"], "FAIL")
                        self.assertIn("picture 0 (skin) cannot be read: ", found["detail"])
                        self.assertNotIn("BytesIO", found["detail"])

    def test_formats_that_are_not_decoded_have_nothing_against_them(self):
        for data in (b"\xabKTX 20\xbb\r\n\x1a\n" + b"\0" * 60, b"DDS " + b"\0" * 124, b"\0\0\0\x20ftypavif" + b"\0" * 20,
                     b"\0\0\0\x20ftypmif1" + b"\0" * 20):
            with self.subTest(data=data[:12]):
                self.assertEqual(glb.picture_fault(data), "")
                with mock.patch("assetforge.images.available", return_value=False):
                    self.assertEqual(glb.picture_fault(data), "")

    def test_a_long_text_in_a_picture_is_no_damage(self):
        import zlib

        note = b"Comment\0\0" + zlib.compress(b"n" * 2_000_000)
        chunk = struct.pack(">I", len(note)) + b"zTXt" + note + struct.pack(">I", zlib.crc32(b"zTXt" + note))
        data = self.good["png"]
        self.assertEqual(self.verdict(data[:33] + chunk + data[33:])["status"], "PASS")

    def test_a_picture_that_is_nowhere_fails(self):
        (self.tmp / "folder").mkdir()
        for image in ({"bufferView": 999}, {"bufferView": -1}, {"uri": "folder"}, {"uri": "gone.png"}, {}):
            with self.subTest(image=image):
                doc, binary = triangle_doc()
                doc["images"] = [image]
                self.assertEqual(check(glb.validate_glb(write_glb(self.tmp / "m.glb", doc, binary)), "GLB-012")["status"], "FAIL")

    def test_without_pillow_only_the_header_counts(self):
        with mock.patch("assetforge.images.available", return_value=False):
            for data in self.good.values():
                self.assertEqual((glb.picture_fault(data), glb.picture_fault(data[:len(data) // 2])), ("", ""))
            self.assertEqual(glb.picture_fault(b"\x5a" * 200), "it has no header of a picture")

    def test_a_picture_too_large_to_read_is_no_fault(self):
        with mock.patch("PIL.Image.open", side_effect=MemoryError):
            self.assertEqual(glb.picture_fault(self.good["png"] + b"another"), "")


class ExternalImagesStayInTheirFolder(Temp):
    """Item 6: an image URI cannot make AssetForge open a file elsewhere,
    least of all an SMB share (which would send Windows credentials)."""

    HOSTILE = ["//host/share/a.png", "\\\\host\\share\\a.png", "%5C%5Chost%5Cshare%5Ca.png", "%2F%2Fhost/a.png",
               "/etc/passwd", "C:/Windows/win.ini", "C:a.png", "file:///C:/a.png", "http://example.com/a.png",
               "../outside.png", "sub/../../outside.png", "..%2Foutside.png", "a.png:stream"]

    def test_hostile_uris_fail_glb012_without_being_opened(self):
        (self.tmp / "outside.png").write_bytes(b"\x89PNG")
        folder = self.tmp / "asset"
        folder.mkdir()
        doc, binary = triangle_doc()
        doc["images"] = [{"uri": uri} for uri in self.HOSTILE]
        path = write_glb(folder / "m.glb", doc, binary)
        opened = []
        real_open = open

        def spy(file, *args, **kwargs):
            opened.append(str(file))
            return real_open(file, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=spy):
            report = glb.validate_glb(path)
        self.assertEqual(check(report, "GLB-012")["status"], "FAIL")
        self.assertIn(f"{len(self.HOSTILE)} image reference(s) point outside", check(report, "GLB-012")["detail"])
        self.assertEqual([item for item in opened if item != str(path)], [], "no hostile URI was opened")
        for uri in self.HOSTILE:
            self.assertIsNone(glb.external_image_path(folder, uri), uri)

    def test_a_file_beside_or_below_the_glb_resolves(self):
        (self.tmp / "tex").mkdir()
        make_png(self.tmp / "tex" / "my tex.png", (4, 4))
        doc, binary = triangle_doc()
        doc["images"] = [{"uri": "tex/my%20tex.png"}]
        self.assertEqual(check(glb.validate_glb(write_glb(self.tmp / "m.glb", doc, binary)), "GLB-012")["status"], "PASS")
        self.assertEqual(glb.external_image_path(Path("."), "a.png"), Path(os.path.abspath("a.png")))


class DegenerateScanIsBounded(Temp):
    """Item 20: the index decode stops at the 300k-triangle cap."""

    def test_large_index_buffer_is_capped_with_the_same_detail(self):
        triangles = glb.DEGENERATE_LIMIT + 1000
        positions = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
        indices = struct.pack("<3I", 0, 1, 2) * triangles
        doc = {
            "asset": {"version": "2.0"}, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]},
                          {"bufferView": 1, "componentType": 5125, "count": triangles * 3, "type": "SCALAR"}],
            "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 36},
                            {"buffer": 0, "byteOffset": 36, "byteLength": len(indices)}],
            "buffers": [{"byteLength": 36 + len(indices)}],
        }
        path = write_glb(self.tmp / "big.glb", doc, positions + indices)
        seen = []
        real = glb._read_indices
        with mock.patch.object(glb, "_read_indices", side_effect=lambda *a, **k: seen.append(len(real(*a, **k))) or real(*a, **k)):
            report = glb.validate_glb(path)
        self.assertEqual(check(report, "GLB-008")["detail"],
                         "0 degenerate triangles in 300000 indexed triangles (inspection capped; not full coverage)")
        self.assertEqual(seen, [glb.DEGENERATE_LIMIT * 3])


# ------------------------------------------------------------------ Blender
def _blender():
    item = providers.get("blender")
    return item if item.get("available") else None


BLENDER = _blender()


@unittest.skipUnless(BLENDER, "Blender is not installed")
class BlenderGameReady(Temp):
    def test_a_script_error_is_reported_not_hidden_by_a_missing_file(self):
        # Item 7: Blender exits 0 after a script raises; the payload names the error.
        broken = self.tmp / "broken.glb"
        broken.write_bytes(b"this is not a GLB at all")
        with self.assertRaises(adapters.AdapterError) as caught:
            adapters.blender_gameready(BLENDER, broken, self.tmp / "out.glb", 100, 256, timeout=300)
        message = str(caught.exception)
        self.assertNotIn("no GLB was written", message)
        self.assertIn("Blender game-ready failed", message)

    def test_nodes_sharing_one_mesh_are_collapsed(self):
        # Item 8: transform_apply refused instanced meshes ("multi user").
        source = make_glb(self.tmp / "one-mesh.glb")
        data = source.read_bytes()
        length = struct.unpack_from("<I", data, 12)[0]
        doc = json.loads(data[20:20 + length])
        doc["nodes"] = [{"mesh": 0, "name": "A", "scale": [2, 2, 2]}, {"mesh": 0, "name": "B", "translation": [3, 0, 0]}]
        doc["scenes"] = [{"nodes": [0, 1]}]
        binary_at = 20 + length
        bin_length = struct.unpack_from("<I", data, binary_at)[0]
        shared = write_glb(self.tmp / "shared.glb", doc, data[binary_at + 8:binary_at + 8 + bin_length])
        out = self.tmp / "out.glb"
        result = adapters.blender_gameready(BLENDER, shared, out, 100, 256, timeout=300)
        self.assertTrue(result["report"]["ok"])
        self.assertTrue(out.is_file())
        self.assertGreaterEqual(glb.inspect_glb(out)["nodes"], 2)


@unittest.skipUnless(BLENDER, "Blender is not installed")
class ColladaWithoutAnImporter(Temp):
    def test_dae_names_the_missing_importer(self):
        # Item 17: Blender 5.x has no Collada importer; the reason says so.
        dae = self.tmp / "box.dae"
        dae.write_text('<?xml version="1.0"?><COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1"/>',
                       encoding="utf-8")
        with self.assertRaises(adapters.AdapterError) as caught:
            adapters.blender_convert(BLENDER, dae, self.tmp / "box.glb", timeout=300)
        message = str(caught.exception)
        if "Collada importer" in message:
            self.assertIn("Blender 4.x", message)
        else:
            # This Blender has the importer; it then fails on the empty document.
            self.assertIn("box.dae", message)


class ProbeCaveatForDae(Temp):
    def test_the_recommendation_carries_the_caveat(self):
        dae = self.tmp / "box.dae"
        dae.write_text("<COLLADA/>", encoding="utf-8")
        report = probe.probe(dae)
        self.assertEqual(report["recommend"][0]["recipe"], "mesh-convert")
        self.assertIn("Collada importer", report["recommend"][0]["reason"])
        self.assertTrue(any("Collada" in item["detail"] for item in report["findings"]))
        fbx = self.tmp / "box.fbx"
        fbx.write_bytes(b"x")
        self.assertNotIn("caveat", probe.probe(fbx)["recommend"][0]["reason"])


# ---------------------------------------------------------------- providers
class EnvSwitch:
    def __init__(self, **values):
        self.values = values

    def __enter__(self):
        self.saved = {name: os.environ.get(name) for name in self.values}
        for name, value in self.values.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        return self

    def __exit__(self, *exc):
        for name, value in self.saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        return False


@unittest.skipUnless(os.name == "nt", "Windows .cmd shim")
class GodotIsRecognisedByItsOwnOutput(Temp):
    """Item 9: any program printing a version number used to pass as Godot."""

    def _shim(self, line: str) -> Path:
        shim = self.tmp / "tool.cmd"
        shim.write_text(f"@echo off\r\necho {line}\r\n", encoding="utf-8")
        return shim

    def test_blender_or_godot_3_is_not_godot_4(self):
        for line in ("Blender 5.3.0", "3.6.1.stable.official.abc", "version 4.2"):
            with EnvSwitch(GODOT_EXE=str(self._shim(line))):
                item = providers.get("godot")
            self.assertFalse(item["available"], line)
            self.assertIn("GODOT_EXE points at", item["reason"])

    def test_godot_4_formats_are_accepted(self):
        for line, version in (("4.7.2.stable.official.ed1daf0bf", "4.7.2"), ("4.3.stable.mono.official.77dcf97d8", "4.3"),
                              ("4.4.dev3.official.f4af8201b", "4.4")):
            with EnvSwitch(GODOT_EXE=str(self._shim(line))):
                item = providers.get("godot")
            self.assertEqual((item["available"], item["version"]), (True, version), line)


class DamagedVersionFilesDoNotCrashDetection(Temp):
    """Item 10."""

    def test_empty_utf16_and_bom_version_files(self):
        (self.tmp / "VERSION").write_bytes(b"")
        self.assertIsNone(providers._version_file(self.tmp))
        (self.tmp / "VERSION").write_bytes("1.2.3\r\n".encode("utf-16"))
        self.assertEqual(providers._version_file(self.tmp), "1.2.3")
        (self.tmp / "VERSION").write_bytes(b"\xef\xbb\xbf2.0.0\n")
        self.assertEqual(providers._version_file(self.tmp), "2.0.0")
        (self.tmp / "VERSION").write_bytes(b"\xff\xfe\x00")
        providers._version_file(self.tmp)  # must not raise

    def test_utf16_skill_frontmatter(self):
        from assetforge import blenderskills

        skill = self.tmp / "SKILL.md"
        skill.write_bytes("---\nname: blender-core\nmetadata:\n  version: 1.4.0\n---\n".encode("utf-16"))
        self.assertEqual(blenderskills._frontmatter(skill), {"name": "blender-core", "version": "1.4.0"})

    def test_a_raising_detector_marks_only_its_provider_unavailable(self):
        with mock.patch.object(providers, "_pillow_version", side_effect=RuntimeError("boom")):
            item = providers.get("pillow")
            everything = providers.detect()
        self.assertFalse(item["available"])
        self.assertIn("boom", item["reason"])
        self.assertEqual([entry["id"] for entry in everything][:3], ["pillow", "node", "gltf-transform"])
        self.assertIn("ffmpeg", [entry["id"] for entry in everything])


class SetVariablesAreDecisions(Temp):
    """Item 11 and 16: a wrong *_EXE is reported, never replaced; a tool that
    is found but fails its probe says why instead of "not on PATH"."""

    def test_missing_files_are_reported_by_variable(self):
        missing = str(self.tmp / "nothing.exe")
        for variable, provider_id in (("BLENDER_EXE", "blender"), ("FFMPEG_EXE", "ffmpeg"), ("GODOT_EXE", "godot"),
                                      ("MAGICK_EXE", "imagemagick"), ("GIMP_EXE", "gimp")):
            with EnvSwitch(**{variable: missing}):
                item = providers.get(provider_id)
            self.assertFalse(item["available"], variable)
            self.assertIsNone(item["path"], variable)
            self.assertIn(f"{variable} points at {missing}: no such file", item["reason"])

    @unittest.skipUnless(os.name == "nt", "Windows .cmd shim")
    def test_a_wrong_program_is_reported_with_what_it_printed(self):
        shim = self.tmp / "magick.cmd"
        shim.write_text("@echo off\r\necho The code execution cannot proceed because X.dll was not found\r\nexit /b 1\r\n",
                        encoding="utf-8")
        with EnvSwitch(MAGICK_EXE=str(shim)):
            item = providers.get("imagemagick")
        self.assertFalse(item["available"])
        self.assertIn("X.dll was not found", item["reason"])

    @unittest.skipUnless(os.name == "nt", "Windows .cmd shim")
    def test_a_found_but_failing_tool_is_named(self):
        shim = self.tmp / "ffmpeg.cmd"
        shim.write_text("@echo off\r\necho missing avcodec-62.dll\r\nexit /b 3\r\n", encoding="utf-8")
        with EnvSwitch(FFMPEG_EXE=None), mock.patch.object(providers, "_program_candidates", return_value=[shim]):
            item = providers.get("ffmpeg")
        self.assertFalse(item["available"])
        self.assertIn("was found but did not report", item["reason"])
        self.assertIn("avcodec-62.dll", item["reason"])

    def test_node_counts_only_when_it_runs(self):
        with mock.patch.object(providers.shutil, "which", side_effect=lambda name: str(self.tmp / "node.exe") if name == "node" else None):
            item = providers.get("node")
        self.assertFalse(item["available"])
        self.assertIn("did not run", item["reason"])


class OneProviderOneDetector(Temp):
    """Item 18: get(id) outside a snapshot runs only that provider's probe;
    the full sweep keeps its order."""

    def test_get_ffmpeg_runs_only_ffmpeg(self):
        commands = []
        real = providers.run
        with mock.patch.object(providers, "run", side_effect=lambda cmd, **kw: commands.append(cmd) or real(cmd, **kw)):
            providers.get("ffmpeg")
        self.assertTrue(all("ffmpeg" in str(cmd[0]).lower() for cmd in commands), commands)

    def test_detect_keeps_the_table_order_and_snapshot_reuses_get(self):
        order = [provider_id for entry in providers.DETECTORS for provider_id in providers._ids(entry)]
        self.assertEqual([item["id"] for item in providers.detect()], order)
        with providers.snapshot():
            first = providers.get("pillow")
            with mock.patch.object(providers, "_pillow_version", side_effect=AssertionError("detected twice")):
                self.assertEqual(providers.get("pillow"), first)
                self.assertEqual(providers.detect()[0], first)


# ------------------------------------------------------------------ comfy
class ComfyProbeIsParallel(Temp):
    """Item 19: 14 ports used to be probed one after another with 2 s timeouts."""

    def test_preference_order_wins_over_answer_order(self):
        alive = {"system": {"comfyui_version": "x"}}

        def answer(url, timeout=2.0):
            if url.endswith(":8188"):
                time.sleep(0.3)
                return alive
            return alive if url.endswith(":7820") else None

        with mock.patch.object(comfybackend, "_alive", side_effect=answer), EnvSwitch(COMFYUI_URL=None):
            self.assertEqual(comfybackend.find_running("")[0], "http://127.0.0.1:8188")

    def test_nothing_listening_is_known_quickly(self):
        with mock.patch.object(comfybackend, "PORTS", (1, 9, 11)), EnvSwitch(COMFYUI_URL=None):
            started = time.monotonic()
            self.assertIsNone(comfybackend.find_running(""))
        self.assertLess(time.monotonic() - started, 1.5)


class ComfyJobsTakeTheGpuLock(Temp):
    """Item 15: two runs must not each start a backend on one GPU."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(audio, "home", return_value=self.tmp / "audio-home")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _overlap(self, enter) -> bool:
        inside = []
        overlapped = threading.Event()

        def job():
            with enter():
                inside.append(1)
                if len(inside) > 1:
                    overlapped.set()
                time.sleep(0.2)
                inside.pop()

        threads = [threading.Thread(target=job) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
        return overlapped.is_set()

    def test_backend_and_swarm_never_overlap(self):
        with mock.patch.object(comfybackend, "find_running", return_value=("http://127.0.0.1:8188", {"system": {}})):
            self.assertFalse(self._overlap(lambda: comfybackend.backend(self.tmp, "auto", self.tmp / "b.log")))
        with mock.patch.object(comfybackend, "swarm_root", return_value=self.tmp), \
             mock.patch.object(comfybackend, "swarm_alive", return_value=True):
            self.assertFalse(self._overlap(lambda: comfybackend.swarm(self.tmp, "auto", self.tmp / "s.log")))

    def test_a_busy_gpu_is_a_backend_error_and_job_errors_pass_through(self):
        busy = audio.AudioError("GPU busy: another AssetForge audio job holds x")
        with mock.patch.object(audio, "gpu_lock", side_effect=busy):
            with self.assertRaises(comfybackend.BackendError) as caught:
                with comfybackend.backend(self.tmp, "auto", self.tmp / "b.log"):
                    pass
        self.assertIn("GPU busy", str(caught.exception))
        with mock.patch.object(comfybackend, "find_running", return_value=("http://127.0.0.1:8188", {"system": {}})):
            with self.assertRaises(audio.AudioError):
                with comfybackend.backend(self.tmp, "auto", self.tmp / "b.log"):
                    raise audio.AudioError("CLAP worker failed")

    def test_a_worker_inside_the_block_takes_the_lock_again(self):
        # audio-music runs a CLAP worker (audio.gpu_lock) inside backend().
        with mock.patch.object(comfybackend, "find_running", return_value=("http://127.0.0.1:8188", {"system": {}})):
            with comfybackend.backend(self.tmp, "auto", self.tmp / "b.log"):
                with audio.gpu_lock(wait=0):
                    pass

    def test_the_running_backend_is_probed_after_the_lock(self):
        order = []
        real_lock = audio.gpu_lock

        def lock(*args, **kwargs):
            order.append("lock")
            return real_lock(*args, **kwargs)

        with mock.patch.object(audio, "gpu_lock", side_effect=lock), \
             mock.patch.object(comfybackend, "find_running", side_effect=lambda explicit="": order.append("probe") or ("u", {"system": {}})):
            with comfybackend.backend(self.tmp, "auto", self.tmp / "b.log"):
                pass
        self.assertEqual(order, ["lock", "probe"])


class ComfyPythonSaysWhy(Temp):
    def test_powershell_output_is_kept(self):
        with mock.patch.object(comfybackend.shutil, "which", return_value="powershell"), \
             mock.patch.object(comfybackend, "run", return_value={"returncode": 1, "stdout": "", "stderr": "ComfyUI is not installed"}):
            with self.assertRaises(comfybackend.BackendError) as caught:
                comfybackend.comfy_python(self.tmp)
        self.assertIn("ComfyUI is not installed", str(caught.exception))


# --------------------------------------------------------------------- GIMP
class _ShiftingGimp:
    """A gimp.Client stand-in where the user opens an image mid-job: GIMP
    lists the newest image first, so AssetForge's image moves to index 1."""

    def __init__(self, target: Path):
        self.target = target
        self.images = []
        self.calls = []

    def check(self):
        return {"running": True}

    def open_image(self, path):
        self.images.insert(0, 7)
        return {"image_id": 7, "width": 4, "height": 4}

    def index_of(self, image_id):
        if image_id not in self.images:
            raise gimp.GimpError("not in list")
        return self.images.index(image_id)

    def call(self, command, params=None):
        self.calls.append((command, dict(params or {})))
        if command == "call_api":
            self.images.insert(0, 99)  # the user opens an image while the script runs
            return ["GIMP_CUTOUT_OK"]
        if command == "add_text":
            self.images.insert(0, 99)
            return {"layer_name": "Text"}
        return {}

    def export_image(self, index, path, flatten=False):
        self.calls.append(("export_image", {"image_index": index}))
        Path(path).write_bytes(b"\x89PNG" + b"\x00" * 64)
        return {"file_size_bytes": 68}

    def close_image(self, index):
        self.calls.append(("close_image", {"image_index": index}))
        self.images.pop(index)


class GimpNeverClosesTheUsersImage(Temp):
    """Item 12."""

    def test_cutout_and_text_follow_their_image_by_id(self):
        for run_job in (lambda: gimp.cutout(self.tmp / "in.png", self.tmp / "out.png"),
                        lambda: gimp.text(self.tmp / "in.png", self.tmp / "out.png", "HI", shadow=True)):
            fake = _ShiftingGimp(self.tmp / "out.png")
            with mock.patch.object(gimp, "Client", return_value=fake):
                run_job()
            indexed = [(name, params["image_index"]) for name, params in fake.calls if "image_index" in params]
            self.assertTrue(all(index == 1 for _, index in indexed[1:]), indexed)
            self.assertEqual(fake.images, [99], "the user's image is still open, AssetForge's is closed")

    def test_a_failing_close_does_not_hide_the_real_error(self):
        fake = _ShiftingGimp(self.tmp / "out.png")
        fake.call = lambda command, params=None: ["GIMP_CUTOUT_ERROR: selection failed"] if command == "call_api" else {}
        fake.close_image = mock.Mock(side_effect=gimp.GimpError("close failed"))
        with mock.patch.object(gimp, "Client", return_value=fake):
            with self.assertRaises(gimp.GimpError) as caught:
                gimp.cutout(self.tmp / "in.png", self.tmp / "out.png")
        self.assertIn("selection failed", str(caught.exception))

    def test_reply_size_is_capped_and_parse_waits_for_a_json_end(self):
        self.assertTrue(gimp._ends_like_json(bytearray(b'{"a": 1}\n')))
        self.assertFalse(gimp._ends_like_json(bytearray(b'{"a": [1, 2,')))
        self.assertEqual(gimp.MAX_REPLY_BYTES, 64 << 20)


# ------------------------------------------------------ untested helpers (22)
class SmallHelpers(Temp):
    def test_explicit_problem(self):
        with EnvSwitch(TEARDOWN_ROOT=str(self.tmp)):
            self.assertIn("TEARDOWN_ROOT does not contain", providers.explicit_problem("teardown", "TEARDOWN_ROOT"))
        with EnvSwitch(TEARDOWN_ROOT=None):
            self.assertEqual(providers.explicit_problem("teardown", "TEARDOWN_ROOT"), "")

    def test_alpha_empty_fraction(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        image = Image.new("RGBA", (4, 2), (255, 0, 0, 255))
        for x in range(4):
            image.putpixel((x, 0), (0, 0, 0, 0))
        image.save(self.tmp / "half.png")
        Image.new("RGB", (2, 2)).save(self.tmp / "rgb.png")
        self.assertAlmostEqual(gimp.alpha_empty_fraction(self.tmp / "half.png"), 0.5)
        self.assertEqual(gimp.alpha_empty_fraction(self.tmp / "rgb.png"), 0.0)

    def test_checkout_version(self):
        self.assertIsNone(gimp._checkout_version(self.tmp))
        (self.tmp / "pyproject.toml").write_text('[project]\nname = "gimp-mcp"\nversion = "0.8.1"\n', encoding="utf-8")
        self.assertEqual(gimp._checkout_version(self.tmp), "0.8.1")

    def test_comfykit_images_lists_pictures_oldest_first(self):
        self.assertEqual(adapters.comfykit_images(self.tmp / "missing"), [])
        for index, name in enumerate(("b.png", "a.webp", "notes.txt", "c.JPG")):
            path = self.tmp / name
            path.write_bytes(b"x")
            os.utime(path, (1000 + index, 1000 + index))
        self.assertEqual([item.name for item in adapters.comfykit_images(self.tmp)], ["b.png", "a.webp", "c.JPG"])

    def test_img2threejs_probe_reports_stdout_when_stderr_is_empty(self):
        with mock.patch.object(adapters, "run", return_value={"returncode": 1, "stdout": "image too small", "stderr": ""}):
            with self.assertRaises(adapters.AdapterError) as caught:
                adapters.img2threejs_probe(self.tmp, self.tmp / "x.png", self.tmp / "x.json")
        self.assertIn("image too small", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
