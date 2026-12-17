"""把区域框和坐标网格画到截图上，方便核对。"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from digitshot.ocr import Reading

_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyh.ttf",
    "C:/Windows/Fonts/simhei.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
)

_STATUS_COLOR = {
    "ok": (14, 107, 82),
    "review": (138, 90, 18),
    "unreadable": (157, 44, 32),
}


def save_overlay(bgr: np.ndarray, readings: list[Reading], path: Path) -> None:
    image = draw_overlay(bgr, readings)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def save_grid(bgr: np.ndarray, path: Path, step: int) -> None:
    image = draw_grid(bgr, step)
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def draw_overlay(bgr: np.ndarray, readings: list[Reading]) -> Image.Image:
    image = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)).convert("RGBA")
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = _font(18)
    for reading in readings:
        x, y, width, height = reading.box
        color = _STATUS_COLOR.get(reading.status, _STATUS_COLOR["review"])
        draw.rectangle((x, y, x + width, y + height), outline=color + (255,), width=2)
        label = reading.name if not reading.text else f"{reading.name} {reading.text}"
        _draw_label(draw, label, x, y, font, color)
    return Image.alpha_composite(image, overlay).convert("RGB")


def draw_grid(bgr: np.ndarray, step: int) -> Image.Image:
    image = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)).convert("RGBA")
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = _font(14)
    width, height = image.size
    for x in range(0, width, step):
        draw.line((x, 0, x, height), fill=(194, 78, 29, 120), width=1)
        draw.text((x + 3, 3), str(x), font=font, fill=(120, 32, 12, 230))
    for y in range(0, height, step):
        draw.line((0, y, width, y), fill=(194, 78, 29, 90), width=1)
        if y > 0:
            draw.text((3, y + 3), str(y), font=font, fill=(120, 32, 12, 230))
    return Image.alpha_composite(image, overlay).convert("RGB")


def auto_step(width: int) -> int:
    if width >= 2400:
        return 200
    if width >= 1200:
        return 100
    return 50


def _draw_label(
    draw: ImageDraw.ImageDraw,
    label: str,
    x: int,
    y: int,
    font: ImageFont.ImageFont,
    color: tuple[int, int, int],
) -> None:
    left, top, right, bottom = draw.textbbox((0, 0), label, font=font)
    text_width = right - left
    text_height = bottom - top
    label_y = y - text_height - 8
    if label_y < 2:
        label_y = y + 2
    box = (x, label_y, x + text_width + 8, label_y + text_height + 6)
    draw.rectangle(box, fill=color + (220,))
    draw.text((x + 4, label_y + 2), label, font=font, fill=(255, 250, 244, 255))


def _font(size: int) -> ImageFont.ImageFont:
    for candidate in _FONT_CANDIDATES:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    return ImageFont.load_default()
