from saakshya.api.highlight import highlight_boxes


def _w(text, x0, y0, x1=None, y1=None):
    return {"text": text, "x0": x0, "y0": y0, "x1": x1 if x1 is not None else x0 + 30,
            "y1": y1 if y1 is not None else y0 + 10}  # fmt: skip


def _line(texts, y, x=50):
    return [_w(t, x + i * 40, y) for i, t in enumerate(texts)]


def test_highlight_exact_run():
    words = _line(["Other", "income"], 90) + _line(["Profit", "for", "the", "year", "924.1"], 100)
    boxes = highlight_boxes(words, "Profit for the year 924.1")
    assert boxes == [{"x0": 50, "y0": 100, "x1": 50 + 4 * 40 + 30, "y1": 110}]


def test_highlight_quote_across_two_lines_gives_two_boxes():
    words = _line(["Profit", "for"], 100) + _line(["the", "year", "924.1"], 114)
    boxes = highlight_boxes(words, "Profit for the year 924.1")
    assert len(boxes) == 2
    assert boxes[0]["y0"] == 100 and boxes[1]["y0"] == 114
    assert boxes[1]["x1"] == 50 + 2 * 40 + 30


def test_highlight_words_within_two_points_share_a_line():
    words = [_w("Profit", 50, 100), _w("for", 90, 101.5), _w("year", 130, 100)]
    assert len(highlight_boxes(words, "Profit for year")) == 1


def test_highlight_normalises_case_and_punctuation():
    words = _line(["TOTAL", "INCOME", "\u2013", "373.24"], 100)
    assert len(highlight_boxes(words, "total income - 373.24")) == 1


def test_highlight_none_when_absent():
    assert highlight_boxes(_line(["Profit", "for", "the", "year"], 100), "completely different") == []
    assert highlight_boxes([], "x y z") == []
    assert highlight_boxes(_line(["a"], 1), "") == []


def test_highlight_falls_back_to_longest_run_of_three():
    words = _line(["Revenue", "from", "operations", "360.08"], 100) + _line(["x"], 120)
    # quote has an extra leading word the page does not: longest run is 4 tokens
    boxes = highlight_boxes(words, "Restated Revenue from operations 360.08")
    assert len(boxes) == 1 and boxes[0]["y0"] == 100
    # a run of only 2 matching tokens is not enough
    assert highlight_boxes(words, "Revenue from zzz yyy") == []
