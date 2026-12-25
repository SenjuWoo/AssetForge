"""upstreams.json: the external pins the bundle's update watch reads.

Offline. The declaration must not drift from the real pins: an exact pin in a
requirements/data file, pyproject.toml, a package.json or a quoted Python
literal has to equal the entry's `tested`.
"""

import json
import os
import re
import unittest
from pathlib import Path

from helpers import ROOT

MANIFEST = ROOT / "upstreams.json"
KINDS = {"git-clone", "github-release", "github-commit", "pypi", "npm", "manual"}
FIELDS = {"id", "kind", "source", "path", "path_env", "tested", "adopt", "note", "range", "hold", "hold_at"}
SHA = re.compile(r"^[0-9a-f]{7,40}$")
# `name==1.2.3` at the start of a requirements line (comments and markers ignored).
REQ_LINE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*==\s*([^\s;#,]+)")
# `"name==1.2.3"` inside a quoted string in pyproject.toml or Python source.
QUOTED_EQ = re.compile(r"[\"']([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?==([^\"'\s;,]+)[\"']")
# `"@scope/name@1.2.3"` or `"name@1.2.3"` inside a quoted string (npx/uvx style).
QUOTED_AT = re.compile(r"[\"'](@?[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9._-]+)?)@(\d[^\"'\s]*)[\"']")
EXACT_NPM = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def pins_in(path: Path) -> dict[str, set[str]]:
    """Exact pins one file states: {normalised package name: {versions}}."""
    found: dict[str, set[str]] = {}
    if not path.is_file():
        return found
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.name == "package.json":
        data = json.loads(text)
        for section in ("dependencies", "devDependencies", "optionalDependencies"):
            for name, spec in (data.get(section) or {}).items():
                if isinstance(spec, str) and EXACT_NPM.match(spec):
                    found.setdefault(norm(name), set()).add(spec)
        return found
    if path.suffix == ".txt":
        for line in text.splitlines():
            match = REQ_LINE.match(line)
            if match:
                found.setdefault(norm(match.group(1)), set()).add(match.group(2))
        return found
    for pattern in (QUOTED_EQ, QUOTED_AT):
        for match in pattern.finditer(text):
            found.setdefault(norm(match.group(1)), set()).add(match.group(2))
    return found


def pin_files() -> list[Path]:
    files = [ROOT / "pyproject.toml"]
    files += sorted((ROOT / "src" / "assetforge" / "data" / "audio").glob("*.txt"))
    files += [ROOT / "node-tools" / "package.json"]
    files += sorted((ROOT / "src" / "assetforge").glob("*.py"))
    return [path for path in files if path.is_file()]


def is_range(row: dict) -> bool:
    return row.get("range") is True or bool(re.search(r"(?i)\brange[- ]pin", str(row.get("note") or "")))


class UpstreamsManifestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = MANIFEST.read_text(encoding="utf-8")
        cls.doc = json.loads(cls.text)
        cls.rows = cls.doc["upstreams"]

    def test_schema_owner_and_unique_ids(self):
        self.assertEqual(self.doc.get("schema"), 1)
        self.assertEqual(self.doc.get("owner"), "asset-forge")
        self.assertIsInstance(self.rows, list)
        self.assertGreater(len(self.rows), 10)
        ids = [row.get("id") for row in self.rows]
        self.assertEqual(len(ids), len(set(ids)), "an id is declared twice")

    def test_every_row_is_well_formed(self):
        for row in self.rows:
            with self.subTest(id=row.get("id")):
                self.assertTrue(str(row.get("id") or "").strip())
                self.assertIn(row.get("kind"), KINDS)
                self.assertEqual(set(row) - FIELDS, set(), "unknown field")
                for key in FIELDS - {"range"}:
                    if key in row:
                        self.assertIsInstance(row[key], str, key)
                if "range" in row:
                    self.assertIsInstance(row["range"], bool)
                if row["kind"] != "manual":
                    self.assertTrue(row.get("source", "").strip(), "source")
                if row["kind"] not in ("git-clone", "manual"):
                    self.assertTrue(row.get("tested", "").strip(), "tested")
                if row["kind"] == "github-commit":
                    self.assertRegex(row["tested"], SHA)
                if row["kind"] in ("github-release", "github-commit"):
                    self.assertRegex(row["source"], r"^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$")
                if row["kind"] == "git-clone":
                    self.assertTrue(row.get("path") or row.get("path_env"), "git-clone needs path or path_env")
                if "hold" in row:
                    self.assertGreater(len(row["hold"].strip()), 20, "a hold says why and what lifts it")
                if "hold_at" in row:
                    self.assertIn("hold", row, "hold_at is the upstream version a hold was decided against")

    def test_every_adopt_path_exists(self):
        for row in self.rows:
            with self.subTest(id=row.get("id")):
                adopt = row.get("adopt", "")
                self.assertTrue(adopt, "adopt names the file where the pin lives")
                self.assertTrue((ROOT / adopt).exists(), adopt)

    def test_tested_equals_the_real_pin(self):
        files = {path: pins_in(path) for path in pin_files()}
        everywhere: dict[str, set[str]] = {}
        for pins in files.values():
            for name, versions in pins.items():
                everywhere.setdefault(name, set()).update(versions)
        checked = 0
        for row in self.rows:
            if row["kind"] not in ("pypi", "npm") or is_range(row):
                continue
            name = norm(row["source"])
            own = files.get(ROOT / row["adopt"], {}).get(name)
            # The adopt file is the authority when it states the pin; otherwise
            # every file that pins the package must agree with each other and with `tested`.
            versions = own if own else everywhere.get(name)
            if not versions or (not own and len(versions) > 1):
                continue
            checked += 1
            with self.subTest(id=row["id"], pinned=sorted(versions)):
                self.assertEqual(versions, {row["tested"]})
        self.assertGreaterEqual(checked, 8)

    def test_commit_and_engine_pins_match(self):
        from assetforge import adapters, engines

        rows = {row["id"]: row for row in self.rows}
        self.assertEqual(rows["unity-mcp-cli"]["tested"], engines.UNITY_MCP_VERSION)
        self.assertEqual(rows["gltfast"]["tested"], adapters.GLTFAST[0][1])
        self.assertEqual(rows["unity-cli"]["tested"], engines.UNITY_CLI_VERSION)
        for row in self.rows:
            if row["kind"] == "github-commit" and row["adopt"].endswith(".py"):
                with self.subTest(id=row["id"]):
                    self.assertIn(row["tested"], (ROOT / row["adopt"]).read_text(encoding="utf-8"))

    def test_range_pins_are_floors_in_pyproject(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        for row in self.rows:
            if row["kind"] == "pypi" and is_range(row):
                with self.subTest(id=row["id"]):
                    floor = re.compile(rf"[\"']{re.escape(row['source'])}>={re.escape(row['tested'])}[\"'<,]", re.I)
                    self.assertRegex(pyproject, floor)

    def test_no_private_path_or_personal_name(self):
        self.assertIsNone(re.search(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]", self.text), "a drive-rooted path")
        self.assertIsNone(re.search(r"(?i)[\\/](?:Users|home)[\\/]", self.text), "a home folder")
        home = Path.home()
        names = {home.name, os.environ.get("USERNAME", ""), os.environ.get("USER", "")}
        for name in {n.strip() for n in names if n and len(n.strip()) >= 4}:
            if name.lower() in {"runner", "runneradmin", "root"}:
                continue
            with self.subTest(name="<local user>"):
                self.assertNotRegex(self.text, re.compile(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", re.I))


if __name__ == "__main__":
    unittest.main()
