import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from digitshot.demo_images import find_font, render_dashboard

ROOT = Path(__file__).resolve().parents[1]


class CliTest(unittest.TestCase):
    def test_run_writes_csv_and_grid(self) -> None:
        font = find_font()
        image, regions = render_dashboard("light", font)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            picture = root / "panel.png"
            image.save(picture)
            region_path = root / "regions.json"
            import json

            region_path.write_text(
                json.dumps({"coords": "pixel", "regions": regions}, ensure_ascii=False),
                encoding="utf-8",
            )
            output = root / "readings.csv"
            overlay = root / "overlay"
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "digitshot",
                    "run",
                    str(picture),
                    "--regions",
                    str(region_path),
                    "-o",
                    str(output),
                    "--overlay-dir",
                    str(overlay),
                ],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            with output.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 5)
            by_name = {row["region"]: row["text"] for row in rows}
            self.assertEqual(by_name["电压"], "220.0")
            self.assertEqual(by_name["功率"], "0.08")
            self.assertTrue((overlay / "panel.png.overlay.png").is_file())

            grid = root / "panel.grid.png"
            grid_run = subprocess.run(
                [sys.executable, "-m", "digitshot", "grid", str(picture), "-o", str(grid)],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(grid_run.returncode, 0, grid_run.stderr)
            self.assertTrue(grid.is_file())
            self.assertGreater(grid.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
