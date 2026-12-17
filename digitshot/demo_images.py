"""生成一张假的仪表截图，用来演示和回归测试。"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

DEMO_ROWS = (
    ("电压", "220.0", "V"),
    ("电流", "1.25", "A"),
    ("温度", "36.5", "°C"),
    ("功率", "0.08", "kW"),
    ("频率", "50.0", "Hz"),
)

_ALT_VALUES = {
    "电压": "219.4",
    "电流": "0.80",
    "温度": "41.2",
    "功率": "1.10",
    "频率": "49.9",
}

_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
)

_CJK_CANDIDATES = (
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyh.ttf",
    "C:/Windows/Fonts/simhei.ttf",
)


def find_font(extra: list[str] | None = None) -> Path:
    for candidate in list(extra or []) + list(_FONT_CANDIDATES):
        path = Path(candidate)
        if path.is_file():
            return path
    raise FileNotFoundError("找不到用来绘制示例数字的字体")


def find_cjk_font() -> Path | None:
    for candidate in _CJK_CANDIDATES:
        path = Path(candidate)
        if path.is_file():
            return path
    return None


def render_dashboard(
    theme: str,
    font_path: Path,
    *,
    font_size: int = 36,
    values: dict[str, str] | None = None,
    measure_texts: list[str] | None = None,
) -> tuple[Image.Image, list[dict[str, int | str]]]:
    """画一张面板。区域框按字体度量固定，不随某一张图上的具体数字变。"""
    if theme not in {"light", "dark"}:
        raise ValueError("theme 只能是 light 或 dark")
    palette = _palette(theme)
    number_font = ImageFont.truetype(str(font_path), font_size)
    label_path = find_cjk_font() or font_path
    label_font = ImageFont.truetype(str(label_path), max(18, font_size - 10))
    image = Image.new("RGB", (760, 560), palette["background"])
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((28, 24, 732, 528), radius=18, fill=palette["card"])
    draw.text((52, 40), "设备读数", font=label_font, fill=palette["muted"])

    displayed = [_row_text(name, default, values) for name, default, _unit in DEMO_ROWS]
    samples = list(displayed)
    if measure_texts:
        samples.extend(measure_texts)
    box_x, rel_top, box_w, box_h = _shared_box(number_font, samples)

    regions: list[dict[str, int | str]] = []
    number_x = 250
    row0 = 108
    gap = 78
    for index, (name, default_text, unit) in enumerate(DEMO_ROWS):
        text = _row_text(name, default_text, values)
        anchor_y = row0 + index * gap
        region_y = anchor_y + rel_top
        regions.append(
            {
                "name": name,
                "x": box_x,
                "y": region_y,
                "width": box_w,
                "height": box_h,
            }
        )
        draw.text((56, anchor_y), name, font=label_font, fill=palette["muted"])
        draw.text((number_x, anchor_y), text, font=number_font, fill=palette["ink"])
        draw.text((box_x + box_w + 16, anchor_y), unit, font=label_font, fill=palette["muted"])
        ink = draw.textbbox((number_x, anchor_y), text, font=number_font)
        if ink[0] < box_x or ink[1] < region_y or ink[2] > box_x + box_w or ink[3] > region_y + box_h:
            raise RuntimeError(f"{name} 的数字画出了识别框")
    return image, regions


def alternate_values() -> dict[str, str]:
    return dict(_ALT_VALUES)


def _row_text(name: str, default: str, values: dict[str, str] | None) -> str:
    if values and name in values:
        return values[name]
    return default


def _shared_box(font: ImageFont.FreeTypeFont, texts: list[str]) -> tuple[int, int, int, int]:
    """返回框的 x、相对行锚点的 y、宽、高。所有行共用这一套尺寸。"""
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    number_x = 250
    anchor_y = 100
    padding = 10
    boxes = [probe.textbbox((number_x, anchor_y), text, font=font) for text in texts]
    # 高度用全套数字和小数点测量，避免某个读数没有小数点时把框裁矮。
    height_box = probe.textbbox((number_x, anchor_y), "0123456789.", font=font)
    left = min(box[0] for box in boxes) - padding
    right = max(box[2] for box in boxes) + padding
    top = min([height_box[1], *(box[1] for box in boxes)]) - padding
    bottom = max([height_box[3], *(box[3] for box in boxes)]) + padding
    return left, top - anchor_y, right - left, bottom - top


def _palette(theme: str) -> dict[str, tuple[int, int, int]]:
    if theme == "dark":
        return {
            "background": (22, 28, 36),
            "card": (32, 42, 54),
            "ink": (244, 247, 250),
            "muted": (154, 178, 196),
        }
    return {
        "background": (232, 226, 216),
        "card": (251, 249, 244),
        "ink": (28, 25, 21),
        "muted": (92, 86, 76),
    }
