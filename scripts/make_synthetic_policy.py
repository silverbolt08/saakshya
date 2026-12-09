"""Generate the fictional, scanned-looking Investment Policy PDF used as a prototype input.

Pipeline: markdown -> simple HTML -> PyMuPDF Story layout (clean PDF) -> rasterise at 200 dpi
-> rotation / grey background / Gaussian noise / JPEG (all seeded) -> image-only PDF.
"""

import argparse
import html
import io
import re
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image

DEFAULT_SRC = Path(__file__).resolve().parents[1] / "data" / "cases" / "_synthetic" / "investment_policy.md"
PAGE = pymupdf.paper_rect("a4")
CONTENT = pymupdf.Rect(72, 80, PAGE.width - 72, PAGE.height - 80)
DPI = 200
NOISE_SIGMA = 6.0
MAX_ROTATION_DEG = 0.8
JPEG_QUALITY = 70
PAPER_GREY = 238
NO_BREAK_SECTIONS = {"7"}  # layout tuning: keeps the scan at about 13 pages
FOOTER = "SYNTHETIC – FOR PROTOTYPE · Page {n} of {total}"

CSS = """
body { font-family: sans-serif; font-size: 11pt; line-height: 2.15; }
h1 { font-size: 20pt; margin-bottom: 6pt; }
h2 { font-size: 15pt; margin-top: 4pt; margin-bottom: 10pt; page-break-before: always; }
p { margin-top: 0; margin-bottom: 13pt; }
li { margin-bottom: 6pt; }
"""


def _inline(text: str) -> str:
    text = html.escape(text, quote=False)
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)


def markdown_to_html(md: str) -> str:
    """Tiny converter: #/## headings, paragraphs, '- ' bullet lists, **bold**."""
    out: list[str] = []
    in_list = False
    first_h2 = True
    for line in md.splitlines():
        stripped = line.strip()
        if in_list and not stripped.startswith("- "):
            out.append("</ul>")
            in_list = False
        if not stripped:
            continue
        if stripped.startswith("## "):
            # the first section follows the title block; short sections share a page
            keep = first_h2 or stripped[3:].split(".")[0] in NO_BREAK_SECTIONS
            style = ' style="page-break-before: avoid"' if keep else ""
            first_h2 = False
            out.append(f"<h2{style}>{_inline(stripped[3:])}</h2>")
        elif stripped.startswith("# "):
            out.append(f"<h1>{_inline(stripped[2:])}</h1>")
        elif stripped.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_inline(stripped[2:])}</li>")
        else:
            out.append(f"<p>{_inline(stripped)}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


def layout_clean_pdf(body_html: str) -> pymupdf.Document:
    """Lay out the HTML across pages, then stamp header and footer (total page count known)."""
    story = pymupdf.Story(html=body_html, user_css=CSS)
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    more = True
    while more:
        dev = writer.begin_page(PAGE)
        more, _ = story.place(CONTENT)
        story.draw(dev)
        writer.end_page()
    writer.close()
    doc = pymupdf.open("pdf", buf.getvalue())
    total = doc.page_count
    for i, page in enumerate(doc, start=1):
        page.insert_htmlbox(
            pymupdf.Rect(72, 28, PAGE.width - 72, 62),
            '<p style="font-family: sans-serif; font-size: 10pt; text-align: right;">'
            "<b>CONFIDENTIAL</b></p>",
        )
        page.insert_htmlbox(
            pymupdf.Rect(72, PAGE.height - 58, PAGE.width - 72, PAGE.height - 24),
            '<p style="font-family: sans-serif; font-size: 10pt; text-align: center;">'
            f"{html.escape(FOOTER.format(n=i, total=total))}</p>",
        )
    return doc


def scan_effect(img: Image.Image, rng: np.random.Generator) -> Image.Image:
    """Grey paper, small rotation, Gaussian noise; deterministic for a given rng state."""
    angle = float(rng.uniform(-MAX_ROTATION_DEG, MAX_ROTATION_DEG))
    arr = np.asarray(img.convert("L"), dtype=np.float64)
    arr = arr * (PAPER_GREY / 255.0)  # white paper -> slight grey
    grey = Image.fromarray(arr.astype(np.uint8), "L")
    grey = grey.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=PAPER_GREY)
    noisy = np.asarray(grey, dtype=np.float64) + rng.normal(0.0, NOISE_SIGMA, size=arr.shape)
    return Image.fromarray(np.clip(noisy, 0, 255).astype(np.uint8), "L")


def make_scanned_pdf(src: Path, out: Path, seed: int) -> int:
    clean = layout_clean_pdf(markdown_to_html(src.read_text(encoding="utf-8")))
    rng = np.random.default_rng(seed)
    scanned = pymupdf.open()
    for page in clean:
        pix = page.get_pixmap(dpi=DPI)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        jpg = io.BytesIO()
        scan_effect(img, rng).save(jpg, format="JPEG", quality=JPEG_QUALITY)
        new = scanned.new_page(width=page.rect.width, height=page.rect.height)
        new.insert_image(new.rect, stream=jpg.getvalue())
    out.parent.mkdir(parents=True, exist_ok=True)
    scanned.save(out, garbage=4, deflate=True)
    return scanned.page_count


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--src", type=Path, default=DEFAULT_SRC)
    args = ap.parse_args()
    pages = make_scanned_pdf(args.src, args.out, args.seed)
    print(f"wrote {args.out} ({pages} pages)")


if __name__ == "__main__":
    main()
