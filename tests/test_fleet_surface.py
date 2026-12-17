"""The fleet agent surface: bounded listings, compact JSON, the usage-error
envelope, the help epilog, true AGENTS.md claims, the shipped documented files,
the installer's base-interpreter choice and the install record doctor reads."""

import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import cli, providers  # noqa: E402
from assetforge import recipes as recipe_lib  # noqa: E402

CEILING = 8 * 1024
LISTINGS = (
    ["brief", "--json"],
    ["capabilities", "--json"],
    ["providers", "--json"],
    ["doctor", "--json"],
    ["recipes", "--json"],
    ["blender-skills", "--json"],
    ["verify", "--quick", "--json"],
    ["engines", "--json"],
)
PLAIN = {"ASSETFORGE_PRETTY": ""}


def in_process(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


class BoundedListings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="af-fleet-"))
        assert run_cli(["init", "."], cls.dir).returncode == 0

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def test_every_listing_stays_under_the_ceiling_here(self):
        for argv in LISTINGS:
            with self.subTest(argv=" ".join(argv)):
                result = run_cli(argv, self.dir, PLAIN)
                self.assertIn(result.returncode, (0, 4, 5), result.stdout[-500:] + result.stderr)
                json.loads(result.stdout)
                self.assertLess(len(result.stdout.encode("utf-8")), CEILING, f"{argv}: {len(result.stdout)} bytes")

    def test_listings_stay_under_the_ceiling_with_every_tool_missing(self):
        # A bare machine: every optional provider absent, each reason at least 160
        # characters (real "not found" reasons average about 110, the longest 290).
        real = providers.detect(None)
        bare = [dict(item, available=False, version=None, path=None,
                     reason=(item.get("reason") or f"{item['id']} was not found; install it").ljust(160, "x"))
                for item in real]
        with mock.patch.object(providers, "detect", return_value=bare), \
                mock.patch.object(providers, "detect_cached", return_value=bare), \
                mock.patch.dict(os.environ, PLAIN):
            for argv in (["brief", "--json"], ["doctor", "--json"], ["providers", "--json"], ["capabilities", "--json"]):
                with self.subTest(argv=" ".join(argv)):
                    code, out, err = in_process(argv)
                    self.assertIn(code, (0, 5), err)
                    self.assertLess(len(out.encode("utf-8")), CEILING, f"{argv}: {len(out)} bytes")

    def test_long_reasons_cannot_push_a_listing_over_the_ceiling(self):
        # 0.24.0 CI: one more provider row tipped a bare-machine `doctor --json` to 8,259 bytes.
        # Bounded listings clip each reason/fix to 160 characters, so their size no longer
        # depends on how long a machine's "not found" reasons are.
        real = providers.detect(None)
        bare = [dict(item, available=False, version=None, path=None,
                     reason=f"{item['id']} was not found here; " + "set the variable that selects it " * 12)
                for item in real]
        with mock.patch.object(providers, "detect", return_value=bare), \
                mock.patch.object(providers, "detect_cached", return_value=bare), \
                mock.patch.dict(os.environ, PLAIN):
            for argv in (["brief", "--json"], ["doctor", "--json"], ["providers", "--json"], ["capabilities", "--json"]):
                with self.subTest(argv=" ".join(argv)):
                    code, out, err = in_process(argv)
                    self.assertIn(code, (0, 5), err)
                    self.assertLess(len(out.encode("utf-8")), CEILING, f"{argv}: {len(out)} bytes")
            code, out, _ = in_process(["doctor", "--json", "--full"])
            self.assertIn("variable that selects it set the variable", out)

    def test_full_restores_the_whole_listing(self):
        doctor = json.loads(run_cli(["doctor", "--json", "--full"], self.dir, PLAIN).stdout)
        self.assertIsInstance(doctor["providers"], list)
        self.assertIn("capabilities", doctor["providers"][0])
        short = json.loads(run_cli(["doctor", "--json"], self.dir, PLAIN).stdout)
        self.assertEqual(set(short["providers"]), {"available", "missing"})
        self.assertEqual(short["full"], "assetforge doctor --json --full")
        caps = json.loads(run_cli(["capabilities", "--json", "--full"], self.dir, PLAIN).stdout)
        self.assertIn("flags", caps["commands"][0])
        recipes = json.loads(run_cli(["recipes", "--json", "--full"], self.dir, PLAIN).stdout)
        self.assertTrue(all("steps" in item for item in recipes))
        rows = json.loads(run_cli(["recipes", "--json"], self.dir, PLAIN).stdout)
        self.assertEqual(len(rows), len(recipes))
        self.assertEqual(set(rows[0]), {"id", "title", "input"})
        provs = json.loads(run_cli(["providers", "--json", "--full"], self.dir, PLAIN).stdout)
        self.assertIn("capabilities", provs["providers"][0])

    def test_json_is_compact_when_piped_and_indented_on_request(self):
        piped = run_cli(["verify", "--quick", "--json"], self.dir, PLAIN)
        self.assertEqual(piped.stdout.strip().count("\n"), 0)
        pretty = run_cli(["verify", "--quick", "--json"], self.dir, {"ASSETFORGE_PRETTY": "1"})
        self.assertIn('\n  "', pretty.stdout)
        self.assertEqual(json.loads(piped.stdout)["failures"], json.loads(pretty.stdout)["failures"])


