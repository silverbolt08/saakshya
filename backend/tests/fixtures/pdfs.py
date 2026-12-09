from pathlib import Path

import pymupdf

_PAGE_W, _PAGE_H = 595, 842
_TEXT_RECT = pymupdf.Rect(50, 60, _PAGE_W - 50, _PAGE_H - 80)


def _write_text(page, text: str, font: str | None) -> None:
    kwargs = {"fontsize": 14}
    if font:
        kwargs |= {"fontname": "custom", "fontfile": font}
    page.insert_textbox(_TEXT_RECT, text, **kwargs)


def _add_text_page(doc, text: str, footer: str | None = None, font: str | None = None) -> None:
    page = doc.new_page(width=_PAGE_W, height=_PAGE_H)
    _write_text(page, text, font)
    if footer:
        page.insert_text((_PAGE_W / 2 - 20, _PAGE_H - 40), footer, fontsize=10)


def _add_scanned_page(doc, text: str, font: str | None = None) -> None:
    tmp = pymupdf.open()
    src = tmp.new_page(width=_PAGE_W, height=_PAGE_H)
    _write_text(src, text, font)
    png = src.get_pixmap(dpi=150).tobytes("png")
    tmp.close()
    page = doc.new_page(width=_PAGE_W, height=_PAGE_H)
    page.insert_image(page.rect, stream=png)


def make_text_pdf(path: Path, pages: list[str], footers: list[str] | None = None) -> Path:
    doc = pymupdf.open()
    for i, text in enumerate(pages):
        _add_text_page(doc, text, footers[i] if footers else None)
    doc.save(str(path))
    doc.close()
    return path


def make_scanned_pdf(path: Path, pages: list[str], font: str | None = None) -> Path:
    doc = pymupdf.open()
    for text in pages:
        _add_scanned_page(doc, text, font)
    doc.save(str(path))
    doc.close()
    return path


def make_mixed_pdf(path: Path, pages: list[tuple[str, bool]]) -> Path:
    doc = pymupdf.open()
    for text, scanned in pages:
        if scanned:
            _add_scanned_page(doc, text)
        else:
            _add_text_page(doc, text)
    doc.save(str(path))
    doc.close()
    return path


# (title, printed page of first page) for the RHP-like fixture; offset is +2.
RHP_FIXTURE_SECTIONS = [
    ("DEFINITIONS AND ABBREVIATIONS", 2),
    ("RISK FACTORS", 3),
    ("THE OFFER", 5),
    ("CAPITAL STRUCTURE", 7),
    ("OUR BUSINESS", 9),
    ("OUR MANAGEMENT", 11),
]


def make_rhp_like_pdf(path: Path, with_toc: bool = True) -> Path:
    """14-page RHP: pages 1-2 cover, 3-14 carry footer numbers 1-12 (offset +2)."""
    starts = {printed + 2: title for title, printed in RHP_FIXTURE_SECTIONS}
    pages: list[str] = []
    footers: list[str | None] = []
    for page_no in range(1, 15):
        if page_no <= 2:
            text, footer = "PROSPECTUS COVER\nSynthetic issuer limited", None
        else:
            footer = str(page_no - 2)
            if page_no == 3 and with_toc:
                lines = ["TABLE OF CONTENTS"] + [
                    f"{title} ........ {printed}" for title, printed in RHP_FIXTURE_SECTIONS
                ]
                text = "\n".join(lines)
            elif page_no == 3:
                text = "GENERAL NOTICE\nThis page intentionally carries no contents list."
            elif page_no in starts:
                text = f"{starts[page_no]}\nBody text for this section."
            else:
                text = "Continuation body text."
        pages.append(text)
        footers.append(footer)
    doc = pymupdf.open()
    for text, footer in zip(pages, footers, strict=True):
        _add_text_page(doc, text, footer)
    doc.save(str(path))
    doc.close()
    return path
