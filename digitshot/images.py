"""读图，兼容中文路径和带透明通道的截图。"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image


class ImageReadError(ValueError):
    """图片打不开。"""


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


def collect_images(path: Path, recursive: bool) -> list[Path]:
    if path.is_file():
        if path.suffix.lower() not in IMAGE_EXTENSIONS:
            raise ImageReadError(f"不是支持的图片：{path}")
        return [path]
    if not path.is_dir():
        raise ImageReadError(f"路径不存在：{path}")
    iterator = path.rglob("*") if recursive else path.glob("*")
    files = [
        item
        for item in iterator
        if item.is_file() and item.suffix.lower() in IMAGE_EXTENSIONS
    ]
    return sorted(files, key=lambda item: str(item).lower())


def load_bgr(path: Path) -> np.ndarray:
    """返回 BGR 三通道图。用 fromfile，避免 Windows 上中文路径读失败。"""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError as exc:
        raise ImageReadError(f"读不到图片：{path}") from exc
    image = None
    if data.size:
        image = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    if image is None:
        image = _load_with_pillow(path)
    return _as_bgr(image, path)


def _load_with_pillow(path: Path) -> np.ndarray:
    try:
        with Image.open(path) as pil_image:
            rgb = pil_image.convert("RGB")
            array = np.array(rgb)
    except OSError as exc:
        raise ImageReadError(f"无法读取图片：{path}") from exc
    return cv2.cvtColor(array, cv2.COLOR_RGB2BGR)


def _as_bgr(image: np.ndarray, path: Path) -> np.ndarray:
    if image.ndim == 2:
        return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    if image.ndim != 3:
        raise ImageReadError(f"无法识别的图片通道：{path}")
    channels = image.shape[2]
    if channels == 3:
        return image
    if channels == 4:
        return cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
    raise ImageReadError(f"无法识别的图片通道：{path}")
