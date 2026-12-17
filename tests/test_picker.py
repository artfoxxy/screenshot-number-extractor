import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from digitshot.demo_images import find_font, render_dashboard
from digitshot.picker import request_allowed, serve


class RequestGuardTest(unittest.TestCase):
    def test_blocks_cross_site_writes_and_allows_missing_header(self) -> None:
        self.assertFalse(request_allowed("POST", {"Sec-Fetch-Site": "cross-site"}))
        self.assertTrue(request_allowed("POST", {"Sec-Fetch-Site": "same-origin"}))
        self.assertTrue(request_allowed("POST", {"Sec-Fetch-Site": "none"}))
        self.assertTrue(request_allowed("POST", {}))
        self.assertTrue(request_allowed("GET", {"Sec-Fetch-Site": "cross-site"}))


class PickerServerTest(unittest.TestCase):
    def test_save_and_cross_site_post(self) -> None:
        font = find_font()
        image, _regions = render_dashboard("light", font)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image_path = root / "panel.png"
            image.save(image_path)
            regions_path = root / "regions.json"
            server = serve("127.0.0.1", 0, [image_path], regions_path, 60)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{port}"
                with urllib.request.urlopen(base + "/") as response:
                    html = response.read().decode("utf-8")
                self.assertIn("固定区域读数", html)
                body = json.dumps(
                    {
                        "coords": "pixel",
                        "regions": [{"name": "电压", "x": 10, "y": 10, "width": 40, "height": 20}],
                    }
                ).encode("utf-8")
                blocked = urllib.request.Request(
                    base + "/api/regions",
                    data=body,
                    method="POST",
                    headers={"Content-Type": "application/json", "Sec-Fetch-Site": "cross-site"},
                )
                with self.assertRaises(urllib.error.HTTPError) as raised:
                    urllib.request.urlopen(blocked)
                self.assertEqual(raised.exception.code, 403)
                allowed = urllib.request.Request(
                    base + "/api/regions",
                    data=body,
                    method="POST",
                    headers={"Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"},
                )
                with urllib.request.urlopen(allowed) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                self.assertTrue(payload["ok"])
                saved = json.loads(regions_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["regions"][0]["name"], "电压")
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
