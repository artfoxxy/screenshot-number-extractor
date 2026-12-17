"""把截图小块放大、校正黑白，并估计小数点的位置。"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

# 屏幕上的数字常常只有二十多像素高。Tesseract 在字高大约 80 像素时更稳，
# 小数点也要放大后才不容易被丢掉。
_TARGET_HEIGHT = 80


@dataclass(frozen=True)
class Glyphs:
    digit_count: int
    dot_count: int
    dot_after: int | None
    confident: bool
    score: float


@dataclass(frozen=True)
class Prepared:
    variants: dict[str, np.ndarray]
    glyphs: Glyphs
    scale: int


def native_view(bgr: np.ndarray) -> tuple[np.ndarray, Glyphs]:
    """原分辨率、深色字浅色底，并估一下小数点。清晰的屏幕字不必先放大。"""
    gray = _dark_on_light(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY))
    return _pad(gray, 20), _choose_glyphs(gray)


def prepare(bgr: np.ndarray) -> Prepared:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gray = _dark_on_light(gray)
    scale = _choose_scale(gray.shape[0])
    gray = cv2.resize(
        gray,
        None,
        fx=scale,
        fy=scale,
        interpolation=cv2.INTER_LANCZOS4,
    )
    gray = _sharpen(gray)
    variants: dict[str, np.ndarray] = {"gray": _pad(gray), "flip": _pad(255 - gray)}
    blurred = cv2.GaussianBlur(gray, (0, 0), 0.8)
    _, otsu = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    variants["otsu"] = _pad(otsu)
    adaptive = _adaptive(gray)
    if adaptive is not None:
        variants["adaptive"] = _pad(adaptive)
    glyphs = _choose_glyphs(gray)
    return Prepared(variants=variants, glyphs=glyphs, scale=scale)


def _choose_scale(height: int) -> int:
    if height <= 0:
        return 2
    if height >= _TARGET_HEIGHT:
        return 2
    scale = int(math.ceil(_TARGET_HEIGHT / height))
    return max(2, min(scale, 6))


def _dark_on_light(gray: np.ndarray) -> np.ndarray:
    """Tesseract 读深色字、浅色底最稳。框边如果颜色均匀，用框边判断底色。"""
    height, width = gray.shape
    ring = max(1, int(round(min(height, width) * 0.08)))
    mask = np.zeros(gray.shape, dtype=bool)
    mask[:ring, :] = True
    mask[-ring:, :] = True
    mask[:, :ring] = True
    mask[:, -ring:] = True
    border = gray[mask]
    if border.size and float(border.std()) < 30:
        background = float(np.median(border))
    else:
        background = float(np.median(gray))
    if background < 150:
        return cv2.bitwise_not(gray)
    return gray


def _sharpen(gray: np.ndarray) -> np.ndarray:
    blurred = cv2.GaussianBlur(gray, (0, 0), 0.8)
    sharp = cv2.addWeighted(gray, 1.35, blurred, -0.35, 0)
    return np.clip(sharp, 0, 255).astype(np.uint8)


def _adaptive(gray: np.ndarray) -> np.ndarray | None:
    block = 31 if min(gray.shape) > 48 else 15
    if min(gray.shape) <= block:
        return None
    try:
        return cv2.adaptiveThreshold(
            gray,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            block,
            8,
        )
    except cv2.error:
        return None


def _pad(gray: np.ndarray, border: int = 28) -> np.ndarray:
    return cv2.copyMakeBorder(
        gray,
        border,
        border,
        border,
        border,
        cv2.BORDER_CONSTANT,
        value=255,
    )


def _choose_glyphs(gray: np.ndarray) -> Glyphs:
    primary = _analyze_glyphs(gray)
    flipped = _analyze_glyphs(255 - gray)
    # 极性判错时，反相图上的字形会明显更像一排数字。
    if flipped.score > primary.score + 12:
        return flipped
    return primary


def _analyze_glyphs(gray: np.ndarray) -> Glyphs:
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    _, ink = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    count, _, stats, _ = cv2.connectedComponentsWithStats(ink, 8)
    height, width = gray.shape
    raw: list[tuple[int, int, int, int, int]] = []
    for index in range(1, count):
        x, y, box_w, box_h, area = (int(value) for value in stats[index])
        if area < 8:
            continue
        if box_w > width * 0.92 or box_h > height * 0.96:
            continue
        raw.append((x, y, box_w, box_h, area))
    if not raw:
        return Glyphs(0, 0, None, False, 0.0)

    median_height = float(np.median([item[3] for item in raw]))
    digits: list[tuple[int, int, int, int]] = []
    dots: list[tuple[int, int, int, int]] = []
    for x, y, box_w, box_h, area in raw:
        if box_h >= median_height * 0.55 and box_w <= max(median_height * 1.8, box_h * 1.6):
            digits.append((x, y, box_w, box_h))
            continue
        dot_limit = max(6.0, median_height * 0.42)
        if box_h <= dot_limit and box_w <= dot_limit and area <= dot_limit * dot_limit:
            dots.append((x, y, box_w, box_h))

    digits.sort(key=lambda item: item[0])
    kept_dots: list[tuple[int, int, int, int]] = []
    if digits:
        band_top = min(item[1] for item in digits)
        band_bottom = max(item[1] + item[3] for item in digits)
        band_height = max(band_bottom - band_top, 1)
        for x, y, box_w, box_h in dots:
            center_y = y + box_h / 2
            if center_y >= band_top + band_height * 0.55:
                kept_dots.append((x, y, box_w, box_h))
    dots = kept_dots

    dot_after = None
    if len(dots) == 1 and digits:
        dot_x = dots[0][0] + dots[0][2] / 2
        dot_after = sum(1 for item in digits if item[0] + item[2] / 2 < dot_x)

    score = 0.0
    if digits:
        heights = np.array([item[3] for item in digits], dtype=float)
        similarity = 1.0 - min(float(heights.std() / (float(heights.mean()) + 1e-6)), 1.0)
        score = len(digits) * similarity * 10
        if len(dots) == 1 and dot_after not in (None, 0, len(digits)):
            score += 8
        elif len(dots) > 1:
            score -= 4
    confident = bool(digits) and len(digits) <= 12 and len(dots) <= 1 and score >= 8
    return Glyphs(len(digits), len(dots), dot_after, confident, score)
