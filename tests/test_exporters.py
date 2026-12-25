import json
import math
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

from helpers import ROOT, make_glb, make_png

sys.path.insert(0, str(ROOT / "src"))

from assetforge import exporters, official, texture  # noqa: E402
from assetforge.glb import _parse, validate_glb  # noqa: E402
from assetforge.store import Project  # noqa: E402
from assetforge.util import sha256_file  # noqa: E402

try:
    import jsonschema
except ImportError:
    jsonschema = None


def complete(asset):
    """Hand-built assets start INCOMPLETE; a finished run marks them COMPLETE."""
    asset.manifest["status"] = "COMPLETE"
    asset.save()
    return asset


class ExporterTests(unittest.TestCase):
    def _asset(self, tmp: Path):
        project = Project.init(tmp / "project", "Export Test")
        asset = project.create_asset("Triangle", "glb-inspect", {})
        glb = make_glb(tmp / "triangle.glb")
        record = asset.add_input(glb, "mesh")
        inside = project.root / record["path"]
        asset.add_artifact(inside, "mesh", "source")
        asset.set_primary("mesh", inside)
        return project, complete(asset)

    def test_export_excludes_review_previews_from_textures(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, asset = self._asset(Path(tmp))
            preview = make_png(asset.path("previews", "qa-review.png"))
            asset.add_artifact(preview, "preview", "qa-review")
            result = exporters.export(project, asset, "generic")
            names = [Path(item["path"]).name for item in result["files"]]
            self.assertNotIn("qa-review.png", names)
            self.assertFalse(any(item["path"].startswith("textures/") for item in result["files"]))

    def test_validate_asset(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, asset = self._asset(Path(tmp))
            report = exporters.validate_asset(project, asset)
            self.assertEqual(report["status"], "PASS")
            self.assertGreater(report["summary"]["PASS"], 0)

    def test_export_generic_and_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, asset = self._asset(Path(tmp))
            result = exporters.export(project, asset, "generic")
            out = Path(result["out_dir"])
            self.assertTrue((out / "export.json").exists())
            self.assertTrue((out / "IMPORT.md").exists())
            self.assertTrue(any(item["path"].endswith(".glb") for item in result["files"]))
            record = json.loads((out / "export.json").read_text(encoding="utf-8"))
            self.assertEqual(record["engine_import"], "NOT_TESTED")
            if jsonschema:
                schema = json.loads((ROOT / "schemas" / "export.schema.json").read_text(encoding="utf-8"))
                jsonschema.validate(record, schema)
            reloaded = project.asset(asset.id)
            self.assertEqual(reloaded.manifest["exports"][0]["target"], "generic")

    def _texture_asset(self, tmp: Path):
        project = Project.init(tmp / "texture-project", "Texture Export Test")
        asset = project.create_asset("Texture", "texture-pack", {})
        png = make_png(tmp / "orm.png")
        record = asset.add_input(png, "image")
        inside = project.root / record["path"]
        asset.add_artifact(inside, "texture", "orm")
        asset.set_primary("image", inside)
        return project, complete(asset)

    def test_texture_only_export_for_three_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, asset = self._texture_asset(Path(tmp))
            for target in ("generic", "godot", "roblox"):
                result = exporters.export(project, asset, target)
                self.assertEqual(result["kind"], "texture")
                self.assertFalse(any(item["path"].endswith(".glb") for item in result["files"]))
                self.assertTrue(any(item["path"].endswith(".png") for item in result["files"]))
                out = Path(result["out_dir"])
                record = json.loads((out / "export.json").read_text(encoding="utf-8"))
                self.assertEqual(record["kind"], "texture")
                self.assertEqual(record["engine_import"], "NOT_TESTED")
                notes = (out / "IMPORT.md").read_text(encoding="utf-8")
                expected = {"roblox": "no mesh", "godot": "no `.glb`", "generic": "linear data"}[target]
                self.assertIn(expected, notes.lower())
                if jsonschema:
                    schema = json.loads((ROOT / "schemas" / "export.schema.json").read_text(encoding="utf-8"))
                    jsonschema.validate(record, schema)

    def test_dry_run_writes_no_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            project, asset = self._asset(Path(tmp))
            before = sha256_file(asset.manifest_path)
            result = exporters.export(project, asset, "godot", dry_run=True)
            self.assertIn(result["status"], ("PASS", "WARNING"))
            self.assertFalse((asset.folder / "exports" / "godot").exists())
            # Nothing at all is written: not the manifest, not a validation report.
            self.assertEqual(sha256_file(asset.manifest_path), before)
            self.assertFalse(asset.path("outputs", "validation.json").exists())

    def test_asset_without_mesh_cannot_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.init(Path(tmp) / "project")
            asset = project.create_asset("Empty")
            with self.assertRaises(exporters.ExportError):
                exporters.export(project, asset, "generic")

    def test_unknown_profile(self):
        with self.assertRaises(exporters.ExportError):
            exporters.load_profile("nope")

    def test_budget_states(self):
        checks = []
        exporters._budget(checks, "triangles", 10, 100)
        exporters._budget(checks, "triangles", 200, 100)
        exporters._budget(checks, "vertices", 5, 0)
        self.assertEqual([item["status"] for item in checks], ["PASS", "FAIL", "NOT_TESTED"])

    def test_primary_deliverable_is_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.init(Path(tmp) / "project")
            asset = project.create_asset("Pick")
            source = make_glb(asset.path("outputs", "source.glb"), node_name="Source")
            optimized = make_glb(asset.path("outputs", "optimized.glb"), node_name="Optimized-Deliverable")
            # Deliberately reversed order: primary must win, not the last record.
            asset.add_artifact(optimized, "mesh", "optimized")
            asset.add_artifact(source, "mesh", "source")
            asset.set_primary("mesh", optimized)
            complete(asset)
            result = exporters.export(project, asset, "generic")
            exported = Path(result["out_dir"]) / f"{asset.id}.glb"
            self.assertEqual(sha256_file(exported), sha256_file(optimized))
            check = [item for item in result["checks"] if item["id"] == "PRIMARY-001"][0]
            self.assertEqual(check["status"], "PASS")

    def test_artifact_path_escape_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.init(Path(tmp) / "project")
            asset = project.create_asset("Escape")
            outside = make_glb(Path(tmp) / "outside.glb")
            asset.manifest["artifacts"].append({
                "path": "../outside.glb",
                "role": "mesh",
                "media_type": "model/gltf-binary",
                "bytes": outside.stat().st_size,
                "sha256": sha256_file(outside),
            })
            asset.save()
            report = exporters.validate_asset(project, asset)
            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any(item["id"] == "ASSET-002" for item in report["checks"]))
            with self.assertRaises(exporters.ExportError):
                exporters.export(project, asset, "generic")

    def test_absolute_and_missing_artifacts_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.init(Path(tmp) / "project")
            asset = project.create_asset("BadPaths")
            outside = make_glb(Path(tmp) / "outside.glb")
            for value in (str(outside), "assets/does-not-exist.glb"):
                with self.subTest(value=value):
                    asset.manifest["artifacts"] = [{"path": value, "role": "mesh", "media_type": "model/gltf-binary"}]
                    asset.manifest["primary"] = {"mesh": value}
                    asset.save()
                    report = exporters.validate_asset(project, asset)
                    self.assertEqual(report["status"], "FAIL")
                    self.assertTrue(any(item["id"] in ("ASSET-002", "ASSET-001") for item in report["checks"]))

    def test_symlink_escape_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.init(Path(tmp) / "project")
            asset = project.create_asset("LinkEscape")
            outside = make_glb(Path(tmp) / "outside.glb")
            link = project.root / "link.glb"
            try:
                link.symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest("this platform does not allow symlink creation")
            asset.manifest["artifacts"] = [{"path": "link.glb", "role": "mesh", "media_type": "model/gltf-binary"}]
            asset.manifest["primary"] = {"mesh": "link.glb"}
            asset.save()
            report = exporters.validate_asset(project, asset)
            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any(item["id"] == "ASSET-002" for item in report["checks"]))
            with self.assertRaises(exporters.ExportError):
                exporters.export(project, asset, "generic")

    def test_validation_failure_blocks_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.init(Path(tmp) / "project")
            asset = project.create_asset("Blocked")
            good = make_glb(asset.path("outputs", "good.glb"))
            outside = make_glb(Path(tmp) / "outside.glb")
            asset.add_artifact(good, "mesh", "source")
            asset.set_primary("mesh", good)
            asset.manifest["artifacts"].append({
                "path": str(outside),
                "role": "mesh",
                "media_type": "model/gltf-binary",
                "bytes": outside.stat().st_size,
                "sha256": sha256_file(outside),
            })
            asset.save()
            with self.assertRaises(exporters.ExportError) as caught:
                exporters.export(project, asset, "generic")
            self.assertIn("blocked by validation", str(caught.exception))

    def test_official_validator_is_separate_from_structural(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Project.init(Path(tmp) / "project")
            asset = project.create_asset("Official")
            record = asset.add_input(make_glb(Path(tmp) / "tri.glb"), "mesh")
            inside = project.root / record["path"]
            asset.add_artifact(inside, "mesh", "source")
            asset.set_primary("mesh", inside)
            structural = validate_glb(inside)
            structural_check = [item for item in structural["checks"] if item["id"] == "GLB-014"][0]
            self.assertEqual(structural_check["status"], "NOT_TESTED")
            report = exporters.validate_asset(project, asset)
            official_check = [item for item in report["checks"] if item["id"] == "GLB-014"][0]
            if official.available(project):
                self.assertEqual(official_check["status"], "PASS")
                self.assertIn("official validator", official_check["detail"])
            else:
                self.assertEqual(official_check["status"], "NOT_TESTED")


def normal_samples(size, bands):
    """16-bit samples of a bumpy surface, as a flat list. The low bytes are busy, which an 8-bit copy would lose."""
    found = []
    for y in range(size[1]):
        for x in range(size[0]):
            slope = (0.6 * math.sin(x / 9 + y / 31), 0.5 * math.cos(y / 7 - x / 40), 1)
            length = math.hypot(*slope)
            found += [round((part / length + 1) / 2 * 65535) for part in slope] + [(x * 641 + y * 97) % 65536][:bands - 3]
    return found


def write_png16(path, size, samples, interlaced=False):
    """A 16-bit grey or RGB(A) PNG written by hand, without a filter; `interlaced` stores it in the seven Adam7 passes."""
    width, height = size
    bands = len(samples) // (width * height)
    passes = [(0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)] if interlaced else [(0, 0, 1, 1)]
    raw = bytearray()
    for left, top, across, down in passes:
        for y in range(top, height, down):
            line = [value for x in range(left, width, across) for value in samples[(y * width + x) * bands:(y * width + x + 1) * bands]]
            raw += b"\0" + struct.pack(f">{len(line)}H", *line)
    parts = [(b"IHDR", struct.pack(">IIBBBBB", width, height, 16, {1: 0, 3: 2, 4: 6}[bands], 0, 0, int(interlaced))), (b"IDAT", zlib.compress(raw)), (b"IEND", b"")]
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"".join(struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body)) for kind, body in parts))