class UsageEnvelope(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="af-usage-"))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def envelope(self, argv, code=2):
        result = run_cli(argv, self.dir, PLAIN)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "", "--json errors keep stderr empty")
        payload = json.loads(result.stdout)
        self.assertEqual(set(payload) - {"job"}, {"schema", "error", "fix", "next"})
        self.assertEqual(payload["error"]["code"], code)
        return payload

    def test_missing_argument_names_the_subcommand_help(self):
        payload = self.envelope(["run", "--json"])
        self.assertEqual(payload["error"]["kind"], "usage")
        self.assertEqual(payload["next"], "assetforge run --help")

    def test_mistyped_command_names_the_closest_one(self):
        self.assertEqual(self.envelope(["rnu", "--json"])["next"], "assetforge run --help")
        self.assertEqual(self.envelope(["zzzzqq", "--json"])["next"], "assetforge brief --json")

    def test_bad_choice_inside_a_subcommand(self):
        payload = self.envelope(["engine-check", "x.glb", "--engine", "blender", "--json"])
        self.assertEqual(payload["next"], "assetforge engine-check --help")

    def test_recipe_error_and_missing_project(self):
        self.assertEqual(self.envelope(["recipes", "show", "--json"])["next"], "assetforge recipes show image-prep --json")
        payload = self.envelope(["status", "--json"], code=3)
        self.assertEqual(payload["next"], "assetforge init . --json")

    def test_without_json_the_error_stays_on_stderr(self):
        result = run_cli(["run"], self.dir, PLAIN)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("usage:", result.stderr)


