"""本地页面：在样张上拖出识别框，并立刻看读数。"""

from __future__ import annotations

import json
import shlex
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from digitshot.images import load_bgr
from digitshot.ocr import ensure_tesseract, recognize_image
from digitshot.regions import RegionError, dump_region_file, parse_region_data

_HTML = Path(__file__).with_name("picker.html").read_text(encoding="utf-8")
_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}


def request_allowed(method: str, headers) -> bool:
    """拦跨站写入。没带 Sec-Fetch-Site 的请求放行，避免误伤非浏览器客户端。"""
    if method.upper() not in {"POST", "PUT", "PATCH", "DELETE"}:
        return True
    site = headers.get("Sec-Fetch-Site")
    if site is None:
        return True
    return site.lower() in {"same-origin", "none"}


class PickerServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        images: list[Path],
        regions_path: Path,
        region_payload: dict,
        min_confidence: float,
    ) -> None:
        super().__init__(address, PickerHandler)
        self.images = images
        self.regions_path = regions_path
        self.region_payload = region_payload
        self.min_confidence = min_confidence


class PickerHandler(BaseHTTPRequestHandler):
    server: PickerServer

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/":
            body = _HTML.encode("utf-8")
            self._bytes(200, "text/html; charset=utf-8", body)
            return
        if parsed.path == "/api/meta":
            images = self.server.images
            folder = images[0].parent if len(images) > 1 or images[0].parent else Path(".")
            target = folder if len(images) > 1 else images[0]
            command = (
                "python -m digitshot run "
                f"{shlex.quote(str(target))} --regions {shlex.quote(str(self.server.regions_path))}"
            )
            self._json(
                200,
                {
                    "images": [path.name for path in images],
                    "regionsPath": str(self.server.regions_path),
                    "regions": self.server.region_payload,
                    "minConfidence": self.server.min_confidence,
                    "command": command,
                },
            )
            return
        if parsed.path == "/api/image":
            index = _index(parse_qs(parsed.query), len(self.server.images))
            if index is None:
                self._json(404, {"error": "没有这张图片"})
                return
            path = self.server.images[index]
            mime = _MIME.get(path.suffix.lower(), "application/octet-stream")
            self._bytes(200, mime, path.read_bytes())
            return
        self._json(404, {"error": "没有这个地址"})

    def do_POST(self) -> None:  # noqa: N802
        if not request_allowed("POST", self.headers):
            self._json(403, {"error": "拒绝跨站请求"})
            return
        parsed = urlparse(self.path)
        try:
            payload = self._read_json()
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
            return
        try:
            if parsed.path == "/api/regions":
                self._save_regions(payload)
                return
            if parsed.path == "/api/recognize":
                self._recognize(payload)
                return
        except RegionError as exc:
            self._json(400, {"error": str(exc)})
            return
        except Exception as exc:  # 本地工具，把原因返回给页面，同时在终端留堆栈。
            traceback.print_exc()
            self._json(500, {"error": str(exc)})
            return
        self._json(404, {"error": "没有这个地址"})

    def log_message(self, fmt: str, *args) -> None:
        return

    def _save_regions(self, payload: dict) -> None:
        if not isinstance(payload, dict):
            raise RegionError("保存内容必须是 JSON 对象")
        dump_region_file(self.server.regions_path, payload)
        self.server.region_payload = json.loads(
            self.server.regions_path.read_text(encoding="utf-8")
        )
        self._json(200, {"ok": True, "path": str(self.server.regions_path)})

    def _recognize(self, payload: dict) -> None:
        if not isinstance(payload, dict):
            raise RegionError("识别请求必须是 JSON 对象")
        index = payload.get("index", 0)
        if not isinstance(index, int) or not 0 <= index < len(self.server.images):
            raise RegionError("图片序号超出范围")
        posted_regions = payload.get("regions", [])
        if not posted_regions:
            self._json(200, {"readings": []})
            return
        region_file = parse_region_data(
            {"coords": payload.get("coords", "pixel"), "regions": payload.get("regions", [])}
        )
        min_confidence = payload.get("minConfidence", self.server.min_confidence)
        try:
            min_confidence = float(min_confidence)
        except (TypeError, ValueError) as exc:
            raise RegionError("最低置信度必须是数字") from exc
        if not 0 <= min_confidence <= 100:
            raise RegionError("最低置信度要在 0 到 100 之间")
        ensure_tesseract()
        image = load_bgr(self.server.images[index])
        readings = recognize_image(
            image,
            region_file,
            min_confidence=min_confidence,
        )
        self._json(
            200,
            {
                "readings": [
                    {
                        "region": reading.name,
                        "text": reading.text,
                        "value": reading.value,
                        "confidence": round(reading.confidence, 1),
                        "status": reading.status,
                        "votes": reading.votes,
                        "box": list(reading.box),
                    }
                    for reading in readings
                ]
            },
        )

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length < 0 or length > 1_000_000:
            raise ValueError("请求体太大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("请求体不是合法 JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._bytes(status, "application/json; charset=utf-8", body)

    def _bytes(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def _index(query: dict[str, list[str]], count: int) -> int | None:
    raw = query.get("i", ["0"])[0]
    try:
        index = int(raw)
    except ValueError:
        return None
    if not 0 <= index < count:
        return None
    return index


def load_saved_regions(path: Path) -> dict:
    if not path.is_file():
        return {"coords": "pixel", "regions": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise RegionError(f"区域文件不是合法 JSON：{path}") from exc
    if isinstance(data, list):
        data = {"coords": "pixel", "regions": data}
    if not isinstance(data, dict):
        raise RegionError(f"区域文件格式不对：{path}")
    data.setdefault("coords", "pixel")
    data.setdefault("regions", [])
    if data["regions"]:
        parse_region_data(data)
    return data


def serve(
    host: str,
    port: int,
    images: list[Path],
    regions_path: Path,
    min_confidence: float,
) -> PickerServer:
    payload = load_saved_regions(regions_path)
    last_error: OSError | None = None
    for candidate in range(port, port + 10):
        try:
            return PickerServer((host, candidate), images, regions_path, payload, min_confidence)
        except OSError as exc:
            last_error = exc
            continue
    raise OSError(f"端口 {port} 起的 10 个端口都被占用") from last_error
