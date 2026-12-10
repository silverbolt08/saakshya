"""Synthetic table pages built with PyMuPDF: words and text exactly as the parser stores them."""

import pymupdf

from saakshya.parse.types import WordBox


def make_page(
    items: list[tuple[float, float, str]], width: float = 612, height: float = 792, size: float = 9
) -> tuple[list[WordBox], str]:
    """Place each string at (x, baseline y); return (words, text) as `parse.pdf` would."""
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)
    for x, y, s in items:
        page.insert_text((x, y), s, fontsize=size)
    words = [WordBox(text=w[4], x0=w[0], y0=w[1], x1=w[2], y1=w[3]) for w in page.get_text("words")]
    text = page.get_text("text")
    doc.close()
    return words, text


def right(x1: float, s: str, size: float = 9) -> float:
    """x0 that right-aligns s at x1 in Helvetica."""
    return x1 - pymupdf.get_text_length(s, fontname="helv", fontsize=size)
