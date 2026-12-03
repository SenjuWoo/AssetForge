"""image-finish: the tone curve is monotone and the pass keeps size and alpha."""
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT

sys.path.insert(0, str(ROOT / "src"))

from assetforge import images  # noqa: E402

try:
    from PIL import Image, ImageDraw
    PIL_OK = True
except ImportError:  # pragma: no cover
    PIL_OK = False


class Curve(unittest.TestCase):
    def test_gentle_s_is_monotone_and_keeps_black_and_white(self):
        table = images.curve_lut(images.CURVES["gentle-s"])
        self.assertEqual((table[0], table[255]), (0, 255))
        self.assertTrue(all(b >= a for a, b in zip(table, table[1:])))
        self.assertLess(table[64], 64)   # lower mids go down
        self.assertGreater(table[191], 191)  # upper mids go up


@unittest.skipUnless(PIL_OK, "Pillow is not installed")
class Finish(unittest.TestCase):
    def test_size_and_alpha_are_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "a.png", Path(tmp) / "b.png"
            image = Image.new("RGBA", (64, 48), (0, 0, 0, 0))
            ImageDraw.Draw(image).ellipse((8, 8, 56, 40), fill=(180, 90, 60, 255))
            image.save(src)
            info = images.finish(src, out)
            self.assertEqual((info["width"], info["height"], info["alpha"]), (64, 48, True))
            with Image.open(out) as result:
                self.assertEqual(result.getchannel("A").tobytes(), image.getchannel("A").tobytes())
            self.assertGreater(info["mean_change"], 0)

    def test_unknown_curve_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "a.png"
            Image.new("RGB", (8, 8)).save(src)
            with self.assertRaises(images.ImageError):
                images.finish(src, Path(tmp) / "b.png", curve="wild")


if __name__ == "__main__":
    unittest.main()
