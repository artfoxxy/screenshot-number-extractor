import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from digitshot.demo_images import alternate_values, find_font, render_dashboard
from digitshot.images import load_bgr
from digitshot.ocr import ensure_tesseract, recognize_image
from digitshot.regions import parse_region_data

ROOT = Path(__file__).resolve().parents[1]
_EXTRA_FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Regular.ttf",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "C:/Windows/Fonts/arial.ttf",
)


class RecognizeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ensure_tesseract()

    def test_fixed_regions_on_light_dark_and_jpeg(self) -> None:
        fonts = [find_font()]
        for candidate in _EXTRA_FONTS:
            path = Path(candidate)
            if path.is_file() and path not in fonts:
                fonts.append(path)
        failures: list[str] = []
        debug = Path(tempfile.mkdtemp(prefix="digitshot-"))
        for font in fonts:
            measure = [text for _name, text, _unit in _rows()] + list(alternate_values().values())
            for theme, values in (("light", None), ("dark", alternate_values())):
                image, regions = render_dashboard(
                    theme,
                    font,
                    values=values,
                    measure_texts=measure,
                )
                expected = {
                    str(region["name"]): _expected_text(str(region["name"]), values)
                    for region in regions
                }
                self._check(image, regions, expected, f"{font.name}/{theme}", failures, debug)
                if theme == "light" and font == fonts[0]:
                    jpeg_path = debug / "light.jpg"
                    image.save(jpeg_path, quality=82)
                    loaded = _bgr_of_file(jpeg_path)
                    self._check_bgr(loaded, regions, expected, "jpeg", failures, debug)
                    self._check_ratio(image, regions, expected, failures, debug)
        self.assertFalse(failures, "\n".join(failures))

    def test_small_type_and_rgba_file(self) -> None:
        font = find_font()
        image, regions = render_dashboard("light", font, font_size=20)
        expected = {str(region["name"]): _expected_text(str(region["name"]), None) for region in regions}
        rgba = image.convert("RGBA")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "rgba.png"
            rgba.save(path)
            loaded = load_bgr(path)
        self.assertEqual(loaded.shape[2], 3)
        failures: list[str] = []
        self._check_bgr(loaded, regions, expected, "small-rgba", failures, Path(tempfile.mkdtemp()))
        self.assertFalse(failures, "\n".join(failures))

    def _check(self, image, regions, expected, label, failures, debug) -> None:
        array = np.array(image.convert("RGB"))
        bgr = cv2.cvtColor(array, cv2.COLOR_RGB2BGR)
        self._check_bgr(bgr, regions, expected, label, failures, debug)

    def _check_bgr(self, bgr, regions, expected, label, failures, debug) -> None:
        region_file = parse_region_data({"coords": "pixel", "regions": regions})
        readings = recognize_image(bgr, region_file, min_confidence=60)
        for reading in readings:
            want = expected[reading.name]
            if reading.text != want or reading.status != "ok":
                crop = _crop(bgr, reading.box)
                dest = debug / f"{label.replace('/', '_')}_{reading.name}.png"
                dest.parent.mkdir(parents=True, exist_ok=True)
                Image.fromarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)).save(dest)
                failures.append(
                    f"{label} {reading.name}: 得到 {reading.text!r} status={reading.status} "
                    f"conf={reading.confidence:.1f} votes={reading.votes} raw={reading.raw!r} "
                    f"source={reading.source} 裁图 {dest}，期望 {want}"
                )

    def _check_ratio(self, image, regions, expected, failures, debug) -> None:
        width, height = image.size
        ratio_regions = [
            {
                "name": region["name"],
                "x": region["x"] / width,
                "y": region["y"] / height,
                "width": region["width"] / width,
                "height": region["height"] / height,
            }
            for region in regions
        ]
        # 左边伸出图片外，右边仍停在原框，避免把单位一起框进去。
        wide = []
        for region in regions:
            item = dict(region)
            item["x"] = -15
            item["width"] = region["x"] + region["width"] + 15
            wide.append(item)
        array = np.array(image.convert("RGB"))
        bgr = cv2.cvtColor(array, cv2.COLOR_RGB2BGR)
        ratio_file = parse_region_data({"coords": "ratio", "regions": ratio_regions})
        readings = recognize_image(bgr, ratio_file, min_confidence=60)
        for reading in readings:
            if reading.text != expected[reading.name]:
                failures.append(f"ratio {reading.name}: {reading.text!r} != {expected[reading.name]}")
        wide_file = parse_region_data({"coords": "pixel", "regions": wide})
        wide_readings = recognize_image(bgr, wide_file, min_confidence=60)
        for reading in wide_readings:
            if reading.text != expected[reading.name]:
                failures.append(f"clamp {reading.name}: {reading.text!r} != {expected[reading.name]}")


def _rows():
    from digitshot.demo_images import DEMO_ROWS

    return DEMO_ROWS


def _expected_text(name: str, values) -> str:
    for row_name, text, _unit in _rows():
        if row_name == name:
            if values and name in values:
                return values[name]
            return text
    raise AssertionError(name)


def _bgr_of_file(path: Path):
    return load_bgr(path)


def _crop(bgr, box):
    x, y, width, height = box
    return bgr[y : y + height, x : x + width]


if __name__ == "__main__":
    unittest.main()
