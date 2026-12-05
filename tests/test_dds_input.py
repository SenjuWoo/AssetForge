import struct
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT

sys.path.insert(0, str(ROOT / "src"))

from assetforge import images, probe, recipes, runner  # noqa: E402
from assetforge.store import Project  # noqa: E402


@unittest.skipUnless(images.available(), "Pillow is not installed")
class DdsInputTests(unittest.TestCase):
    """A game DDS is an input picture, including one whose header leaves out DDSD_CAPS and DDSD_PIXELFORMAT."""

    def setUp(self):
        from PIL import Image

        self.tmp = tempfile.TemporaryDirectory()
        self.source = Path(self.tmp.name) / "rock.dds"
        Image.new("RGBA", (32, 32), (90, 80, 70, 255)).save(self.source, "DDS", pixel_format="DXT5")
        data = bytearray(self.source.read_bytes())
        struct.pack_into("<I", data, 8, 0x20006)
        self.source.write_bytes(bytes(data))

    def tearDown(self):
        self.tmp.cleanup()

    def test_probe_reads_dds_as_image(self):
        self.assertEqual(probe.probe(self.source)["kind"], "image")

    def test_image_prep_converts_dds_without_touching_the_source(self):
        before = self.source.read_bytes()
        project = Project.init(Path(self.tmp.name) / "project", "DDS")
        recipe = recipes.get("image-prep", project)
        params = recipes.resolve_params(recipe, {"format": "png"})
        _job, asset, _ = runner.execute(project, recipe, {"image": self.source}, params)
        self.assertEqual(asset.manifest["status"], "COMPLETE")
        self.assertEqual(self.source.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
