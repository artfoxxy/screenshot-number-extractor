"""读取并换算固定识别区域。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


class RegionError(ValueError):
    """区域文件或命令行里的框不合法。"""


@dataclass(frozen=True)
class Region:
    name: str
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class RegionFile:
    coords: str
    regions: list[Region]


def load_region_file(path: Path) -> RegionFile:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise RegionError(f"读不到区域文件：{path}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RegionError(f"区域文件不是合法 JSON：{path}（第 {exc.lineno} 行）") from exc
    return parse_region_data(data)


def parse_region_data(data: object) -> RegionFile:
    if isinstance(data, list):
        data = {"coords": "pixel", "regions": data}
    if not isinstance(data, dict):
        raise RegionError("区域文件必须是 JSON 对象，或区域数组")
    coords = data.get("coords", "pixel")
    if coords not in {"pixel", "ratio"}:
        raise RegionError("coords 只能是 pixel 或 ratio")
    items = data.get("regions")
    if not isinstance(items, list) or not items:
        raise RegionError("regions 里至少要有一个区域")
    if len(items) > 50:
        raise RegionError("区域最多 50 个")
    regions = [_parse_region(item, index, coords) for index, item in enumerate(items)]
    return RegionFile(coords=str(coords), regions=regions)


def parse_box_arg(text: str, index: int) -> Region:
    """解析「名称:x,y,宽,高」。名称可以省略。"""
    if ":" in text:
        name, rest = text.split(":", 1)
        name = name.strip() or f"读数{index + 1}"
    else:
        name, rest = f"读数{index + 1}", text
    parts = [part.strip() for part in rest.split(",")]
    if len(parts) != 4:
        raise RegionError(f"--box 应为 名称:x,y,宽,高，收到 {text}")
    try:
        x, y, width, height = (float(part) for part in parts)
    except ValueError as exc:
        raise RegionError(f"--box 里有非数字：{text}") from exc
    if width <= 0 or height <= 0:
        raise RegionError(f"{name} 的宽高必须大于 0")
    return Region(name, x, y, width, height)


def resolve_box(
    region: Region,
    coords: str,
    image_width: int,
    image_height: int,
) -> tuple[int, int, int, int]:
    """换成像素框并裁进图片内，返回 x, y, width, height。"""
    if coords == "ratio":
        x = region.x * image_width
        y = region.y * image_height
        width = region.width * image_width
        height = region.height * image_height
    else:
        x, y, width, height = region.x, region.y, region.width, region.height
    x0 = int(round(x))
    y0 = int(round(y))
    x1 = int(round(x + width))
    y1 = int(round(y + height))
    x0 = min(max(x0, 0), image_width - 1)
    y0 = min(max(y0, 0), image_height - 1)
    x1 = min(max(x1, x0 + 1), image_width)
    y1 = min(max(y1, y0 + 1), image_height)
    return x0, y0, x1 - x0, y1 - y0


def _parse_region(item: object, index: int, coords: str) -> Region:
    if not isinstance(item, dict):
        raise RegionError(f"第 {index + 1} 个区域必须是对象")
    name = str(item.get("name") or f"读数{index + 1}").strip() or f"读数{index + 1}"
    if "box" in item:
        box = item["box"]
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            raise RegionError(f"{name} 的 box 需要 4 个数：x, y, 宽, 高")
        values = box
    else:
        missing = [key for key in ("x", "y", "width", "height") if key not in item]
        if missing:
            raise RegionError(f"{name} 缺少 {', '.join(missing)}")
        values = [item["x"], item["y"], item["width"], item["height"]]
    try:
        x, y, width, height = (float(value) for value in values)
    except (TypeError, ValueError) as exc:
        raise RegionError(f"{name} 的坐标必须是数字") from exc
    if width <= 0 or height <= 0:
        raise RegionError(f"{name} 的宽高必须大于 0")
    if coords == "ratio":
        for label, value in (("x", x), ("y", y), ("width", width), ("height", height)):
            if not 0 <= value <= 1:
                raise RegionError(f"{name} 的 {label} 在比例模式下必须在 0 到 1 之间")
        if x + width > 1.001 or y + height > 1.001:
            raise RegionError(f"{name} 的比例框超出了图片")
    return Region(name, x, y, width, height)


def dump_region_file(path: Path, data: dict) -> None:
    region_file = parse_region_data(data)
    payload = {
        "coords": region_file.coords,
        "regions": [
            {
                "name": region.name,
                "x": region.x,
                "y": region.y,
                "width": region.width,
                "height": region.height,
            }
            for region in region_file.regions
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
