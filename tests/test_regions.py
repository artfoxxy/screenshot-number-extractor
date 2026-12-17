import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from digitshot.ocr import normalize_number, repair_with_glyphs
from digitshot.preprocess import Glyphs
from digitshot.regions import Region, RegionError, parse_box_arg, parse_region_data, resolve_box


class NormalizeTest(unittest.TestCase):
    def test_keeps_decimal_text(self) -> None:
        self.assertEqual(normalize_number(" 12.34 "), "12.34")
        self.assertEqual(normalize_number("220.0"), "220.0")
        self.assertEqual(normalize_number("0.08"), "0.08")
        self.assertEqual(normalize_number("-3.5"), "-3.5")

    def test_fills_missing_leading_zero(self) -> None:
        self.assertEqual(normalize_number(".5"), "0.5")
        self.assertEqual(normalize_number("-.5"), "-0.5")

    def test_rejects_noise(self) -> None:
        self.assertIsNone(normalize_number(""))
        self.assertIsNone(normalize_number("12.3.4"))
        self.assertIsNone(normalize_number("abc"))
        self.assertIsNone(normalize_number("."))


class RepairTest(unittest.TestCase):
    def test_inserts_dot_where_glyphs_saw_it(self) -> None:
        glyphs = Glyphs(digit_count=4, dot_count=1, dot_after=2, confident=True, score=30)
        self.assertEqual(repair_with_glyphs("1234", glyphs), "12.34")
        self.assertEqual(repair_with_glyphs("-1234", glyphs), "-12.34")

    def test_refuses_when_digit_count_disagrees(self) -> None:
        glyphs = Glyphs(digit_count=4, dot_count=1, dot_after=2, confident=True, score=30)
        self.assertIsNone(repair_with_glyphs("123", glyphs))
        glyphs = Glyphs(digit_count=4, dot_count=1, dot_after=2, confident=False, score=0)
        self.assertIsNone(repair_with_glyphs("1234", glyphs))


class RegionTest(unittest.TestCase):
    def test_ratio_box_maps_onto_pixels(self) -> None:
        region_file = parse_region_data(
            {
                "coords": "ratio",
                "regions": [{"name": "电压", "x": 0.1, "y": 0.2, "width": 0.25, "height": 0.1}],
            }
        )
        box = resolve_box(region_file.regions[0], region_file.coords, 1000, 500)
        self.assertEqual(box, (100, 100, 250, 50))

    def test_clamps_pixel_box_inside_the_image(self) -> None:
        region = Region("电压", -20, 10, 80, 40)
        self.assertEqual(resolve_box(region, "pixel", 100, 80), (0, 10, 60, 40))

    def test_rejects_ratio_above_one(self) -> None:
        with self.assertRaises(RegionError):
            parse_region_data(
                {"coords": "ratio", "regions": [{"name": "电压", "x": 2, "y": 0, "width": 1, "height": 1}]}
            )

    def test_box_argument(self) -> None:
        region = parse_box_arg("电压:10,20,30,40", 0)
        self.assertEqual(region, Region("电压", 10, 20, 30, 40))
        unnamed = parse_box_arg("10,20,30,40", 1)
        self.assertEqual(unnamed.name, "读数2")


if __name__ == "__main__":
    unittest.main()
