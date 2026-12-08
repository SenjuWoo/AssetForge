"""The gimp provider: the plug-in protocol, both recipes, and detection.

The stub plug-in speaks the same wire format as gimp-mcp's plug-in (one JSON
request per connection, one JSON reply), so the client and both recipes are
tested everywhere. Live tests run only when a real GIMP has its MCP server up.
"""

import json
import os
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT

sys.path.insert(0, str(ROOT / "src"))

from assetforge import gimp, providers, recipes, runner  # noqa: E402
from assetforge.store import Project  # noqa: E402

try:
    from PIL import Image, ImageDraw
    PIL_OK = True
except ImportError:  # pragma: no cover
    PIL_OK = False


class _Handler(socketserver.StreamRequestHandler):
    """Answers one request the way gimp-mcp's plug-in does."""

    def handle(self):
        line = self.rfile.readline()
        try:
            request = json.loads(line.decode("utf-8"))
        except ValueError:
            self.wfile.write(b'{"status": "error", "error": "bad request"}\n')
            return
        reply = self.server.handle(request)
        self.wfile.write(json.dumps(reply).encode("utf-8") + b"\n")


class StubPlugin(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, source: Path | None = None):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.requests: list[dict] = []
        self.source = source
        self.opened: Path | None = None

    @property
    def port(self) -> int:
        return self.server_address[1]

    def start(self):
        thread = threading.Thread(target=self.serve_forever, daemon=True)
        thread.start()
        return self

    def stop(self):
        self.shutdown()
        self.server_close()

    # -- the plug-in side -------------------------------------------------
    def handle(self, request: dict) -> dict:
        self.requests.append(request)
        kind = request.get("type")
        params = request.get("params") or {}
        if kind == "check_server":
            return {"status": "success", "results": {"running": True, "port": self.port}}
        if kind == "open_image":
            self.opened = Path(params["file_path"])
            with Image.open(self.opened) as image:
                width, height = image.size
            return {"status": "success", "results": {"image_id": 7, "width": width, "height": height,
                                                     "color_mode": "RGB", "num_layers": 1,
                                                     "display_opened": False}}
        if kind == "list_images":
            return {"status": "success", "results": {"images": [
                {"index": 0, "image_id": 7, "name": self.opened.name if self.opened else "Untitled",
                 "file_path": str(self.opened) if self.opened else "Untitled"},
            ], "count": 1}}
        if kind == "call_api":
            return {"status": "success", "results": ["GIMP_CUTOUT_OK"]}
        if kind == "add_text":
            return {"status": "success", "results": {"layer_name": "Text Layer", "layer_id": 9,
                                                     "text_width": 120, "text_height": 40,
                                                     "position": [params.get("x"), params.get("y")]}}
        if kind == "apply_drop_shadow":
            return {"status": "success", "results": {"status": "success"}}
        if kind == "export_image":
            target = Path(params["file_path"])
            cutout = any(item.get("type") == "call_api" for item in self.requests)
            self._write_png(target, cutout=cutout, text=params.get("text"))
            return {"status": "success", "results": {"status": "success", "file_path": str(target),
                                                     "format": "png",
                                                     "file_size_bytes": target.stat().st_size}}
        if kind == "close_image":
            return {"status": "success", "results": {"status": "success"}}
        return {"status": "error", "error": f"stub does not implement {kind!r}"}

    def _write_png(self, target: Path, cutout: bool, text=None) -> None:
        assert self.source is not None
        with Image.open(self.source) as image:
            canvas = image.convert("RGBA")
        if cutout:
            pixels = canvas.load()
            width, height = canvas.size
            for x in range(width):
                for y in range(height):
                    if x < 8 or y < 8 or x >= width - 8 or y >= height - 8:
                        pixels[x, y] = (0, 0, 0, 0)
        else:
            ImageDraw.Draw(canvas).rectangle((0, 0, 10, 10), fill=(255, 0, 0, 255))
        target.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(target)


def make_photo(path: Path) -> Path:
    image = Image.new("RGB", (64, 48), (250, 250, 250))
    ImageDraw.Draw(image).ellipse((20, 10, 44, 38), fill=(180, 40, 40))
    image.save(path)
    return path


