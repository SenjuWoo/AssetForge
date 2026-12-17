"""glb-web (gltfpack): pure verdicts and parsing, then live packs when gltfpack is installed."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from helpers import ROOT, run_cli  # noqa: E402

from assetforge import providers, recipes, runner  # noqa: E402
from assetforge.steps import webpack  # noqa: E402
from assetforge.store import Project  # noqa: E402

INSPECT = """
 OVERVIEW
 ────────────────────────────────────────────
key,value
version,2.0
generator,gltfpack 1.3




 MESHES
 ────────────────────────────────────────────
#,name,mode,meshPrimitives,glPrimitives,vertices,indices,attributes,instances,size
0,,TRIANGLES,1,1,3,u16,"NORMAL:i8_norm, POSITION:u16",2,45
1,,TRIANGLES,1,4,6,u16,"NORMAL:i8_norm, POSITION:u16",1,33
2,,LINES,1,9,10,u16,"POSITION:u16",1,20




 MATERIALS
 ────────────────────────────────────────────
#,name,instances,textures,alphaMode,doubleSided
0,Textured,1,baseColorTexture,OPAQUE,
"""

SOURCE = {"nodes": [{"name": "Panel"}, {"name": "Frame"}], "materials": [{"name": "Wood"}],
          "images": [{"mimeType": "image/png"}]}


def packed(**extra):
    doc = {"nodes": [{}, {"name": "Panel"}, {"name": "Frame"}], "materials": [{"name": "Wood"}],
           "images": [{"mimeType": "image/ktx2"}],
           "extensionsRequired": ["KHR_mesh_quantization", "EXT_meshopt_compression", "KHR_texture_basisu"]}
    doc.update(extra)
    return doc


def verdict(out_doc=None, decode=None, textures="ktx2", simplify=1.0, out_bytes=500):
    checks = webpack.web_verdict(textures=textures, simplify=simplify, source_bytes=1000, out_bytes=out_bytes,
                                 source_doc=SOURCE, out_doc=out_doc or packed(),
                                 decode=decode if decode is not None else {"ok": True, "source_triangles": 6,
                                                                           "out_triangles": 6})
    return {c["id"]: c for c in checks}


class Parsing(unittest.TestCase):
    def test_sections_and_drawn_triangles(self):
        sections = webpack.parse_inspect(INSPECT)
        self.assertEqual(set(sections), {"overview", "meshes", "materials"})
        self.assertEqual(sections["materials"][0]["name"], "Textured")
        # 1 x 2 instances + 4 x 1; the LINES mesh draws no triangles
        self.assertEqual(webpack.drawn_triangles(sections), 6)
        self.assertIsNone(webpack.drawn_triangles({}))

    def test_loader_note_names_every_required_extension(self):
        note = webpack.loader_note("crate-web.glb", ["EXT_meshopt_compression", "KHR_texture_basisu"])
        self.assertIn("setMeshoptDecoder", note)
        self.assertIn("KTX2Loader", note)
        self.assertIn("crate-web.glb", note)


class Verdicts(unittest.TestCase):
    def test_a_good_pack_passes_and_keeps_render_and_validator_honest(self):
        checks = verdict()
        for key in ("WEB-PACK", "WEB-DECODE", "WEB-EXT", "WEB-TEXTURES"):
            self.assertEqual(checks[key]["status"], "PASS", checks[key]["detail"])
        self.assertEqual(checks["WEB-RENDER"]["status"], "NOT_TESTED")
        self.assertEqual(checks["GLB-014"]["status"], "NOT_TESTED")
        self.assertIn("setKTX2Loader", checks["WEB-EXT"]["detail"])

    def test_lost_triangles_or_names_fail_decode(self):
        self.assertEqual(verdict(decode={"ok": True, "source_triangles": 6, "out_triangles": 5})["WEB-DECODE"]["status"], "FAIL")
        lost = verdict(out_doc=packed(nodes=[{"name": "Panel"}]))["WEB-DECODE"]
        self.assertEqual(lost["status"], "FAIL")
        self.assertIn("Frame", lost["detail"])
        # simplify below 1 may drop triangles on purpose
        self.assertEqual(verdict(simplify=0.5, decode={"ok": True, "source_triangles": 6, "out_triangles": 3})["WEB-DECODE"]["status"], "PASS")

    def test_unreadable_or_unchecked_decode(self):
        self.assertEqual(verdict(decode={"ok": False, "error": "boom"})["WEB-DECODE"]["status"], "FAIL")
        checks = webpack.web_verdict(textures="ktx2", simplify=1.0, source_bytes=1000, out_bytes=500, source_doc=SOURCE,
                                     out_doc=packed(), decode=None)
        self.assertEqual({c["id"]: c["status"] for c in checks}["WEB-DECODE"], "NOT_TESTED")

    def test_textures_size_and_unknown_extensions(self):
        self.assertEqual(verdict(textures="webp")["WEB-TEXTURES"]["status"], "FAIL")
        self.assertEqual(verdict(textures="keep")["WEB-TEXTURES"]["status"], "PASS")
        self.assertEqual(verdict(out_bytes=1500)["WEB-PACK"]["status"], "WARNING")
        odd = verdict(out_doc=packed(extensionsRequired=["EXT_mesh_gpu_instancing_x"]))["WEB-EXT"]
        self.assertEqual(odd["status"], "WARNING")


class Live(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.project = Project.init(self.root / "project", "Web Pack Test")

    def tearDown(self):
        self.tmp.cleanup()

    def need(self, provider_id):
        item = providers.get(provider_id, self.project)
        if not item.get("available"):
            self.skipTest(f"{provider_id} not installed: {item.get('reason')}")

    def test_sword_packs_smaller_and_decodes_with_every_triangle(self):
        self.need("gltfpack")
        self.need("gltf-transform")
        sword = ROOT / "examples" / "assets" / "enchanted-fire-sword.glb"
        before = sword.read_bytes()
        recipe = recipes.get("glb-web", self.project)
        job, asset, ctx = runner.execute(self.project, recipe, {"mesh": sword}, recipes.resolve_params(recipe, {}))
        self.assertEqual(job.data["status"], "SUCCEEDED", job.data.get("error"))
        checks = {c["id"]: c for c in asset.manifest["validation"] if c["id"].startswith("WEB")}
        for key in ("WEB-PACK", "WEB-DECODE", "WEB-EXT", "WEB-TEXTURES"):
            self.assertEqual(checks[key]["status"], "PASS", checks[key]["detail"])
        self.assertLess(ctx.outputs["web"]["bytes"], len(before) // 2)
        self.assertEqual(sword.read_bytes(), before)
        self.assertTrue((asset.folder / "outputs" / "LOADER.md").is_file())

    def test_textures_become_ktx2_or_webp(self):
        self.need("gltfpack")
        scene = ROOT / "examples" / "assets" / "textured-scene.glb"
        recipe = recipes.get("glb-web", self.project)
        for mode, mime in (("ktx2", "image/ktx2"), ("webp", "image/webp")):
            job, asset, _ = runner.execute(self.project, recipe, {"mesh": scene},
                                           recipes.resolve_params(recipe, {"textures": mode}))
            checks = {c["id"]: c for c in asset.manifest["validation"]}
            self.assertEqual(checks["WEB-TEXTURES"]["status"], "PASS", checks["WEB-TEXTURES"]["detail"])
            self.assertIn(mime, checks["WEB-TEXTURES"]["detail"])

    def test_missing_gltfpack_exits_4_naming_the_setup_command(self):
        scene = ROOT / "examples" / "assets" / "textured-scene.glb"
        done = run_cli(["run", "glb-web", "--input", str(scene), "--json"], cwd=self.root / "project",
                       env={"GLTFPACK_EXE": str(self.root / "missing" / "gltfpack.exe")})
        self.assertEqual(done.returncode, 4, done.stdout[-1500:])
        self.assertIn("GLTFPACK_EXE", done.stdout)
        self.assertIn("tool-setup gltfpack", done.stdout)


if __name__ == "__main__":
    unittest.main()
