"""The character adapter contract without Blender, model downloads or GPU work."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT, make_png
from test_rig_materials_probe import skinned_doc, write_glb

sys.path.insert(0, str(ROOT / "src"))

from assetforge import providers, recipes, runner  # noqa: E402
from assetforge.steps import charbaby  # noqa: E402
from assetforge.store import Project  # noqa: E402


class CharacterRecipe(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = Project.init(self.root / "project")
        self.recipe = recipes.get("character-generate", self.project)
        self.params = recipes.resolve_params(self.recipe)
        self.inputs = {"front": make_png(self.root / "front.png"), "profile": make_png(self.root / "side.png")}

    def test_detection_never_overrides_an_explicit_root(self):
        root = self.root / "charbaby"
        exe = ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
        for name in ("src/charbaby/pipeline.py", "blender/build_base_hd.py", exe):
            (root / name).parent.mkdir(parents=True)
            (root / name).touch()
        (root / "pyproject.toml").write_text('[project]\nversion = "0.1.0"', encoding="utf-8")
        with mock.patch.object(providers, "_repo_tools_dir", return_value=self.root), \
                mock.patch.dict(os.environ, {"CHARBABY_ROOT": str(root / "missing")}):
            self.assertFalse(providers._detect_charbaby(None)[0]["available"])
            os.environ["CHARBABY_ROOT"] = str(root)
            info = providers._detect_charbaby(None)[0]
            self.assertTrue(info["available"])
            self.assertEqual(info["details"]["upstream"], providers.CHARBABY_UPSTREAM)
            self.assertEqual(info["details"]["pinned_commit"], providers.CHARBABY_PIN)
            self.assertFalse(info["details"]["pin_matches"])
            with mock.patch.object(providers.blenderskills, "revision", return_value=providers.CHARBABY_PIN):
                info = providers._detect_charbaby(None)[0]
            self.assertTrue(info["details"]["pin_matches"])
            (root / exe).unlink()
            self.assertFalse(providers._detect_charbaby(None)[0]["available"])

    def test_plan_and_preflight(self):
        self.assertEqual(self.params["budget"], "character")
        self.assertTrue(self.params["body_fit"])
        self.assertEqual(set(runner.needs(self.recipe, self.params)[0]), {"charbaby", "blender"})
        with self.assertRaises(recipes.RecipeError):
            runner.execute(self.project, self.recipe, self.inputs, dict(self.params, timeout=-1))
        with self.assertRaises(recipes.RecipeError):
            runner.execute(self.project, self.recipe, {"profile": self.inputs["profile"]}, self.params)

    def _execute(self, mode):
        def worker(argv, **kwargs):
            self.assertTrue(kwargs["isolate_python"] and kwargs["end_tree"])
            self.assertEqual(kwargs["cwd"], self.root)
            config = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
            self.assertEqual(set(config["refs"]), set(self.inputs))
            for path in config["refs"].values():
                self.assertTrue(Path(path).is_relative_to(self.project.root))
            work = Path(config["work"])
            doc, binary = skinned_doc()
            doc["meshes"][0]["extras"] = {"targetNames": ["Blink"]}
            doc["meshes"][0]["primitives"][0]["targets"] = [{"POSITION": 0}]
            glb = write_glb(work / "master.glb", doc, binary)
            blend = work / "master.blend"
            blend.write_bytes(b"blend")
            report = {"glb": str(glb), "blend": str(blend), "warnings": ["Partial silhouette"],
                      "body_fit": {"status": "partial"}, "metrics": {}}
            if mode == "escape":
                report["glb"] = str(write_glb(self.root / "outside.glb", doc, binary))
            (work / "result.json").write_text(json.dumps(report), encoding="utf-8")
            return {"returncode": 0, "timed_out": mode == "timeout", "stdout": "worker output", "stderr": ""}

        def collapse(provider, source, target, *args, **kwargs):
            if mode == "loss":
                write_glb(target, *skinned_doc())
            else:
                shutil.copyfile(source, target)
            return {"report": {}}

        fake = {"available": True, "path": str(self.root), "details": {"python": sys.executable}}
        with mock.patch.object(providers, "get", return_value=fake), \
                mock.patch.object(providers, "tool_versions", return_value={}), \
                mock.patch.object(charbaby, "run", side_effect=worker), \
                mock.patch.object(charbaby.audio, "gpu_lock"), \
                mock.patch.object(runner.official, "available", return_value=False), \
                mock.patch.object(runner.adapters, "blender_gameready", side_effect=collapse):
            return runner.execute(self.project, self.recipe, self.inputs, self.params)

    def test_preserves_master_and_reports_fit_separately_from_controls(self):
        job, asset, ctx = self._execute("ok")
        self.assertEqual(job.data["status"], "SUCCEEDED")
        self.assertTrue(asset.manifest["primary"]["mesh"].endswith("master-gameready.glb"))
        self.assertTrue(any(a["label"] == "master" for a in asset.manifest["artifacts"] if a["role"] == "blend"))
        checks = {c["id"]: c["status"] for c in ctx.validation}
        self.assertEqual(checks["CHARACTER-001"], "WARNING")
        self.assertEqual(checks["CHARACTER-002"], "PASS")
        self.assertEqual(checks["CHARACTER-VISUAL"], "NOT_TESTED")

    def test_missing_morph_fails_even_when_skeleton_remains(self):
        with self.assertRaisesRegex(runner.ValidationFailed, "Blink"):
            self._execute("loss")

    def test_rejects_external_output(self):
        with self.assertRaisesRegex(runner.RunFailed, "work directory"):
            self._execute("escape")

    def test_timeout_keeps_worker_log(self):
        with self.assertRaisesRegex(runner.RunFailed, "timed out"):
            self._execute("timeout")
        self.assertIn("worker output", next(self.project.root.rglob("worker.log")).read_text(encoding="utf-8"))
