"""A model is judged from every side: MESH-SIDES through eyeproof, flat models, the open look a rebuilt mesh leaves,
`look --views round`, the record of what was drawn, and what a verdict says about the sides nobody saw (0.33.0).

No renderer runs here: Blender and eyeproof are stand-ins that write the files the real ones write."""

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from helpers import ROOT, make_glb, make_png

sys.path.insert(0, str(ROOT / "src"))

from assetforge import cli, exporters, look, mcp, providers, recipes, review, runner, sides  # noqa: E402
from assetforge.glb import validate_glb  # noqa: E402
from assetforge.steps import blender_skills  # noqa: E402
from assetforge.store import Project  # noqa: E402

try:
    import PIL  # noqa: F401
    PIL_OK = True
except ImportError:
    PIL_OK = False

# Answers like eyeproof 1.1.0; FAKE_SAYS is the result, FAKE_LOG collects the calls.
FAKE = '''import json, os, sys
args = sys.argv[1:]
version = os.environ.get("FAKE_VERSION", "1.1.0")
if args == ["--version"]:
    print("eyeproof " + version); sys.exit(0)
if args[:1] != ["model"] or version == "1.0.0":
    print(json.dumps({"error": "invalid choice: 'model'"})); sys.exit(2)
if "--help" in args:
    sys.exit(0)
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
says = os.environ.get("FAKE_SAYS", "")
for given in [args[1]] + [args[n + 1] for n, word in enumerate(args) if word == "--reference"]:
    if not os.path.isfile(given):
        print(json.dumps({"error": "no such file: " + given})); sys.exit(2)
if says == "refuse":
    print(json.dumps({"error": "no triangles in it", "fix": "export a mesh"})); sys.exit(2)
if says == "garbage":
    print("Traceback"); sys.exit(0)
if says == "hang":
    import time; time.sleep(60)
with open(args[args.index("--out") + 1], "wb") as sheet:
    sheet.write(b"\\x89PNG stand-in")
print(says or json.dumps({"suspects_total": 0, "suspects": []}))
'''
SMEARED = json.dumps({"suspects_total": 2, "suspects": [
    {"kind": "open", "value": 0.12, "why": "here the camera sees the inside", "view": "yaw225"},
    {"kind": "smeared-paint", "what": "the colour hardly changes along one axis"}],
    "references": [{"picture": "x", "view": "front", "outline_overlap": 0.4, "best_view": "yaw45", "best_overlap": 0.83}]})


