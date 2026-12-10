"""Second, independent OCR engine (RapidOCR / PaddleOCR models on onnxruntime).

Engine B exists only so that a number read by Tesseract can be cross-checked: if the two
engines disagree on a digit, that number must not pass the "every digit matches" gate.
"""

import re
from functools import lru_cache
from pathlib import Path

from saakshya.parse.ocr import OcrResult
from saakshya.parse.types import WordBox


@lru_cache(maxsize=1)
def _engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


def _line_words(box: list[list[float]], text: str) -> list[WordBox]:
    """Split a recognised line into words. RapidOCR returns lines, not words, so each word
    gets the line's box sliced proportionally by character offset: an approximation that is
    good enough for highlighting, not for exact glyph positions."""
    xs = [p[0] for p in box]
    ys = [p[1] for p in box]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    n = max(len(text), 1)
    width = x1 - x0
    return [
        WordBox(
            text=m.group(),
            x0=x0 + width * m.start() / n,
            y0=y0,
            x1=x0 + width * m.end() / n,
            y1=y1,
        )
        for m in re.finditer(r"\S+", text)
    ]


def rapid_ocr_image(image_path: Path) -> OcrResult:
    result, _elapse = _engine()(str(image_path))
    words: list[WordBox] = []
    lines: list[str] = []
    scores: list[float] = []
    for box, text, score in result or []:
        text = text.strip()
        if not text:
            continue
        lines.append(text)
        scores.append(float(score) * 100)
        words.extend(_line_words(box, text))
    mean = sum(scores) / len(scores) if scores else 0.0
    return OcrResult(text="\n".join(lines), words=words, mean_confidence=mean)