class HelpAndDocs(unittest.TestCase):
    def test_help_names_the_agent_entry_and_starts_nothing(self):
        result = run_cli(["--help"], ROOT, PLAIN)
        self.assertEqual(result.returncode, 0)
        self.assertIn("assetforge brief --json", result.stdout)
        self.assertIn("exit codes", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_readme_recipe_count_is_the_real_count(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        count = int(re.search(r"^(\d+) built-in recipes", readme, re.M).group(1))
        self.assertEqual(count, len(recipe_lib.load_all(None, [])))

    def test_claude_md_is_one_line_and_agents_md_is_small(self):
        self.assertEqual((ROOT / "CLAUDE.md").read_text(encoding="utf-8").strip(), "@AGENTS.md")
        self.assertLess(len((ROOT / "AGENTS.md").read_bytes()), 6 * 1024)

    def test_every_command_agents_md_names_exists(self):
        names = {item["name"] for item in cli.command_list()}
        top = {name.split()[0] for name in names}
        text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        for word in re.findall(r"`assetforge ([a-z][a-z-]+)", text):
            with self.subTest(command=word):
                self.assertIn(word, top)
        for flag in ("--full", "--detach", "--wait", "--dry-run", "--print-config", "--search"):
            with self.subTest(flag=flag):
                self.assertIn(flag, text)
                self.assertTrue(any(flag in item["flags"] for item in cli.command_list()), flag)

    def test_listing_commands_agents_md_calls_bounded_take_full(self):
        flags = {item["name"]: item["flags"] for item in cli.command_list()}
        for name in ("doctor", "capabilities", "providers", "recipes", "blender-skills"):
            with self.subTest(command=name):
                self.assertIn("--full", flags[name])

    def test_companion_manifest_advertises_the_mcp_server(self):
        entry = json.loads((ROOT / "uabs-companion.json").read_text(encoding="utf-8"))["entry"]
        self.assertEqual(entry["capabilities"]["mcp"], "assetforge mcp")
        self.assertIn("mcp", {item["name"] for item in cli.command_list()})


class DocumentedFilesShip(unittest.TestCase):
    """Every repo file AGENTS.md or README.md names is in the release payload,
    except the source-checkout-only files AGENTS.md declares as such."""

    def payload(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("build_release", ROOT / "scripts" / "build_release.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.PAYLOAD

    def test_named_files_are_in_the_payload(self):
        payload = self.payload()
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        checkout_only = set(re.findall(r"`([^`]+)`", agents.split("Source checkout only", 1)[1].split("\n", 1)[0]))
        self.assertTrue({"STATE.md", "PLAN.md", "tests/", "lesson-inbox/"} <= checkout_only)
        named = set()
        for doc in ("AGENTS.md", "README.md"):
            text = (ROOT / doc).read_text(encoding="utf-8")
            named |= set(re.findall(r"`([A-Za-z0-9_./-]+\.(?:md|py|json|ps1|bat|cmd|toml|glb|png))`", text))
            named |= set(re.findall(r"\]\(((?!https?:|#)[^)#\s]+)", text))
            named |= set(re.findall(r"`([a-z0-9_-]+/(?:[A-Za-z0-9_./*-]*)?)`", text))
        checked = 0
        for name in sorted(named):
            clean = name.rstrip("/").split("*")[0].rstrip("/")
            if not clean or name in checkout_only or not (ROOT / clean).exists():
                continue
            checked += 1
            with self.subTest(file=name):
                self.assertTrue(any(clean == item or clean.startswith(item + "/") for item in payload),
                                f"{name} is named in the docs but not in PAYLOAD")
        self.assertGreater(checked, 10)

    def test_checkout_only_files_stay_out(self):
        payload = self.payload()
        for name in ("STATE.md", "PLAN.md", "tests", "lesson-inbox", ".github"):
            self.assertNotIn(name, payload)


class InstallerChoice(unittest.TestCase):
    def test_python_c_arguments_use_inner_single_quotes(self):
        # Windows PowerShell 5.1 strips inner double quotes from native arguments.
        for script in sorted(ROOT.glob("*.ps1")):
            text = script.read_text(encoding="utf-8")
            for match in re.finditer(r'-c\s+"((?:[^"`]|`.)*)"', text):
                with self.subTest(script=script.name, code=match.group(1)[:60]):
                    self.assertNotIn('\\"', match.group(1))
                    self.assertNotIn('""', match.group(1))
            for match in re.finditer(r'\$probeCode = "([^"]*)"', text):
                self.assertIn("_base_executable", match.group(1))

    @unittest.skipUnless(sys.platform == "win32" and shutil.which("powershell.exe"), "Windows PowerShell 5.1")
    def test_dry_run_under_windows_powershell_changes_nothing(self):
        env = dict(os.environ, PSModulePath="")
        before = sorted(path.name for path in ROOT.iterdir())
        result = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                 str(ROOT / "Install.ps1"), "-DryRun"], capture_output=True, text=True,
                                errors="replace", timeout=120, env=env, stdin=subprocess.DEVNULL)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("dry run: would build", result.stdout)
        chosen = re.search(r"^python: (.+?\.exe) ", result.stdout, re.M)
        self.assertIsNotNone(chosen, result.stdout)
        self.assertNotIn("\\environments\\", chosen.group(1))
        self.assertEqual(sorted(path.name for path in ROOT.iterdir()), before)


class InstallRecordCheck(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="af-install-"))

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_no_record_no_check(self):
        self.assertIsNone(cli.install_record_check(self.root))

    def test_a_python_path_that_is_gone_is_a_warning_with_the_fix(self):
        (self.root / "INSTALLATION.json").write_text(json.dumps(
            {"version": "0.0.1", "python": "3.14.0", "python_path": str(self.root / "gone" / "python.exe")}), encoding="utf-8")
        venv = self.root / ".venv"
        venv.mkdir()
        (venv / "pyvenv.cfg").write_text(f"home = {self.root / 'gone'}\nversion = 3.14.0\n", encoding="utf-8")
        check = cli.install_record_check(self.root)
        self.assertEqual(check["status"], "WARNING")
        self.assertIn("python_path", check["detail"])
        self.assertIn(".venv home", check["detail"])
        self.assertIn("Install.ps1", check["fix"])

    def test_present_paths_pass(self):
        (self.root / "INSTALLATION.json").write_text(json.dumps(
            {"version": "0.0.1", "python": "3.14.0", "python_path": sys.executable}), encoding="utf-8")
        self.assertEqual(cli.install_record_check(self.root)["status"], "PASS")


@unittest.skipUnless(sys.platform == "win32", "Windows job objects")
class EndTree(unittest.TestCase):
    """A capture whose browser is still closing when node exits must not keep
    its working folder busy: run(end_tree=True) ends and waits for leftovers."""

    @staticmethod
    def alive(pid: int) -> bool:
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)

    def start_leaver(self, end_tree: bool) -> int:
        from assetforge import util

        code = ("import subprocess, sys; "
                "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], "
                "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); print(p.pid)")
        result = util.run([sys.executable, "-c", code], timeout=60, end_tree=end_tree)
        self.assertEqual(result["returncode"], 0, result)
        return int(result["stdout"].strip())

    def test_end_tree_leaves_nothing_running(self):
        pid = self.start_leaver(end_tree=True)
        self.assertFalse(self.alive(pid), "the grandchild outlived run(end_tree=True)")

    def test_default_still_lets_a_started_program_live(self):
        pid = self.start_leaver(end_tree=False)
        try:
            self.assertTrue(self.alive(pid))
        finally:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)


if __name__ == "__main__":
    unittest.main()
