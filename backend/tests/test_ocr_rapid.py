from PIL import Image, ImageDraw, ImageFont

from saakshya.parse.ocr_rapid import rapid_ocr_image


def _render(path, text):
    img = Image.new("RGB", (900, 160), "white")
    try:
        font = ImageFont.truetype("arial.ttf", 56)
    except OSError:
        font = ImageFont.load_default(size=56)
    ImageDraw.Draw(img).text((30, 40), text, fill="black", font=font)
    img.save(path)


def test_rapid_ocr_reads_number(tmp_path):
    p = tmp_path / "t.png"
    _render(p, "Total 852.18 crore")
    res = rapid_ocr_image(p)
    assert "852.18" in res.text
    assert 0 < res.mean_confidence <= 100
    assert res.words and all(w.x1 > w.x0 and w.y1 >= w.y0 for w in res.words)
    assert all(0 <= w.x0 <= 900 for w in res.words)


def test_rapid_ocr_none_result(tmp_path, monkeypatch):
    from saakshya.parse import ocr_rapid

    monkeypatch.setattr(ocr_rapid, "_engine", lambda: (lambda _p: (None, [])))
    res = rapid_ocr_image(tmp_path / "x.png")
    assert res.text == "" and res.words == [] and res.mean_confidence == 0.0
