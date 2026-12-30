"""Audio runtimes share one copy of torch: uv is told to hardlink, and
`audio-setup --link` turns copies that already exist into hardlinks."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT

sys.path.insert(0, str(ROOT / "src"))

from assetforge import audio  # noqa: E402

BIG = 200 * 1024


def same_file(a: Path, b: Path) -> bool:
    return os.stat(a).st_ino == os.stat(b).st_ino and os.stat(a).st_dev == os.stat(b).st_dev


class SharedFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "audio home"
        self._old = os.environ.get("ASSETFORGE_AUDIO_HOME")
        os.environ["ASSETFORGE_AUDIO_HOME"] = str(self.home)

    def tearDown(self):
        if self._old is None:
            os.environ.pop("ASSETFORGE_AUDIO_HOME", None)
        else:
            os.environ["ASSETFORGE_AUDIO_HOME"] = self._old
        self.tmp.cleanup()

    def _write(self, rel: str, data: bytes) -> Path:
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_identical_copies_become_one_file(self):
        torch = os.urandom(BIG)
        a = self._write("envs/speech/Lib/site-packages/torch/lib/torch_cuda.dll", torch)
        b = self._write("envs/sfx/Lib/site-packages/torch/lib/torch_cuda.dll", torch)
        c = self._write("envs/kokoro/Lib/site-packages/torch/lib/torch_cuda.dll", torch)
        other = self._write("envs/sfx/Lib/site-packages/other.bin", os.urandom(BIG))
        before = audio.disk_usage([self.home / "envs"])
        result = audio.link_duplicates([self.home / "envs"])
        after = audio.disk_usage([self.home / "envs"])
        self.assertEqual(result["linked"], 2)
        self.assertEqual(result["saved_bytes"], 2 * BIG)
        self.assertEqual(result["failed"], 0)
        self.assertTrue(same_file(a, b) and same_file(b, c))
        self.assertFalse(same_file(a, other))
        for path in (a, b, c):
            self.assertEqual(path.read_bytes(), torch)
        self.assertEqual(before["listed_bytes"], after["listed_bytes"])
        self.assertEqual(before["disk_bytes"] - after["disk_bytes"], 2 * BIG)
        self.assertEqual(list(self.home.rglob("*.aflink")), [])

    def test_second_pass_changes_nothing(self):
        data = os.urandom(BIG)
        self._write("envs/a/x.dll", data)
        self._write("envs/b/x.dll", data)
        audio.link_duplicates([self.home / "envs"])
        self.assertEqual(audio.link_duplicates([self.home / "envs"])["linked"], 0)

    def test_same_size_different_content_is_left_alone(self):
        a = self._write("envs/a/x.dll", b"a" * BIG)
        b = self._write("envs/b/x.dll", b"b" * BIG)
        self.assertEqual(audio.link_duplicates([self.home / "envs"])["linked"], 0)
        self.assertFalse(same_file(a, b))

    def test_small_files_are_not_linked(self):
        a = self._write("envs/a/__init__.py", b"x" * 100)
        b = self._write("envs/b/__init__.py", b"x" * 100)
        audio.link_duplicates([self.home / "envs"])
        self.assertFalse(same_file(a, b))

    def test_read_only_model_copies_are_linked(self):
        weights = os.urandom(BIG)
        a = self._write("hf/hub/models--a/snapshots/1/speech_tokenizer/model.safetensors", weights)
        b = self._write("hf/hub/models--b/snapshots/2/speech_tokenizer/model.safetensors", weights)
        os.chmod(b, 0o444)
        result = audio.link_duplicates(audio.shared_roots())
        self.assertEqual(result["linked"], 1)
        self.assertTrue(same_file(a, b))

    def test_replacing_one_runtime_file_does_not_change_another(self):
        # What uv and pip do on an upgrade: write a new file over the name.
        data = os.urandom(BIG)
        a = self._write("envs/a/x.dll", data)
        b = self._write("envs/b/x.dll", data)
        audio.link_duplicates([self.home / "envs"])
        fresh = a.with_name("x.dll.new")
        fresh.write_bytes(b"new" * 10)
        os.replace(fresh, a)
        self.assertEqual(b.read_bytes(), data)

    def test_disk_usage_counts_a_hardlinked_file_once(self):
        a = self._write("envs/a/x.dll", os.urandom(BIG))
        (self.home / "envs" / "b").mkdir(parents=True)
        os.link(a, self.home / "envs" / "b" / "x.dll")
        usage = audio.disk_usage([self.home / "envs"])
        self.assertEqual(usage["listed_bytes"], 2 * BIG)
        self.assertEqual(usage["disk_bytes"], BIG)


class UvEnvironment(unittest.TestCase):
    def test_hardlinks_are_requested(self):
        with mock.patch("assetforge.audio._uv_cache_default", return_value=Path.home()):
            env = audio.uv_environment("uv")
        self.assertEqual(env["UV_LINK_MODE"], "hardlink")

    def test_cache_on_the_runtimes_volume_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.dict(os.environ, {"ASSETFORGE_AUDIO_HOME": str(Path(tmp) / "home")}), \
             mock.patch("assetforge.audio._uv_cache_default", return_value=Path(tmp) / "cache"):
            self.assertNotIn("UV_CACHE_DIR", audio.uv_environment("uv"))

    def test_cache_on_another_volume_moves_into_the_audio_home(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.dict(os.environ, {"ASSETFORGE_AUDIO_HOME": str(Path(tmp) / "home")}), \
             mock.patch("assetforge.audio._uv_cache_default", return_value=Path(tmp) / "cache"), \
             mock.patch("assetforge.audio._volume", side_effect=lambda p: "D" if "cache" in str(p) else "C"):
            env = audio.uv_environment("uv")
        self.assertEqual(env["UV_CACHE_DIR"], str(Path(tmp) / "home" / "uv-cache"))

    def test_setup_runs_uv_with_that_environment(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.dict(os.environ, {"ASSETFORGE_AUDIO_HOME": tmp}), \
             mock.patch("assetforge.audio.uv_path", return_value="uv"), \
             mock.patch("assetforge.audio.uv_environment", return_value={"UV_LINK_MODE": "hardlink"}), \
             mock.patch("assetforge.audio.run", return_value={"returncode": 1, "stderr": "stop"}) as run:
            audio.setup(["kokoro"], device="cpu", log=lambda *_: None)
        self.assertEqual(run.call_args.kwargs["env"], {"UV_LINK_MODE": "hardlink"})


OFFLINE_STUB = """import json, os, sys
from pathlib import Path
req = Path(sys.argv[1]); out = req.with_name('result.json')
calls = req.with_name('calls.txt')
with calls.open('a') as fh: fh.write(os.environ.get('HF_HUB_OFFLINE', '-') + '\\n')
if os.environ.get('HF_HUB_OFFLINE') == '1' and json.loads(req.read_text()).get('miss'):
    out.write_text(json.dumps({'ok': False, 'error': 'LocalEntryNotFoundError: cannot find the requested files in the disk cache'}))
