"""Motion: the Kimodo runtime state, HF-access gate, generation argv and
the motion-generate recipe.

A fake runtime (a bare venv with a stub `kimodo.scripts.generate` module
that writes stub NPZ/BVH files and records its argv and environment) stands
in for the real model runtime, so the contract is tested everywhere. The
real runtime is proven by `assetforge motion-setup kimodo` on a machine
with Hugging Face access to the gated Llama-3-8B text encoder.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, run_cli

sys.path.insert(0, str(ROOT / "src"))

from assetforge import motion, providers  # noqa: E402

STUB_GENERATE = r'''
import argparse, json, os, sys
from pathlib import Path

parser = argparse.ArgumentParser(description="stub kimodo_gen")
parser.add_argument("prompt", nargs="?", default=None)
parser.add_argument("--model", default="stub")
parser.add_argument("--duration", default="5.0")
parser.add_argument("--num_samples", type=int, default=1)
parser.add_argument("--seed", type=int, default=None)
parser.add_argument("--output", default="output")
parser.add_argument("--bvh", action="store_true")
parser.add_argument("--no-postprocess", action="store_true")
args = parser.parse_args()

stem = Path(args.output)
record = {"argv": sys.argv, "prompt": args.prompt, "model": args.model,
          "duration": args.duration, "num_samples": args.num_samples, "seed": args.seed,
          "bvh": args.bvh, "TEXT_ENCODER_DEVICE": os.environ.get("TEXT_ENCODER_DEVICE"),
          "TEXT_ENCODER_MODE": os.environ.get("TEXT_ENCODER_MODE"),
          "TEXT_ENCODERS_DIR": os.environ.get("TEXT_ENCODERS_DIR"),
          "HF_HOME": os.environ.get("HF_HOME"), "HF_TOKEN_PATH": os.environ.get("HF_TOKEN_PATH"),
          "HF_HUB_CACHE": os.environ.get("HF_HUB_CACHE"), "PYTHONPATH": os.environ.get("PYTHONPATH"),
          "isolated": sys.flags.isolated, "cwd": os.getcwd()}
stem.with_name(stem.name + ".call.json").write_text(json.dumps(record), encoding="utf-8")
if args.num_samples == 1:
    targets = [stem.with_suffix(".npz")] + ([stem.with_suffix(".bvh")] if args.bvh else [])
else:
    stem.mkdir(parents=True, exist_ok=True)
    targets = []
    for i in range(args.num_samples):
        base = stem / f"{stem.name}_{i:02d}"
        targets.append(base.with_suffix(".npz"))
        if args.bvh:
            targets.append(base.with_suffix(".bvh"))
for target in targets:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"stub {target.name}\n", encoding="utf-8")
print("stub generation done")
'''


def make_runtime(home: Path, marker: bool = True) -> Path:
    """A real but empty venv standing in for the Kimodo runtime, with the
    stub generate module installed where the real package would be."""
    folder = home / "envs" / "kimodo"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(folder)],
                   check=True, capture_output=True)
    python = motion._python_in(folder)
    purelib = subprocess.run([str(python), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                             check=True, capture_output=True, text=True).stdout.strip()
    scripts = Path(purelib) / "kimodo" / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    (scripts.parent / "__init__.py").write_text("", encoding="utf-8")
    (scripts / "__init__.py").write_text("", encoding="utf-8")
    (scripts / "generate.py").write_text(STUB_GENERATE, encoding="utf-8")
    if marker:
        (folder / motion.MARKER).write_text(
            json.dumps({"torch": "stub", "cuda": True, "gpu": "stub GPU", "installed": "stub"}), encoding="utf-8")
    return folder


class Env(unittest.TestCase):
    KEYS = ("ASSETFORGE_MOTION_HOME", "ASSETFORGE_AUDIO_HOME", "ASSETFORGE_KIMODO_HOME", "KIMODO_HOME",
            "HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "HF_HOME", "HOME", "USERPROFILE", "TEXT_ENCODERS_DIR")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "motion home"
        self.fake_user = self.root / "user"
        self.fake_user.mkdir()
        self._old = {k: os.environ.get(k) for k in self.KEYS}
        os.environ["ASSETFORGE_MOTION_HOME"] = str(self.home)
        os.environ["ASSETFORGE_AUDIO_HOME"] = str(self.root / "audio home")
        os.environ["HF_HOME"] = str(self.root / "hf")
        os.environ["HOME"] = str(self.fake_user)
        os.environ["USERPROFILE"] = str(self.fake_user)
        for key in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "ASSETFORGE_KIMODO_HOME", "KIMODO_HOME", "TEXT_ENCODERS_DIR"):
            os.environ.pop(key, None)

    def tearDown(self):
        for key, value in self._old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def seed_cache(self, repo):
        snap = self.home / "hf" / "hub" / ("models--" + repo.replace("/", "--")) / "snapshots" / "abc123"
        snap.mkdir(parents=True)
        (snap / "config.json").write_text("{}", encoding="utf-8")
        return snap

    def seed_dropin(self):
        """A complete local text-encoder folder under the motion home: both
        public adapters, their configs pointed at a local Llama folder
        holding config plus a weights shard."""
        root = self.home / "text-encoders"
        base, adapter = motion.TEXT_ENCODER_REPOS
        llama = root / motion.LLAMA_REPO
        llama.mkdir(parents=True)
        (llama / "config.json").write_text("{}", encoding="utf-8")
        (llama / "model-00001-of-00004.safetensors").write_text("stub", encoding="utf-8")
        (root / base).mkdir(parents=True)
        (root / base / "config.json").write_text("{}", encoding="utf-8")
        for repo in (base, adapter):
            (root / repo).mkdir(parents=True, exist_ok=True)
            (root / repo / "adapter_config.json").write_text(
                json.dumps({"base_model_name_or_path": str(llama)}), encoding="utf-8")
        return root

    def cli_env(self):
        return {"ASSETFORGE_MOTION_HOME": str(self.home), "ASSETFORGE_AUDIO_HOME": str(self.root / "audio home"),
                "HF_HOME": str(self.root / "hf"), "HOME": str(self.fake_user), "USERPROFILE": str(self.fake_user),
                "TEXT_ENCODERS_DIR": ""}


class RuntimeState(Env):
    def test_missing_runtime_says_what_to_run(self):
        state = motion.runtime_state()
        self.assertFalse(state["available"])
        self.assertIn("assetforge motion-setup kimodo", state["reason"])

    def test_ready_runtime_without_encoder_route_names_both(self):
        # The PEFT adapter config resolves the gated Llama repo config at
        # load, so with no token and no drop-in folder the runtime is not
        # yet usable — and the reason names both routes out.
        make_runtime(self.home)
        state = motion.runtime_state()
        self.assertFalse(state["available"])
        self.assertIn("HF_TOKEN", state["reason"])
        self.assertIn("text-encoders", state["reason"])
        self.assertEqual(state["details"]["cached"], [])
        self.assertIsNone(state["details"]["text_encoder_dir"])

    def test_dropin_folder_makes_runtime_available(self):
        make_runtime(self.home)
        root = self.seed_dropin()
        state = motion.runtime_state()
        self.assertTrue(state["available"])
        self.assertEqual(Path(state["details"]["text_encoder_dir"]), root)

    def test_ready_runtime_with_token_is_available(self):
        make_runtime(self.home)
        os.environ["HF_TOKEN"] = "test-token"
        item = providers.get("kimodo")
        self.assertTrue(item["available"])
        self.assertIn("1.0.0", item["version"])

    def test_cached_snapshot_files_are_reported(self):
        make_runtime(self.home)
        repo = motion.TEXT_ENCODER_REPOS[0]
        self.seed_cache(repo)
        state = motion.runtime_state()
        self.assertEqual(state["details"]["cached"], [repo])

    def test_runtime_without_marker_is_not_available(self):
        make_runtime(self.home, marker=False)
        state = motion.runtime_state()
        self.assertFalse(state["available"])
        self.assertIn("smoke test", state["reason"])


class Generate(Env):
    def test_generation_refuses_without_an_encoder_route(self):
        make_runtime(self.home)
        out = self.root / "work"
        with self.assertRaisesRegex(motion.MotionError, "HF_TOKEN"):
            motion.generate("a person walks", out_dir=out, timeout=120)
        self.assertFalse((out / "motion.call.json").exists())

    def test_argv_and_environment_reach_kimodo(self):
        make_runtime(self.home)
        dropin = self.seed_dropin()
        out = self.root / "work"
        result = motion.generate("a person walks forward and sits", duration="2.5", samples=2, seed=7,
                                 out_dir=out, timeout=120)
        names = sorted(p.name for p in result["files"])
        self.assertEqual(names, ["motion_00.bvh", "motion_00.npz", "motion_01.bvh", "motion_01.npz"])
        call = json.loads((out / "motion.call.json").read_text(encoding="utf-8"))
        self.assertEqual(call["prompt"], "a person walks forward and sits")
        self.assertEqual(call["model"], "Kimodo-SOMA-RP-v1.2")
        self.assertEqual(call["duration"], "2.5")
        self.assertEqual(call["num_samples"], 2)
        self.assertEqual(call["seed"], 7)
        self.assertTrue(call["bvh"])
        self.assertEqual(call["TEXT_ENCODER_DEVICE"], "cpu")
        self.assertEqual(call["TEXT_ENCODER_MODE"], "local")
        self.assertEqual(Path(call["TEXT_ENCODERS_DIR"]), dropin)
        self.assertEqual(Path(call["HF_HOME"]), self.home / "hf")

    def test_check_args_rejects_what_the_recipe_must_not_run(self):
        with self.assertRaisesRegex(motion.MotionError, "prompt"):
            motion.check_args("  ", "5.0", 1, motion.DEFAULT_MODEL, "cpu")
        with self.assertRaisesRegex(motion.MotionError, "duration"):
            motion.check_args("walks", "soon", 1, motion.DEFAULT_MODEL, "cpu")
        with self.assertRaisesRegex(motion.MotionError, "model"):
            motion.check_args("walks", "5.0", 1, "--output=x", "cpu")
        with self.assertRaisesRegex(motion.MotionError, "samples"):
            motion.check_args("walks", "5.0", 0, motion.DEFAULT_MODEL, "cpu")

    def test_a_newer_model_long_clips_and_one_length_per_sentence_pass(self):
        self.assertEqual(motion.check_args("walks. sits", "3, 90.5", 40, "Kimodo-SOMA-RP-v9", "cpu"), ("3.0 90.5", 40))


class Recipe(Env):
    def setUp(self):
        super().setUp()
        make_runtime(self.home)
        self.seed_dropin()
        self.project = self.root / "project"
        result = run_cli(["init", str(self.project), "--name", "T"], self.root, self.cli_env())
        self.assertEqual(result.returncode, 0, result.stderr)

    def run_recipe(self, *args):
        result = run_cli(["run", *args, "--json"], self.project, self.cli_env())
        payload = json.loads(result.stdout) if result.stdout.strip().startswith("{") else {}
        return result, payload

    def test_motion_becomes_recorded_npz_and_bvh(self):
        result, payload = self.run_recipe("motion-generate", "--set", "prompt=a person waves",
                                          "--set", "duration=2.5", "--set", "seed=7")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        asset_id = payload["asset"]["id"] if isinstance(payload.get("asset"), dict) else payload["asset"]
        folder = next((self.project / "assets").glob(f"{asset_id}*"))
        manifest = json.loads((folder / "asset.json").read_text(encoding="utf-8"))
        roles = {a["role"] for a in manifest["artifacts"]}
        self.assertIn("motion-npz", roles)
        self.assertIn("motion-bvh", roles)
        for artifact in manifest["artifacts"]:
            if artifact["role"].startswith("motion-"):
                self.assertTrue((self.project / artifact["path"]).is_file(), artifact["path"])
        checks = manifest["validation"]
        self.assertTrue(any(c["id"] == "MOTION-001" and c["status"] == "PASS" for c in checks))

    def test_motion_needs_a_prompt(self):
        result, _ = self.run_recipe("motion-generate")
        self.assertEqual(result.returncode, 6)
        self.assertIn("prompt", result.stderr + result.stdout)


class Cli(Env):
    def test_setup_list_reports_without_installing(self):
        result = run_cli(["motion-setup", "--list", "--json"], self.root, self.cli_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual([item["id"] for item in data["runtimes"]], ["kimodo", "motionbricks"])
        self.assertFalse(any(item["available"] for item in data["runtimes"]), data["runtimes"])
        self.assertEqual(Path(data["home"]), self.home)
        self.assertFalse((self.home / "envs").exists())


if __name__ == "__main__":
    unittest.main()
