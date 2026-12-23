"""0.22.0 engine surface: Unreal 5.9 and Unity detection, the read-only
`engines` command with its per-agent MCP snippets, Unreal's headless
engine-check, and the unreal/unity export targets."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT, make_glb, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import adapters, cli, exporters, providers  # noqa: E402
from assetforge.store import Project  # noqa: E402

UNREAL = providers.get("unreal")
UNITY = providers.get("unity")


def _with_env(name: str, value: str, provider_id: str) -> dict:
    saved = os.environ.get(name)
    os.environ[name] = value
    try:
        return providers.get(provider_id)
    finally:
        if saved is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = saved


def _fake_unreal(root: Path) -> Path:
    (root / "Engine" / "Build").mkdir(parents=True)
    (root / "Engine" / "Build" / "Build.version").write_text(json.dumps({
        "MajorVersion": 5, "MinorVersion": 9, "PatchVersion": 0, "Changelist": 1234,
        "BranchName": "++UE5+Release-5.9"}), encoding="utf-8")
    bin64 = root / "Engine" / "Binaries" / "Win64"
    bin64.mkdir(parents=True)
    (bin64 / "UnrealEditor-Cmd.exe").write_bytes(b"")
    plugins = root / "Engine" / "Plugins"
    for rel in ("Experimental/ModelContextProtocol/ModelContextProtocol.uplugin",
                "Experimental/Toolsets/AllToolsets/AllToolsets.uplugin",
                "Experimental/AIAssistant/AIAssistant.uplugin",
                "Experimental/PythonScriptPlugin/PythonScriptPlugin.uplugin",
                "Interchange/Runtime/Interchange.uplugin"):
        target = plugins / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("{}", encoding="utf-8")
    return root


class EngineDetection(unittest.TestCase):
    def test_unreal_engine_folder_is_read_without_launching_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _fake_unreal(Path(tmp) / "UE_5.9")
            item = _with_env("UNREAL_ENGINE_ROOT", str(root), "unreal")
            self.assertTrue(item["available"], item["reason"])
            self.assertEqual(item["version"], "5.9.0")
            self.assertEqual(item["path"], str(root))
            details = item["details"]
            self.assertEqual(details["branch"], "++UE5+Release-5.9")
            self.assertTrue(details["mcp"]["installed"])
            self.assertTrue(details["mcp"]["toolsets"])
            self.assertEqual(details["mcp"]["endpoint"], "http://127.0.0.1:8000/mcp")
            self.assertTrue(details["assistant"])
            self.assertTrue(details["python"])
            self.assertTrue(details["interchange"])
            self.assertEqual(item["mcp"], "http://127.0.0.1:8000/mcp")

    def test_a_wrong_unreal_engine_root_is_reported_not_bypassed(self):
        with tempfile.TemporaryDirectory() as tmp:
            item = _with_env("UNREAL_ENGINE_ROOT", tmp, "unreal")
            self.assertFalse(item["available"])
            self.assertIsNone(item["path"])
            self.assertIn("UNREAL_ENGINE_ROOT points at", item["reason"])

    def test_unity_editor_is_found_by_its_versioned_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "6000.6.8f1" / "Editor" / "Unity.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"")
            item = _with_env("UNITY_EXE", str(exe), "unity")
            self.assertTrue(item["available"], item["reason"])
            self.assertEqual(item["version"], "6000.6.8f1")
            self.assertEqual(item["path"], str(exe))
            self.assertEqual(item["details"]["root"], str(exe.parent))
            self.assertIn("Unity-MCP", item["mcp"])

    def test_a_missing_unity_exe_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            item = _with_env("UNITY_EXE", str(Path(tmp) / "Unity.exe"), "unity")
            self.assertFalse(item["available"])
            self.assertIn("UNITY_EXE points at", item["reason"])

    def test_short_engine_names_resolve(self):
        self.assertEqual(providers.get("ue")["id"], "unreal")
        self.assertEqual(providers.get("unity-editor")["id"], "unity")
        for provider_id in ("unreal", "unity", "godot"):
            item = providers.get(provider_id)
            self.assertTrue(item["capabilities"], provider_id)
            self.assertTrue(item["use"], provider_id)


class EnginesCommand(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="af-engines-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_engines_lists_all_three_with_routes(self):
        done = run_cli(["engines", "--json"], self.dir)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        payload = json.loads(done.stdout)
        self.assertEqual([row["id"] for row in payload["engines"]], ["unreal", "unity", "godot"])
        by_id = {row["id"]: row for row in payload["engines"]}
        self.assertEqual(by_id["unreal"]["mcp"]["name"], "unreal-mcp")
        self.assertEqual(by_id["unreal"]["mcp"]["url"], "http://127.0.0.1:8000/mcp")
        self.assertIn("ACP", by_id["unreal"]["mcp"]["acp"])
        self.assertEqual(by_id["godot"]["mcp"]["name"], "godot-mcp")
        self.assertEqual(by_id["unity"]["mcp"]["name"], "unity-mcp")
        self.assertIn("Read-only", payload["note"])

    def test_print_config_speaks_every_agent_host(self):
        done = run_cli(["engines", "--engine", "unreal", "--print-config"], self.dir)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        text = done.stdout
        self.assertIn("http://127.0.0.1:8000/mcp", text)
        self.assertIn("[mcp_servers.unreal-mcp]", text)
        self.assertIn("claude mcp add --transport http unreal-mcp", text)
        self.assertIn("Antigravity", text)
        self.assertIn("Kimi", text)
        self.assertIn("Hermes", text)

    def test_print_config_json_for_godot_carries_godot_path(self):
        done = run_cli(["engines", "--engine", "godot", "--print-config", "--json"], self.dir)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        snippet = json.loads(done.stdout)["snippets"]["godot"]
        entry = snippet["json"]["mcpServers"]["godot-mcp"]
        # The built commit when tool-setup made it on this machine, else npm's release.
        self.assertIn(entry["command"], ("node", "npx"))
        self.assertRegex(entry["args"][-1], r"godot-mcp-[0-9a-f]{12}|@coding-solo/godot-mcp@0\.1\.1")
        self.assertIn("GODOT_PATH", entry["env"])
        self.assertIn("[mcp_servers.godot-mcp]", snippet["codex_toml"])

    def test_unknown_engine_is_a_usage_error(self):
        done = run_cli(["engines", "--engine", "frostbite"], self.dir)
        self.assertEqual(done.returncode, 2)

    def test_brief_carries_the_engines(self):
        self.assertEqual(run_cli(["init", "."], self.dir).returncode, 0)
        done = run_cli(["brief", "--json"], self.dir)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        rows = {row["id"]: row for row in json.loads(done.stdout)["engines"]}
        self.assertEqual(set(rows), {"unreal", "unity", "godot"})
        self.assertIn("mcp", rows["unreal"])


class ExportTargets(unittest.TestCase):
    def _mesh_asset(self, tmp: Path):
        project = Project.init(tmp / "project", "Engine Export Test")
        asset = project.create_asset("Triangle", "glb-inspect", {})
        glb = make_glb(tmp / "triangle.glb")
        record = asset.add_input(glb, "mesh")
        inside = project.root / record["path"]
        asset.add_artifact(inside, "mesh", "source")
        asset.set_primary("mesh", inside)
        asset.manifest["status"] = "COMPLETE"
        asset.save()
        return project, asset

    def test_unreal_and_unity_exports_carry_their_import_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, asset = self._mesh_asset(Path(tmp))
            for target, needle in (("unreal", "Interchange"), ("unity", "glTFast")):
                result = exporters.export(project, asset, target)
                out = Path(result["out_dir"])
                self.assertTrue((out / "IMPORT.md").is_file())
                self.assertIn(needle, (out / "IMPORT.md").read_text(encoding="utf-8"))
                record = json.loads((out / "export.json").read_text(encoding="utf-8"))
                self.assertEqual(record["target"], target)
                self.assertEqual(record["engine_import"], "NOT_TESTED")

    def test_unreal_and_unity_audio_profiles_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.init(Path(tmp) / "project", "Audio Export Test")
            asset = project.create_asset("Bell", "audio-edit", {})
            wav = Path(tmp) / "bell.wav"
            wav.write_bytes(b"RIFF")
            record = asset.add_input(wav, "audio")
            asset.add_artifact(project.root / record["path"], "audio", "source")
            asset.set_primary("audio", project.root / record["path"])
            asset.manifest["status"] = "COMPLETE"
            asset.save()
            for target in ("unreal", "unity"):
                profile = exporters.load_profile(target)
                self.assertIn("wav", profile["audio"]["formats"])


class UnrealEngineCheck(unittest.TestCase):
    def test_missing_unreal_is_a_provider_error(self):
        original = providers.get
        providers.get = lambda provider_id, project=None: {"id": provider_id, "available": False, "reason": "Unreal Engine was not found"}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                glb = make_glb(Path(tmp) / "triangle.glb")
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    code = cli.main(["engine-check", str(glb), "--engine", "unreal", "--json"])
                self.assertEqual(code, cli.EXIT_PROVIDER)
                self.assertIn("Unreal Engine was not found", out.getvalue())
        finally:
            providers.get = original

    @unittest.skipUnless(UNREAL["available"], "Unreal Engine is not installed")
    def test_unreal_imports_a_real_glb_through_interchange(self):
        with tempfile.TemporaryDirectory() as tmp:
            glb = make_glb(Path(tmp) / "triangle.glb")
            before = glb.read_bytes()
            # Its own temp folder: another run on this machine may hold a project in the shared one.
            with tempfile.TemporaryDirectory() as own:
                done = run_cli(["engine-check", str(glb), "--engine", "unreal", "--timeout", "1700", "--json"], Path(tmp), {"TEMP": own, "TMP": own, "TMPDIR": own})
                self.assertEqual(list(Path(own).glob("assetforge-*")), [], "its project is removed")
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            report = json.loads(done.stdout)
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["engine"], "unreal")
            self.assertTrue(str(report["engine_version"]).startswith("5."))
            self.assertGreaterEqual(report["meshes"], 1)
            self.assertIn("StaticMesh", report["classes"])
            self.assertTrue(report["saved_assets"])
            self.assertEqual(report["engine_errors"], [])
            self.assertIn("rendering", report["not_tested"])
            self.assertEqual(glb.read_bytes(), before, "the source file is never modified")
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["triangle.glb"], "nothing is left beside it")

    def test_a_project_the_stopped_engine_still_holds_is_removed(self):
        work = Path(tempfile.mkdtemp())
        (work / "held.log").write_text("x", encoding="utf-8")
        real, calls = adapters.shutil.rmtree, []

        def held(path, ignore_errors=False):
            calls.append(path)
            if len(calls) > 2:
                real(path)

        with mock.patch.object(adapters.shutil, "rmtree", side_effect=held):
            adapters._remove_work(work)
        self.assertFalse(work.exists())
        self.assertEqual(len(calls), 3)

    @unittest.skipUnless(UNREAL["available"], "Unreal Engine is not installed")
    def test_a_file_unreal_cannot_import_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken.glb"
            broken.write_bytes(b"this is not a glb at all" * 8)
            with self.assertRaisesRegex(adapters.AdapterError, "Unreal"):
                adapters.unreal_import_check(UNREAL, broken)


class McpEnginesTool(unittest.TestCase):
    def test_mcp_server_exposes_engines_and_snippets(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
            messages = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                    "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "assetforge_engines", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
                    "name": "assetforge_engines", "arguments": {"engine": "unreal", "print_config": True}}},
            ]
            feed = "".join(json.dumps(m) + "\n" for m in messages)
            proc = subprocess.run([sys.executable, "-m", "assetforge", "mcp"], input=feed, capture_output=True,
                                  text=True, encoding="utf-8", timeout=180, cwd=tmp, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            replies = {m["id"]: m for m in map(json.loads, proc.stdout.splitlines()) if "id" in m}
            names = [tool["name"] for tool in replies[2]["result"]["tools"]]
            self.assertIn("assetforge_engines", names)
            report = replies[3]["result"]["structuredContent"]
            self.assertTrue(report["ok"], report)
            self.assertEqual([row["id"] for row in report["data"]["engines"]], ["unreal", "unity", "godot"])
            snippets = replies[4]["result"]["structuredContent"]
            self.assertTrue(snippets["ok"], snippets)
            self.assertIn("unreal-mcp", snippets["data"]["snippets"]["unreal"]["json"]["mcpServers"])


if __name__ == "__main__":
    unittest.main()