class Sides(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.fake = self.dir / "eyeproof.py"
        self.fake.write_text(FAKE, encoding="utf-8")
        self.log = self.dir / "calls.txt"
        self.env = {"ASSETFORGE_SIDES": "1", "EYEPROOF_EXE": str(self.fake), "FAKE_LOG": str(self.log), "FAKE_SAYS": ""}
        patched = mock.patch.dict(os.environ, self.env)
        patched.start()
        self.addCleanup(patched.stop)
        sides._measured.clear()
        self.project = Project.init(self.dir / "project", "Sides")

    def calls(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()] if self.log.is_file() else []

    def asset(self, open_look="THING-VISUAL"):
        asset = self.project.create_asset("thing", "mesh")
        glb = make_glb(asset.path("outputs", "thing.glb"))
        asset.add_artifact(glb, "mesh", "thing")
        asset.set_primary("mesh", glb)
        asset.manifest["validation"] = [{"artifact": "thing.glb", "id": open_look, "status": "NOT_TESTED", "detail": "open it"}]
        asset.manifest["status"] = "COMPLETE"
        asset.save()
        return asset, glb


def row(report, check=sides.CHECK):
    return next(item for item in report["checks"] if item["id"] == check)


class EyeproofTests(Sides):
    def test_without_the_command_the_check_is_open_and_names_it(self):
        glb = make_glb(self.dir / "a.glb")
        with mock.patch.dict(os.environ, {"FAKE_VERSION": "1.0.0"}):
            old = sides.check(None, glb)
        with mock.patch.dict(os.environ, {"EYEPROOF_EXE": str(self.dir / "gone.exe")}):
            gone = sides.check(None, glb)
        with mock.patch.dict(os.environ, {"EYEPROOF_EXE": ""}), mock.patch.object(providers.shutil, "which", return_value=None):
            absent = sides.check(None, glb)
        with mock.patch.dict(os.environ, {"ASSETFORGE_SIDES": "0"}):
            off = sides.check(None, glb)
        for found, words in ((old, "1.0.0 has no `model` command"), (gone, "no such file"), (absent, "not on PATH"), (off, "ASSETFORGE_SIDES")):
            self.assertEqual(found["status"], "NOT_TESTED")
            self.assertIn(words, found["detail"])
            self.assertIn("eyeproof model a.glb --out SHEET.png", found["detail"])
        self.assertEqual(self.calls(), [])

    def test_suspects_warn_with_the_view_to_open_and_none_passes(self):
        glb = make_glb(self.dir / "a.glb")
        good = sides.check(None, glb, sheet=self.dir / "good.png")
        self.assertEqual((good["status"], good["suspects_total"]), ("PASS", 0))
        self.assertTrue((self.dir / "good.png").is_file())
        with mock.patch.dict(os.environ, {"FAKE_SAYS": SMEARED}):
            bad = sides.check(None, glb, reference=make_glb(self.dir / "picture.bin"), front=-90)
        self.assertEqual((bad["status"], bad["suspects_total"]), ("WARNING", 2))
        self.assertEqual([item["kind"] for item in bad["suspects"]], ["open", "smeared-paint"])
        self.assertEqual(bad["suspects"][0]["view"], "back-left")
        self.assertIn("open the view back-left", bad["detail"])
        self.assertIn("hardly changes along one axis", bad["detail"])
        self.assertEqual(bad["shows"], {"view": "front-right", "overlap": 0.83})
        self.assertIn("--front=-90", self.calls()[-1])
        self.assertFalse([name for name in sides.VIEWS.values() if look.bad_view(name)], "a view `look` cannot draw")

    def test_paths_are_read_from_the_folder_the_caller_stands_in(self):
        make_glb(self.dir / "a.glb")
        make_png(self.dir / "picture.png")
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        os.chdir(self.dir)
        with mock.patch.dict(os.environ, {"EYEPROOF_EXE": "eyeproof.py"}):
            out = io.StringIO()
            with redirect_stdout(out):
                cli.main(["validate", "a.glb", "--reference", "picture.png", "--json"])
        os.chdir(before)
        found = row(json.loads(out.getvalue()))
        self.assertEqual(found["status"], "PASS", found["detail"])

    def test_a_run_that_fails_is_never_a_verdict(self):
        glb = make_glb(self.dir / "a.glb")
        for says, words in (("refuse", "no triangles in it"), ("garbage", "Traceback"), ("hang", "ran past 2 s")):
            with self.subTest(says), mock.patch.dict(os.environ, {"FAKE_SAYS": says, "ASSETFORGE_SIDES_TIMEOUT": "2"}):
                sides._measured.clear()
                found = sides.check(None, glb, sheet=self.dir / "none.png")
                self.assertEqual(found["status"], "NOT_TESTED")
                self.assertIn(words, found["detail"])
                self.assertFalse((self.dir / "none.png").exists())

    def test_collision_hulls_are_not_mistaken_for_the_model(self):
        found = sides.check(None, make_glb(self.dir / "a.glb", node_name="Crate-convcolonly"))
        self.assertEqual(found["status"], "NOT_TESTED")
        self.assertIn("collision hulls", found["detail"])


class RecordTests(Sides):
    def test_a_result_stands_until_the_mesh_or_the_tool_changes(self):
        asset, glb = self.asset()
        first = exporters.validate_asset(self.project, asset)
        self.assertEqual(row(first)["status"], "PASS")
        sheet = self.project.root / row(first)["sheet"]
        self.assertTrue(sheet.is_file())
        self.assertIn(row(first)["sheet"], [item["path"] for item in asset.manifest["artifacts"] if item["role"] == "preview"])
        again = exporters.validate_asset(self.project, self.project.asset(asset.id))
        self.assertEqual([item["id"] for item in again["checks"]].count(sides.CHECK), 1)
        self.assertEqual(len(self.calls()), 1, "measured twice")
        with mock.patch.dict(os.environ, {"FAKE_VERSION": "1.2.0", "FAKE_SAYS": SMEARED}):
            newer = exporters.validate_asset(self.project, self.project.asset(asset.id))
        self.assertEqual((row(newer)["status"], newer["status"]), ("WARNING", "WARNING"))
        make_glb(glb, node_name="Changed")
        self.assertEqual(row(exporters.validate_asset(self.project, self.project.asset(asset.id)))["status"], "PASS")
        self.assertEqual(len(self.calls()), 3)

    def test_an_image_to_3d_asset_is_compared_with_its_own_picture(self):
        asset, _ = self.asset()
        given = asset.add_input(make_glb(self.dir / "seen.png"), "image")["path"]
        self.assertIsNone(sides.picture_of(asset, None), "any other picture may be a texture")
        asset.manifest["source"] = {"recipe": "comfy-3d"}
        report = exporters.validate_asset(self.project, asset)
        self.assertEqual(row(report)["reference"], given)
        self.assertIn("--reference", self.calls()[-1])

    def test_open_looks_are_said_and_a_dry_run_writes_nothing(self):
        asset, _ = self.asset()
        plan = exporters.export(self.project, asset, "godot", dry_run=True)
        self.assertEqual(plan["open_looks"], ["THING-VISUAL"])
        self.assertFalse(asset.path("previews", "thing-sides.png").exists())
        out = io.StringIO()
        with mock.patch.object(Project, "find", return_value=self.project), redirect_stdout(out):
            self.assertEqual(cli.main(["validate", asset.id]), 0)
        self.assertIn("PASS, 1 look open: THING-VISUAL", out.getvalue())
        self.assertEqual(exporters.validate_asset(self.project, asset)["open_looks"], ["THING-VISUAL"])


class FlatTests(Sides):
    def test_a_card_is_a_warning_until_it_is_declared_one(self):
        card = make_glb(self.dir / "card.glb", depth=0)
        self.assertIn("no depth at all on its Z axis", row(validate_glb(card), "GLB-010")["detail"])
        self.assertEqual(row(validate_glb(card), "GLB-010")["status"], "WARNING")
        thin = validate_glb(make_glb(self.dir / "thin.glb", depth=0.01))
        self.assertIn("only 1.0% of its longest side", row(thin, "GLB-010")["detail"])
        self.assertEqual(row(validate_glb(make_glb(self.dir / "plank.glb", depth=0.03)), "GLB-010")["status"], "PASS")
        self.assertEqual(row(validate_glb(card, flat=True), "GLB-010")["status"], "PASS")

    def test_the_declaration_is_remembered_and_can_be_taken_back(self):
        asset, glb = self.asset()
        make_glb(glb, depth=0)
        self.assertEqual(row(exporters.validate_asset(self.project, asset), "GLB-010")["status"], "WARNING")
        exporters.validate_asset(self.project, asset, flat=True)
        later = exporters.validate_asset(self.project, self.project.asset(asset.id))
        self.assertEqual(row(later, "GLB-010")["status"], "PASS")
        self.assertIn("declared flat", row(later)["detail"])
        self.assertEqual(row(exporters.validate_asset(self.project, asset, flat=False), "GLB-010")["status"], "WARNING")


@unittest.skipUnless(PIL_OK, "Pillow draws the sheets")
class LookTests(Sides):
    def setUp(self):
        super().setUp()
        self.asked = []

        def render(provider, script, prefix, args, **_):
            given = dict(item[2:].split("=", 1) for item in args)
            self.asked.append(given)
            views = []
            for view in given["views"].split(","):
                name = f"view-{view.replace(':', '_')}.png"
                make_png(Path(given["out-dir"]) / name, (200, 200))
                views.append({"name": view, "file": name})
            return {"report": {"views": views, "animations": [], "engine": "eevee", "objects": 1, "materials": 1,
                               "dimensions": [1, 1, 1], "seconds": 0.1}}

        real = providers.get
        for target, name, value in ((look.adapters, "blender_script", render), (look.providers, "get", lambda provider, project=None:
                                    {"available": True, "path": "blender"} if provider == "blender" else real(provider, project))):
            patched = mock.patch.object(target, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def test_round_is_the_default_and_a_tile_never_shrinks(self):
        done = look.file(self.project, make_glb(self.dir / "a.glb"), self.dir / "out")
        self.assertEqual(self.asked[0]["views"], "front,45:4,90:4,135:4,back,225:4,270:4,315:4,top,bottom,wire")
        self.assertEqual([Path(item["path"]).name for item in done["pictures"]], ["a-views.png", "a-views-2.png"])
        self.assertIn("back-left, left, front-left, top, bottom", ", ".join(done["facts"]["views"]))
        self.assertEqual(look.unseen(done["facts"]["views"]), [])
        look.file(self.project, self.dir / "a.glb", self.dir / "out", views="q34,45:4,side,right")
        self.assertEqual(self.asked[-1]["views"], "q34,45:4,side", "one angle is drawn once")
        self.assertFalse((self.dir / "out" / "a-views-2.png").exists(), "a sheet of an earlier look stayed")

    def test_the_reference_lies_beside_its_side_and_the_others_say_so(self):
        done = look.file(self.project, make_glb(self.dir / "a.glb"), self.dir / "out", views="right,back,wire",
                         reference=make_png(self.dir / "seen.png"), reference_view="front-right")
        self.assertEqual(self.asked[0]["views"], "90:4,back,wire,45:4", "the side the picture shows is drawn too")
        beside, views = done["pictures"]
        self.assertIn("the reference beside front-right", beside["what"])
        self.assertIn("back - not in the reference", views["what"])
        self.assertNotIn("right - not in the reference", views["what"].replace("front-right", ""))
        self.assertNotIn("wire - not", views["what"])

    def test_a_verdict_says_which_sides_nobody_saw(self):
        asset, glb = self.asset()
        asset.add_artifact(make_glb(asset.path("inputs", "raw.glb"), node_name="Raw"), "mesh", "source")  # replaced, so never drawn
        blind = review.record(self.project, asset, "pass", "me", "looks fine")
        self.assertEqual(blind["warnings"], ["no look on record for thing.glb"])
        self.assertEqual(row(blind["report"], "THING-VISUAL")["status"], "PASS", "a warning never refuses a verdict")
        look.asset(self.project, self.project.asset(asset.id), views="q34,front,side,back,top")
        part = review.record(self.project, self.project.asset(asset.id), "pass", "me", "still fine", ["THING-VISUAL"])
        self.assertEqual(part["warnings"], ["thing.glb: views not looked at: back-right, back-left, left, front-left, bottom"])
        look.asset(self.project, self.project.asset(asset.id), views="round")
        seen = self.project.asset(asset.id)
        self.assertEqual(review.record(self.project, seen, "pass", "me", "every side", ["THING-VISUAL"])["warnings"], [])
        self.assertIn("bottom", next(iter(seen.manifest["reviews"][-1]["looked"].values())))
        make_glb(glb, node_name="Changed")
        gaps = review.record(self.project, self.project.asset(asset.id), "pass", "me", "after an edit")["warnings"]
        self.assertIn("changed since the look", gaps[0])

    def test_the_picture_of_an_image_to_3d_asset_is_laid_beside_the_side_it_fits(self):
        asset, _ = self.asset()
        asset.add_input(make_png(self.dir / "seen.png"), "image")
        asset.manifest["source"] = {"recipe": "comfy-3d"}
        with mock.patch.dict(os.environ, {"FAKE_SAYS": SMEARED}):
            exporters.validate_asset(self.project, asset)
        done = look.asset(self.project, asset)
        shown = next(item for item in done["looked"] if item["kind"] == "mesh")
        self.assertIn("the reference beside front-right", shown["pictures"][0]["what"])
        self.assertIn("open the view back-left", shown["facts"]["suspected"])


class RunTests(Sides):
    def test_a_rebuilt_mesh_waits_for_a_look(self):
        """mesh-gameready with the Blender call replaced by a copy: the run itself leaves the judgement open."""
        real = providers.get

        def collapse(provider, source, target, *_, **__):
            shutil.copy2(source, target)
            return {"report": {}}

        def get(name, project=None):
            return {"id": name, "available": True, "path": "blender", "version": "5.3"} if name == "blender" else real(name, project)

        source = make_glb(self.dir / "axe.glb")
        recipe = recipes.get("mesh-gameready", self.project)
        with mock.patch.object(providers, "get", get), mock.patch("assetforge.adapters.blender_gameready", collapse):
            _, asset, _ = runner.execute(self.project, recipe, {"mesh": source}, recipes.resolve_params(recipe, {}))
        waiting = review.open_checks(asset)
        self.assertEqual([item["id"] for item in waiting], ["MESH-VISUAL"])
        self.assertIn("assetforge look", waiting[0]["detail"])
        self.assertEqual(row({"checks": asset.manifest["validation"]})["status"], "PASS")
        self.assertEqual(len(self.calls()), 1)
        recipe = recipes.get("glb-inspect", self.project)
        _, asset, _ = runner.execute(self.project, recipe, {"mesh": source}, recipes.resolve_params(recipe, {}))
        self.assertEqual(review.open_checks(asset), [], "nothing was changed, so nothing waits")

    def test_qa_sheets_show_every_side_and_the_materials(self):
        script = self.dir / "review_shots.py"
        script.write_text('"front" "back" "right" "left" "top" "bottom" "three_quarter" --views "material"', encoding="utf-8")
        views, modes = blender_skills.review_sheets(script, {"objects": {"A": {"materials": 0}, "B": {"materials": 2}}})
        self.assertEqual(views[:4], ["--views", "front", "right", "back"])
        self.assertEqual(modes, ["random", "wire", "material"])
        self.assertEqual(blender_skills.review_sheets(script, {"objects": {"A": {"materials": 0}}})[1], ["random", "wire"])
        script.write_text("an older script", encoding="utf-8")
        self.assertEqual(blender_skills.review_sheets(script, {"objects": {"A": {}}}), ([], ["random", "wire"]))


class McpTests(unittest.TestCase):
    def test_the_tools_pass_the_new_arguments_on(self):
        with mock.patch.object(mcp, "_with_project", side_effect=lambda a, argv, **_: {"argv": argv}):
            shown = mcp.tool_look({"target": "a.glb", "views": "round", "reference": "p.png", "reference_view": "back"})["argv"]
            checked = mcp.tool_validate({"asset": "a.glb", "reference": "p.png", "front": -90, "flat": False})["argv"]
        parser = cli.build_parser()
        self.assertEqual(parser.parse_args(shown).reference_view, "back")
        found = parser.parse_args(checked)
        self.assertEqual((found.reference, found.front, found.flat), ("p.png", -90.0, False))
        self.assertIsNone(parser.parse_args(["validate", "a.glb"]).flat)


if __name__ == "__main__":
    unittest.main()
