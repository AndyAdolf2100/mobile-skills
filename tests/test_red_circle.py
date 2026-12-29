import runpy
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "shared/red-circle-docs/scripts/annotate.py"
helpers = runpy.run_path(str(SCRIPT))
annotate, layout = helpers["annotate"], helpers["layout"]
SIZE = (390, 420)
FIRST = ("1.1", 287, 16, 90, 62, "left")
SECOND = ("1.2", 26, 160, 178, 62, "right")

try:
    from PIL import Image, PngImagePlugin, __version__

    HAS_PILLOW = tuple(map(int, __version__.split(".")[:2])) >= (10, 1)
except ImportError:
    HAS_PILLOW = False


class RedCircle(unittest.TestCase):
    def test_marks_and_auto_side_respect_all_targets(self):
        scale, plan = layout(SIZE, [(*FIRST[:-1], "auto"), SECOND])
        self.assertEqual(scale, 1)
        self.assertEqual([row[0] for row in plan], ["1.1", "1.2"])
        self.assertLess(plan[0][2][2], FIRST[1])
        self.assertGreater(plan[1][2][0], SECOND[1] + SECOND[3])
        _, occupied = layout(
            SIZE,
            [
                ("2.1", 100, 120, 60, 40, "auto"),
                ("2.2", 170, 120, 60, 40, "right"),
            ],
        )
        self.assertLess(occupied[0][2][2], 100)

    def test_rejects_invalid_numbers_bounds_and_collisions(self):
        for marks in [
            [],
            [("1", *FIRST[1:])],
            [FIRST, ("1.1", *SECOND[1:])],
            [(*FIRST[:-1], "right")],
            [(*FIRST[:-1], "bad")],
            [("1.1", -1, 40, 80, 40, "auto")],
            [("1.1", 20, 400, 80, 40, "top")],
            [("1.1", 0, 0, 390, 420, "auto")],
            [FIRST, ("1.2", 280, 10, 45, 30, "top")],
            [FIRST, ("1.2", 170, 10, 50, 60, "right")],
        ]:
            with self.subTest(marks=marks), self.assertRaises(ValueError):
                layout(SIZE, marks)

    def test_never_overwrites_existing_files_even_without_pillow(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, output = Path(tmp) / "source.png", Path(tmp) / "output.png"
            for existing in (source, output):
                existing.write_bytes(b"untouched")
                with self.assertRaises(FileExistsError):
                    annotate(source, existing, [FIRST])
                self.assertEqual(existing.read_bytes(), b"untouched")

    @unittest.skipUnless(HAS_PILLOW, "Drawing requires Pillow >= 10.1")
    def test_marks_on_synthetic_png_leave_input_and_other_pixels_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, output = Path(tmp) / "source.png", Path(tmp) / "output.png"
            meta = PngImagePlugin.PngInfo()
            meta.add_text("Comment", "mock source")
            Image.new("RGB", SIZE, "#123456").save(source, pnginfo=meta)
            original = source.read_bytes()
            with self.assertRaises(ValueError):
                annotate(source, output, [FIRST, (*SECOND[:-1], "left")])
            self.assertFalse(output.exists())
            annotate(source, output, [FIRST, SECOND])
            self.assertEqual(source.read_bytes(), original)
            with Image.open(output) as result:
                self.assertEqual(result.size, SIZE)
                self.assertNotIn("Comment", result.info)
                self.assertEqual(result.getpixel((0, 0)), (18, 52, 86, 255))
                for _, (x, y, r, b), badge in layout(SIZE, [FIRST, SECOND])[1]:
                    self.assertEqual(
                        result.getpixel(((x + r) // 2, y)), (216, 40, 50, 255)
                    )
                    self.assertEqual(
                        result.getpixel(((x + r) // 2, (y + b) // 2)), (18, 52, 86, 255)
                    )
                    self.assertIn(
                        (255, 255, 255, 255),
                        [c for _, c in result.crop(badge).getcolors(4096)],
                    )
