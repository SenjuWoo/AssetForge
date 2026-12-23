"""Pinned tool archives (pins.py) and `assetforge tool-setup`.

No network: archives are built locally; a fixture pin points at them.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from assetforge import matmaker, pins  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def make_zip(path: Path, entries: dict[str, bytes]) -> str:
    with zipfile.ZipFile(path, "w") as bundle:
        for name, data in entries.items():
            bundle.writestr(name, data)
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PinInstall(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def fixture_pin(self, archive: Path, digest: str, marker: str = "tool/tool.exe") -> pins.Pin:
        pin = pins.Pin("fixture", "Fixture", "9.9", "https://invalid.example/" + archive.name,
                       archive.stat().st_size, digest, marker, "MIT", ("none",))
        patcher = mock.patch.dict(pins.PINS, {"fixture": pin})
        patcher.start()
        self.addCleanup(patcher.stop)
        return pin

    def test_table_pins_are_complete(self):
        for pin in pins.PINS.values():
            self.assertRegex(pin.sha256, r"^[0-9a-f]{64}$", pin.id)
            self.assertTrue(pin.url.startswith("https://github.com/"), pin.id)
            self.assertGreater(pin.bytes, 0, pin.id)
            self.assertTrue(pin.recipes, pin.id)
        self.assertEqual(pins.get("material-maker").version, matmaker.VERSION)
        self.assertEqual(pins.get("material-maker").sha256, matmaker.ZIP_SHA256)

    def test_a_local_archive_installs_and_a_second_run_keeps_it(self):
        archive = self.root / "fixture.zip"
        digest = make_zip(archive, {"tool/tool.exe": b"MZ", "tool/readme.txt": b"hi"})
        self.fixture_pin(archive, digest)
        tools = self.root / "tools"
        first = pins.install("fixture", root=tools, archive=archive, log=lambda *_: None)
        self.assertTrue(first["installed"])
        self.assertEqual(first["sha256"], digest)
        self.assertTrue((tools / "fixture-9.9" / "tool" / "tool.exe").is_file())
        second = pins.install("fixture", root=tools, log=lambda *_: None)
        self.assertFalse(second["installed"])
        self.assertEqual(Path(second["path"]), tools / "fixture-9.9" / "tool" / "tool.exe")

    def test_a_wrong_hash_is_refused_and_nothing_is_unpacked(self):
        archive = self.root / "fixture.zip"
        make_zip(archive, {"tool/tool.exe": b"MZ"})
        self.fixture_pin(archive, "0" * 64)
        tools = self.root / "tools"
        with self.assertRaisesRegex(pins.PinError, "does not match"):
            pins.install("fixture", root=tools, archive=archive, log=lambda *_: None)
        self.assertFalse((tools / "fixture-9.9").exists())

    def test_an_archive_without_the_marker_or_with_an_escaping_entry_is_refused(self):
        archive = self.root / "nomarker.zip"
        digest = make_zip(archive, {"other/file.txt": b"x"})
        self.fixture_pin(archive, digest)
        with self.assertRaisesRegex(pins.PinError, "holds no"):
            pins.install("fixture", root=self.root / "tools", archive=archive, log=lambda *_: None)
        evil = self.root / "evil.zip"
        digest = make_zip(evil, {"tool/tool.exe": b"MZ", "../outside.txt": b"x"})
        self.fixture_pin(evil, digest)
        with self.assertRaisesRegex(pins.PinError, "outside the target"):
            pins.install("fixture", root=self.root / "tools", archive=evil, log=lambda *_: None)
        self.assertFalse((self.root / "outside.txt").exists())

    def test_a_given_archive_is_checked_even_when_installed(self):
        archive = self.root / "fixture.zip"
        digest = make_zip(archive, {"tool/tool.exe": b"MZ"})
        self.fixture_pin(archive, digest)
        tools = self.root / "tools"
        pins.install("fixture", root=tools, archive=archive, log=lambda *_: None)
        wrong = self.root / "wrong.zip"
        make_zip(wrong, {"tool/tool.exe": b"XX"})
        with self.assertRaisesRegex(pins.PinError, "does not match"):
            pins.install("fixture", root=tools, archive=wrong, log=lambda *_: None)

    def test_unknown_tool(self):
        with self.assertRaisesRegex(pins.PinError, "unknown tool"):
            pins.get("nope")


class ToolSetupCommand(unittest.TestCase):
    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "assetforge", *args], cwd=ROOT, capture_output=True, text=True,
                              env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "src")}, timeout=120)

    def test_list_is_json_and_changes_nothing(self):
        done = self.cli("tool-setup", "--list", "--json")
        self.assertEqual(done.returncode, 0, done.stderr)
        rows = {row["id"]: row for row in json.loads(done.stdout)["tools"]}
        self.assertEqual(set(rows), {"material-maker", "gltfpack", "terrain3d", "godot-mcp"})
        self.assertEqual(done.stderr, "")

    def test_unknown_tool_is_a_usage_error_with_an_envelope(self):
        done = self.cli("tool-setup", "nope", "--json")
        self.assertEqual(done.returncode, 2)
        self.assertIn("unknown tool", json.loads(done.stdout)["error"]["message"])


if __name__ == "__main__":
    unittest.main()