@unittest.skipUnless(PIL_OK, "Pillow is not installed")
class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.source = make_photo(self.dir / "photo.png")
        self.plugin = StubPlugin(self.source).start()
        self.addCleanup(self.plugin.stop)
        self.env = mock.patch.dict(os.environ, {"GIMP_MCP_PORT": str(self.plugin.port)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_check_speaks_the_plugin_protocol(self):
        self.assertEqual(gimp.Client().check()["running"], True)
        self.assertEqual(self.plugin.requests[0]["type"], "check_server")

    def test_cutout_opens_edits_exports_and_closes(self):
        target = self.dir / "out.png"
        info = gimp.cutout(self.source, target, threshold=20, grow=1, feather=1)
        self.assertEqual(info["width"], 64)
        self.assertTrue(target.is_file())
        with Image.open(target) as image:
            self.assertEqual(image.getpixel((0, 0))[3], 0)
            self.assertEqual(image.getpixel((32, 24))[3], 255)
        # The image's index is looked up again before every indexed call: an
        # image the user opens mid-job shifts GIMP's list.
        self.assertEqual([item["type"] for item in self.plugin.requests],
                         ["check_server", "open_image", "list_images", "call_api",
                          "list_images", "export_image", "list_images", "close_image"])
        script = self.plugin.requests[3]["params"]["args"][1][0]
        self.assertIn("gimp-image-select-contiguous-color", script)
        self.assertIn("context_set_sample_threshold_int(20)", script)

    def test_text_adds_a_layer_and_an_optional_shadow(self):
        target = self.dir / "label.png"
        info = gimp.text(self.source, target, "LEVEL 2", color="#ffcc00", size=32, x=6, y=8, shadow=True)
        self.assertEqual(info["layer_name"], "Text Layer")
        add = next(item for item in self.plugin.requests if item["type"] == "add_text")["params"]
        self.assertEqual((add["text"], add["color"], add["size"], add["x"], add["y"]),
                         ("LEVEL 2", "#ffcc00", 32, 6, 8))
        shadow = next(item for item in self.plugin.requests if item["type"] == "apply_drop_shadow")
        self.assertEqual(shadow["params"]["layer_name"], "Text Layer")
        self.assertTrue(target.is_file())

    def test_a_closed_gimp_names_the_start_command(self):
        self.plugin.stop()
        with self.assertRaises(gimp.GimpError) as caught:
            gimp.cutout(self.source, self.dir / "out.png")
        self.assertIn("Tools > MCP > Start MCP Server", str(caught.exception))


@unittest.skipUnless(PIL_OK, "Pillow is not installed")
class DetectionTests(unittest.TestCase):
    def test_installed_plugin_is_available_and_reports_the_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "3.2"
            (folder / "plug-ins" / "gimp-mcp-plugin").mkdir(parents=True)
            (folder / "plug-ins" / "gimp-mcp-plugin" / "gimp-mcp-plugin.py").write_text("# plug-in\n", encoding="utf-8")
            exe = Path(tmp) / "gimp-3.2.exe"
            exe.write_bytes(b"")
            with mock.patch("assetforge.providers._program_candidates", return_value=[exe]), \
                 mock.patch("assetforge.providers._gimp_version", return_value="3.2.6"), \
                 mock.patch("assetforge.gimp.config_dir", return_value=folder), \
                 mock.patch("assetforge.gimp.server_running", return_value=True):
                item = providers.get("gimp")
            self.assertTrue(item["available"], item["reason"])
            self.assertEqual(item["version"], "3.2.6")
            self.assertTrue(item["details"]["plugin_installed"])
            self.assertTrue(item["details"]["server_running"])
            self.assertEqual(item["details"]["port"], 9877)
            self.assertIsNone(item["details"]["plugin_version"])

    def test_plugin_version_is_read_from_the_installed_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "3.2"
            plugin = folder / "plug-ins" / "gimp-mcp-plugin" / "gimp-mcp-plugin.py"
            plugin.parent.mkdir(parents=True)
            plugin.write_text('import gi\nPLUGIN_VERSION = "0.8.0"\n', encoding="utf-8")
            self.assertEqual(gimp.plugin_version(folder), "0.8.0")
            plugin.write_text("# 0.5 had no constant\n", encoding="utf-8")
            self.assertIsNone(gimp.plugin_version(folder))
            self.assertIsNone(gimp.plugin_version(Path(tmp) / "missing"))

    def test_a_missing_plugin_names_install_plugin(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "3.2"
            folder.mkdir()
            exe = Path(tmp) / "gimp-3.2.exe"
            exe.write_bytes(b"")
            with mock.patch("assetforge.providers._program_candidates", return_value=[exe]), \
                 mock.patch("assetforge.providers._gimp_version", return_value="3.2.6"), \
                 mock.patch("assetforge.gimp.config_dir", return_value=folder), \
                 mock.patch("assetforge.gimp.server_running", return_value=False):
                item = providers.get("gimp")
            self.assertFalse(item["available"])
            self.assertIn("install-plugin", item["reason"])

    def test_gimp_30_is_reported_not_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "3.0"
            folder.mkdir()
            exe = Path(tmp) / "gimp-3.2.exe"
            exe.write_bytes(b"")
            with mock.patch("assetforge.providers._program_candidates", return_value=[exe]), \
                 mock.patch("assetforge.providers._gimp_version", return_value="3.0.0"), \
                 mock.patch("assetforge.gimp.config_dir", return_value=folder), \
                 mock.patch("assetforge.gimp.server_running", return_value=False):
                item = providers.get("gimp")
            self.assertFalse(item["available"])
            self.assertIn("needs GIMP 3.2", item["reason"])

    def test_no_gimp_names_the_places_it_looked(self):
        with mock.patch("assetforge.providers._program_candidates", return_value=[]):
            item = providers.get("gimp")
        self.assertFalse(item["available"])
        self.assertIn("GIMP 3 was not found", item["reason"])


class _FakeProc:
    def __init__(self, exit_code=None):
        self.pid = 4242
        self.returncode = exit_code
        self.stopped = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.stopped = True
        self.returncode = 0

    def kill(self):
        self.terminate()

    def wait(self, timeout=None):
        return self.returncode


class McpLauncherTests(unittest.TestCase):
    """`assetforge gimp-mcp`: gimp-mcp's server on stdio with a headless GIMP behind it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "gimp-mcp"
        self.root.mkdir()
        (self.root / "gimp_mcp_server.py").write_text("# server\n", encoding="utf-8")
        (self.root / "pyproject.toml").write_text('[project]\nversion = "0.8.0"\n', encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "GIMP_MCP_ROOT"}
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        self.which = mock.patch("shutil.which", return_value="uv")
        self.which.start()

    def tearDown(self):
        self.which.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_a_checkout_runs_through_uv_run(self):
        argv = gimp.mcp_server_command(self.root)
        self.assertEqual(argv[:2], ["uv", "run"])
        self.assertIn(str(self.root), argv)
        self.assertEqual(argv[-1], "gimp_mcp_server.py")

    def test_without_a_checkout_the_package_matches_the_installed_plugin(self):
        with mock.patch("assetforge.gimp.plugin_version", return_value="0.8.0"):
            self.assertEqual(gimp.mcp_server_command()[-1], "gimp-mcp-plugin@0.8.0")
        with mock.patch("assetforge.gimp.plugin_version", return_value=None):
            self.assertEqual(gimp.mcp_server_command()[-1], "gimp-mcp-plugin@latest")

    def test_a_folder_without_the_server_is_refused(self):
        with self.assertRaises(gimp.GimpError):
            gimp.mcp_server_command(Path(self.tmp.name))

    def test_missing_uv_is_named(self):
        with mock.patch("shutil.which", return_value=None):
            with self.assertRaises(gimp.GimpError) as caught:
                gimp.mcp_server_command(self.root)
        self.assertIn("uv", str(caught.exception))

    def _session(self, started=True, error=None):
        import contextlib

        @contextlib.contextmanager
        def fake(*_args, **_kwargs):
            if error:
                raise error
            yield {"started": started, "port": 9877}
        return fake

    def test_server_runs_inside_the_gimp_session_and_its_exit_code_is_returned(self):
        proc = _FakeProc()
        proc.wait = lambda timeout=None: 0
        with mock.patch("assetforge.gimp.session", self._session()), \
             mock.patch("assetforge.gimp.plugin_version", return_value="0.8.0"), \
             mock.patch("assetforge.gimp.subprocess.Popen", return_value=proc) as popen:
            self.assertEqual(gimp.serve_mcp(self.root, log=lambda *_: None), 0)
        self.assertEqual(popen.call_args.args[0][-1], "gimp_mcp_server.py")
        # stdin and stdout are inherited: they are the MCP channel.
        self.assertNotIn("stdout", popen.call_args.kwargs)

    def test_server_still_starts_when_gimp_cannot(self):
        proc = _FakeProc()
        proc.wait = lambda timeout=None: 0
        messages = []
        with mock.patch("assetforge.gimp.session", self._session(error=gimp.GimpError("no gimp-console"))), \
             mock.patch("assetforge.gimp.plugin_version", return_value="0.8.0"), \
             mock.patch("assetforge.gimp.subprocess.Popen", return_value=proc) as popen:
            self.assertEqual(gimp.serve_mcp(self.root, log=messages.append), 0)
        popen.assert_called_once()
        self.assertIn("no gimp-console", messages[-1])

    def test_version_mismatch_is_reported(self):
        proc = _FakeProc()
        proc.wait = lambda timeout=None: 0
        messages = []
        with mock.patch("assetforge.gimp.session", self._session()), \
             mock.patch("assetforge.gimp.plugin_version", return_value="0.6.0"), \
             mock.patch("assetforge.gimp.subprocess.Popen", return_value=proc):
            gimp.serve_mcp(self.root, log=messages.append)
        self.assertTrue(any("install-plugin" in m for m in messages))

    def test_kill_on_close_ignores_a_process_without_a_handle(self):
        job = gimp._KillOnClose()
        try:
            self.assertFalse(job.add(_FakeProc()))
        finally:
            job.close()

    def test_cli_has_the_command(self):
        from assetforge import cli
        args = cli.build_parser().parse_args(["gimp-mcp", "--root", str(self.root)])
        self.assertEqual(args.root, str(self.root))


class HeadlessSessionTests(unittest.TestCase):
    """A job starts GIMP headless when no server is up and ends it afterwards,
    so nobody has to open GIMP or answer a dialog."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.gui = Path(self.tmp.name) / "gimp-3.2.exe"
        self.console = Path(self.tmp.name) / "gimp-console-3.2.exe"
        self.gui.write_bytes(b"")
        self.console.write_bytes(b"")
        env = {k: v for k, v in os.environ.items() if k not in ("ASSETFORGE_GIMP_AUTOSTART", "GIMP_MCP_PORT")}
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        self.stopped = []
        self.stop = mock.patch("assetforge.gimp._stop", side_effect=self.stopped.append)
        self.stop.start()

    def tearDown(self):
        self.stop.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_console_build_is_found_beside_the_gui_binary(self):
        self.assertEqual(gimp.console_exe(self.gui), self.console)
        self.assertEqual(gimp.console_exe(self.console), self.console)
        self.assertIsNone(gimp.console_exe(Path(self.tmp.name) / "other" / "gimp-3.2.exe"))

    def test_a_running_server_is_used_and_left_alone(self):
        with mock.patch("assetforge.gimp.server_running", return_value=True), \
             mock.patch("assetforge.gimp.subprocess.Popen") as popen:
            with gimp.session(self.gui) as info:
                self.assertFalse(info["started"])
        popen.assert_not_called()
        self.assertEqual(self.stopped, [])

    def test_no_server_starts_headless_gimp_and_ends_it(self):
        proc = _FakeProc()
        with mock.patch("assetforge.gimp.server_running", side_effect=[False, False, True]), \
             mock.patch("assetforge.gimp.time.sleep"), \
             mock.patch("assetforge.gimp.subprocess.Popen", return_value=proc) as popen:
            with gimp.session(self.gui) as info:
                self.assertTrue(info["started"])
                self.assertEqual(self.stopped, [])
        argv = popen.call_args.args[0]
        self.assertEqual(argv[0], str(self.console))
        self.assertIn("--no-interface", argv)
        self.assertIn("(plug-in-mcp-server RUN-NONINTERACTIVE)", argv)
        self.assertEqual(popen.call_args.kwargs["stdin"], gimp.subprocess.DEVNULL)
        self.assertEqual(self.stopped, [proc])

    def test_headless_gimp_is_ended_when_the_job_fails(self):
        proc = _FakeProc()
        with mock.patch("assetforge.gimp.server_running", side_effect=[False, True]), \
             mock.patch("assetforge.gimp.subprocess.Popen", return_value=proc):
            with self.assertRaises(gimp.GimpError):
                with gimp.session(self.gui):
                    raise gimp.GimpError("job failed")
        self.assertEqual(self.stopped, [proc])

    def test_gimp_that_exits_early_is_reported(self):
        with mock.patch("assetforge.gimp.server_running", return_value=False), \
             mock.patch("assetforge.gimp.subprocess.Popen", return_value=_FakeProc(exit_code=3)):
            with self.assertRaises(gimp.GimpError) as caught:
                with gimp.session(self.gui):
                    pass
        self.assertIn("exited with code 3", str(caught.exception))

    def test_autostart_can_be_switched_off(self):
        with mock.patch.dict(os.environ, {"ASSETFORGE_GIMP_AUTOSTART": "0"}), \
             mock.patch("assetforge.gimp.server_running", return_value=False), \
             mock.patch("assetforge.gimp.subprocess.Popen") as popen:
            with gimp.session(self.gui) as info:
                self.assertFalse(info["started"])
        popen.assert_not_called()

    def test_missing_console_build_names_the_fix(self):
        self.console.unlink()
        with mock.patch("assetforge.gimp.server_running", return_value=False):
            with self.assertRaises(gimp.GimpError) as caught:
                with gimp.session(self.gui):
                    pass
        self.assertIn("gimp-console", str(caught.exception))


@unittest.skipUnless(PIL_OK, "Pillow is not installed")
class RecipeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.project = Project.init(self.dir / "project", "GIMP Test")
        self.source = make_photo(self.dir / "photo.png")
        self.plugin = StubPlugin(self.source).start()
        self.addCleanup(self.plugin.stop)
        self.env = mock.patch.dict(os.environ, {"GIMP_MCP_PORT": str(self.plugin.port)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def run_recipe(self, recipe_id, **overrides):
        recipe = recipes.get(recipe_id, self.project)
        params = recipes.resolve_params(recipe, {key: str(value) for key, value in overrides.items()})
        real_get = providers.get

        def fake_get(provider_id, project=None):
            if provider_id == "gimp":
                return {"id": "gimp", "available": True, "reason": "", "version": "3.2.6", "path": None,
                        "details": {"port": self.plugin.port, "server_running": True}}
            return real_get(provider_id, project)

        with mock.patch("assetforge.runner.providers.get", side_effect=fake_get):
            return runner.execute(self.project, recipe, {"image": self.source}, params)

    def test_cutout_recipe_records_the_run(self):
        job, asset, _ = self.run_recipe("gimp-cutout", threshold=20)
        self.assertEqual(job.data["status"], "SUCCEEDED")
        names = [Path(item["path"]).name for item in asset.manifest["artifacts"]]
        self.assertIn("photo-gimp-cutout.png", names)
        checks = {item["id"]: item["status"] for item in asset.manifest["validation"]}
        self.assertEqual(checks["GIMP-CUT"], "PASS")
        self.assertEqual(checks["GIMP-CUT-VISUAL"], "NOT_TESTED")
        self.assertTrue(any(item["role"] == "preview" for item in asset.manifest["artifacts"]))

    def test_text_recipe_records_the_layer(self):
        job, asset, _ = self.run_recipe("gimp-text", text="LEVEL 2", color="#ffcc00", size=32, x=6, y=8, shadow="true")
        self.assertEqual(job.data["status"], "SUCCEEDED")
        names = [Path(item["path"]).name for item in asset.manifest["artifacts"]]
        self.assertIn("photo-gimp-text.png", names)
        detail = next(item for item in asset.manifest["validation"] if item["id"] == "GIMP-TEXT")["detail"]
        self.assertIn("Text Layer", detail)
        self.assertIn("120x40", detail)

    def test_text_recipe_requires_text(self):
        with self.assertRaises(Exception):
            self.run_recipe("gimp-text")


class LiveTests(unittest.TestCase):
    """Runs against a real GIMP: the one that is open with its server started,
    or a headless GIMP the session starts and ends. Skipped without GIMP."""

    @classmethod
    def setUpClass(cls):
        if not PIL_OK:
            raise unittest.SkipTest("Pillow is not installed")
        item = providers.get("gimp")
        if not item.get("available"):
            raise unittest.SkipTest(f"GIMP is unavailable: {item.get('reason')}")
        if not gimp.server_running() and not gimp.console_exe(item.get("path")):
            raise unittest.SkipTest("GIMP's MCP server is not running and gimp-console is absent")
        cls.session = gimp.session(item.get("path"))
        cls.session.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.session.__exit__(None, None, None)

    def test_live_cutout_and_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = make_photo(folder / "live.png")
            cut = folder / "cut.png"
            gimp.cutout(source, cut)
            with Image.open(cut) as image:
                self.assertEqual(image.getpixel((0, 0))[3], 0)
                self.assertEqual(image.getpixel((32, 24))[3], 255)
            label = folder / "label.png"
            info = gimp.text(source, label, "LIVE", color="#ff0000", size=16, x=2, y=2)
            self.assertTrue(info["layer_name"])
            self.assertTrue(label.is_file())


if __name__ == "__main__":
    unittest.main()
