"""Random sets of normal maps with a known direction, exported through chains of engines, each package being the source
of the next. Whatever a package says about a map (export.json, material record, file name, PASS) has to agree with its
pixels. ASSETFORGE_DIRECTION_RUNS sets how many sets are made (25)."""

from __future__ import annotations

import json
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from assetforge import exporters, texture  # noqa: E402
from assetforge.store import Project  # noqa: E402

WANTED = {"unreal": "directx", "godot": "opengl", "unity": "opengl"}
STEMS = ("rock_normal", "RockNormal", "T_Rock_Normal", "rock-nrm", "tile_1_normal", "tile1_normal", "a", "detail", "rocknormal", "ROCK_NORMAL", "wall normal")
WORDS = {"opengl": ("_gl", "_GL", "_opengl", "-OpenGL", "GL"), "directx": ("_dx", "_DX", "_directx", "-DirectX", "DX")}
KINDS = ("normal", "detail_normal", "detailNormal", "normalTexture", "clearcoatNormalMap", "normal_gl", "normal_dx", "normal2")


def pictures(count: int) -> dict[int, dict[str, object]]:
    """Normal maps of different small reliefs, each in both directions."""
    from PIL import Image, ImageChops

    made = {}
    for seed in range(count):
        dice = random.Random(seed)
        height = Image.new("L", (24, 24), 90)
        for _ in range(5):
            x, y = dice.randrange(18), dice.randrange(18)
            height.paste(dice.randrange(40, 240), (x, y, x + dice.randrange(3, 8), y + dice.randrange(3, 8)))
        up = texture.normal_from_height(height).convert("RGB")
        red, green, blue = up.split()
        made[seed] = {"opengl": up, "directx": Image.merge("RGB", (red, ImageChops.invert(green), blue))}
    return made


class DirectionTests(unittest.TestCase):
    def setUp(self):
        self.maps = pictures(12)
        self.known = {picture.tobytes(): (seed, way) for seed, ways in self.maps.items() for way, picture in ways.items()}

    def _truth(self, path: Path) -> tuple[int, str]:
        from PIL import Image

        with Image.open(path) as image:
            return self.known[image.convert("RGB").tobytes()]

    def _source(self, dice: random.Random) -> tuple[dict, dict, str]:
        """Files with what they truly are, a true (perhaps silent) record, and the file an engine's own material names."""
        files, stated, maps = {}, {}, {}
        for _ in range(dice.randint(1, 3)):
            way, stem = dice.choice(list(WORDS)), dice.choice(STEMS)
            if dice.random() < 0.5:
                word = dice.choice(WORDS[way])
                stem += word if stem.lower().endswith(("normal", "nrm")) or word[0] in "_-" else "_" + word
            name = stem + dice.choice((".png", ".png", ".png", ".dds"))
            if name.lower() in map(str.lower, files):
                continue
            files[name] = (dice.randrange(12), way)
            kind = dice.choice(KINDS)
            if dice.random() < 0.6 and kind not in maps and texture.named_convention(kind) in ("", way):
                maps[kind], stated[kind] = name, way
        record = {"maps": maps}
        # One word is true when it holds for every kind that does not name its own direction.
        silent = {way for kind, way in stated.items() if len(stated) == 1 or not texture.named_convention(kind)}
        how = dice.choice(("nothing", "each", "some", "one word"))
        if how == "each":
            record["normal_convention"] = stated
        elif how == "some":
            record["normal_convention"] = {kind: way for kind, way in stated.items() if dice.random() < 0.5}
        elif how == "one word" and len(silent) == 1:
            record["normal_convention"] = silent.pop()
        return files, record, dice.choice(list(files)) if dice.random() < 0.25 else ""

    def _asset(self, project: Project, write: dict):
        """An asset of these files: {name: function that writes it}."""
        asset = project.create_asset("Maps", "image-optimize", {})
        for name, put in write.items():
            path = asset.path("outputs", name)
            put(path)
            picture = path.suffix in (".png", ".dds")
            asset.add_artifact(path, "texture" if picture else "data", "deliverable")
            if picture:
                asset.set_primary("image", path)
        asset.manifest["status"] = "COMPLETE"
        asset.save()
        return asset

    def _agrees(self, result: dict, files: dict, record: dict) -> dict:
        folder = Path(result["out_dir"])
        packed = {}
        for item in result["files"]:
            path = folder / item["path"]
            if path.suffix in (".png", ".dds"):
                seed, way = packed[path.name] = self._truth(path)
                self.assertEqual(item.get("normal_convention", way), way, "export.json")
                self.assertIn(texture.named_convention(path.stem), ("", way), "a file name")
        self.assertEqual(sorted(seed for seed, _ in packed.values()), sorted(seed for seed, _ in files.values()), "a map is lost")
        for check in result["checks"]:
            if check["id"] == "TEXTURE-NORMAL" and check["status"] == "PASS" and "beside it is the one" not in check["detail"]:
                renamed = check["detail"].partition("the packaged copy, ")[2].partition(", was turned")[0]
                self.assertEqual(packed[renamed or check["artifact"]][1], WANTED[result["target"]], check["detail"])
        if record["maps"]:
            data = json.loads((folder / "textures" / "rock.json").read_text(encoding="utf-8"))
            self.assertEqual(len(data["maps"]), len(record["maps"]), "an entry of the record is lost")
            stated = data.get("normal_convention")
            for kind, name in data["maps"].items():
                self.assertIn(stated.get(kind) if isinstance(stated, dict) else stated, (None, packed[name][1]), "the record")
        return packed

    def test_every_claim_of_a_package_agrees_with_the_pixels(self):
        for run in range(int(os.environ.get("ASSETFORGE_DIRECTION_RUNS") or 25)):
            dice = random.Random(run)
            files, record, held = self._source(dice)
            write = {name: self.maps[seed][way].save for name, (seed, way) in files.items()}
            if record["maps"]:
                write["rock.json"] = lambda path, record=record: path.write_text(json.dumps(record), encoding="utf-8")
            if held:
                write["rock.tres"] = lambda path, held=held: path.write_text(f'path="res://{held}"', encoding="utf-8")
            with tempfile.TemporaryDirectory() as folder:
                project = Project.init(Path(folder) / "project", "Directions")
                asset = self._asset(project, write)
                for step in range(3):
                    engine = dice.choice(list(WANTED))
                    with self.subTest(run=run, step=step, engine=engine, files=files, record=record, held=held):
                        result = exporters.export(project, asset, engine)
                        files = self._agrees(result, files, record)
                    textures = Path(result["out_dir"]) / "textures"
                    asset = self._asset(project, {path.name: lambda target, path=path: target.write_bytes(path.read_bytes()) for path in textures.iterdir()})


if __name__ == "__main__":
    unittest.main()