else:
    out.write_text(json.dumps({'ok': True, 'items': []}))
"""


def cache_model(home: Path, repo: str) -> None:
    folder = home / "hf" / "hub" / ("models--" + repo.replace("/", "--"))
    (folder / "snapshots" / "abc").mkdir(parents=True)
    (folder / "refs").mkdir(parents=True)
    (folder / "refs" / "main").write_text("abc", encoding="utf-8")


class CachedModelsRunOffline(unittest.TestCase):
    """A model repository that moves `main` must not make a run download its
    whole snapshot again (MOSS-SoundEffect: 11 GB for a README edit)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        folder = self.home / "envs" / "kokoro"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(folder)], check=True, capture_output=True)
        stub = Path(self.tmp.name) / "stub.py"
        stub.write_text(OFFLINE_STUB, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "HF_HUB_OFFLINE"}
        env.update(ASSETFORGE_AUDIO_HOME=str(self.home), ASSETFORGE_AUDIO_WORKER=str(stub), ASSETFORGE_AUDIO_GPU_WAIT="60")
        self.patch = mock.patch.dict(os.environ, env, clear=True)
        self.patch.start()
        self.work = Path(self.tmp.name) / "work"

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def calls(self):
        return (self.work / "calls.txt").read_text().split()

    def test_cached_runtime_runs_offline(self):
        cache_model(self.home, "hexgrad/Kokoro-82M")
        audio.run_worker("kokoro", {"job": "speak"}, self.work, timeout=60)
        self.assertEqual(self.calls(), ["1"])

    def test_uncached_runtime_runs_online(self):
        audio.run_worker("kokoro", {"job": "speak"}, self.work, timeout=60)
        self.assertEqual(self.calls(), ["-"])

    def test_a_file_missing_from_the_cache_is_fetched_by_one_online_retry(self):
        cache_model(self.home, "hexgrad/Kokoro-82M")
        audio.run_worker("kokoro", {"job": "speak", "miss": True}, self.work, timeout=60)
        self.assertEqual(self.calls(), ["1", "-"])
        self.assertIn("retry online", (self.work / "worker.log").read_text())

    def test_a_value_the_user_set_wins(self):
        cache_model(self.home, "hexgrad/Kokoro-82M")
        with mock.patch.dict(os.environ, {"HF_HUB_OFFLINE": "0"}):
            audio.run_worker("kokoro", {"job": "speak"}, self.work, timeout=60)
        self.assertEqual(self.calls(), ["0"])

    def test_smoke_test_does_not_change_it(self):
        cache_model(self.home, "hexgrad/Kokoro-82M")
        audio.run_worker("kokoro", {"job": "smoke"}, self.work, timeout=60)
        self.assertEqual(self.calls(), ["-"])


class LinkCommand(unittest.TestCase):
    def test_audio_setup_link_reports_before_and_after(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            data = os.urandom(BIG)
            for name in ("speech", "sfx"):
                path = home / "envs" / name / "t.dll"
                path.parent.mkdir(parents=True)
                path.write_bytes(data)
            env = dict(os.environ, ASSETFORGE_AUDIO_HOME=str(home), PYTHONPATH=str(ROOT / "src"))
            proc = subprocess.run([sys.executable, "-m", "assetforge", "audio-setup", "--link", "--json"],
                                  capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertEqual(report["linked"], 1)
            self.assertEqual(report["before"]["disk_bytes"] - report["after"]["disk_bytes"], BIG)
            listing = subprocess.run([sys.executable, "-m", "assetforge", "audio-setup", "--list", "--sizes", "--json"],
                                     capture_output=True, text=True, env=env, timeout=120)
            disk = json.loads(listing.stdout)["disk"]["runtimes"]
            self.assertEqual((disk["listed_bytes"], disk["disk_bytes"]), (2 * BIG, BIG))


if __name__ == "__main__":
    unittest.main()