def read_png16(path):
    """(size, bands, samples) of a 16-bit PNG, decoded here without Pillow so that a lost byte cannot hide."""
    data, offset, body = path.read_bytes(), 8, b""
    width, height, depth, colour, _, _, interlaced = struct.unpack_from(">IIBBBBB", data, 16)
    if (depth, interlaced) != (16, 0):
        raise AssertionError(f"{path.name}: {depth} bits, interlaced {interlaced}")
    while offset < len(data):
        length, kind = struct.unpack_from(">I4s", data, offset)
        chunk = data[offset + 8:offset + 8 + length]
        if struct.unpack_from(">I", data, offset + 8 + length)[0] != zlib.crc32(kind + chunk):
            raise AssertionError(f"{path.name}: wrong checksum in {kind}")
        body += chunk if kind == b"IDAT" else b""
        offset += 12 + length
    bands = {2: 3, 6: 4}[colour]
    raw, stride, step, samples = zlib.decompress(body), width * bands * 2, bands * 2, []
    above = bytes(stride)
    for start in range(0, height * (stride + 1), stride + 1):
        kind, line = raw[start], bytearray(raw[start + 1:start + 1 + stride])
        for index in range(stride):
            left, up, corner = line[index - step] if index >= step else 0, above[index], above[index - step] if index >= step else 0
            guess = left + up - corner
            paeth = min((abs(guess - left), 0, left), (abs(guess - up), 1, up), (abs(guess - corner), 2, corner))[2]
            line[index] = (line[index] + (0, left, up, (left + up) // 2, paeth)[kind]) & 255
        above = bytes(line)
        samples += struct.unpack(f">{width * bands}H", line)
    return (width, height), bands, samples


def checks_of(result, check_id):
    return [item for item in result["checks"] if item["id"] == check_id]


class EngineTextureTests(unittest.TestCase):
    """Normal maps, packed masks and records as each engine reads them."""

    def setUp(self):
        from PIL import Image

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.project = Project.init(self.dir / "project", "Engine textures")
        self.colour = self.dir / "moss.png"
        picture = Image.new("RGB", (32, 32), (90, 90, 90))
        picture.paste((200, 200, 200), (8, 4, 20, 18))
        picture.save(self.colour)

    def _set(self, convention="opengl"):
        asset = self.project.create_asset("Moss", "texture-pbr", {})
        result = texture.make_pbr_set(self.colour, asset.path("outputs"), name="moss", convention=convention, metallic=0.25)
        for kind, path in result["files"].items():
            asset.add_artifact(path, "texture", kind)
        base = asset.path("outputs", "moss.png")
        base.write_bytes(self.colour.read_bytes())
        asset.add_artifact(base, "texture", "base color")
        asset.add_artifact(result["material"], "data", "material")
        asset.set_primary("image", base)
        return complete(asset)

    def _loose(self, name, label="deliverable"):
        from PIL import Image

        asset = self.project.create_asset("Loose", "image-optimize", {})
        path = asset.path("outputs", name)
        texture.normal_from_height(Image.open(self.colour)).save(path)
        asset.add_artifact(path, "texture", label)
        asset.set_primary("image", path)
        return complete(asset)

    def _packaged(self, result, name):
        return Path(result["out_dir"]) / "textures" / name

    def _pixels(self, path):
        from PIL import Image

        with Image.open(path) as image:
            image.load()
            return image.copy()

    def test_the_packaged_normal_map_has_the_green_the_engine_reads(self):
        for made, target, wanted in (("opengl", "unreal", "directx"), ("directx", "godot", "opengl"), ("directx", "unity", "opengl"),
                                     ("opengl", "godot", "opengl"), ("directx", "unreal", "directx")):
            with self.subTest(made=made, target=target):
                asset = self._set(made)
                source = asset.path("outputs", "moss-normal.png")
                before = sha256_file(source)
                result = exporters.export(self.project, asset, target)
                self.assertEqual(sha256_file(source), before, "the asset's own file must stay as it was")
                copy = self._packaged(result, "moss-normal.png")
                old, new = self._pixels(source).split(), self._pixels(copy).split()
                self.assertEqual(old[0].tobytes(), new[0].tobytes())
                self.assertEqual(old[2].tobytes(), new[2].tobytes())
                expected = old[1].tobytes() if made == wanted else bytes(255 - value for value in old[1].tobytes())
                self.assertEqual(new[1].tobytes(), expected)
                record = json.loads(self._packaged(result, "moss-material.json").read_text(encoding="utf-8"))
                self.assertEqual(record["normal_convention"], wanted)
                own = json.loads(asset.path("outputs", "moss-material.json").read_text(encoding="utf-8"))
                self.assertEqual(own["normal_convention"], made)
                self.assertEqual([item["status"] for item in checks_of(result, "TEXTURE-NORMAL")], ["PASS"])
                listed = {item["path"]: item for item in result["files"]}
                self.assertEqual(listed["textures/moss-normal.png"]["sha256"], sha256_file(copy))
                self.assertEqual(listed["textures/moss-normal.png"]["normal_convention"], wanted)

    def test_a_loose_normal_map_without_a_record_is_a_warning_that_names_the_fix(self):
        for name, label in (("rock_normal.png", "deliverable"), ("rock.png", "normal map"), ("rock_7.png", "deliverable")):
            with self.subTest(name=name, label=label):
                asset = self._loose(name, label)
                result = exporters.export(self.project, asset, "unreal", dry_run=True)
                found = checks_of(result, "TEXTURE-NORMAL")
                self.assertEqual([item["status"] for item in found], ["WARNING"])
                self.assertIn(name, found[0]["detail"])
                self.assertIn(f"{Path(name).stem}_gl.png", found[0]["detail"])
                self.assertEqual(result["status"], "WARNING")
                copy = self._packaged(exporters.export(self.project, asset, "unreal"), name)
                self.assertEqual(sha256_file(copy), sha256_file(asset.path("outputs", name)), "an unknown map is not touched")
                self.assertIn("Flip Green Channel", (copy.parent.parent / "IMPORT.md").read_text(encoding="utf-8"))

    def test_the_convention_in_a_file_name_counts_as_a_record(self):
        for name, packaged in (("rock_nor_gl_2k.png", "rock_nor_dx_2k.png"), ("Rock_NormalGL.png", "Rock_NormalDX.png"),
                               ("rock-normal-opengl.png", "rock-normal-directx.png"), ("rock_nor_dx_2k.png", ""), ("Rock_NormalDX.png", ""),
                               ("rock_normal_directx.png", "")):
            with self.subTest(name=name):
                asset = self._loose(name)
                result = exporters.export(self.project, asset, "unreal")
                self.assertEqual([item["status"] for item in checks_of(result, "TEXTURE-NORMAL")], ["PASS"])
                self.assertEqual([item["path"] for item in result["files"]], [f"textures/{packaged or name}"], "a turned map does not keep the old direction in its name")
                same = sha256_file(self._packaged(result, packaged or name)) == sha256_file(asset.path("outputs", name))
                self.assertEqual(same, not packaged)
                notes = self._notes(result)
                self.assertIn(f"`{packaged or name}`: green points down", notes)
                self.assertNotIn("nothing settles", notes)

    def test_the_padding_of_an_atlas_does_not_hide_a_normal_map(self):
        from PIL import Image

        picture = texture.normal_from_height(Image.open(self.colour)).convert("RGB")
        wide = (picture.width * 2, picture.height)
        for background in ((0, 0, 0), (128, 128, 128), (255, 255, 255, 0)):
            with self.subTest(background=background):
                atlas = Image.new("RGBA" if len(background) == 4 else "RGB", wide, background)
                atlas.paste(picture, (0, 0))
                asset = self._records("atlas_normal_gl.png", {}, atlas)
                result = exporters.export(self.project, asset, "unreal")
                self.assertEqual(result["files"][0]["converted_from"], "opengl")
                found = checks_of(exporters.export(self.project, self._records("wall_normal.png", {}, atlas), "unity", dry_run=True), "TEXTURE-NORMAL")
                self.assertEqual([item["status"] for item in found], ["WARNING"])

    def test_a_renamed_map_is_followed_by_its_record_and_never_takes_a_name(self):
        from PIL import Image

        picture = texture.normal_from_height(Image.open(self.colour)).convert("RGB")
        record = {"maps": {"normal_gl": "rock_normal_gl.png", "base_color": "rock_normal_dx.png"}, "color_space": {"normal_gl": "linear"}}
        asset = self._records("rock_normal_gl.png", {"rock.json": record}, picture)
        other = asset.path("outputs", "rock_normal_dx.png")
        Image.new("RGB", (8, 8), (90, 60, 20)).save(other)
        asset.add_artifact(other, "texture", "base color")
        result = exporters.export(self.project, complete(asset), "unreal")
        packaged = json.loads(self._packaged(result, "rock.json").read_text(encoding="utf-8"))
        self.assertEqual(packaged["maps"], {"normal_dx": "rock_normal_dx-2.png", "base_color": "rock_normal_dx.png"})
        self.assertEqual((packaged["color_space"], packaged["normal_convention"]), ({"normal_dx": "linear"}, "directx"))
        self.assertTrue(self._packaged(result, "rock_normal_dx-2.png").is_file())
        material = asset.path("outputs", "rock.mat")
        material.write_text("normal = rock_normal_gl.png", encoding="utf-8")
        asset.add_artifact(material, "data", "engine material")
        result = exporters.export(self.project, complete(asset), "unreal")
        self.assertTrue(self._packaged(result, "rock_normal_gl.png").is_file(), "the engine file beside it points at this name")

    def test_a_mask_never_takes_the_name_of_another_file(self):
        from PIL import Image

        asset = self._records("crate_ORM.png", {}, Image.new("RGB", (8, 8), (250, 100, 30)))
        for name in ("crate_mask.png", "crate_ORM.jpg"):
            Image.new("RGB", (8, 8), (250, 100, 30)).save(asset.path("outputs", name))
            asset.add_artifact(asset.path("outputs", name), "texture", "deliverable")
        result = exporters.export(self.project, complete(asset), "unity")
        self.assertEqual(sorted(Path(item["path"]).name for item in result["files"]), ["crate_mask-2.png", "crate_mask-3.png", "crate_mask.png"])

    def test_a_colour_picture_is_not_taken_for_a_normal_map(self):
        asset = self.project.create_asset("Picture", "image-optimize", {})
        path = asset.path("outputs", "abnormal.png")
        path.write_bytes(self.colour.read_bytes())
        asset.add_artifact(path, "texture", "deliverable")
        asset.set_primary("image", path)
        result = exporters.export(self.project, complete(asset), "unreal", dry_run=True)
        self.assertEqual(checks_of(result, "TEXTURE-NORMAL"), [])

    def test_unity_gets_one_mask_texture_instead_of_the_orm(self):
        asset = self._set()
        result = exporters.export(self.project, asset, "unity")
        names = {Path(item["path"]).name for item in result["files"]}
        self.assertIn("moss-mask.png", names)
        self.assertNotIn("moss-orm.png", names)
        mask = self._pixels(self._packaged(result, "moss-mask.png"))
        orm = self._pixels(asset.path("outputs", "moss-orm.png"))
        self.assertEqual(mask.mode, "RGBA")
        occlusion, roughness, metallic = orm.split()
        red, green, blue, alpha = mask.split()
        self.assertEqual(red.tobytes(), metallic.tobytes())
        self.assertEqual(green.tobytes(), occlusion.tobytes())
        self.assertEqual(blue.getextrema(), (0, 0))
        self.assertEqual(alpha.tobytes(), bytes(255 - value for value in roughness.tobytes()))
        record = json.loads(self._packaged(result, "moss-material.json").read_text(encoding="utf-8"))
        self.assertEqual(record["maps"]["mask"], "moss-mask.png")
        self.assertNotIn("orm", record["maps"])
        self.assertNotIn("orm_channels", record)
        self.assertEqual(record["mask_channels"], {"r": "metallic", "g": "occlusion", "b": "empty", "a": "smoothness"})
        self.assertEqual(record["color_space"]["mask"], "linear")
        for name in record["maps"].values():
            self.assertTrue(self._packaged(result, name).is_file(), name)
        notes = (Path(result["out_dir"]) / "IMPORT.md").read_text(encoding="utf-8")
        for words in ("moss-mask.png", "Metallic Map", "Occlusion Map", "Mask Map", "sRGB", "Metallic Alpha"):
            self.assertIn(words, notes)

    def test_godot_and_unreal_keep_the_orm(self):
        for target in ("godot", "unreal"):
            result = exporters.export(self.project, self._set(), target)
            names = {Path(item["path"]).name for item in result["files"]}
            self.assertIn("moss-orm.png", names)
            self.assertNotIn("moss-mask.png", names)

    def test_a_lone_orm_becomes_a_mask_for_unity(self):
        from PIL import Image

        asset = self.project.create_asset("Packed", "texture-pack", {})
        path = asset.path("outputs", "crate_ORM.png")
        Image.new("RGB", (8, 8), (250, 100, 30)).save(path)
        asset.add_artifact(path, "texture", "orm")
        asset.set_primary("image", path)
        result = exporters.export(self.project, complete(asset), "unity")
        self.assertEqual([Path(item["path"]).name for item in result["files"]], ["crate_mask.png"])
        self.assertEqual(self._pixels(self._packaged(result, "crate_mask.png")).getpixel((4, 4)), (30, 250, 0, 155))

    def test_a_roughness_map_without_an_orm_is_a_warning_for_unity(self):
        from PIL import Image

        asset = self.project.create_asset("Bricks", "texture-procedural", {})
        for kind in ("albedo", "roughness"):
            path = asset.path("outputs", f"bricks_{kind}.png")
            Image.new("RGB", (8, 8), (90, 60, 40)).save(path)
            asset.add_artifact(path, "texture", kind)
        asset.set_primary("image", asset.path("outputs", "bricks_albedo.png"))
        result = exporters.export(self.project, complete(asset), "unity")
        self.assertEqual([item["status"] for item in checks_of(result, "TEXTURE-MASK")], ["WARNING"])
        self.assertIn("texture-pack", checks_of(result, "TEXTURE-MASK")[0]["detail"])
        self.assertEqual(checks_of(exporters.export(self.project, asset, "godot"), "TEXTURE-MASK"), [])

    def test_a_target_that_names_no_convention_gets_the_files_as_they_are(self):
        asset = self._set("directx")
        for target in ("generic", "roblox"):
            result = exporters.export(self.project, asset, target)
            self.assertEqual(checks_of(result, "TEXTURE-NORMAL"), [])
            for item in result["files"]:
                self.assertEqual(item["sha256"], sha256_file(asset.path("outputs", Path(item["path"]).name)))
                self.assertEqual(set(item), {"path", "sha256", "bytes"})

    def test_a_project_profile_can_name_its_own_convention(self):
        folder = self.project.root / "profiles"
        folder.mkdir()
        (folder / "skyrim.json").write_text(json.dumps({"extends": "generic", "normal_map": "directx"}), encoding="utf-8")
        result = exporters.export(self.project, self._set(), "skyrim")
        record = json.loads(self._packaged(result, "moss-material.json").read_text(encoding="utf-8"))
        self.assertEqual(record["normal_convention"], "directx")
        for wrong in ({"normal_map": "up"}, {"packed_mask": "rgb"}, {"collision": "hulls"}, {"gltf": {"reads": "all"}}):
            (folder / "wrong.json").write_text(json.dumps({"extends": "generic", **wrong}), encoding="utf-8")
            with self.subTest(wrong=wrong), self.assertRaises(exporters.ExportError):
                exporters.load_profile("wrong", self.project)

    def _records(self, name, records, picture=None):
        """A normal map (or `picture`) called `name`, with material records beside it: {file name: record}."""
        asset = self._loose(name)
        if picture is not None:
            picture.save(asset.path("outputs", name))
            asset.add_artifact(asset.path("outputs", name), "texture", "deliverable")
        for file_name, record in records.items():
            path = asset.path("outputs", file_name)
            path.write_text(json.dumps(record), encoding="utf-8")
            asset.add_artifact(path, "data", file_name)
        return complete(asset)

    def _notes(self, result):
        return (Path(result["out_dir"]) / "IMPORT.md").read_text(encoding="utf-8")

    def test_a_16_bit_normal_map_is_turned_at_16_bits(self):
        for alpha, interlaced in ((False, False), (True, False), (False, True)):
            with self.subTest(alpha=alpha, interlaced=interlaced):
                size, bands = (150, 270), 4 if alpha else 3
                samples = normal_samples(size, bands)
                asset = self._loose("rock_nor_gl_4k.png")
                source = asset.path("outputs", "rock_nor_gl_4k.png")
                write_png16(source, size, samples, interlaced)
                asset.add_artifact(source, "texture", "deliverable")
                result = exporters.export(self.project, complete(asset), "unreal")
                self.assertEqual([item["status"] for item in checks_of(result, "TEXTURE-NORMAL")], ["PASS"])
                copy = self._packaged(result, "rock_nor_dx_4k.png")
                self.assertEqual(self._pixels(copy).size, size)
                found_size, found_bands, found = read_png16(copy)
                self.assertEqual((found_size, found_bands), (size, bands))
                self.assertEqual(found, [65535 - value if index % bands == 1 else value for index, value in enumerate(samples)])

    def test_a_16_bit_orm_becomes_a_16_bit_mask(self):
        samples = normal_samples((40, 30), 3)
        asset = self._loose("rock_orm.png", "orm")
        source = asset.path("outputs", "rock_orm.png")
        write_png16(source, (40, 30), samples)
        asset.add_artifact(source, "texture", "orm")
        result = exporters.export(self.project, complete(asset), "unity")
        size, bands, mask = read_png16(self._packaged(result, "rock_mask.png"))
        self.assertEqual((size, bands), ((40, 30), 4))
        self.assertEqual(mask[0::4], samples[2::3])
        self.assertEqual(mask[1::4], samples[0::3])
        self.assertEqual(set(mask[2::4]), {0})
        self.assertEqual(mask[3::4], [65535 - value for value in samples[1::3]])

    def test_a_dds_is_copied_with_a_warning_because_turning_it_would_unpack_it(self):
        from PIL import Image

        for form in ("DXT1", "BC5"):
            with self.subTest(form=form):
                asset = self._loose("rock_normal_gl.dds")
                source = asset.path("outputs", "rock_normal_gl.dds")
                texture.normal_from_height(Image.open(self.colour)).convert("RGB").save(source, "DDS", pixel_format=form)
                asset.add_artifact(source, "texture", "deliverable")
                complete(asset)
                result = exporters.export(self.project, asset, "unreal")
                found = checks_of(result, "TEXTURE-NORMAL")
                self.assertEqual([item["status"] for item in found], ["WARNING"])
                self.assertIn("Flip Green Channel", found[0]["detail"])
                self.assertEqual(result["files"][0]["sha256"], sha256_file(source))
                self.assertEqual(result["files"][0]["normal_convention"], "opengl")
                self.assertNotIn("converted_from", result["files"][0])
                self.assertIn("Turn on **Flip Green Channel**", self._notes(result))
                self.assertEqual([item["status"] for item in checks_of(exporters.export(self.project, asset, "godot"), "TEXTURE-NORMAL")], ["PASS"])

    def test_16_bits_that_cannot_be_kept_are_copied_with_a_warning(self):
        grey = {"maps": {"normal": "rock.png", "orm": "rock.png"}, "normal_convention": "opengl"}
        for target, check in (("unreal", "TEXTURE-NORMAL"), ("unity", "TEXTURE-MASK")):
            with self.subTest(target=target):
                asset = self._records("rock.png", {"rock.json": grey})
                source = asset.path("outputs", "rock.png")
                write_png16(source, (40, 30), normal_samples((40, 30), 3)[::3])
                asset.add_artifact(source, "texture", "deliverable")
                result = exporters.export(self.project, complete(asset), target)
                self.assertEqual([item["status"] for item in checks_of(result, check)], ["WARNING"])
                self.assertIn("16-bit", checks_of(result, check)[0]["detail"])
                self.assertEqual({item["path"]: item for item in result["files"]}["textures/rock.png"]["sha256"], sha256_file(source))

    def test_a_webp_keeps_its_colours_where_it_is_transparent(self):
        from PIL import Image

        asset = self._loose("rock_normal_gl.webp")
        source = asset.path("outputs", "rock_normal_gl.webp")
        image = texture.normal_from_height(Image.open(self.colour)).convert("RGBA")
        image.putalpha(Image.linear_gradient("L").point(lambda value: value // 64 * 64).resize(image.size))
        image.save(source, "WEBP", lossless=True, exact=True)
        asset.add_artifact(source, "texture", "deliverable")
        result = exporters.export(self.project, complete(asset), "unreal")
        old, new = self._pixels(source).split(), self._pixels(self._packaged(result, "rock_normal_dx.webp")).split()
        self.assertEqual(old[3].getextrema()[0], 0)
        for band in (0, 2, 3):
            self.assertEqual(old[band].tobytes(), new[band].tobytes())
        self.assertEqual(new[1].tobytes(), bytes(255 - value for value in old[1].tobytes()))

    def test_the_notes_tell_the_direction_that_was_written(self):
        folder = self.project.root / "profiles"
        folder.mkdir()
        for engine, convention, turn_on, leave_off in (
            ("unity", "directx", "turn on **Flip Green Channel**", "leave **Flip Green Channel** off"),
            ("unreal", "opengl", "turn on **Flip Green Channel**", "leave **Flip Green Channel** off"),
            ("godot", "directx", "turn on **Normal Map Invert Y**", "leave **Normal Map Invert Y** off"),
        ):
            with self.subTest(engine=engine):
                (folder / "own.json").write_text(json.dumps({"extends": engine, "normal_map": convention}), encoding="utf-8")
                asset = self._loose("rock_normal_gl.png")
                result = exporters.export(self.project, asset, "own")
                self.assertEqual(result["files"][0]["normal_convention"], convention)
                notes = self._notes(result).replace("Turn on", "turn on").replace("Leave", "leave")
                self.assertIn("green points " + ("up" if convention == "opengl" else "down"), notes)
                self.assertIn(turn_on, notes)
                self.assertNotIn(leave_off, notes)
                self.assertIn("as the profile own asks", notes)
                self.assertIn("unless your materials turn the green themselves", notes)
                own = self._notes(exporters.export(self.project, asset, engine)).replace("Turn on", "turn on").replace("Leave", "leave")
                self.assertIn("green points " + ("down" if convention == "opengl" else "up"), own)
                self.assertIn(leave_off, own)
                self.assertNotIn(turn_on, own)

    def test_every_material_record_that_names_a_normal_map_counts(self):
        said = {"maps": {"normal": "shared.png"}, "normal_convention": "opengl"}
        silent = {"maps": {"normal": "shared.png"}}
        for records in ({"a.json": said, "b.json": silent}, {"a.json": silent, "b.json": said},
                        {"a.json": {"maps": {"normal_map": "shared.png"}, "normal_convention": "opengl"}},
                        {"a.json": {"maps": {"normal_gl": "shared.png"}}}):
            with self.subTest(records=records):
                result = exporters.export(self.project, self._records("shared.png", records), "unreal")
                self.assertEqual([item["status"] for item in checks_of(result, "TEXTURE-NORMAL")], ["PASS"])
                listed = {item["path"]: item for item in result["files"]}
                self.assertEqual(listed["textures/shared.png"]["converted_from"], "opengl")
                for name in records:
                    packaged = json.loads(self._packaged(result, name).read_text(encoding="utf-8"))
                    self.assertEqual(packaged["normal_convention"], "directx")

    def test_material_records_that_disagree_about_green_are_a_warning_that_names_both(self):
        asset = self._records("shared.png", {"a.json": {"maps": {"normal": "shared.png"}, "normal_convention": "opengl"},
                                             "b.json": {"maps": {"normal": "shared.png"}, "normal_convention": "directx"}})
        result = exporters.export(self.project, asset, "unreal")
        found = checks_of(result, "TEXTURE-NORMAL")
        self.assertEqual([item["status"] for item in found], ["WARNING"])
        self.assertIn("a.json", found[0]["detail"])
        self.assertIn("b.json", found[0]["detail"])
        self.assertEqual(sha256_file(self._packaged(result, "shared.png")), sha256_file(asset.path("outputs", "shared.png")))

    def test_a_record_that_calls_a_picture_something_else_is_believed(self):
        asset = self._records("shared.png", {"a.json": {"maps": {"base_color": "shared.png"}}})
        self.assertEqual(checks_of(exporters.export(self.project, asset, "unreal", dry_run=True), "TEXTURE-NORMAL"), [])
        asset = self._records("rock_normal_gl.png", {"a.json": {"maps": {"detail": "rock_normal_gl.png"}}})
        result = exporters.export(self.project, asset, "unreal")
        self.assertEqual([item["status"] for item in checks_of(result, "TEXTURE-NORMAL")], ["PASS"])
        self.assertIn("converted_from", {item["path"]: item for item in result["files"]}["textures/rock_normal_dx.png"])

    def test_a_material_record_of_another_shape_does_not_stop_the_export(self):
        from PIL import Image

        orm = Image.new("RGB", (8, 8), (250, 100, 30))
        for record in ({"maps": {"orm": "rock-orm.png"}, "color_space": "linear"}, {"maps": {"orm": ["rock-orm.png"]}},
                       {"maps": {"orm": "rock-orm.png", "normal": {"file": "x.png"}}, "normal_convention": ["opengl"], "orm_channels": "rgb"}):
            with self.subTest(record=record):
                result = exporters.export(self.project, self._records("rock-orm.png", {"rock.json": record}, orm), "unity")
                self.assertTrue(self._packaged(result, "rock.json").is_file())
                self.assertEqual(len(checks_of(result, "TEXTURE-MASK")), 1)

    def test_an_ordinary_picture_is_neither_flagged_nor_changed(self):
        from PIL import Image

        def ramp(left, right):
            image = Image.new("RGB", (64, 64))
            for x in range(64):
                image.paste(tuple(a + (b - a) * x // 63 for a, b in zip(left, right)), (x, 0, x + 1, 64))
            return image

        for name, picture in (("button_normal.png", Image.new("RGB", (64, 32), (200, 30, 30))), ("sky.png", Image.new("RGB", (64, 64), (135, 206, 235))),
                              ("orc-normal-attack.png", ramp((90, 60, 20), (180, 160, 90))), ("ice.png", ramp((110, 190, 240), (165, 205, 225))),
                              ("lilac.png", Image.new("RGB", (64, 64), (128, 128, 255)))):
            for target in ("unreal", "godot"):
                with self.subTest(name=name, target=target):
                    asset = self._records(name, {}, picture)
                    result = exporters.export(self.project, asset, target)
                    self.assertEqual(checks_of(result, "TEXTURE-NORMAL"), [])
                    self.assertEqual(result["files"][0]["sha256"], sha256_file(asset.path("outputs", name)))
                    self.assertNotIn("Flip Green", self._notes(result))

    def test_a_picture_whose_name_also_says_a_direction_is_reported_and_not_changed(self):
        from PIL import Image

        for color in ((99, 102, 241), (88, 101, 242), (96, 165, 250), (129, 140, 248), (200, 30, 30)):  # a button with white text
            for size, at in (((128, 48), (0, 0)), ((160, 80), (16, 16))):
                with self.subTest(color=color, size=size):
                    button = Image.new("RGB", (128, 48), color)
                    button.paste((255, 255, 255), (40, 18, 88, 30))
                    picture = Image.new("RGBA", size, (0, 0, 0, 0))
                    picture.paste(button, at)
                    self.assertEqual(checks_of(exporters.export(self.project, self._records("button_normal.png", {}, picture), "unity", dry_run=True), "TEXTURE-NORMAL"), [])
                    asset = self._records("button_normal_dx.png", {}, picture)
                    result = exporters.export(self.project, asset, "unity")
                    found = checks_of(result, "TEXTURE-NORMAL")
                    self.assertEqual([item["status"] for item in found], ["WARNING"])
                    self.assertIn("ordinary picture", found[0]["detail"])
                    self.assertEqual(result["files"][0]["sha256"], sha256_file(asset.path("outputs", "button_normal_dx.png")))

    def _again(self, result):
        """A new asset made from a package, as someone does who uses it as the source of the next one."""
        asset = self.project.create_asset("Again", "image-optimize", {})
        for item in result["files"]:
            source = Path(result["out_dir"]) / item["path"]
            target = asset.path("outputs", source.name)
            target.write_bytes(source.read_bytes())
            picture = source.suffix.lower() in (".png", ".dds")
            asset.add_artifact(target, "texture" if picture else "data", "deliverable")
            if picture:
                asset.set_primary("image", target)
        return complete(asset)

    def _normals(self, *names):
        from PIL import Image

        picture = texture.normal_from_height(Image.open(self.colour)).convert("RGB")
        return {name: picture for name in names}

    def _several(self, record, pictures, extra=()):
        first, *others = pictures
        asset = self._records(first, {"rock.json": record} if record else {}, pictures[first])
        for name in others:
            pictures[name].save(asset.path("outputs", name))
            asset.add_artifact(asset.path("outputs", name), "texture", "deliverable")
        for name, data in extra:
            asset.path("outputs", name).write_bytes(data)
            asset.add_artifact(asset.path("outputs", name), "data", "engine material")
        return complete(asset)

    def _record(self, result):
        return json.loads(self._packaged(result, "rock.json").read_text(encoding="utf-8"))

    def test_a_record_with_several_normal_maps_says_the_direction_of_each(self):
        maps = {"maps": {"normal": "a.png", "detail_normal": "b.png"}, "normal_convention": {"normal": "opengl"}}
        result = exporters.export(self.project, self._several(maps, self._normals("a.png", "b.png")), "unreal")
        self.assertEqual(self._record(result)["normal_convention"], {"normal": "directx"}, "the one nothing is known about stays unknown")
        maps = {"maps": {"normal": "a.png", "detail_normal": "b.dds"}, "normal_convention": "opengl"}
        result = exporters.export(self.project, self._several(maps, self._normals("a.png", "b.dds")), "unreal")
        self.assertEqual(self._record(result)["normal_convention"], {"normal": "directx", "detail_normal": "opengl"})
        found = checks_of(exporters.export(self.project, self._again(result), "unreal", dry_run=True), "TEXTURE-NORMAL")
        self.assertEqual({item["artifact"]: item["status"] for item in found}, {"a.png": "PASS", "b.dds": "WARNING"}, "the DDS is still the other way round")

    def test_an_asset_that_holds_both_directions_keeps_both(self):
        for record in ({}, {"maps": {"normal_gl": "rock_normal_gl.png", "normal_dx": "rock_normal_dx.png"}}, {"maps": {"normal_gl": "up.png", "normal_dx": "down.png"}}):
            names = list(record["maps"].values()) if record else ["rock_normal_gl.png", "rock_normal_dx.png"]
            with self.subTest(record=record):
                asset = self._several(record, self._normals(*names))
                result = exporters.export(self.project, asset, "unreal")
                self.assertEqual({item["status"] for item in checks_of(result, "TEXTURE-NORMAL")}, {"PASS"})
                for name in names:
                    self.assertEqual(sha256_file(self._packaged(result, name)), sha256_file(asset.path("outputs", name)))
                if record:
                    data = self._record(result)
                    self.assertEqual((data["maps"], data["normal_convention"]), (record["maps"], {"normal_gl": "opengl", "normal_dx": "directx"}))
                    again = checks_of(exporters.export(self.project, self._again(result), "unreal", dry_run=True), "TEXTURE-NORMAL")
                    self.assertEqual({item["status"] for item in again}, {"PASS"})

    def test_a_map_whose_name_another_file_points_at_is_copied_as_it_is(self):
        name = "rock_normal_gl.png"
        for file, data, held in (("rock.mat", b"normal = rock_normal_gl.png", True), ("rock.mat", "normal = Rock_Normal_GL.png".encode("utf-16"), True),
                                 ("rock.mat", "x normal = Rock_Normal_GL.png".encode("utf-16-le"), True), ("rock.mat", b"\1" + name.encode("utf-16-be"), True),
                                 ("rock.mat", b"normal = wood-rock_normal_gl.png", False)):
            with self.subTest(data=data):
                result = exporters.export(self.project, self._several({}, self._normals(name), [(file, data)]), "unreal")
                found = checks_of(result, "TEXTURE-NORMAL")[0]
                self.assertEqual(found["status"], "WARNING" if held else "PASS")
                self.assertTrue(self._packaged(result, name if held else "rock_normal_dx.png").is_file())
                self.assertEqual(f"write rock_normal_dx.png in {file}" in found["detail"], held)
        for record in ({}, {"maps": {"normal": name}}):
            asset = self._several(record, self._normals(name), [("rock.mat", b"normal = rock_normal_gl.png")])
            result = exporters.export(self.project, asset, "unreal")
            self.assertEqual(sha256_file(self._packaged(result, name)), sha256_file(asset.path("outputs", name)), "a name never says the wrong direction")
            self.assertIn("Turn on **Flip Green Channel**", self._notes(result))
            again = exporters.export(self.project, self._again(result), "godot")
            self.assertEqual(checks_of(again, "TEXTURE-NORMAL")[0]["status"], "PASS", "a package can be the source of the next asset")
            self.assertNotIn("converted_from", next(item for item in again["files"] if item["path"].endswith(".png")))

    def test_a_name_without_a_separator_is_read_too(self):
        for name, target, turned in (("RockNormalGL.png", "unreal", "RockNormalDX.png"), ("RockNormalOpenGL.png", "unreal", "RockNormalDirectX.png"),
                                     ("rockNormal_gl.png", "unreal", "rockNormal_dx.png"), ("T_RockNormal_GL.png", "unreal", "T_RockNormal_DX.png"),
                                     ("RockNormalMapGL.png", "unreal", "RockNormalMapDX.png"), ("RockNormalDX.png", "godot", "RockNormalGL.png"),
                                     ("rocknormal_gl.png", "unreal", "rocknormal_dx.png"), ("RockNormal.png", "unreal", ""), ("rocknormal.png", "unreal", "")):
            with self.subTest(name=name):
                result = exporters.export(self.project, self._several({}, self._normals(name)), target)
                self.assertEqual([item["status"] for item in checks_of(result, "TEXTURE-NORMAL")], ["PASS" if turned else "WARNING"])
                self.assertEqual(self._pixels(self._packaged(result, turned or name)).getpixel((9, 9))[1] == self._normals(name)[name].getpixel((9, 9))[1], not turned)

    def test_only_a_normal_map_the_other_way_round_makes_a_pair(self):
        from PIL import Image

        gl, dx = "rock_normal_gl.png", "rock_normal_dx.png"
        result = exporters.export(self.project, self._several({}, {**self._normals(gl), dx: Image.new("RGB", (32, 32), (88, 101, 242))}), "unreal")
        self.assertEqual({item["artifact"]: item["status"] for item in checks_of(result, "TEXTURE-NORMAL")}, {gl: "PASS", dx: "WARNING"})
        self.assertEqual([item["path"] for item in result["files"] if "converted_from" in item], ["textures/rock_normal_dx-2.png"])
        self.assertNotIn(f"`{dx}`: nothing settles", self._notes(result), "an ordinary picture needs no step in the engine")
        for up, down in ((gl, "rock_normal_dx.dds"), ("Rock_NormalOpenGL.png", "Rock_NormalDX.png")):
            for target in ("unreal", "godot"):
                with self.subTest(up=up, down=down, target=target):
                    result = exporters.export(self.project, self._several({}, self._normals(up, down)), target)
                    self.assertEqual([item["status"] for item in checks_of(result, "TEXTURE-NORMAL")], ["PASS", "PASS"])
                    self.assertFalse([item for item in result["files"] if "converted_from" in item])
        # A record that lists only the one the engine does not read gets it turned: the record has to lead to a right map.
        result = exporters.export(self.project, self._several({"maps": {"normal": gl}}, self._normals(gl, dx)), "unreal")
        self.assertEqual(self._record(result), {"maps": {"normal": "rock_normal_dx-2.png"}, "normal_convention": "directx"})

    def test_another_map_of_a_record_is_never_turned(self):
        from PIL import Image

        for kind in ("height_normalized", "normalizedHeight", "NORMALIZED"):
            with self.subTest(kind=kind):
                asset = self._several({"maps": {"normal": "n.png", kind: "h.png"}, "normal_convention": "opengl"},
                                      {**self._normals("n.png"), "h.png": Image.new("L", (32, 32), 90)})
                result = exporters.export(self.project, asset, "unreal")
                self.assertEqual(sha256_file(self._packaged(result, "h.png")), sha256_file(asset.path("outputs", "h.png")))
                self.assertEqual(self._record(result)["normal_convention"], "directx")

    def test_a_long_name_is_read_at_once(self):
        import re
        import time

        for name in ("crate_ORM", "crate_orm_2k", "orm2kmap", "crate-orm.texture", "ORM map 4K"):
            self.assertTrue(exporters.ORM_FILE.search(name), name)
        rules = [rule for module in (exporters, texture) for rule in vars(module).values() if isinstance(rule, re.Pattern)]
        self.assertGreater(len(rules), 4)
        start = time.perf_counter()
        for word in ("orm", "normal", "nrm_", "a_n_", "T_Rock"):
            for tail in ("0", "0k", "map", "_", "tex", "gl", "- ", "N", "aB"):
                for rule in rules:
                    rule.search(word + tail * 2000 + "!x")
        self.assertLess(time.perf_counter() - start, 5)

    def test_no_map_of_a_record_is_lost_when_its_kind_changes(self):
        record = {"maps": {"normal_gl": "a.png", "normal_dx": "b.dds"}, "normal_convention": {"normal_gl": "opengl", "normal_dx": "opengl"}}
        result = exporters.export(self.project, self._several(record, self._normals("a.png", "b.dds")), "unreal")
        self.assertEqual({item["artifact"]: item["status"] for item in checks_of(result, "TEXTURE-NORMAL")}, {"a.png": "PASS", "b.dds": "WARNING"})
        self.assertEqual(self._record(result), {"maps": record["maps"], "normal_convention": {"normal_gl": "directx", "normal_dx": "opengl"}})

    def test_maps_that_do_not_belong_together_are_no_pair(self):
        for up, down in (("tile_1_normal_gl.png", "tile1_normal_dx.png"), ("wall_1_1_normal_gl.png", "wall_11_normal_dx.png")):
            result = exporters.export(self.project, self._several({}, self._normals(up, down)), "unreal")
            self.assertEqual([item["path"] for item in result["files"] if "converted_from" in item], [f"textures/{up.replace('_gl', '_dx')}"])
        self.assertEqual(len({texture.same_but_green(name) for name in ("RockNormalGL", "rock_normal_dx", "Rock-Normal", "rock normal DirectX")}), 1)

    def test_a_padded_map_is_known_by_every_spelling_of_its_name(self):
        from PIL import Image

        for padding in ((0, 0, 0, 0), (128, 128, 128, 255)):
            picture = Image.new("RGBA", (96, 96), padding)
            picture.paste(self._normals("x")["x"], (4, 4))
            for name in ("rocknormal_gl.png", "ROCKNORMALGL.png", "T_ROCKNORMAL_GL.png", "T_Rock_N_GL.png", "RockNormalTexture_GL.png"):
                with self.subTest(name=name, padding=padding):
                    result = exporters.export(self.project, self._several({}, {name: picture}), "unreal")
                    self.assertEqual([item["status"] for item in checks_of(result, "TEXTURE-NORMAL")], ["PASS"])
                    self.assertEqual(len([item for item in result["files"] if "converted_from" in item]), 1)

    def test_a_record_never_says_more_than_is_true(self):
        for record, files, expected in (
                # kinds as three.js writes them
                ({"maps": {"normal": "a.png", "detailNormal": "b.png"}, "normal_convention": "opengl"}, ("a.png", "b.png"), "directx"),
                # one word does not speak of the kind that names the other direction
                ({"maps": {"normal": "a.png", "normal_dx": "b.png"}, "normal_convention": "opengl"}, ("a.png", "b.png"), "directx"),
                ({"maps": {"normal_gl": "a.png", "normal_dx": "b.png"}, "normal_convention": "opengl"}, ("a.png", "b.png"), {"normal_gl": "opengl", "normal_dx": "directx"}),
                # what it says of a map that is not in the package stays
                ({"maps": {"normal": "a.png"}, "normal_convention": {"normal": "opengl", "clearcoatNormalMap": "opengl"}}, ("a.png",),
                 {"normal": "directx", "clearcoatNormalMap": "opengl"}),
                ({"maps": {"normal": "a.png"}, "normal_convention": "OpenGL"}, ("a.png",), "directx")):
            with self.subTest(record=record):
                result = exporters.export(self.project, self._several(record, self._normals(*files)), "unreal")
                self.assertEqual({item["status"] for item in checks_of(result, "TEXTURE-NORMAL")}, {"PASS"})
                self.assertEqual(self._record(result)["normal_convention"], expected)

    def test_every_record_follows_a_new_name(self):
        asset = self._several({"maps": {"normal": "rock_normal_gl.png"}}, self._normals("rock_normal_gl.png"),
                              [("other.json", b'{"maps": {}, "source": "rock_normal_gl.png", "file": "textures/rock_normal_gl.png"}')])
        result = exporters.export(self.project, asset, "unreal")
        self.assertEqual(json.loads(self._packaged(result, "other.json").read_text(encoding="utf-8")),
                         {"maps": {}, "source": "rock_normal_dx.png", "file": "textures/rock_normal_dx.png"})
        # So does any other JSON file beside it; an address and a full path are other files.
        elsewhere = {"from": "https://example.org/rock_normal_gl.png", "made": "C:/art/rock_normal_gl.png", "at": "/art/rock_normal_gl.png"}
        sheet = {"image": "rock_normal_gl.png", "frames": {"rock_normal_gl.png": [0, 0]}, **elsewhere}
        asset = self._several({}, self._normals("rock_normal_gl.png"), [("sheet.json", json.dumps(sheet).encode())])
        result = exporters.export(self.project, asset, "unreal")
        self.assertEqual([item["status"] for item in checks_of(result, "TEXTURE-NORMAL")], ["PASS"])
        self.assertEqual(json.loads(self._packaged(result, "sheet.json").read_text(encoding="utf-8")),
                         {"image": "rock_normal_dx.png", "frames": {"rock_normal_dx.png": [0, 0]}, **elsewhere})

    def test_a_record_follows_a_new_name_wherever_it_says_the_old_one(self):
        record = {"image": "rock_normal_gl.png", "maps": {"normal_gl": "rock_normal_gl.png"}, "layers": [{"file": "rock_normal_gl.png"}]}
        data = self._record(exporters.export(self.project, self._several(record, self._normals("rock_normal_gl.png")), "unreal"))
        self.assertEqual((data["image"], data["maps"], data["layers"]), ("rock_normal_dx.png", {"normal_dx": "rock_normal_dx.png"}, [{"file": "rock_normal_dx.png"}]))

    def test_no_map_of_a_record_is_lost_when_an_orm_becomes_the_mask(self):
        from PIL import Image

        for maps, expected in (({"mask": "wear.png", "orm": "crate_orm.png"}, {"mask": "wear.png", "mask_2": "crate_mask.png"}),
                               ({"orm": "crate_orm.png", "orm_lid": "lid_orm.png"}, {"mask": "crate_mask.png", "mask_2": "lid_mask.png"}),
                               ({"orm": "crate_orm.png", "ORM": "crate_orm.png"}, {"mask": "crate_mask.png", "mask_2": "crate_mask.png"})):
            with self.subTest(maps=maps):
                pictures = {name: Image.new("RGB", (8, 8), (250, 100, 30)) for name in dict.fromkeys(maps.values())}
                self.assertEqual(self._record(exporters.export(self.project, self._several({"maps": maps}, pictures), "unity"))["maps"], expected)

    def test_the_direction_in_a_name_is_the_word_behind_normal(self):
        for name, says, turned in (("gl_wall_normal_dx", "directx", "gl_wall_normal_gl"), ("gl_wall_normal_gl", "opengl", "gl_wall_normal_dx"),
                                   ("gl_normal", "opengl", "dx_normal"), ("Rock_NormalOpenGL", "opengl", "Rock_NormalDirectX"), ("rock_normal_gl_dx", "", "rock_normal_gl_dx")):
            with self.subTest(name=name):
                self.assertEqual((texture.named_convention(name), texture.other_convention(name, says or "opengl")), (says, turned))
        found = checks_of(exporters.export(self.project, self._several({}, self._normals("gl_rock_normal_gl_dx.png")), "unreal", dry_run=True), "TEXTURE-NORMAL")[0]
        self.assertIn("rock_normal_gl.png (green up) or rock_normal_dx.png (green down)", found["detail"])

    def test_the_notes_for_a_project_profile_agree_with_its_check(self):
        for engine, asked, other in (("unreal", "opengl", "directx"), ("unity", "directx", "opengl"), ("godot", "directx", "opengl")):
            with self.subTest(engine=engine):
                profiles = self.project.root / "profiles"
                profiles.mkdir(exist_ok=True)
                (profiles / f"my-{engine}.json").write_text(json.dumps({"extends": engine, "normal_map": asked}), encoding="utf-8")
                asset = self._several({"maps": {"normal": "a.dds"}, "normal_convention": other}, self._normals("a.dds"))
                result = exporters.export(self.project, asset, f"my-{engine}")
                found, notes = checks_of(result, "TEXTURE-NORMAL")[0], self._notes(result)
                self.assertEqual(found["status"], "WARNING")
                self.assertIn(f"the profile my-{engine} asks for", found["detail"])
                self.assertIn(f"but the profile my-{engine} asks for the other way", notes)
                self.assertNotIn(" off.", notes)
                self.assertEqual("If your materials turn the green themselves, turn on" in found["detail"], "materials turn the green themselves, turn on" in notes)

    def test_a_file_named_as_another_map_is_not_taken_for_a_normal_map(self):
        from PIL import Image

        picture = texture.normal_from_height(Image.open(self.colour)).convert("RGB")
        for name in ("crate_ORM.png", "crate_albedo.png"):
            with self.subTest(name=name):
                self.assertEqual(checks_of(exporters.export(self.project, self._records(name, {}, picture), "unity"), "TEXTURE-NORMAL"), [])
        self.assertEqual(len(checks_of(exporters.export(self.project, self._records("crate.png", {}, picture), "unity"), "TEXTURE-NORMAL")), 1)

    def test_a_palette_normal_map_is_still_recognised_by_its_name(self):
        from PIL import Image

        picture = texture.normal_from_height(Image.open(self.colour)).convert("RGB").quantize(256)
        result = exporters.export(self.project, self._records("rock_normal_gl.png", {}, picture), "unreal")
        self.assertEqual([item["status"] for item in checks_of(result, "TEXTURE-NORMAL")], ["PASS"])
        self.assertEqual(result["files"][0]["converted_from"], "opengl")

    def test_unity_recognises_an_orm_by_its_file_name(self):
        from PIL import Image

        orm = Image.new("RGB", (8, 8), (250, 100, 30))
        for name, label, wanted in (("crate_ORM.png", "deliverable", "crate_mask.png"), ("T_Crate_ORM_2k.png", "deliverable", "T_Crate_mask_2k.png"),
                                    ("tex7.png", "crate_orm.png", "tex7-mask.png")):
            with self.subTest(name=name, label=label):
                asset = self._records(name, {}, orm)
                asset.add_artifact(asset.path("outputs", name), "texture", label)
                result = exporters.export(self.project, complete(asset), "unity")
                self.assertEqual([Path(item["path"]).name for item in result["files"]], [wanted])
                self.assertEqual([item["status"] for item in checks_of(result, "TEXTURE-MASK")], ["PASS"])
                self.assertEqual(self._pixels(self._packaged(result, wanted)).getpixel((4, 4)), (30, 250, 0, 155))
                self.assertIn("Metallic Map", self._notes(result))
        for name, records in (("storm.png", {}), ("orm-dragon.png", {}), ("base_orm.png", {"a.json": {"maps": {"base_color": "base_orm.png"}}})):
            with self.subTest(name=name):
                result = exporters.export(self.project, self._records(name, records, orm), "unity")
                self.assertIn(f"textures/{name}", [item["path"] for item in result["files"]])

    def test_a_record_follows_the_mask_under_whatever_name_it_lists_the_orm(self):
        from PIL import Image

        record = {"maps": {"occlusion": "crate_orm.png", "roughness": "crate_orm.png", "metallic": "crate_orm.png"}}
        asset = self._records("crate_orm.png", {"crate.json": record}, Image.new("RGB", (8, 8), (250, 100, 30)))
        result = exporters.export(self.project, asset, "unity")
        packaged = json.loads(self._packaged(result, "crate.json").read_text(encoding="utf-8"))
        self.assertEqual(set(packaged["maps"].values()), {"crate_mask.png"})
        self.assertEqual(packaged["mask_channels"], texture.MASK_CHANNELS)

    def test_an_orm_with_another_channel_order_is_a_warning_and_stays(self):
        from PIL import Image

        record = {"maps": {"orm": "rock_orm.png"}, "orm_channels": {"r": "metallic", "g": "roughness", "b": "occlusion"}}
        asset = self._records("rock_orm.png", {"rock.json": record}, Image.new("RGB", (8, 8), (250, 100, 30)))
        result = exporters.export(self.project, asset, "unity")
        self.assertEqual([item["status"] for item in checks_of(result, "TEXTURE-MASK")], ["WARNING"])
        self.assertIn("textures/rock_orm.png", [item["path"] for item in result["files"]])

    def test_a_normal_map_baked_in_blender_records_that_green_points_up(self):
        from types import SimpleNamespace
        from unittest import mock

        from PIL import Image

        from assetforge.steps import blender

        asset = self.project.create_asset("Hero", "blender-flatten", {})
        maps = asset.path("outputs", "maps")
        maps.mkdir(parents=True)
        texture.normal_from_height(Image.open(self.colour)).save(maps / "hero_Body_Normal.png")
        Image.new("RGB", (32, 32), (120, 90, 60)).save(maps / "hero_Body_BaseColor.png")
        report = {"bake": {"size": 32, "device": "OPTIX", "maps_dir": str(maps), "objects": [
            {"object": "Body", "hero_triangles": 9, "triangles": 1, "seconds": 1, "maps": {"normal": "hero_Body_Normal.png", "base": "hero_Body_BaseColor.png"}}]}}
        source = asset.path("outputs", "hero.blend")
        source.write_bytes(b"BLENDER")
        glb = make_glb(asset.path("outputs", "hero-flat.glb"))
        ctx = SimpleNamespace(asset=asset, project=self.project, params={"bake": 512}, validation=[], outputs={"blend": source}, report=lambda *_: None,
                              input=lambda *_: source, artifact=lambda path, role, label="", save=True: asset.add_artifact(path, role, label or None, save=save) and None)
        with mock.patch.object(blender, "_provider", lambda *_: {"path": "blender.exe"}),                 mock.patch.object(blender.adapters, "blender_script", lambda *_, **__: {"report": report}),                 mock.patch.object(type(asset), "path", lambda self, *parts: glb if parts[-1].endswith(".glb") else self.dir.joinpath(*parts)):
            blender._blender_flatten(ctx)
        said = {Path(item["path"]).name: item.get("normal_convention") for item in asset.manifest["artifacts"] if item["role"] == "texture"}
        self.assertEqual(said, {"hero_Body_Normal.png": "opengl", "hero_Body_BaseColor.png": None})

    def test_a_material_maker_set_records_its_convention_and_is_converted(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from unittest import mock

        from PIL import Image

        from assetforge.steps import material

        for made, target, wanted in (("unreal", "godot", "opengl"), ("godot", "unreal", "directx")):
            with self.subTest(made=made, target=target):
                asset = self.project.create_asset("Bricks", "texture-procedural", {})

                def export(exe, graph, name, folder, timeout):
                    folder.mkdir(parents=True)
                    texture.normal_from_height(Image.open(self.colour), convention="directx" if made == "unreal" else "opengl").save(folder / "bricks_normal.png")
                    return {"files": [folder / "bricks_normal.png"], "returncode": 0, "log": ""}

                ctx = SimpleNamespace(asset=asset, params={"target": made}, validation=[], outputs={}, set_pictures=lambda pictures: None,
                                      artifact=asset.add_artifact)
                with mock.patch.multiple(material, _provider=lambda *_: {"path": "mm.exe"}, _graph=lambda *_: Path("bricks.ptex"), _gpu_render_turn=nullcontext,
                                         _gpu_tenants=lambda *_: None, _thumbnails=lambda *_: [], _contact_sheet=lambda *_: None), \
                        mock.patch.multiple(material.matmaker, graph_info=lambda *_: {"material_type": "pbr"}, install_targets=lambda *_: [], export=export):
                    material._material_export(ctx)
                source = asset.path("outputs", f"bricks-{made}", "bricks_normal.png")
                asset.set_primary("image", source)
                result = exporters.export(self.project, complete(asset), target)
                self.assertEqual([item["status"] for item in checks_of(result, "TEXTURE-NORMAL")], ["PASS"])
                self.assertEqual(result["files"][0]["normal_convention"], wanted)
                self.assertNotEqual(result["files"][0]["sha256"], sha256_file(source))

    def test_an_engine_material_file_beside_the_maps_is_copied_not_refused(self):
        asset = self._loose("rock_normal_gl.png")
        path = asset.path("outputs", "rock.tres")
        path.write_text('[gd_resource type="StandardMaterial3D"]\n', encoding="utf-8")
        asset.add_artifact(path, "data", "godot material (tres)")
        result = exporters.export(self.project, asset, "godot")
        self.assertEqual(self._packaged(result, "rock.tres").read_bytes(), path.read_bytes())
        broken = asset.path("outputs", "rock.json")
        broken.write_text("{", encoding="utf-8")
        asset.add_artifact(broken, "data", "material")
        with self.assertRaises(exporters.ExportBlocked):
            exporters.export(self.project, asset, "godot")


def glb_with(path, nodes, roots=None, required=(), moved=()):
    """A GLB of small triangles whose nodes are `nodes`: a name, or a dict of node fields with a name. An animation turns
    the nodes in `moved`."""
    data = make_glb(path).read_bytes()
    length = struct.unpack_from("<I", data, 12)[0]
    doc = json.loads(data[20:20 + length])
    rows = [{"name": item, "mesh": index} if isinstance(item, str) else {"mesh": index, **item} for index, item in enumerate(nodes)]
    doc["nodes"] = [{key: value for key, value in row.items() if value is not None} for row in rows]
    doc["scenes"] = [{"nodes": list(range(len(rows))) if roots is None else roots}]
    doc["meshes"] = [{**doc["meshes"][0], "name": f"Mesh{index}"} for index in range(len(rows))]
    binary = data[28 + length:]
    if any("skin" in row for row in rows):
        start = len(binary)
        binary += bytes(12) + struct.pack("<12f", *[1, 0, 0, 0] * 3)
        doc["buffers"][0]["byteLength"] = len(binary)
        doc["bufferViews"] += [{"buffer": 0, "byteOffset": start, "byteLength": 12}, {"buffer": 0, "byteOffset": start + 12, "byteLength": 48}]
        doc["accessors"] += [{"bufferView": 3, "componentType": 5121, "count": 3, "type": "VEC4"},
                             {"bufferView": 4, "componentType": 5126, "count": 3, "type": "VEC4"}]
        doc["skins"] = [{"joints": [0]}]
        for row in rows:
            if "skin" in row:
                mesh = json.loads(json.dumps(doc["meshes"][row["mesh"]]))
                mesh["primitives"][0]["attributes"].update(JOINTS_0=3, WEIGHTS_0=4)
                doc["meshes"][row["mesh"]] = mesh
    if moved:
        start, first, view = len(binary), len(doc["accessors"]), len(doc["bufferViews"])
        binary += struct.pack("<2f8f", 0, 1, 0, 0, 0, 1, 0, 0, 1, 0)
        doc["buffers"][0]["byteLength"] = len(binary)
        doc["bufferViews"] += [{"buffer": 0, "byteOffset": start, "byteLength": 8}, {"buffer": 0, "byteOffset": start + 8, "byteLength": 32}]
        doc["accessors"] += [{"bufferView": view, "componentType": 5126, "count": 2, "type": "SCALAR", "min": [0], "max": [1]},
                             {"bufferView": view + 1, "componentType": 5126, "count": 2, "type": "VEC4"}]
        doc["animations"] = [{"name": "Open", "samplers": [{"input": first, "output": first + 1}],
                              "channels": [{"sampler": 0, "target": {"node": index, "path": "rotation"}} for index in moved]}]
    if required:
        doc["extensionsUsed"] = doc["extensionsRequired"] = list(required)
    text = json.dumps(doc).encode("utf-8")
    text += b" " * (-len(text) % 4)
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 28 + len(text) + len(binary)) + struct.pack("<II", len(text), 0x4E4F534A) + text
                     + struct.pack("<II", len(binary), 0x004E4942) + binary)
    return path


class EngineMeshTests(unittest.TestCase):
    """Collision names, compressed files and the notes, per engine."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.project = Project.init(self.dir / "project", "Engine meshes")

    def _mesh(self, nodes, **fields):
        asset = self.project.create_asset("Crate", "mesh-collision", {})
        path = glb_with(asset.path("outputs", "crate.glb"), nodes, **fields)
        asset.add_artifact(path, "mesh", "collision")
        asset.set_primary("mesh", path)
        return complete(asset)

    def _export(self, nodes, target, **fields):
        asset = self._mesh(nodes, **fields)
        source = asset.path("outputs", "crate.glb")
        before = sha256_file(source)
        result = exporters.export(self.project, asset, target)
        self.assertEqual(sha256_file(source), before)
        out = Path(result["out_dir"])
        packaged = out / f"{asset.id}.glb"
        self.assertNotEqual(validate_glb(packaged)["status"], "FAIL")
        doc = _parse(packaged)[0]
        shown = [node.get("name") for node in doc["nodes"] if node.get("mesh") is not None]
        return result, shown, (out / "IMPORT.md").read_text(encoding="utf-8"), doc

    def _status(self, result, check_id="COLLISION-NAMES"):
        return [item["status"] for item in checks_of(result, check_id)]

    def test_unreal_gets_ucx_names_for_the_node_each_hull_is_made_for(self):
        for nodes, wanted in (
            (["Crate", "Crate-convcolonly"], ["Crate", "UCX_Crate"]),
            (["Big Crate.001", "Big Crate.001-convcolonly"], ["Big Crate.001", "UCX_Big Crate.001"]),
            (["Crate", "Crate-convcolonly", "Crate-convcolonly.001"], ["Crate", "UCX_Crate_01", "UCX_Crate_02"]),
            (["Crate", "Crate_01", "Crate-convcolonly", "Crate-convcolonly.001", "Crate_01-convcolonly"],
             ["Crate", "Crate_01", "UCX_Crate_02", "UCX_Crate_03", "UCX_Crate_01"]),
            (["Crate", "UCX_Crate_01", "UBX_Crate_02"], ["Crate", "UCX_Crate_01", "UBX_Crate_02"]),
            (["Crate", "Collision-convcolonly"], ["Crate", "UCX_Crate"]),
        ):
            with self.subTest(nodes=nodes):
                result, shown, _, _ = self._export(nodes, "unreal")
                self.assertEqual(shown, wanted)
                self.assertEqual(self._status(result), ["PASS"])

    def test_a_hull_unreal_has_no_mesh_for_leaves_the_package_with_a_warning(self):
        lid = {"name": "Lid", "children": [3]}
        result, shown, notes, doc = self._export(["Crate", lid, "Collision-convcolonly", "Grip", "Grip-convcolonly"], "unreal", roots=[0, 1, 2, 4])
        self.assertEqual(shown, ["Crate", "Lid", "Grip", "UCX_Grip"])
        self.assertEqual(self._status(result), ["WARNING"])
        self.assertIn("Collision-convcolonly", checks_of(result, "COLLISION-NAMES")[0]["detail"])
        self.assertIn("The `UCX_` meshes", notes)
        self.assertEqual([mesh["name"] for mesh in doc["meshes"]], ["Mesh0", "Mesh1", "Mesh3", "Mesh4"])
        self.assertEqual([node.get("mesh") for node in doc["nodes"]], [0, 1, None, 2, 3])
        self.assertEqual(doc["scenes"][0]["nodes"], [0, 1, 4])

    def test_a_package_without_any_ucx_mesh_does_not_speak_of_them(self):
        result, shown, notes, _ = self._export(["Crate", "Lid", "Collision-convcolonly"], "unreal")
        self.assertEqual(shown, ["Crate", "Lid"])
        self.assertNotIn("UCX_", checks_of(result, "COLLISION-NAMES")[0]["detail"])
        self.assertNotIn("UCX_", notes)
        self.assertIn("left out", notes)

    def test_a_hull_of_a_skinned_mesh_is_no_static_mesh_in_unreal(self):
        result, shown, _, _ = self._export(["Bone", {"name": "Body", "skin": 0}, "Body-convcolonly", "Hat"], "unreal")
        self.assertEqual(shown, ["Bone", "Body", "Hat"])
        self.assertEqual(self._status(result), ["WARNING"])

    def test_a_hull_unreal_would_use_stays_as_it_is(self):
        """The names Unreal Engine 5.9 takes: any character it does not know as "_", either case, one more _part on the
        hull, a duplicate number on the mesh, and the common name of LOD0_ and LOD1_ meshes."""
        for nodes in (["Crate", "Lid", "UCX_Crate", "UCX_Crate.001"], ["Crate", "Lid", "UCX_Crate_left", "UCX_Crate_right"], ["Crate", "Lid", "UCX_crate"],
                      ["House_01", "Shed", "UCX_House"], ["House_01", "Shed", "UBX_House_b"], ["Big Crate.A", "Lid", "ucx_big_crate_a_02"],
                      ["LOD0_Crate", "LOD1_Crate", "Lid", "UCX_Crate"]):
            with self.subTest(nodes=nodes):
                asset = self._mesh(nodes)
                result = exporters.export(self.project, asset, "unreal")
                self.assertEqual(self._status(result), ["PASS"])
                self.assertEqual(result["files"][0]["sha256"], sha256_file(asset.path("outputs", "crate.glb")))

    def test_a_godot_hull_finds_its_mesh_by_the_same_rule(self):
        for nodes, wanted in ((["Crate", "Lid", "Crate_left-convcolonly", "crate_right-convcolonly"], ["UCX_Crate_01", "UCX_Crate_02"]),
                              (["Crate", "Lid", "Crate-convcolonly", "UCX_Crate_01", "Crate-convcolonly.001"], ["UCX_Crate_02", "UCX_Crate_01", "UCX_Crate_03"]),
                              (["LOD0_Crate", "LOD1_Crate", "Lid", "LOD0_Crate-convcolonly"], ["UCX_Crate"])):
            with self.subTest(nodes=nodes):
                result, shown, _, _ = self._export(nodes, "unreal")
                self.assertEqual([name for name in shown if name.startswith("UCX_")], wanted)
                self.assertEqual(self._status(result), ["PASS"])

    def test_an_animated_mesh_is_no_static_mesh_in_unreal(self):
        hinge = {"name": "Hinge", "mesh": None, "children": [1]}
        for nodes, options in (([hinge, "Door", "Frame", "Door-convcolonly", "Frame-convcolonly"], {"roots": [0, 2, 3, 4], "moved": [0]}),
                               (["Frame", "Door", "Door-convcolonly", "Frame-convcolonly"], {"moved": [1]}),
                               (["Frame", "Door", "UCX_Door", "UCX_Frame"], {"moved": [1, 2]}),
                               (["Frame", {"name": "Door", "mesh": 1}, {"name": "Gate", "mesh": 1}, "Door-convcolonly", "Frame-convcolonly"], {"moved": [2]})):
            with self.subTest(nodes=nodes):
                result, shown, notes, _ = self._export(nodes, "unreal", **options)
                self.assertEqual([name for name in shown if "UCX" in name or "colonly" in name], ["UCX_Frame"])
                self.assertEqual(self._status(result), ["WARNING"])
                self.assertIn("skeletal mesh", checks_of(result, "COLLISION-NAMES")[0]["detail"])
                self.assertIn("skeletal mesh", notes)
        result, shown, _, _ = self._export([{"name": "Bone", "children": [2]}, {"name": "Body", "skin": 0}, "Hat", "Hat-convcolonly"], "unreal", roots=[0, 1, 3], moved=[0])
        self.assertIn("UCX_Hat", shown, "an animated bone does not make the mesh it carries skeletal")

    def test_a_hull_goes_to_the_only_mesh_only_when_it_names_no_other(self):
        result, shown, _, _ = self._export(["Hat", {"name": "Body", "skin": 0}, "Body-convcolonly", "Hat-convcolonly"], "unreal")
        self.assertEqual(shown, ["Hat", "Body", "UCX_Hat"])
        self.assertEqual(self._status(result), ["WARNING"])
        self.assertIn("Body-convcolonly", checks_of(result, "COLLISION-NAMES")[0]["detail"])
        _, shown, _, _ = self._export(["Hat", {"name": "Body", "skin": 0}, "Collision-convcolonly"], "unreal")
        self.assertEqual(shown, ["Hat", "Body"], "one hull around both is not the collision of one of them")

    def test_meshes_that_share_a_name(self):
        result, shown, _, _ = self._export(["Crate", "Crate", "Crate-convcolonly", "Crate-convcolonly"], "unreal")
        self.assertEqual(shown, ["Crate", "Crate"])
        self.assertEqual(self._status(result), ["WARNING"])
        self.assertIn("its own name", checks_of(result, "COLLISION-NAMES")[0]["detail"])
        self.assertEqual(result["files"][0]["removed_nodes"], ["Crate-convcolonly", "Crate-convcolonly"])
        result, shown, _, _ = self._export(["Crate", "Crate", "UCX_Crate"], "unreal")
        self.assertEqual(shown, ["Crate", "Crate", "UCX_Crate"], "Unreal gives it to the first of them")
        self.assertEqual(self._status(result), ["WARNING"])

    def test_every_renamed_node_is_recorded(self):
        result, shown, _, _ = self._export(["Crate", "Crate-convcolonly", "Crate-convcolonly"], "unreal")
        self.assertEqual(shown, ["Crate", "UCX_Crate_01", "UCX_Crate_02"])
        self.assertEqual(result["files"][0]["renamed_nodes"], [{"node": 1, "from": "Crate-convcolonly", "to": "UCX_Crate_01"},
                                                                 {"node": 2, "from": "Crate-convcolonly", "to": "UCX_Crate_02"}])

    def test_a_mesh_named_like_its_parent_gets_a_name_a_hull_can_use(self):
        """Unreal gives the second node of one name a suffix nobody can know, so no hull would find it."""
        group = {"name": "Crate", "mesh": None, "children": [1]}
        for hull in ("Crate-convcolonly", "UCX_Crate"):
            with self.subTest(hull=hull):
                result, shown, _, doc = self._export([group, "Crate", "Lid", hull], "unreal", roots=[0, 2, 3])
                self.assertEqual(shown, ["Crate_2", "Lid", "UCX_Crate_2"])
                self.assertEqual(doc["nodes"][0]["name"], "Crate")
                self.assertEqual(self._status(result), ["PASS"])

    def test_a_file_of_hulls_alone_is_left_with_a_warning(self):
        result, shown, _, _ = self._export(["Crate-convcolonly", "Lid-convcolonly"], "unreal")
        self.assertEqual(shown, ["Crate-convcolonly", "Lid-convcolonly"])
        self.assertEqual(self._status(result), ["WARNING"])

    def test_an_exact_collision_mesh_is_a_warning_in_unreal_because_it_becomes_convex(self):
        result, shown, _, _ = self._export(["Wall", "Wall-colonly"], "unreal")
        self.assertEqual(shown, ["Wall", "UCX_Wall"])
        self.assertEqual(self._status(result), ["WARNING"])
        self.assertIn("convex", checks_of(result, "COLLISION-NAMES")[0]["detail"])

    def test_godot_keeps_its_hints_and_gets_them_for_unreal_names(self):
        result, shown, _, _ = self._export(["Crate", "Crate-convcolonly"], "godot")
        self.assertEqual(shown, ["Crate", "Crate-convcolonly"])
        self.assertEqual(self._status(result), ["PASS"])
        result, shown, _, _ = self._export(["Crate", "UCX_Crate_01", "UCX_Crate_02"], "godot")
        self.assertEqual(shown, ["Crate", "Crate_01-convcolonly", "Crate_02-convcolonly"])
        self.assertEqual(self._status(result), ["PASS"])

    def test_unity_gets_a_warning_and_the_script_that_makes_colliders(self):
        result, shown, notes, _ = self._export(["Crate", "Crate-convcolonly"], "unity")
        self.assertEqual(shown, ["Crate", "Crate-convcolonly"])
        self.assertEqual(self._status(result), ["WARNING"])
        self.assertIn("Editor~/AssetForgeColliders.cs", [item["path"] for item in result["files"]])
        self.assertTrue((Path(result["out_dir"]) / "Editor~" / "AssetForgeColliders.cs").is_file(), "Unity compiles nothing in a folder that ends in ~")
        self.assertIn("Tools > AssetForge > Make Colliders", notes)
        self.assertIn("once per project", notes)
        result, _, notes, _ = self._export(["Crate"], "unity")
        self.assertEqual([Path(item["path"]).suffix for item in result["files"]], [".glb"])
        self.assertNotIn("Make Colliders", notes)

    def test_other_targets_warn_and_get_the_file_unchanged(self):
        for target in ("generic", "roblox"):
            asset = self._mesh(["Crate", "Crate-convcolonly"])
            result = exporters.export(self.project, asset, target)
            self.assertEqual(self._status(result), ["WARNING"])
            self.assertEqual(result["files"][0]["sha256"], sha256_file(asset.path("outputs", "crate.glb")))
            self.assertEqual(checks_of(exporters.export(self.project, self._mesh(["Crate"]), target), "COLLISION-NAMES"), [])

    def test_a_file_the_engine_cannot_read_is_refused_with_what_to_export_instead(self):
        geometry = ("EXT_meshopt_compression", "KHR_meshopt_compression")
        for target, extensions in (("unreal", (*geometry, "KHR_texture_basisu", "EXT_texture_webp")), ("unity", ("KHR_meshopt_compression", "EXT_texture_webp")),
                                   ("godot", (*geometry, "KHR_draco_mesh_compression", "KHR_mesh_quantization"))):
            for extension in extensions:
                with self.subTest(target=target, extension=extension):
                    asset = self._mesh(["Crate"], required=[extension])
                    with self.assertRaises(exporters.ExportBlocked) as caught:
                        exporters.export(self.project, asset, target)
                    self.assertIn(extension, str(caught.exception))
                    self.assertIn("Export the model it was packed from", str(caught.exception))
                    self.assertEqual("mesh-convert" in str(caught.exception), "textur" not in extension)
                    self.assertFalse((asset.folder / "exports" / target).exists())
        # Blender drops KTX2 textures, so it is no way out for a file that also holds them.
        with self.assertRaises(exporters.ExportBlocked) as caught:
            exporters.export(self.project, self._mesh(["Crate"], required=["EXT_meshopt_compression", "KHR_texture_basisu"]), "godot")
        self.assertNotIn("mesh-convert", str(caught.exception))

    def test_an_extension_unity_needs_a_package_for_is_named_with_it(self):
        for extension, package in (("KHR_draco_mesh_compression", "com.unity.cloud.draco"), ("KHR_texture_basisu", "com.unity.cloud.ktx"),
                                   ("EXT_meshopt_compression", "com.unity.meshopt.decompress")):
            with self.subTest(extension=extension):
                result, _, notes, _ = self._export(["Crate"], "unity", required=[extension])
                self.assertEqual(self._status(result, "GLTF-EXTENSIONS"), ["WARNING"])
                self.assertIn(package, checks_of(result, "GLTF-EXTENSIONS")[0]["detail"])
                self.assertIn(package, notes)

    def test_extensions_an_engine_reads_pass_and_unknown_ones_warn(self):
        for target in ("godot", "unity", "unreal"):
            result, _, _, _ = self._export(["Crate"], target, required=["KHR_texture_transform"])
            self.assertEqual(self._status(result, "GLTF-EXTENSIONS"), ["PASS"])
            result, _, _, _ = self._export(["Crate"], target, required=["VENDOR_new_thing"])
            self.assertEqual(self._status(result, "GLTF-EXTENSIONS"), ["WARNING"])
        result, _, _, _ = self._export(["Crate"], "generic", required=["EXT_meshopt_compression"])
        self.assertEqual(self._status(result, "GLTF-EXTENSIONS"), [])

    def test_a_project_profile_can_lift_a_refusal(self):
        folder = self.project.root / "profiles"
        folder.mkdir()
        (folder / "own.json").write_text(json.dumps({"extends": "unreal", "gltf": {"refuses": [], "reads": ["EXT_meshopt_compression"]}}), encoding="utf-8")
        result, _, _, _ = self._export(["Crate"], "own", required=["EXT_meshopt_compression"])
        self.assertEqual(self._status(result, "GLTF-EXTENSIONS"), ["PASS"])

    def test_the_notes_name_the_engines_own_lod_route(self):
        for target, words in (("godot", "LOD"), ("unreal", "Nanite"), ("unity", "Mesh LOD")):
            _, _, notes, _ = self._export(["Crate"], target)
            self.assertIn(words, notes)
        for target in ("generic", "roblox"):
            self.assertNotIn("LOD", self._export(["Crate"], target)[2])


if __name__ == "__main__":
    unittest.main()
