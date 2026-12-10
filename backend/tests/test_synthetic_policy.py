import re
import subprocess
import sys
from pathlib import Path

import pymupdf
import pytest

from saakshya.parse.ocr import ocr_image

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "make_synthetic_policy.py"


def _tesseract_available() -> bool:
    try:
        from saakshya.parse.ocr import available_langs

        return "eng" in available_langs()
    except Exception:  # noqa: BLE001 - any probe failure means "unavailable"
        return False


@pytest.mark.skipif(not _tesseract_available(), reason="requires Tesseract")
def test_policy_is_scanned_and_ocr_recovers_clauses(tmp_path):
    out = tmp_path / "policy.pdf"
    subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out), "--seed", "7"],
        check=True,
        cwd=REPO_ROOT,
    )
    doc = pymupdf.open(out)
    assert 12 <= doc.page_count <= 14
    texts = []
    for i, page in enumerate(doc):
        assert len(page.get_text().strip()) == 0
        png = tmp_path / f"p{i}.png"
        page.get_pixmap(dpi=200).save(png)
        texts.append(ocr_image(png, langs="eng").text)
    flat = re.sub(r"\s+", " ", " ".join(texts))
    for needle in ("IP/EQ/4.2.1", "2,000", "50", "Version 3.2", "SYNTHETIC"):
        assert needle in flat, needle
