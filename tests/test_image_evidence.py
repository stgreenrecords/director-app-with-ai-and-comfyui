from pathlib import Path
import tempfile
import unittest
import sys
import numpy as np
from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import frame_pair
import image_evidence


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.rect = [.1, .1, .9, .9]
        rng = np.random.default_rng(42)
        self.image = Image.fromarray(rng.integers(10, 220, size=(480, 640), dtype=np.uint8)).convert("RGB")

    def test_orientation_no_overwrite_and_invalid_regions(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "still.jpg"
            exif = Image.Exif()
            exif[274] = 6
            self.image.save(p, exif=exif)
            source = p.read_bytes()
            info = frame_pair.review([p], self.rect, False)
            self.assertEqual(info["images"][0]["size"], [480, 640])
            self.assertIsNone(info["pair"])
            self.assertEqual(source, p.read_bytes())
            with self.assertRaises(ValueError):
                frame_pair.review([p], [0, 0, 1, 2], False)
            with self.assertRaises(ValueError):
                image_evidence.box_for((50, 50), [0, float("nan"), 1, 1])

    def test_matching_untextured_regions_are_insufficient(self):
        white = Image.new("RGB", (200, 200), (255, 255, 255))
        evidence = image_evidence.inspect(white, self.rect)
        self.assertEqual(evidence["white_pct"], 100)
        self.assertEqual(evidence["white_patch"], 160**2)
        self.assertEqual(evidence["metrics"]["fine"], 0)
        self.assertIn("reason", frame_pair.compare(white, white, self.rect))
        self.assertIn("reason", frame_pair.compare(self.image, white, self.rect))

    def test_common_scale_and_blur(self):
        same = frame_pair.compare(self.image, self.image, self.rect)
        self.assertFalse(same["inspect_loss"])
        self.assertEqual(same["offset"], [0, 0])
        blurred = self.image.filter(ImageFilter.GaussianBlur(radius=1.3))
        info = frame_pair.compare(self.image, blurred, self.rect)
        self.assertTrue(info["inspect_loss"], info.get("reason"))

    def test_transparency_and_unsupported_comparison(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "still.png"
            Image.new("RGBA", (30, 30), (0, 0, 0, 0)).save(p)
            with self.assertRaises(ValueError):
                image_evidence.decode(p)
            self.image.save(p)
            self.assertNotIn("normalized", frame_pair.review([p, p], self.rect, False)["pair"])


if __name__ == "__main__":
    unittest.main()
