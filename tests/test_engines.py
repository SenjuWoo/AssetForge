"""The engine surface: Unreal 5.9 and Unity detection, the read-only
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

from helpers import ROOT, make_glb, make_textured_glb, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import adapters, cli, engines, exporters, providers  # noqa: E402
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
            self.assertIn("unity mcp", item["mcp"])
            self.assertIn("unity.import_check", item["capabilities"])

    def test_the_newest_unity_editor_is_picked(self):
        with tempfile.TemporaryDirectory() as tmp:
            for version in ("6000.6.8f1", "6000.7.0b9", "6000.7.0f1", "6000.7.0a12", "2022.3.62f1"):
                exe = Path(tmp) / "Unity" / "Hub" / "Editor" / version / "Editor" / "Unity.exe"
                exe.parent.mkdir(parents=True)
                exe.write_bytes(b"")
            with mock.patch.dict(os.environ, {"ProgramFiles": tmp, "ProgramFiles(x86)": "", "UNITY_EXE": ""}):
                found = [providers._unity_version(path) for path in providers.unity_candidates()]
        self.assertEqual(found[:5], ["6000.7.0f1", "6000.7.0b9", "6000.7.0a12", "6000.6.8f1", "2022.3.62f1"])

    def test_the_unity_command_line_tool_is_not_the_editor(self):
        with tempfile.TemporaryDirectory() as tmp:
            editor, tool = Path(tmp) / "Editor", Path(tmp) / "Unity" / "bin"
            (editor / "Data").mkdir(parents=True)
            tool.mkdir(parents=True)
            for folder in (editor, tool):
                (folder / "unity.exe").write_bytes(b"")
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
                with mock.patch.object(providers.shutil, "which", return_value=str(editor / "unity.exe")):
                    self.assertEqual(providers.unity_cli(), str(tool / "unity.exe"), "an Editor folder on PATH answers to the same name")
                with mock.patch.object(providers.shutil, "which", return_value=str(tool / "unity.exe")):
                    self.assertEqual(providers.unity_cli(), str(tool / "unity.exe"))
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(editor)}), mock.patch.object(providers.shutil, "which", return_value=None):
                self.assertIsNone(providers.unity_cli())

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
        self.assertEqual(by_id["unity"]["mcp"]["name"], "unity")
        for row in payload["engines"]:
            self.assertEqual(row["import_check"], row["available"], "engine-check launches all three")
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

    def test_unity_is_driven_by_its_own_tool_and_keeps_an_alternative(self):
        found = engines.route("unity", {"details": {"mcp": {"cli": "unity.exe"}}})
        self.assertEqual((found["command"], found["args"][0], found["installed"]), ("unity.exe", "mcp", True))
        self.assertIn("unity pipeline install --project-path <project>", found["starts"])
        self.assertIn("unity mcp configure <client>", found["config"])
        self.assertEqual(engines.route("unity")["command"], "unity")
        other = found["alternatives"][0]
        self.assertEqual(other["name"], "unity-mcp")
        self.assertIn(engines.UNITY_MCP_VERSION, other["server"])
        self.assertIn("gamedev-mcp-server", other["command"])
        self.assertIn("unity mcp", engines.summary("unity"))
        text = engines.render("unity")
        self.assertIn("[mcp_servers.unity]", text)
        self.assertIn("# Alternative: unity-mcp", text)
        self.assertIn("unity mcp configure <client>", text)

    def test_the_unreal_route_says_what_its_server_lets_in(self):
        warning = engines.route("unreal")["warning"]
        self.assertIn("no authentication", warning)
        self.assertIn("PowerShell", warning)
        self.assertIn("+BlockedNames=ShellToolset", warning)
        self.assertIn("Config/DefaultGame.ini", warning)
        self.assertIn("# WARNING:", engines.render("unreal"))
        listed = run_cli(["engines", "--engine", "unreal"], self.dir)
        self.assertIn("warning: the server has no authentication", listed.stdout)
        self.assertEqual({name for name, on in adapters.UNREAL_PLUGINS.items() if not on}, {"AllToolsets", "ModelContextProtocol"},
                         "the throwaway project opens no control server")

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

    def _run(self, first: dict | str | None, second: dict | str | None = None, log: str = "", glb=make_glb, codes=(0, 0)):
        """engine-check with two stand-in engine processes. Each prints one AF_RESULT line; a text is all it says, and None
        is one that ran into the time limit. An exit code of None is a program that could not be started."""
        calls, replies = [], [first, second]

        def fake(command, timeout=0, cwd=None, env=None, **_):
            calls.append([str(part) for part in command])
            self.project = json.loads(next(Path(cwd).glob("*.uproject")).read_text(encoding="utf-8"))
            if len(calls) == 1:
                (Path(cwd) / "Content" / "AFCheck").mkdir(parents=True)
                (Path(cwd) / "Content" / "AFCheck" / "Triangle.uasset").write_bytes(b"x")
            reply, code = replies.pop(0), codes[len(calls) - 1]
            return {"returncode": code, "timed_out": reply is None, "stderr": "",
                    "stdout": reply if isinstance(reply, str) else log + ("AF_RESULT " + json.dumps(reply) + "\n" if reply else ""),
                    **({"error": "[WinError 193] not a program"} if code is None else {})}

        with tempfile.TemporaryDirectory() as tmp:
            engine = Path(tmp) / "UnrealEditor-Cmd.exe"
            engine.write_bytes(b"")
            source = glb(Path(tmp) / "triangle.glb")
            provider = {"id": "unreal", "available": True, "version": "5.9.0", "details": {"editor_cmd": str(engine)}}
            out = io.StringIO()
            with mock.patch.object(providers, "get", lambda *_args, **_kw: provider), mock.patch.object(adapters, "run", fake), \
                    contextlib.redirect_stdout(out):
                code = cli.main(["engine-check", str(source), "--engine", "unreal", "--json"])
        self.calls = calls
        return code, json.loads(out.getvalue())

    IMPORTED = {"ok": True, "imported": ["/Game/AFCheck/Triangle"], "objects": ["Triangle"], "classes": ["StaticMesh"]}
    TRIANGLE = {"name": "Triangle", "class": "StaticMesh", "triangles": 1, "render_triangles": 1, "nanite_triangles": 1,
                "box_cm": [[0, 0, 0], [100, 25, 100]], "materials": [{"slot": "Mat", "material": "Mat"}]}

    def test_a_second_process_loads_what_the_first_one_saved(self):
        code, report = self._run(self.IMPORTED, {"ok": True, "assets": [self.TRIANGLE]})
        self.assertEqual((code, report["status"], report["warnings"]), (0, "PASS", []), report)
        self.assertEqual(len(self.calls), 2)
        self.assertIn("import_check.py", " ".join(self.calls[0]))
        self.assertIn("load_check.py", " ".join(self.calls[1]))
        self.assertEqual((report["meshes"], report["triangles"], report["material_slots"]), (1, 1, 1))
        self.assertEqual(report["size_m"], [1.0, 1.0, 0.25], "centimetres with Z up become metres with Y up")
        self.assertEqual(report["in_glb"], {"triangles": 1, "degenerate_triangles": 0, "size_m": [1.0, 1.0, 0.25], "animations": 0})
        self.assertTrue(report["source"].endswith("triangle.glb"), "still the file that was checked")
        self.assertIn("placement of the parts in a level", report["not_tested"])
        self.assertIn({"Name": "AllToolsets", "Enabled": False}, self.project["Plugins"])

    def test_the_engine_is_started_without_a_trace_in_the_users_settings(self):
        self._run(self.IMPORTED, {"ok": True, "assets": [self.TRIANGLE]})
        for call in self.calls:
            self.assertIn("-ForceUseProjectForEngineSavedDir", call, "its settings stay in the temporary project")
            script = next(part for part in call if part.startswith("-script="))
            self.assertNotIn("\\", script, "Unreal reads a quoted \\t in it as a tab")

    def test_an_engine_that_gave_no_answer_is_not_tested(self):
        memory = ("[2026.12.25-02.41.14:085][  0]LogMemory: Error: Ran out of memory, the paging file is too small\n"
                  "[2026.12.25-02.41.15:085][  0]LogExit: Exiting.\n")
        good = {"ok": True, "assets": [self.TRIANGLE]}
        for first, second, codes, words in ((memory, None, (3, 0), "paging file is too small"), ("LogExit: Exiting.\n", None, (4294967295, 0), "Exiting"),
                                            ("", None, (None, 0), "WinError 193"), (self.IMPORTED, memory, (0, 3), "paging file is too small")):
            with self.subTest(words=words, codes=codes):
                code, report = self._run(first, second or good, codes=codes)
                self.assertEqual((code, report["status"]), (cli.EXIT_RUN, "NOT_TESTED"))
                self.assertIn(words, report["error"]["message"])
                self.assertNotIn("2026", report["error"]["message"])

    def test_a_refused_file_fails_with_the_reasons_unreal_logged(self):
        log = ("[2026.12.25-02.41.14:085][  0]LogInterchangeEngine: Error: Buffer from BIN chunk is too small.\n"
               "[2026.12.25-02.41.15:085][  0]LogInit: Display: LogInterchangeEngine: Error: Buffer from BIN chunk is too small.\n")
        refused = {"ok": False, "imported": [], "objects": [], "classes": []}
        code, report = self._run(refused, None, log, codes=(1, 0))
        self.assertEqual((code, report["status"]), (cli.EXIT_VALIDATION, "FAIL"))
        self.assertEqual(report["error"], "Unreal could not import the file: LogInterchangeEngine: Error: Buffer from BIN chunk is too small.")
        self.assertIn("gave no reason", self._run(refused, None)[1]["error"])

        def no_mesh(path):
            data = make_glb(path).read_bytes()
            return path if path.write_bytes(data.replace(b'"mesh":0,', b'"mess":0,')) else None

        code, report = self._run(refused, None, glb=no_mesh)
        self.assertEqual((code, report["status"], report["meshes"]), (0, "WARNING", 0), report)
        self.assertIn("no mesh was imported", report["warnings"][0])

    def test_a_clip_unreal_dropped_is_a_warning(self):
        def clips(path):
            make_textured_glb(path)
            data = path.read_bytes()
            length = int.from_bytes(data[12:16], "little")
            doc = json.loads(data[20:20 + length])
            doc["animations"] = [{"name": name, "channels": [], "samplers": []} for name in ("Walk", "CamFly")]
            text = json.dumps(doc).encode("utf-8")
            text += b" " * (-len(text) % 4)
            rest = data[20 + length:]
            path.write_bytes(data[:8] + (20 + len(text) + len(rest)).to_bytes(4, "little") + len(text).to_bytes(4, "little") + data[16:20] + text + rest)
            return path

        # One clip on two skeletons is two assets, and still one clip.
        both = [{"name": name, "class": "AnimSequence", "clip": 0, "seconds": 1.0} for name in ("Walk", "Walk1")]
        mesh = {**self.TRIANGLE, "triangles": 2, "box_cm": [[0, 0, 0], [300, 25, 100]]}
        code, report = self._run(self.IMPORTED, {"ok": True, "assets": [mesh, *both]}, glb=clips)
        self.assertEqual((code, report["status"], report["in_glb"]["animations"], len(report["animations"])), (0, "WARNING", 2, 2), report)
        self.assertEqual(len(report["warnings"]), 1, report["warnings"])
        self.assertIn("the GLB holds 2, the engine 1", report["warnings"][0])
        code, report = self._run(self.IMPORTED, {"ok": True, "assets": [mesh, *both, {**both[0], "name": "CamFly", "clip": 1}]}, glb=clips)
        self.assertEqual((code, report["status"]), (0, "PASS"), report)

    def test_a_crash_after_the_answer_is_a_warning(self):
        good = {"ok": True, "assets": [self.TRIANGLE]}
        for codes, crashed in (((0, 3221225477), True), ((3, 0), True), ((1, 1), False)):
            code, report = self._run(self.IMPORTED, good, codes=codes)
            self.assertEqual((code, report["status"]), (0, "WARNING" if crashed else "PASS"), report)
            self.assertEqual(len(report["warnings"]), crashed)
        self.assertIn("3221225477", self._run(self.IMPORTED, good, codes=(0, 3221225477))[1]["warnings"][0])

    def test_a_model_that_changed_on_the_way_is_a_warning(self):
        small = {**self.TRIANGLE, "triangles": 2, "box_cm": [[0, 0, 0], [1, 0, 1]], "materials": [{"slot": "Mat", "material": None}]}
        code, report = self._run(self.IMPORTED, {"ok": True, "assets": [small]})
        self.assertEqual((code, report["status"]), (0, "WARNING"))
        self.assertEqual(len(report["warnings"]), 3, report["warnings"])
        code, report = self._run({**self.IMPORTED, "objects": ["Triangle", "Gone"], "classes": ["StaticMesh", "StaticMesh"]},
                                 {"ok": True, "assets": [self.TRIANGLE]})
        self.assertIn("Gone", report["warnings"][0])

    def test_empty_meshes_fail_with_the_engines_own_words(self):
        log = ("[2026.12.25-02.41.14:085][  0]LogStaticMesh: Error: Bad MeshDescription on Triangle\n"
               "[2026.12.25-02.41.14:089][ 12]LogStaticMesh: Error: Bad MeshDescription on Triangle\n")
        code, report = self._run(self.IMPORTED, {"ok": True, "assets": [{**self.TRIANGLE, "triangles": 0}]}, log)
        self.assertEqual((code, report["status"]), (cli.EXIT_VALIDATION, "FAIL"))
        self.assertIn("none of the 1 triangles", report["error"])
        self.assertEqual(report["error"].count("Bad MeshDescription"), 1, "said once, without the engine's clock")
        self.assertNotIn("2026", report["error"])

    def test_assets_that_do_not_load_fail_and_a_stopped_engine_is_not_tested(self):
        code, report = self._run(self.IMPORTED, {"ok": False, "error": "no saved asset was found on disk"})
        self.assertEqual((code, report["status"]), (cli.EXIT_VALIDATION, "FAIL"))
        self.assertIn("could not load the assets it had saved", report["error"])
        code, report = self._run(self.IMPORTED, None)
        self.assertEqual((code, report["status"]), (cli.EXIT_RUN, "NOT_TESTED"))
        self.assertIn("Unreal load timed out", report["error"]["message"])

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
            self.assertEqual((report["triangles"], report["size_m"], report["warnings"]), (1, [1.0, 1.0, 0.25], []))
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
            with self.assertRaisesRegex(adapters.AdapterError, "Unreal could not import the file: Log") as caught:
                adapters.unreal_import_check(UNREAL, broken)
            self.assertNotIsInstance(caught.exception, adapters.EngineNotTested)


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
