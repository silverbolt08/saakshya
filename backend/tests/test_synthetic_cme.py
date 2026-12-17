from saakshya.synthetic_cme import WATERMARK, bank_industries, build


def test_bank_industries_lists_cme_industries():
    assert bank_industries() == [
        "Consumer", "Defence & Aerospace Electronics", "Energy",
        "Financial Services", "Healthcare", "Information Technology",
    ]


def test_build_has_single_issuer_row_and_watermark():
    wb = build("Acme")
    assert WATERMARK == "SYNTHETIC – FOR PROTOTYPE"
    assert wb["Limits"].cell(1, 1).value == WATERMARK
    rows = list(wb["Limits"].iter_rows(values_only=True))
    assert any(r[0] == "Single issuer (Acme)" for r in rows)
