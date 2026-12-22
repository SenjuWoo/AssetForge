"""Body fitting works with synthetic masks and poses, without network or model weights."""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from helpers import ROOT

sys.path.insert(0, str(ROOT / "src"))
from assetforge import charbaby_fit as fit

try:
    import numpy as np
    from PIL import Image
except ImportError:
    np = None


BASE = {"phenotype": {"height": .55, "weight": .4}, "targets": {"custom": .2}}


class BodyFitTests(unittest.TestCase):
    def test_no_data_no_change(self):
        for refs in ({}, {"three_quarter": "ignored"}, {"front": "nonexistent.png"}):
            result = fit.fit_body(refs, BASE)
            self.assertEqual(result["status"], "unchanged")
            self.assertEqual(result["targets"], BASE["targets"])
            self.assertTrue(result["warnings"])
            json.dumps(result, allow_nan=False)

    def test_mpfb_only(self):
        for override in ({"adapter": "custom"}, {"source_blend_path": "seed.blend"}):
            with patch.object(fit, "_read") as read:
                result = fit.fit_body({"front": "unused"}, {**BASE, **override})
                read.assert_not_called()
                self.assertEqual(result["status"], "unchanged")


@unittest.skipIf(np is None, "needs images extra")
class Measurements(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def mask(self, width, *, alpha=False, cropped=False):
        arr = np.zeros((1040, 500), dtype=np.uint8)
        arr[20:1020, 200:300] = 255
        arr[190:600, 250 - width // 2:250 + width // 2] = 255
        if cropped:
            arr[0:25, 230:270] = 255
        path = self.root / f"{width}-{cropped}.png"
        im = Image.fromarray(arr)
        if alpha:
            im = im.convert("RGBA")
            im.putalpha(Image.fromarray(arr))
        im.save(path)
        return str(path)

    def test_mask_axis_independence_and_target_directions(self):
        base = copy.deepcopy(BASE)
        result = fit.fit_body({"body_front": self.mask(240, alpha=True),
                               "body_profile": self.mask(100)}, base)
        self.assertEqual(base, BASE)
        self.assertEqual(result["phenotype"], BASE["phenotype"])
        self.assertEqual(result["status"], "fitted")
        self.assertEqual(result["measurements"]["hip-scale-horiz"], .24)
        self.assertEqual(result["measurements"]["hip-scale-depth"], .10)
        self.assertGreater(result["targets"]["hip-scale-horiz-incr"], 0)
        self.assertGreater(result["targets"]["hip-scale-depth-decr"], 0)
        self.assertTrue(all(0 <= x <= 1 for x in result["targets"].values()))
        json.dumps(result, allow_nan=False)

    def test_no_fake_profile_or_overwrite(self):
        key = "hip-scale-horiz-decr"
        result = fit.fit_body({"body_front": self.mask(240)}, {**BASE, "targets": {key: .25}})
        self.assertEqual(result["targets"][key], .25)
        self.assertNotIn("hip-scale-horiz-incr", result["targets"])
        self.assertFalse(any("depth" in k for k in result["targets"]))

    def test_cropped_mask_and_opaque_photo_are_not_body_measurements(self):
        path = self.root / "opaque.png"
        Image.new("RGB", (1024, 1024), "white").save(path)
        for refs in ({"body_front": self.mask(220, cropped=True)}, {"body_front": str(path)},
                     {"front": self.mask(220)}):
            result = fit.fit_body(refs, BASE)
            self.assertEqual(result["targets"], BASE["targets"])

    def test_pose_crop_uses_visible_bands_and_rejects_merged_arms(self):
        mask = np.zeros((600, 500), dtype=bool)
        mask[:, 130:370] = True
        pose = [(0., 0., 0.)] * 33
        pose[11:13] = [(145, 100, .99), (355, 100, .99)]
        pose[23:25] = [(180, 390, .99), (320, 390, .99)]
        pose[13] = (145, 320, .99)
        with patch.object(fit, "_read", return_value=(mask, pose, "pose+segmentation")):
            result = fit.fit_body({"front": "frame"}, BASE)
            self.assertEqual(result["confidence"], {"hip-scale-horiz": .45})
            self.assertIn("hip-scale-horiz-incr", result["targets"])
            self.assertEqual(result["phenotype"]["height"], .55)
            pose[23] = (180, 720, .4)
            self.assertEqual(fit.fit_body({"front": "frame"}, BASE)["status"], "unchanged")
