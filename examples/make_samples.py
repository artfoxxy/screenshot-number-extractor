"""生成可直接拿来试跑的示例截图和区域文件。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from digitshot.demo_images import alternate_values, find_font, render_dashboard


def main() -> None:
    out_dir = ROOT / "examples" / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    font = find_font()
    light, regions = render_dashboard("light", font)
    dark, _ = render_dashboard("dark", font, values=alternate_values())
    light.save(out_dir / "light.png")
    light.save(out_dir / "light.jpg", quality=82)
    dark.save(out_dir / "dark.png")
    payload = {"coords": "pixel", "regions": regions}
    region_path = ROOT / "examples" / "regions.json"
    region_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"示例图片：{out_dir}")
    print(f"区域文件：{region_path}")
    print(f"字体：{font}")


if __name__ == "__main__":
    main()
