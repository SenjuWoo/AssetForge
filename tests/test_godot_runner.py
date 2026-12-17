"""The shared headless-Godot project runner (adapters.GodotProject).

Unit tests run everywhere; the live tests need Godot 4 and skip without it.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from assetforge import adapters, providers  # noqa: E402

GODOT = providers.get("godot")
ROOT = Path(__file__).resolve().parents[1]


class ResultLine(unittest.TestCase):
    def test_last_result_line_wins_and_noise_is_ignored(self):
        out = 'Godot Engine v4\nAF_RESULT {"ok": false}\nnoise\nAF_RESULT {"ok": true, "n": 2}\n'
        self.assertEqual(adapters.af_result(out), {"ok": True, "n": 2})

    def test_missing_or_broken_result_is_none(self):
        self.assertIsNone(adapters.af_result("no result here"))
        self.assertIsNone(adapters.af_result("AF_RESULT {not json"))
        self.assertIsNone(adapters.af_result("AF_RESULT [1, 2]"))


class ProjectFolder(unittest.TestCase):
    def test_files_are_written_and_the_folder_is_removed(self):
        provider = {"path": "godot-not-run", "version": "test"}
        with adapters.GodotProject(provider, "Fixture", '[physics]\n\n3d/physics_engine="Jolt Physics"') as project:
            work = project.work
            text = (work / "project.godot").read_text(encoding="utf-8")
            self.assertIn('config/name="Fixture"', text)
            self.assertIn('3d/physics_engine="Jolt Physics"', text)
            project.add("sub/a.txt", "hello")
            project.add("b.bin", b"\x00\x01")
            self.assertEqual(project.add_script("import_check.gd"), "res://import_check.gd")
            self.assertEqual((work / "sub" / "a.txt").read_text(encoding="utf-8"), "hello")
            self.assertEqual((work / "b.bin").read_bytes(), b"\x00\x01")
            self.assertTrue((work / "import_check.gd").exists())
        self.assertFalse(work.exists())


@unittest.skipUnless(GODOT["available"], "Godot 4 is not installed")
class LiveRunner(unittest.TestCase):
    def test_a_script_reports_through_af_result_with_args(self):
        script = ('extends SceneTree\nfunc _init():\n\tvar a = OS.get_cmdline_user_args()\n'
                  '\tprint("AF_RESULT " + JSON.stringify({"ok": true, "args": a}))\n\tquit()\n')
        with adapters.GodotProject(GODOT, "RunnerLive") as project:
            project.add("probe.gd", script)
            payload = project.script("res://probe.gd", ["1.5", "two"], timeout=120)
        self.assertEqual(payload["args"], ["1.5", "two"])
        self.assertEqual(payload["_returncode"], 0)

    def test_a_script_without_a_result_is_an_adapter_error(self):
        with adapters.GodotProject(GODOT, "RunnerSilent") as project:
            project.add("silent.gd", "extends SceneTree\nfunc _init():\n\tquit()\n")
            with self.assertRaisesRegex(adapters.AdapterError, "reported no result"):
                project.script("res://silent.gd", timeout=120)

    def test_import_and_physics_checks_still_pass_on_the_sample(self):
        glb = ROOT / "examples" / "assets" / "triangle.glb"
        report = adapters.godot_import_check(GODOT, glb, timeout=240)
        self.assertGreaterEqual(report["meshes"], 1)
        drop = adapters.godot_physics_check(GODOT, glb, timeout=240)
        self.assertTrue(drop.get("jolt_registered"))
        self.assertNotIn("_returncode", drop)


if __name__ == "__main__":
    unittest.main()
