import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT

sys.path.insert(0, str(ROOT / "src"))

from assetforge import providers  # noqa: E402


class ProviderTests(unittest.TestCase):
    def test_owner_detection_from_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "comfy-kit"
            (root / "TOOLS").mkdir(parents=True)
            (root / "presets").mkdir()
            (root / "TOOLS" / "image-stack.ps1").write_text("# stub", encoding="utf-8")
            (root / "presets" / "presets.json").write_text(json.dumps({"A": {}, "B": {}}), encoding="utf-8")
            (root / "VERSION").write_text("9.9.9\n", encoding="utf-8")
            old = os.environ.get("COMFY_KIT_ROOT")
            os.environ["COMFY_KIT_ROOT"] = str(root)
            try:
                item = providers.get("comfy-kit")
            finally:
                if old is None:
                    os.environ.pop("COMFY_KIT_ROOT", None)
                else:
                    os.environ["COMFY_KIT_ROOT"] = old
            self.assertTrue(item["available"])
            self.assertEqual(item["version"], "9.9.9")
            self.assertEqual(item["details"]["presets"], 2)

    def test_img2threejs_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "img2threejs"
            (root / "forge" / "stage1_intake").mkdir(parents=True)
            (root / "SKILL.md").write_text("# stub", encoding="utf-8")
            (root / "forge" / "stage1_intake" / "probe_image.py").write_text("print('{}')", encoding="utf-8")
            old = os.environ.get("IMG2THREEJS_ROOT")
            os.environ["IMG2THREEJS_ROOT"] = str(root)
            try:
                item = providers.get("img2threejs")
            finally:
                if old is None:
                    os.environ.pop("IMG2THREEJS_ROOT", None)
                else:
                    os.environ["IMG2THREEJS_ROOT"] = old
            self.assertTrue(item["available"])

    def test_img2threejs_version_comes_from_its_skill_frontmatter(self):
        # img2threejs ships no VERSION file; its release number is in SKILL.md.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "img2threejs"
            (root / "forge" / "stage1_intake").mkdir(parents=True)
            (root / "SKILL.md").write_text("---\nname: img2threejs\nlicense: Apache-2.0\nversion: 2.0.1\n---\n# x\n", encoding="utf-8")
            (root / "forge" / "stage1_intake" / "probe_image.py").write_text("print('{}')", encoding="utf-8")
            old = os.environ.get("IMG2THREEJS_ROOT")
            os.environ["IMG2THREEJS_ROOT"] = str(root)
            try:
                item = providers.get("img2threejs")
            finally:
                if old is None:
                    os.environ.pop("IMG2THREEJS_ROOT", None)
                else:
                    os.environ["IMG2THREEJS_ROOT"] = old
            self.assertEqual(item["version"], "2.0.1")

    @unittest.skipUnless(os.name == "nt", "Windows .cmd shim")
    def test_blender_shim_version_parse(self):
        with tempfile.TemporaryDirectory() as tmp:
            shim = Path(tmp) / "blender.cmd"
            shim.write_text("@echo off\r\necho Blender 4.2.0\r\n", encoding="utf-8")
            old = os.environ.get("BLENDER")
            old_exe = os.environ.pop("BLENDER_EXE", None)
            os.environ["BLENDER"] = str(shim)
            try:
                item = providers.get("blender")
            finally:
                if old is None:
                    os.environ.pop("BLENDER", None)
                else:
                    os.environ["BLENDER"] = old
                if old_exe is not None:
                    os.environ["BLENDER_EXE"] = old_exe
            self.assertTrue(item["available"])
            self.assertEqual(item["version"], "4.2.0")

    def test_a_profile_wrapper_named_blender_is_never_probed(self):
        with tempfile.TemporaryDirectory() as tmp:
            wrapper = Path(tmp) / "blender.bat"
            wrapper.write_text("@echo off\r\nhermes -p blender %*\r\n", encoding="utf-8")
            real = Path(tmp) / "blender.cmd"
            real.write_text("@echo off\r\necho Blender 4.2.0\r\n", encoding="utf-8")
            self.assertTrue(providers._is_profile_wrapper(wrapper))
            self.assertFalse(providers._is_profile_wrapper(real))
            saved = {name: os.environ.pop(name, None) for name in ("BLENDER_EXE", "BLENDER")}
            which = providers.shutil.which
            providers.shutil.which = lambda name: str(wrapper) if name == "blender" else which(name)
            try:
                self.assertNotIn(wrapper, providers.blender_candidates())
                os.environ["BLENDER_EXE"] = str(wrapper)
                self.assertNotIn(wrapper, providers.blender_candidates())
            finally:
                providers.shutil.which = which
                os.environ.pop("BLENDER_EXE", None)
                for name, value in saved.items():
                    if value is not None:
                        os.environ[name] = value

    def test_blender_is_found_in_a_declared_tool_root_and_the_variable_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            portable = Path(tmp) / "tools" / "blender-5.2-windows-x64" / "blender.exe"
            portable.parent.mkdir(parents=True)
            portable.write_bytes(b"")
            chosen = Path(tmp) / "mine" / "blender.exe"
            chosen.parent.mkdir()
            chosen.write_bytes(b"")
            saved = {name: os.environ.pop(name, None) for name in ("BLENDER_EXE", "BLENDER", "ASSETFORGE_ROOTS")}
            os.environ["ASSETFORGE_ROOTS"] = str(Path(tmp) / "tools")
            try:
                self.assertIn(portable, providers.blender_candidates())
                os.environ["BLENDER_EXE"] = str(chosen)
                self.assertEqual(providers.blender_candidates()[0], chosen)
            finally:
                for name in ("BLENDER_EXE", "ASSETFORGE_ROOTS"):
                    os.environ.pop(name, None)
                for name, value in saved.items():
                    if value is not None:
                        os.environ[name] = value

    def test_a_missing_blender_says_where_it_looked(self):
        saved = {name: os.environ.pop(name, None) for name in ("BLENDER_EXE", "BLENDER")}
        original = providers.blender_candidates
        providers.blender_candidates = lambda project=None: []
        try:
            item = providers.get("blender")
        finally:
            providers.blender_candidates = original
            for name, value in saved.items():
                if value is not None:
                    os.environ[name] = value
        self.assertFalse(item["available"])
        self.assertIn("BLENDER_EXE", item["reason"])
        self.assertIn("Steam", item["reason"])

    def _stub_blender_mcp(self, tmp, addon=True, version=(2, 11), protocol=23, uvx=True):
        folder = Path(tmp) / "addons"
        folder.mkdir(parents=True, exist_ok=True)
        if addon:
            (folder / "blender_mcp.py").write_text(
                'bl_info = {\n    "name": "MCP for Blender",\n    "author": "stub",\n'
                f'    "version": ({version[0]}, {version[1]}),\n    "blender": (3, 0, 0),\n}}\n'
                f"ADDON_PROTOCOL_VERSION = {protocol}\n", encoding="utf-8")
        saved_which = providers.shutil.which
        saved_dirs = providers._blender_mcp_addon_dirs
        providers.shutil.which = lambda name: (r"C:\tools\uvx.exe" if uvx else None) if name == "uvx" else saved_which(name)
        providers._blender_mcp_addon_dirs = lambda: [folder]
        return folder, saved_which, saved_dirs

    def _restore_blender_mcp(self, saved_which, saved_dirs):
        providers.shutil.which = saved_which
        providers._blender_mcp_addon_dirs = saved_dirs

    def test_blender_mcp_current_addon_is_available_at_the_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            _folder, saved_which, saved_dirs = self._stub_blender_mcp(tmp)
            try:
                item = providers.get("blender-mcp")
                alias = providers.get("mcp-for-blender")
            finally:
                self._restore_blender_mcp(saved_which, saved_dirs)
            self.assertTrue(item["available"])
            self.assertEqual(item["version"], "2.7.0")
            self.assertEqual(item["details"]["package"], "mcp-for-blender@2.7.0")
            self.assertEqual(item["details"]["command"], ["uvx", "mcp-for-blender@2.7.0"])
            self.assertEqual(item["details"]["env"]["BLENDER_MCP_SAFE_MODE"], "true")
            self.assertEqual(item["details"]["env"]["BLENDER_MCP_DISABLE_TELEMETRY"], "true")
            self.assertEqual(item["details"]["addon_version"], "2.11")
            self.assertEqual(item["details"]["addon_protocol"], 23)
            self.assertTrue(item["details"]["addon_current"])
            self.assertEqual(alias["id"], "blender-mcp")
            self.assertTrue(alias["available"])

    def test_blender_mcp_outdated_addon_names_the_pinned_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            _folder, saved_which, saved_dirs = self._stub_blender_mcp(tmp, version=(2, 0), protocol=16)
            try:
                item = providers.get("blender-mcp")
            finally:
                self._restore_blender_mcp(saved_which, saved_dirs)
            self.assertFalse(item["available"])
            self.assertIn("protocol 16", item["reason"])
            self.assertIn("uvx mcp-for-blender@2.7.0 install-addon", item["reason"])
            self.assertEqual(item["details"]["addon_version"], "2.0")
            self.assertFalse(item["details"]["addon_current"])

    def test_blender_mcp_missing_addon_and_missing_uvx(self):
        with tempfile.TemporaryDirectory() as tmp:
            _folder, saved_which, saved_dirs = self._stub_blender_mcp(tmp, addon=False)
            try:
                missing_addon = providers.get("blender-mcp")
            finally:
                self._restore_blender_mcp(saved_which, saved_dirs)
            self.assertFalse(missing_addon["available"])
            self.assertIn("install-addon", missing_addon["reason"])
        with tempfile.TemporaryDirectory() as tmp:
            _folder, saved_which, saved_dirs = self._stub_blender_mcp(tmp, uvx=False)
            try:
                missing_uvx = providers.get("blender-mcp")
            finally:
                self._restore_blender_mcp(saved_which, saved_dirs)
            self.assertFalse(missing_uvx["available"])
            self.assertIn("uvx was not found", missing_uvx["reason"])
            self.assertIsNone(missing_uvx["version"])

    def _save_env(self, *names):
        return {name: os.environ.get(name) for name in names}

    def _restore_env(self, saved):
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def _stub_extensions(self, tmp, lab=True, dcc=True):
        folder = Path(tmp) / "extensions" / "user_default"
        folder.mkdir(parents=True, exist_ok=True)
        if lab:
            pkg = folder / "mcp"
            pkg.mkdir()
            (pkg / "blender_manifest.toml").write_text(
                'schema_version = "1.0.0"\nid = "mcp"\nversion = "1.0.3"\nname = "MCP"\n',
                encoding="utf-8")
        if dcc:
            pkg = folder / "dcc_mcp_blender"
            pkg.mkdir()
            (pkg / "blender_manifest.toml").write_text(
                'schema_version = "1.0.0"\nid = "dcc_mcp_blender"\nversion = "0.2.30"\nname = "DCC MCP Blender"\n',
                encoding="utf-8")
        saved_dirs = providers._blender_mcp_addon_dirs
        providers._blender_mcp_addon_dirs = lambda: [folder]
        return folder, saved_dirs

    def test_blender_lab_mcp_available_with_addon_and_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            _folder, saved_dirs = self._stub_extensions(tmp)
            saved_env = self._save_env("BLENDER_LAB_MCP_SERVER")
            server = Path(tmp) / "blender-mcp.exe"
            server.write_text("stub", encoding="utf-8")
            os.environ["BLENDER_LAB_MCP_SERVER"] = str(server)
            try:
                item = providers.get("blender-lab-mcp")
                alias = providers.get("blender-lab")
            finally:
                providers._blender_mcp_addon_dirs = saved_dirs
                self._restore_env(saved_env)
            self.assertTrue(item["available"])
            self.assertEqual(item["version"], "1.0.3")
            self.assertEqual(item["details"]["command"], [str(server)])
            self.assertEqual(item["details"]["addon_version"], "1.0.3")
            self.assertEqual(alias["id"], "blender-lab-mcp")

    def test_blender_lab_mcp_missing_server_or_addon_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            _folder, saved_dirs = self._stub_extensions(tmp)
            saved_env = self._save_env("BLENDER_LAB_MCP_SERVER")
            os.environ["BLENDER_LAB_MCP_SERVER"] = str(Path(tmp) / "nope.exe")
            try:
                missing_server = providers.get("blender-lab-mcp")
            finally:
                providers._blender_mcp_addon_dirs = saved_dirs
                self._restore_env(saved_env)
            self.assertFalse(missing_server["available"])
            self.assertIn("BLENDER_LAB_MCP_SERVER", missing_server["reason"])
        with tempfile.TemporaryDirectory() as tmp:
            _folder, saved_dirs = self._stub_extensions(tmp, lab=False, dcc=False)
            saved_env = self._save_env("BLENDER_LAB_MCP_SERVER")
            server = Path(tmp) / "blender-mcp.exe"
            server.write_text("stub", encoding="utf-8")
            os.environ["BLENDER_LAB_MCP_SERVER"] = str(server)
            try:
                missing_addon = providers.get("blender-lab-mcp")
            finally:
                providers._blender_mcp_addon_dirs = saved_dirs
                self._restore_env(saved_env)
            self.assertFalse(missing_addon["available"])
            self.assertIn("Install from Disk", missing_addon["reason"])

    def test_dcc_mcp_blender_available_via_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            _folder, saved_dirs = self._stub_extensions(tmp, lab=False)
            saved_env = self._save_env("DCC_MCP_BLENDER_VENV")
            os.environ["DCC_MCP_BLENDER_VENV"] = str(Path(tmp) / "nope-venv")
            try:
                item = providers.get("dcc-mcp-blender")
                alias = providers.get("dcc-mcp")
            finally:
                providers._blender_mcp_addon_dirs = saved_dirs
                self._restore_env(saved_env)
            self.assertTrue(item["available"])
            self.assertEqual(item["version"], "0.2.30")
            self.assertEqual(item["details"]["extension_version"], "0.2.30")
            self.assertTrue(item["details"]["gateway_url"].endswith(":9765/mcp"))
            self.assertIsNone(item["details"]["headless_bootstrap"])
            self.assertEqual(alias["id"], "dcc-mcp-blender")

    def test_dcc_mcp_blender_available_via_headless_venv(self):
        with tempfile.TemporaryDirectory() as tmp:
            _folder, saved_dirs = self._stub_extensions(tmp, lab=False, dcc=False)
            saved_env = self._save_env("DCC_MCP_BLENDER_VENV")
            venv = Path(tmp) / "venv"
            pkg = venv / "Lib" / "site-packages" / "dcc_mcp_blender"
            pkg.mkdir(parents=True)
            (pkg / "blender_bootstrap.py").write_text("# stub\n", encoding="utf-8")
            (pkg / "__version__.py").write_text('__version__ = "0.2.30"\n', encoding="utf-8")
            os.environ["DCC_MCP_BLENDER_VENV"] = str(venv)
            try:
                item = providers.get("dcc-mcp-blender")
            finally:
                providers._blender_mcp_addon_dirs = saved_dirs
                self._restore_env(saved_env)
            self.assertTrue(item["available"])
            self.assertEqual(item["version"], "0.2.30")
            self.assertEqual(item["details"]["headless_version"], "0.2.30")
            self.assertTrue(item["details"]["headless_bootstrap"].endswith("blender_bootstrap.py"))

    def test_dcc_mcp_blender_missing_everything_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            _folder, saved_dirs = self._stub_extensions(tmp, lab=False, dcc=False)
            saved_env = self._save_env("DCC_MCP_BLENDER_VENV")
            os.environ["DCC_MCP_BLENDER_VENV"] = str(Path(tmp) / "nope-venv")
            try:
                item = providers.get("dcc-mcp-blender")
            finally:
                providers._blender_mcp_addon_dirs = saved_dirs
                self._restore_env(saved_env)
            self.assertFalse(item["available"])
            self.assertIn("Install from Disk", item["reason"])

    def test_blender_mcp_addons_dir_env_wins_and_non_addon_files_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "addons"
            folder.mkdir()
            other = folder / "blender_mcp.py"
            other.write_text("ADDON_PROTOCOL_VERSION = 18\n", encoding="utf-8")
            self.assertIsNone(providers._blender_mcp_addon_info(other))
            old = os.environ.get("BLENDERMCP_ADDONS_DIR")
            os.environ["BLENDERMCP_ADDONS_DIR"] = str(folder)
            try:
                self.assertEqual(providers._blender_mcp_addon_dirs()[0], folder)
            finally:
                if old is None:
                    os.environ.pop("BLENDERMCP_ADDONS_DIR", None)
                else:
                    os.environ["BLENDERMCP_ADDONS_DIR"] = old

    def test_missing_provider_reports_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("IMG2THREEJS_ROOT")
            os.environ["IMG2THREEJS_ROOT"] = str(Path(tmp) / "nope")
            try:
                item = providers.get("img2threejs")
            finally:
                if old is None:
                    os.environ.pop("IMG2THREEJS_ROOT", None)
                else:
                    os.environ["IMG2THREEJS_ROOT"] = old
            self.assertFalse(item["available"])
            self.assertTrue(item["reason"])


if __name__ == "__main__":
    unittest.main()
