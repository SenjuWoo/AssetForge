import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT

sys.path.insert(0, str(ROOT / "src"))

from assetforge import blenderskills, cli, providers  # noqa: E402
from assetforge.store import Project  # noqa: E402


def make_skills(tmp: Path) -> Path:
    root = tmp / "blender-skills"
    skills = root / "skills"
    for name, version in (("blender-core", "1.2.0"), ("blender-asset-qa", "1.2.0"), ("blender-pbr-materials", "1.2.0")):
        folder = skills / name
        (folder / "scripts").mkdir(parents=True)
        (folder / "SKILL.md").write_text(
            "---\n"
            f"name: {name}\n"
            f"description: Test skill {name}\n"
            "license: MIT\n"
            "metadata:\n"
            f"  version: {version}\n"
            "---\n\n# Test\n",
            encoding="utf-8",
        )
        (folder / "scripts" / "run.py").write_text("print('ok')\n", encoding="utf-8")
    (root / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    return root


class BlenderSkillsTests(unittest.TestCase):
    def test_catalog_accepts_checkout_and_installed_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_skills(Path(tmp))
            for candidate in (root, root / "skills"):
                with mock.patch.dict(os.environ, {"BLENDER_SKILLS_ROOT": str(candidate)}):
                    found, reason = blenderskills.locate()
                self.assertEqual(reason, "")
                self.assertEqual(found[1], (root / "skills").resolve())
                items = blenderskills.catalog(found[1])
                self.assertEqual(len(items), 3)
                self.assertEqual(items[0]["name"], "blender-asset-qa")
                self.assertEqual(items[0]["version"], "1.2.0")
                self.assertTrue(items[0]["skill_md"].endswith("SKILL.md"))

    def test_routes_resolve_on_the_1x_and_the_2x_skill_set(self):
        def items(*names):
            return [{"name": name} for name in names]

        # 2.x folded texturing into pbr-materials, time-of-day into weather-fx and
        # workflow-recipes into pipeline-automation, and added three skills.
        two = items("blender-pbr-materials", "blender-weather-fx", "blender-lighting-lookdev",
                    "blender-pipeline-automation", "blender-camera-framing", "blender-compositing",
                    "blender-gaussian-splats", "blender-rendering")
        def first(route, skills):
            return [item["name"] for item in blenderskills.route(route, skills)]

        self.assertEqual(first("texturing", two), ["blender-pbr-materials"])
        self.assertEqual(first("recipes", two), ["blender-pipeline-automation"])
        self.assertEqual(first("lighting", two), ["blender-lighting-lookdev", "blender-weather-fx"])
        self.assertEqual(first("camera", two), ["blender-camera-framing"])
        self.assertEqual(first("compositing", two), ["blender-compositing"])
        self.assertEqual(first("splats", two), ["blender-gaussian-splats"])
        one = items("blender-texturing", "blender-pbr-materials", "blender-time-of-day",
                    "blender-workflow-recipes", "blender-pipeline-automation")
        self.assertEqual(first("recipes", one)[0], "blender-workflow-recipes")
        self.assertIn("blender-texturing", first("texturing", one))
        self.assertEqual(first("weather", one), ["blender-time-of-day"])
        for name in blenderskills.ROUTES:
            if name not in ("camera", "compositing", "splats"):
                continue
            self.assertEqual(first(name, one), [], name)

    def test_project_relative_integration_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_skills(Path(tmp))
            project = Project.init(Path(tmp) / "project", "Relative")
            project.data["integrations"] = {"blender_skills": "../blender-skills"}
            project.save()
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("BLENDER_SKILLS_ROOT", None)
                found, reason = blenderskills.locate(project)
            self.assertEqual(reason, "")
            self.assertEqual(found[1], (root / "skills").resolve())

    def test_a_checkout_in_a_declared_tool_root_is_found(self):
        # A plain clone beside other tools must be found without a variable,
        # the same way comfy-kit and img2threejs are.
        with tempfile.TemporaryDirectory() as tmp:
            tools = Path(tmp) / "tools"
            tools.mkdir()
            root = make_skills(tools)
            home = Path(tmp) / "home"
            home.mkdir()
            env = {"ASSETFORGE_ROOTS": str(tools)}
            with mock.patch.dict(os.environ, env), mock.patch.object(Path, "home", return_value=home):
                os.environ.pop("BLENDER_SKILLS_ROOT", None)
                found, reason = blenderskills.locate()
            self.assertEqual(reason, "")
            self.assertEqual(found[1], (root / "skills").resolve())

    def test_release_version_comes_from_the_plugin_manifest(self):
        # Upstream 1.3.0 bumped .claude-plugin/plugin.json but left the
        # per-skill metadata at 1.2.0; the release is what we tested.
        with tempfile.TemporaryDirectory() as tmp:
            root = make_skills(Path(tmp))
            (root / ".claude-plugin").mkdir()
            (root / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "x", "version": "1.3.0"}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"BLENDER_SKILLS_ROOT": str(root)}):
                provider = providers.get("blender-skills")
            self.assertEqual(provider["version"], "1.3.0")
            self.assertEqual(provider["details"]["skill_version"], "1.2.0")

    def test_route_materials(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_skills(Path(tmp))
            with mock.patch.dict(os.environ, {"BLENDER_SKILLS_ROOT": str(root)}):
                provider = providers.get("blender-skills")
            self.assertTrue(provider["available"])
            self.assertEqual(provider["details"]["skills"], 3)
            items = blenderskills.catalog(Path(provider["details"]["skills_dir"]))
            names = [item["name"] for item in blenderskills.route("materials", items)]
            self.assertEqual(names, ["blender-pbr-materials"])

    def test_invalid_explicit_root_is_reported(self):
        with mock.patch.dict(os.environ, {"BLENDER_SKILLS_ROOT": os.path.join(tempfile.gettempdir(), "missing-blender-skills")}):
            provider = providers.get("blender-skills")
        self.assertFalse(provider["available"])
        self.assertIn("BLENDER_SKILLS_ROOT", provider["reason"])

    def test_cli_lists_and_routes_with_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_skills(Path(tmp))
            with mock.patch.dict(os.environ, {"BLENDER_SKILLS_ROOT": str(root)}):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    code = cli.main(["blender-skills", "--json"])
            self.assertEqual(code, 0)
            payload = json.loads(output.getvalue())
            self.assertTrue(payload["provider"]["available"])
            self.assertEqual(len(payload["skills"]), 3)
            self.assertIn("materials", payload["routes"])

    def test_cli_absent_returns_provider_exit(self):
        with mock.patch.dict(os.environ, {"BLENDER_SKILLS_ROOT": os.path.join(tempfile.gettempdir(), "missing-blender-skills")}):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = cli.main(["blender-skills", "--json"])
        self.assertEqual(code, 4)
        payload = json.loads(output.getvalue())
        self.assertFalse(payload["provider"]["available"])
        self.assertEqual(payload["skills"], [])


class ExecEnvironmentTests(unittest.TestCase):
    def test_git_bash_path_unmangling_is_switched_off(self):
        # blender-skills 1.3.5+ rewrites "/name" arguments when MSYSTEM is set,
        # undoing Git Bash path conversion. AssetForge starts the runner from a
        # native argument list, so nothing was converted; MSYSTEM inherited from a
        # Git Bash shell must not rewrite an argument that starts with "/".
        from assetforge import adapters
        with tempfile.TemporaryDirectory() as tmp:
            skills = Path(tmp) / "skills"
            runner = skills / "blender-core" / "scripts" / "run_in_blender.py"
            runner.parent.mkdir(parents=True)
            runner.write_text("", encoding="utf-8")
            script = Path(tmp) / "x.py"
            script.write_text("", encoding="utf-8")
            seen = {}

            def fake_run(command, **kwargs):
                seen.update(kwargs)
                return {"returncode": 0, "stdout": '{"ok": true}', "stderr": ""}

            with mock.patch.dict(os.environ, {"MSYSTEM": "UCRT64"}),                  mock.patch("assetforge.adapters.run", side_effect=fake_run):
                adapters.blender_skills_exec({"details": {"skills_dir": str(skills)}}, {"path": "blender"}, script, ["/Root"])
            self.assertEqual(seen["env"]["MSYSTEM"], "")
            self.assertEqual(seen["env"]["BLENDER_EXE"], "blender")


if __name__ == "__main__":
    unittest.main()
