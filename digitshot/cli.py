"""命令行：批量识别、画框、坐标网格。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image

from digitshot import __version__
from digitshot.export import grouped_payload, reading_row, write_output
from digitshot.images import ImageReadError, collect_images, load_bgr
from digitshot.ocr import TesseractMissing, ensure_tesseract, recognize_image
from digitshot.picker import serve
from digitshot.preview import auto_step, save_grid, save_overlay
from digitshot.regions import RegionError, RegionFile, load_region_file, parse_box_arg, parse_region_data


def main(argv: list[str] | None = None) -> None:
    sys.exit(run(argv))


def run(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "func", None) is None:
        parser.print_help()
        return 2
    try:
        return args.func(args)
    except RegionError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (TesseractMissing, ImageReadError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 0
    except KeyboardInterrupt:
        print("\n已停止。", file=sys.stderr)
        return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="digitshot",
        description="从电脑截图的固定区域识别带小数点的阿拉伯数字。",
    )
    parser.add_argument("--version", action="version", version=f"digitshot {__version__}")
    sub = parser.add_subparsers(dest="command")

    run_parser = sub.add_parser("run", help="按固定区域批量识别一张图或整个文件夹")
    run_parser.add_argument("path", type=Path, help="图片文件，或放截图的文件夹")
    run_parser.add_argument("--regions", type=Path, help="区域 JSON 文件")
    run_parser.add_argument(
        "--box",
        action="append",
        default=[],
        help="直接指定一个框，格式为 名称:x,y,宽,高。可以重复写",
    )
    run_parser.add_argument(
        "--coords",
        choices=("pixel", "ratio"),
        default="pixel",
        help="--box 的坐标单位。pixel 是像素，ratio 是相对宽高的 0 到 1",
    )
    run_parser.add_argument(
        "-o",
        "--output",
        default=None,
        help="结果路径。默认 readings.csv 或 readings.json；- 表示写到标准输出",
    )
    run_parser.add_argument("--format", choices=("csv", "json"), default="csv")
    run_parser.add_argument("--min-confidence", type=float, default=60, help="低于此置信度标为待核对")
    run_parser.add_argument("--recursive", action="store_true", help="包含子文件夹里的图片")
    run_parser.add_argument("--overlay-dir", type=Path, default=None, help="把读数画回截图，存到这个目录")
    run_parser.add_argument("--debug-dir", type=Path, default=None, help="保存每个区域放大后的中间图")
    run_parser.set_defaults(func=cmd_run)

    pick_parser = sub.add_parser("pick", help="在浏览器里拖框，保存区域并预览读数")
    pick_parser.add_argument("path", type=Path, help="一张样张，或一个截图文件夹")
    pick_parser.add_argument(
        "--regions",
        type=Path,
        default=Path("regions.json"),
        help="区域保存路径，默认 ./regions.json",
    )
    pick_parser.add_argument("--host", default="127.0.0.1")
    pick_parser.add_argument("--port", type=int, default=47321)
    pick_parser.add_argument("--min-confidence", type=float, default=60)
    pick_parser.add_argument("--recursive", action="store_true")
    pick_parser.set_defaults(func=cmd_pick)

    grid_parser = sub.add_parser("grid", help="给一张图打上坐标网格，用来手写区域")
    grid_parser.add_argument("path", type=Path)
    grid_parser.add_argument("-o", "--output", type=Path, default=None)
    grid_parser.add_argument("--step", type=int, default=0, help="网格间距，0 为按图宽自动取")
    grid_parser.set_defaults(func=cmd_grid)

    check_parser = sub.add_parser("check", help="检查 tesseract 是否可用")
    check_parser.set_defaults(func=cmd_check)
    return parser


def cmd_run(args: argparse.Namespace) -> int:
    ensure_tesseract()
    if not 0 <= args.min_confidence <= 100:
        raise RegionError("最低置信度要在 0 到 100 之间")
    images = collect_images(args.path, args.recursive)
    if not images:
        print("没有找到图片。支持 png、jpg、jpeg、webp、bmp、tif。", file=sys.stderr)
        return 1
    region_file = _region_file(args)
    destination = args.output
    if destination is None:
        destination = "readings.json" if args.format == "json" else "readings.csv"

    grouped: list[tuple[str, list]] = []
    rows: list[dict[str, object]] = []
    if args.overlay_dir is not None:
        args.overlay_dir.mkdir(parents=True, exist_ok=True)
    if args.debug_dir is not None:
        args.debug_dir.mkdir(parents=True, exist_ok=True)

    for index, path in enumerate(images, start=1):
        print(f"[{index}/{len(images)}] {path.name}", file=sys.stderr)
        bgr = load_bgr(path)
        readings = recognize_image(
            bgr,
            region_file,
            min_confidence=args.min_confidence,
            collect_debug=args.debug_dir is not None,
        )
        grouped.append((path.name, readings))
        for reading in readings:
            rows.append(reading_row(path.name, reading))
            if args.debug_dir is not None and reading.debug_images:
                _save_debug(args.debug_dir, _file_token(path), reading.name, reading.debug_images)
        if args.overlay_dir is not None:
            save_overlay(bgr, readings, args.overlay_dir / f"{_file_token(path)}.overlay.png")

    payload = grouped_payload(grouped, args.min_confidence)
    written = write_output(destination, rows, payload, args.format)
    ok = sum(1 for row in rows if row["status"] == "ok")
    review = sum(1 for row in rows if row["status"] == "review")
    bad = sum(1 for row in rows if row["status"] == "unreadable")
    print(
        f"完成 {len(images)} 张图片，{len(rows)} 个读数：可信 {ok}，待核对 {review}，未识别 {bad}",
        file=sys.stderr,
    )
    if written is not None:
        print(f"结果已写入 {written}", file=sys.stderr)
    return 0


def cmd_pick(args: argparse.Namespace) -> int:
    ensure_tesseract()
    images = collect_images(args.path, args.recursive)
    if not images:
        print("没有找到图片。", file=sys.stderr)
        return 1
    try:
        server = serve(args.host, args.port, images, args.regions, args.min_confidence)
    except OSError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    host, port = server.server_address[:2]
    print(f"在浏览器打开 http://{host}:{port}", file=sys.stderr)
    print("在样张上拖框框住数字，四周留一点空白，不要把单位和汉字框进去。", file=sys.stderr)
    print("Ctrl+C 结束。", file=sys.stderr)
    server.serve_forever()
    return 0


def cmd_grid(args: argparse.Namespace) -> int:
    if not args.path.is_file():
        raise ImageReadError(f"请指定一张图片：{args.path}")
    bgr = load_bgr(args.path)
    step = args.step if args.step > 0 else auto_step(bgr.shape[1])
    output = args.output or Path(f"{args.path.stem}.grid.png")
    save_grid(bgr, output, step)
    print(f"坐标网格已写入 {output}（间距 {step} 像素）", file=sys.stderr)
    return 0


def cmd_check(_args: argparse.Namespace) -> int:
    ensure_tesseract()
    import pytesseract

    print(f"tesseract {pytesseract.get_tesseract_version()}")
    print("环境可用。")
    return 0


def _region_file(args: argparse.Namespace) -> RegionFile:
    if args.regions and args.box:
        raise RegionError("--regions 和 --box 只能用一种")
    if args.regions:
        return load_region_file(args.regions)
    if args.box:
        regions = [parse_box_arg(text, index) for index, text in enumerate(args.box)]
        return parse_region_data(
            {
                "coords": args.coords,
                "regions": [
                    {
                        "name": region.name,
                        "x": region.x,
                        "y": region.y,
                        "width": region.width,
                        "height": region.height,
                    }
                    for region in regions
                ],
            }
        )
    raise RegionError("请提供 --regions 区域文件，或用 --box 名称:x,y,宽,高")


def _file_token(path: Path) -> str:
    suffix = path.suffix.lower().lstrip(".") or "img"
    return f"{path.stem}.{suffix}"


def _save_debug(directory: Path, stem: str, name: str, images: dict) -> None:
    safe = "".join(char if char.isalnum() or char in "-_" else "_" for char in name)[:40] or "region"
    for label, gray in images.items():
        Image.fromarray(gray).save(directory / f"{stem}_{safe}_{label}.png")
