"""img2threejs 2.x: strict-quality BLOCKED specs, build passes, and which
install an agent host's skill folders point at."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT

sys.path.insert(0, str(ROOT / "src"))

from assetforge import adapters, providers  # noqa: E402

FLAGS_V2 = 'parser.add_argument("--pass-id")\nparser.add_argument("--force")\nparser.add_argument("--blocked-report")\n'


def make_owner(root: Path, version: str, generator: str = FLAGS_V2) -> Path:
    (root / "forge" / "stage1_intake").mkdir(parents=True)
    (root / "forge" / "stage3_build").mkdir(parents=True)
    (root / "SKILL.md").write_text(f"---\nname: img2threejs\nversion: {version}\n---\n# x\n", encoding="utf-8")
    (root / "forge" / "stage1_intake" / "probe_image.py").write_text("", encoding="utf-8")
    (root / "forge" / "stage3_build" / "generate_threejs_factory.py").write_text(generator, encoding="utf-8")
    return root


def make_pointer(root: Path, version: str) -> Path:
    root.mkdir(parents=True)
    (root / "SKILL.md").write_text(f"---\nname: img2threejs\nversion: {version}\n---\n# pointer\n", encoding="utf-8")
    return root


def writes_output(seen: dict):
    def fake_run(command, **kwargs):
        seen["command"] = command
        Path(command[command.index("--out") + 1]).write_text("x" * 600, encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}
    return fake_run


class CodegenTests(unittest.TestCase):
    def test_blocked_spec_names_the_problems_and_the_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_owner(Path(tmp) / "img2threejs", "2.0.1")
            report = Path(tmp) / "work" / "blocked.json"

            def fake_run(command, **kwargs):
                target = Path(command[command.index("--blocked-report") + 1])
                target.write_text(json.dumps({
                    "status": "BLOCKED", "gate": "strict-quality",
                    "cause": ["missing buildPasses", "missing sculptPipeline", "missing lookDevTargets", "missing viewEvidence"],
                    "nextAction": "refine-spec: author a subject-specific ObjectSculptSpec, then rerun strict-quality",
                }), encoding="utf-8")
                return {"returncode": 2, "stdout": "", "stderr": ""}

            with mock.patch("assetforge.adapters.run", side_effect=fake_run):
                with self.assertRaises(adapters.AdapterError) as caught:
                    adapters.img2threejs_codegen(root, Path(tmp) / "spec.json", Path(tmp) / "out.ts", blocked_report=report)
            message = str(caught.exception)
            self.assertIn("strict-quality gate (4 problems)", message)
            self.assertIn("missing buildPasses", message)
            self.assertIn("and 1 more", message)
            self.assertIn("refine-spec", message)
            self.assertIn(str(report), message)

    def test_blocked_report_printed_on_stdout_is_read_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_owner(Path(tmp) / "img2threejs", "2.0.1")
            printed = json.dumps({"status": "BLOCKED", "cause": ["missing viewEvidence"], "nextAction": "refine-spec"})
            with mock.patch("assetforge.adapters.run", return_value={"returncode": 2, "stdout": printed, "stderr": ""}):
                with self.assertRaises(adapters.AdapterError) as caught:
                    adapters.img2threejs_codegen(root, Path(tmp) / "spec.json", Path(tmp) / "out.ts")
            self.assertIn("(1 problem)", str(caught.exception))

    def test_other_failures_keep_the_tool_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_owner(Path(tmp) / "img2threejs", "2.0.1")
            with mock.patch("assetforge.adapters.run", return_value={"returncode": 2, "stdout": "", "stderr": "spec validation failed: x"}):
                with self.assertRaises(adapters.AdapterError) as caught:
                    adapters.img2threejs_codegen(root, Path(tmp) / "spec.json", Path(tmp) / "out.ts")
            self.assertIn("spec validation failed", str(caught.exception))

    def test_pass_id_and_flags_are_passed_when_declared(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_owner(Path(tmp) / "img2threejs", "2.0.1")
            seen = {}
            with mock.patch("assetforge.adapters.run", side_effect=writes_output(seen)):
                adapters.img2threejs_codegen(root, Path(tmp) / "spec.json", Path(tmp) / "out.ts",
                                             pass_id="blockout-pass", blocked_report=Path(tmp) / "b.json")
            command = seen["command"]
            self.assertEqual(command[command.index("--pass-id") + 1], "blockout-pass")
            self.assertIn("--force", command)
            self.assertIn("--blocked-report", command)

    def test_older_generator_gets_no_flags_it_does_not_declare(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_owner(Path(tmp) / "img2threejs", "1.4.0", generator="# old\n")
            seen = {}
            with mock.patch("assetforge.adapters.run", side_effect=writes_output(seen)):
                adapters.img2threejs_codegen(root, Path(tmp) / "spec.json", Path(tmp) / "out.ts", blocked_report=Path(tmp) / "b.json")
            self.assertNotIn("--force", seen["command"])
            self.assertNotIn("--blocked-report", seen["command"])
            with self.assertRaises(adapters.AdapterError) as caught:
                adapters.img2threejs_codegen(root, Path(tmp) / "spec.json", Path(tmp) / "out.ts", pass_id="blockout-pass")
            self.assertIn("--pass-id", str(caught.exception))

    def test_pass_id_is_validated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_owner(Path(tmp) / "img2threejs", "2.0.1")
            with self.assertRaises(adapters.AdapterError):
                adapters.img2threejs_codegen(root, Path(tmp) / "spec.json", Path(tmp) / "out.ts", pass_id="--allow-nonstrict")


class DetectionTests(unittest.TestCase):
    def _detect(self, home: Path) -> dict:
        env = {k: v for k, v in os.environ.items() if k != "IMG2THREEJS_ROOT"}
        with mock.patch.object(providers.Path, "home", return_value=home), \
             mock.patch.dict("os.environ", env, clear=True), \
             mock.patch("assetforge.providers._declared_roots", return_value=[]):
            return providers.get("img2threejs")

    def test_newest_install_wins_over_host_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            make_owner(home / ".agents" / "skills" / "img2threejs", "1.5.2")
            make_owner(home / ".claude" / "skills" / "img2threejs", "2.0.1")
            item = self._detect(home)
            self.assertEqual(item["version"], "2.0.1")
            self.assertIn(".claude", item["path"])

    def test_managed_release_is_found_when_no_host_links_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            make_owner(home / ".img2threejs" / "releases" / "abc123" / "img2threejs", "2.0.1")
            make_pointer(home / ".agents" / "skills" / "img2threejs", "1.5.1")
            item = self._detect(home)
            self.assertTrue(item["available"])
            self.assertEqual(item["version"], "2.0.1")

    def test_stale_pointer_skill_is_a_notice(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            make_owner(home / ".claude" / "skills" / "img2threejs", "2.0.1")
            pointer = make_pointer(home / ".agents" / "skills" / "img2threejs", "1.5.1")
            item = self._detect(home)
            self.assertEqual(item["details"]["pointers"], [{"path": str(pointer), "version": "1.5.1"}])
            self.assertIn("older than the installed 2.0.1", item["notice"])
            self.assertIn(str(pointer), item["notice"])

    def test_current_pointer_is_not_a_notice(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            make_owner(home / ".claude" / "skills" / "img2threejs", "2.0.1")
            make_pointer(home / ".agents" / "skills" / "img2threejs", "2.0.1")
            self.assertEqual(self._detect(home)["notice"], "")

    def test_prerelease_sorts_before_its_release(self):
        self.assertLess(providers._version_key("2.1.0-beta.1"), providers._version_key("2.1.0"))
        self.assertLess(providers._version_key("2.0.1"), providers._version_key("2.1.0-beta.1"))
        self.assertLess(providers._version_key(None), providers._version_key("0.0.1"))


if __name__ == "__main__":
    unittest.main()
