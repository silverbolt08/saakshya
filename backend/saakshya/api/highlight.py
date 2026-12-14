"""Bounding boxes for a quote on a page, from the parser's word boxes (PDF points, top-left origin)."""

from __future__ import annotations

from typing import TypedDict

from saakshya.verify.gates import normalise_text

Box = TypedDict("Box", {"x0": float, "y0": float, "x1": float, "y1": float})

MIN_PARTIAL_RUN = 3
LINE_TOLERANCE_PT = 2.0


def _token(text: str) -> str:
    return normalise_text(text).replace(" ", "")


def _longest_common_run(page: list[str], quote: list[str]) -> tuple[int, int]:
    """(start in page, length) of the longest contiguous run shared with the quote; the
    earliest on the page wins a tie."""
    best_len = best_start = 0
    prev = [0] * (len(quote) + 1)
    for i, p in enumerate(page, start=1):
        cur = [0] * (len(quote) + 1)
        for j, q in enumerate(quote, start=1):
            if p == q:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best_len:
                    best_len, best_start = cur[j], i - cur[j]
        prev = cur
    return best_start, best_len


def highlight_boxes(words: list[dict], quote: str) -> list[Box]:
    """One box per text line of the first run of page words equal to the whole quote; when
    the whole quote is not on the page, of the longest run of at least 3 shared tokens."""
    qtoks = normalise_text(quote).split()
    if not qtoks:
        return []
    kept = [(w, _token(w.get("text", ""))) for w in words]
    kept = [(w, t) for w, t in kept if t]
    ptoks = [t for _, t in kept]
    n = len(qtoks)
    start = next((i for i in range(len(ptoks) - n + 1) if ptoks[i : i + n] == qtoks), None)
    length = n
    if start is None:
        start, length = _longest_common_run(ptoks, qtoks)
        if length < MIN_PARTIAL_RUN:
            return []
    boxes: list[Box] = []
    line_y = None
    for w, _ in kept[start : start + length]:
        x0, y0, x1, y1 = (float(w[k]) for k in ("x0", "y0", "x1", "y1"))
        if boxes and line_y is not None and abs(y0 - line_y) <= LINE_TOLERANCE_PT:
            b = boxes[-1]
            b["x0"], b["y0"] = min(b["x0"], x0), min(b["y0"], y0)
            b["x1"], b["y1"] = max(b["x1"], x1), max(b["y1"], y1)
        else:
            boxes.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1})
        line_y = y0
    return boxes
