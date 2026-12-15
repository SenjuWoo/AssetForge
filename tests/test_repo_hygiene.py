"""Repository contracts no single module owns: public text, pins, the companion entry."""

import json
import os
import re
import subprocess
import unittest
from pathlib import Path

from helpers import ROOT

TEXT = {".md", ".json", ".py", ".ps1", ".bat", ".cmd", ".yml", ".yaml", ".toml", ".txt", ".gd", ".mjs"}
# A home folder or a drive-rooted backup path, with either slash. `C:\Users\<name>` in a
# generic example is fine when <name> is a placeholder in angle brackets or a variable.
MACHINE_PATH = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+(?![<%$\{]|you\b|name\b|USER)[A-Za-z0-9._-]+|\bZ:[\\/]+Backup", re.I)
# Docs, manifests and CI text: no drive other than C: (an engine or backup drive is
# the operator's PC layout). Code comments may use a generic example drive.
DOC_TEXT = {".md", ".json", ".yml", ".yaml", ".toml", ".txt"}
OTHER_DRIVE = re.compile(r"(?<![A-Za-z0-9])[D-Zd-z]:[\\/]+[A-Za-z0-9_.-]")


def tracked() -> list[Path]:
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if out.returncode != 0:
        return []
    return [ROOT / name for name in out.stdout.decode("utf-8").split("\0") if name]


class HygieneTests(unittest.TestCase):
    def test_no_tracked_text_names_a_machine_path(self):
        # The two guard tests spell the forbidden prefixes themselves.
        guards = {"test_repo_hygiene.py", "test_schemas.py"}
        files = [path for path in tracked()
                 if path.suffix.lower() in TEXT and path.is_file() and path.name not in guards]
        if not files:
            self.skipTest("not a Git checkout")
        home = str(Path.home())
        for path in files:
            text = path.read_text(encoding="utf-8", errors="replace")
            hit = MACHINE_PATH.search(text)
            with self.subTest(file=str(path.relative_to(ROOT))):
                self.assertIsNone(hit, hit.group(0) if hit else "")
                if len(home) > 8:
                    self.assertNotIn(home, text)
                    self.assertNotIn(home.replace("\\", "/"), text)
                if path.suffix.lower() in DOC_TEXT:
                    drive = OTHER_DRIVE.search(text)
                    self.assertIsNone(drive, drive.group(0) if drive else "")

    def test_no_tracked_text_names_the_windows_user(self):
        # Public text names only the project's GitHub owner: not the account this
        # checkout lives under (a bare user name, not just a home path).
        user = (os.environ.get("USERNAME") or os.environ.get("USER") or "").strip()
        if len(user) < 4 or user.lower() == "senjuwoo" or user.lower() in {"runner", "runneradmin", "root"}:
            self.skipTest("no distinctive local user name to guard")
        word = re.compile(rf"(?<![A-Za-z0-9]){re.escape(user)}(?![A-Za-z0-9])", re.I)
        files = [path for path in tracked() if path.suffix.lower() in TEXT and path.is_file()]
        if not files:
            self.skipTest("not a Git checkout")
        for path in files:
            with self.subTest(file=str(path.relative_to(ROOT))):
                self.assertIsNone(word.search(path.read_text(encoding="utf-8", errors="replace")))

    def test_node_tools_are_pinned_with_integrity(self):
        package = json.loads((ROOT / "node-tools" / "package.json").read_text(encoding="utf-8"))
        lock = json.loads((ROOT / "node-tools" / "package-lock.json").read_text(encoding="utf-8"))
        for name, version in package["dependencies"].items():
            with self.subTest(package=name):
                self.assertRegex(version, r"^\d", "an exact version, not a range")
                self.assertEqual(lock["packages"][f"node_modules/{name}"]["version"], version)
        for key, entry in lock["packages"].items():
            if key and not entry.get("link"):
                with self.subTest(locked=key):
                    self.assertTrue(entry.get("integrity"), "every locked package carries an integrity hash")

    def test_companion_entry_matches_the_bundle_fragment(self):
        own = json.loads((ROOT / "uabs-companion.json").read_text(encoding="utf-8"))
        self.assertEqual(own["schema"], 1)
        fragment = json.loads((ROOT / "integration" / "COMPANIONS.asset-forge.json").read_text(encoding="utf-8"))
        self.assertEqual(fragment, {own["id"]: own["entry"]})
        for marker in own["entry"]["markers"]:
            self.assertTrue((ROOT / marker).exists(), marker)

    def test_version_mirrors_outside_the_package(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        ownership = (ROOT / "WORKSPACE_OWNERSHIP.md").read_text(encoding="utf-8")
        self.assertIn(f"current version is `{version}`", ownership)

    def test_release_payload_exists_and_scripts_are_crlf_safe(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("build_release", ROOT / "scripts" / "build_release.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for item in module.PAYLOAD:
            with self.subTest(payload=item):
                self.assertTrue((ROOT / item).exists(), item)
        attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        self.assertIn("* text=auto eol=lf", attributes)
        for pattern in ("*.ps1 text eol=crlf", "*.bat text eol=crlf", "*.cmd text eol=crlf"):
            self.assertIn(pattern, attributes)


if __name__ == "__main__":
    unittest.main()
