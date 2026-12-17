"""把识别结果写成 CSV 或 JSON。"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

from digitshot.ocr import Reading, format_float

CSV_FIELDS = (
    "file",
    "region",
    "text",
    "value",
    "confidence",
    "status",
    "votes",
    "x",
    "y",
    "width",
    "height",
    "raw",
)


def reading_row(filename: str, reading: Reading) -> dict[str, object]:
    x, y, width, height = reading.box
    return {
        "file": filename,
        "region": reading.name,
        "text": reading.text or "",
        "value": "" if reading.value is None else format_float(reading.value),
        "confidence": round(reading.confidence, 1),
        "status": reading.status,
        "votes": reading.votes,
        "x": x,
        "y": y,
        "width": width,
        "height": height,
        "raw": reading.raw,
    }


def grouped_payload(by_file: list[tuple[str, list[Reading]]], min_confidence: float) -> dict:
    images = []
    for filename, readings in by_file:
        images.append(
            {
                "file": filename,
                "readings": [
                    {
                        "region": reading.name,
                        "text": reading.text,
                        "value": reading.value,
                        "confidence": round(reading.confidence, 1),
                        "status": reading.status,
                        "votes": reading.votes,
                        "box": list(reading.box),
                        "raw": reading.raw,
                        "source": reading.source,
                    }
                    for reading in readings
                ],
            }
        )
    return {"min_confidence": min_confidence, "images": images}


def write_output(
    destination: str,
    rows: list[dict[str, object]],
    payload: dict,
    output_format: str,
) -> Path | None:
    if destination == "-":
        if output_format == "json":
            json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
            sys.stdout.write("\n")
        else:
            _write_csv(sys.stdout, rows)
        return None
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    if output_format == "json":
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            _write_csv(handle, rows)
    return path


def _write_csv(handle, rows: list[dict[str, object]]) -> None:
    writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
    writer.writeheader()
    writer.writerows(rows)
