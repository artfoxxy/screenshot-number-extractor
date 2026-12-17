"""对固定区域做数字 OCR，并在多种预处理之间投票。"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field

import numpy as np
import pytesseract
from PIL import Image

from digitshot.preprocess import Glyphs, native_view, prepare
from digitshot.regions import RegionFile, resolve_box

_WHITELIST = "0123456789.-"
_NUMBER = re.compile(r"-?(?:\d+\.\d+|\d+)")
_PRIMARY = (("gray", 7), ("gray", 13))
_FALLBACK = (
    ("gray", 8),
    ("otsu", 7),
    ("otsu", 13),
    ("adaptive", 7),
    ("flip", 7),
)

TESSERACT_HELP = """未找到 tesseract，无法识别数字。请先安装：
  Ubuntu / Debian: sudo apt install tesseract-ocr
  macOS: brew install tesseract
  Windows: https://github.com/UB-Mannheim/tesseract/wiki
装好后如果命令不在 PATH 里，设置环境变量 TESSERACT_CMD 为 tesseract.exe 的完整路径。"""


class TesseractMissing(RuntimeError):
    """本机没有 tesseract 可执行文件。"""


@dataclass
class Candidate:
    text: str
    confidence: float
    source: str
    raw: str


@dataclass
class Reading:
    name: str
    text: str | None
    value: float | None
    confidence: float
    status: str
    votes: int
    box: tuple[int, int, int, int]
    raw: str
    source: str
    debug_images: dict[str, np.ndarray] | None = field(default=None, repr=False)


def ensure_tesseract() -> None:
    command = os.environ.get("TESSERACT_CMD", "tesseract")
    if shutil.which(command) is None and not os.path.isfile(command):
        raise TesseractMissing(TESSERACT_HELP)
    pytesseract.pytesseract.tesseract_cmd = command


def normalize_number(raw: str | None) -> str | None:
    """整理成带可选负号和至多一个小数点的数字字符串。"""
    if raw is None:
        return None
    text = raw.strip().replace(" ", "")
    text = text.replace("·", ".").replace("。", ".").replace(",", ".")
    text = re.sub(r"[^0-9.\-]", "", text)
    if not text or text.count("-") > 1 or text.count(".") > 2:
        return None
    if "-" in text:
        if not text.startswith("-"):
            text = text.replace("-", "")
        else:
            text = "-" + text[1:].replace("-", "")
    text = text.replace("..", ".")
    if text in {"", "-", ".", "-."}:
        return None
    matched = re.fullmatch(r"(-?)\.(\d+)", text)
    if matched:
        text = f"{matched.group(1)}0.{matched.group(2)}"
    if not _NUMBER.fullmatch(text):
        return None
    digits = text.replace("-", "").replace(".", "")
    if len(digits) > 16:
        return None
    return text


def repair_with_glyphs(raw: str, glyphs: Glyphs) -> str | None:
    """OCR 把小数点吃掉时，按连通域看到的点位把点插回去。"""
    if not glyphs.confident or glyphs.dot_count != 1 or glyphs.dot_after in (None, 0):
        return None
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) != glyphs.digit_count:
        return None
    index = glyphs.dot_after
    if index is None or index <= 0 or index >= len(digits):
        return None
    sign = "-" if (raw or "").lstrip().startswith("-") else ""
    return f"{sign}{digits[:index]}.{digits[index:]}"


def recognize_image(
    bgr: np.ndarray,
    region_file: RegionFile,
    *,
    min_confidence: float,
    collect_debug: bool = False,
) -> list[Reading]:
    image_height, image_width = bgr.shape[:2]
    readings: list[Reading] = []
    for region in region_file.regions:
        box = resolve_box(region, region_file.coords, image_width, image_height)
        x, y, width, height = box
        crop = bgr[y : y + height, x : x + width]
        reading = recognize_roi(
            crop,
            name=region.name,
            box=box,
            min_confidence=min_confidence,
            collect_debug=collect_debug,
        )
        readings.append(reading)
    return readings


def recognize_roi(
    bgr: np.ndarray,
    *,
    name: str,
    box: tuple[int, int, int, int],
    min_confidence: float,
    collect_debug: bool = False,
) -> Reading:
    if bgr.size == 0 or bgr.shape[0] < 4 or bgr.shape[1] < 4:
        return _unreadable(name, box, "")
    # 放大有时会把等宽字体的 3、5 描变形。原图两种行模式一致时直接采用。
    native_image, glyphs = native_view(bgr)
    candidates: list[Candidate] = []
    _consider({"native": native_image}, glyphs, "native", 7, candidates)
    _consider({"native": native_image}, glyphs, "native", 6, candidates)
    debug_images = {"native": native_image} if collect_debug else None
    if _native_lock(candidates, glyphs):
        return _decide(
            [item for item in candidates if item.source.startswith("native/")],
            glyphs,
            name=name,
            box=box,
            min_confidence=min_confidence,
            debug_images=debug_images,
        )
    prepared = prepare(bgr)
    if prepared.glyphs.score > glyphs.score:
        glyphs = prepared.glyphs
    for variant, psm in _PRIMARY:
        _consider(prepared.variants, glyphs, variant, psm, candidates)
    if not _early_accept(candidates, glyphs):
        for variant, psm in _FALLBACK:
            _consider(prepared.variants, glyphs, variant, psm, candidates)
    if debug_images is not None:
        debug_images.update(prepared.variants)
    return _decide(
        candidates,
        glyphs,
        name=name,
        box=box,
        min_confidence=min_confidence,
        debug_images=debug_images,
    )


def format_float(value: float) -> str:
    text = f"{value:.8f}".rstrip("0").rstrip(".")
    if text in {"", "-0", "-"}:
        return "0"
    return text


def _consider(
    variants: dict[str, np.ndarray],
    glyphs: Glyphs,
    variant: str,
    psm: int,
    candidates: list[Candidate],
) -> None:
    image = variants.get(variant)
    if image is None:
        return
    raw, confidence = _ocr(image, psm)
    text = normalize_number(raw)
    if text is not None:
        candidates.append(Candidate(text, confidence, f"{variant}/psm{psm}", raw))
    repaired = repair_with_glyphs(raw, glyphs)
    # 只有原结果没有小数点时才采纳字形修补，避免覆盖已经读对的数。
    if repaired and (text is None or "." not in text) and repaired != text:
        repaired_confidence = min(confidence, 92) * 0.92 if confidence else 70
        candidates.append(
            Candidate(repaired, repaired_confidence, f"repair/{variant}/psm{psm}", raw)
        )


def _ocr(image: np.ndarray, psm: int) -> tuple[str, float]:
    config = (
        f"--oem 1 --psm {psm} --dpi 300 "
        f"-c tessedit_char_whitelist={_WHITELIST} "
        "-c tessedit_do_invert=0 "
        "-c load_system_dawg=0 "
        "-c load_freq_dawg=0"
    )
    try:
        data = pytesseract.image_to_data(
            Image.fromarray(image),
            config=config,
            output_type=pytesseract.Output.DICT,
        )
    except pytesseract.TesseractError:
        return "", 0.0
    parts: list[str] = []
    confidences: list[float] = []
    for token, confidence in zip(data["text"], data["conf"]):
        piece = str(token or "").strip()
        if not piece:
            continue
        parts.append(piece)
        try:
            value = float(confidence)
        except (TypeError, ValueError):
            continue
        if value >= 0:
            confidences.append(value)
    mean = sum(confidences) / len(confidences) if confidences else 0.0
    return "".join(parts), mean


def _native_lock(candidates: list[Candidate], glyphs: Glyphs) -> bool:
    native = [item for item in candidates if item.source.startswith("native/")]
    if len(native) < 2:
        return False
    if len({_value_key(item.text) for item in native}) != 1:
        return False
    best = max(native, key=lambda item: item.confidence)
    if best.confidence < 80:
        return False
    if glyphs.confident and glyphs.dot_count == 1 and "." not in best.text:
        return False
    return True


def _early_accept(candidates: list[Candidate], glyphs: Glyphs) -> bool:
    parsed = [item for item in candidates if item.confidence >= 0]
    if len(parsed) < 2:
        return False
    keys = {_value_key(item.text) for item in parsed}
    if len(keys) != 1:
        return False
    best = max(parsed, key=lambda item: item.confidence)
    if best.confidence < 88:
        return False
    # 字形明确看见小数点、而文本里没有点时，不提前结束，留给后面的修补。
    if glyphs.confident and glyphs.dot_count == 1 and "." not in best.text:
        return False
    return True


def _decide(
    candidates: list[Candidate],
    glyphs: Glyphs,
    *,
    name: str,
    box: tuple[int, int, int, int],
    min_confidence: float,
    debug_images: dict[str, np.ndarray] | None,
) -> Reading:
    if not candidates:
        reading = _unreadable(name, box, "")
        reading.debug_images = debug_images
        return reading
    grouped: dict[float, list[Candidate]] = {}
    for candidate in candidates:
        grouped.setdefault(_value_key(candidate.text), []).append(candidate)
    ranked: list[tuple[float, Candidate, list[Candidate]]] = []
    for key, items in grouped.items():
        chosen = _pick_display(items)
        score = (
            sum(item.confidence for item in items)
            + 10 * (len(items) - 1)
            + _glyph_bonus(chosen.text, glyphs)
        )
        ranked.append((score, chosen, items))
    ranked.sort(key=lambda item: item[0], reverse=True)
    _, chosen, items = ranked[0]
    ambiguous = False
    if len(ranked) > 1:
        second_score = ranked[1][0]
        second_value = _value_key(ranked[1][1].text)
        if second_score >= ranked[0][0] * 0.82 and second_value != _value_key(chosen.text):
            ambiguous = True
    status = _status(chosen.confidence, len(items), ambiguous, min_confidence)
    return Reading(
        name=name,
        text=chosen.text,
        value=float(chosen.text),
        confidence=chosen.confidence,
        status=status,
        votes=len(items),
        box=box,
        raw=chosen.raw,
        source=chosen.source,
        debug_images=debug_images,
    )


def _pick_display(items: list[Candidate]) -> Candidate:
    dotted = [item for item in items if "." in item.text]
    pool = dotted or items
    return max(pool, key=lambda item: item.confidence)


def _glyph_bonus(text: str, glyphs: Glyphs) -> float:
    if not glyphs.confident:
        return 0.0
    digits = text.replace("-", "").replace(".", "")
    bonus = 0.0
    if glyphs.digit_count == len(digits):
        bonus += 12
    else:
        bonus -= 4
    if glyphs.dot_count == 1 and "." in text:
        bonus += 12
    elif glyphs.dot_count == 1 and "." not in text:
        bonus -= 8
    elif glyphs.dot_count == 0 and "." not in text:
        bonus += 4
    return bonus


def _status(confidence: float, votes: int, ambiguous: bool, min_confidence: float) -> str:
    if ambiguous or confidence < min_confidence or (votes < 2 and confidence < 90):
        return "review"
    return "ok"


def _unreadable(name: str, box: tuple[int, int, int, int], raw: str) -> Reading:
    return Reading(
        name=name,
        text=None,
        value=None,
        confidence=0.0,
        status="unreadable",
        votes=0,
        box=box,
        raw=raw,
        source="",
    )


def _value_key(text: str) -> float:
    return round(float(text), 6)
