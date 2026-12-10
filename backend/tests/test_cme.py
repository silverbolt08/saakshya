from datetime import date
from decimal import Decimal
from pathlib import Path

from saakshya.analyse.cme import cme_values, read_cme

CME = Path(__file__).resolve().parents[2] / "data/cases/tonbo/synthetic/cme_summary_2026-09-30.xlsx"
DEFENCE = "Defence & Aerospace Electronics"


def test_real_workbook():
    c = read_cme(CME, issuer_label="Tonbo", bank_industry=DEFENCE)
    assert c.as_on == date(2026, 9, 30)
    assert c.industry_exposure_existing == Decimal(38)
    assert c.annual_ipo_utilised == Decimal(212)
    assert c.equity_cme_utilised == Decimal(742)
    assert c.issuer_utilised == Decimal(0)
    assert c.issuer_existing_holding == Decimal(0)
    assert c.confirmed["issuer_existing_holding"] is True
    assert c.limits == {
        "IP/EQ/4.4.2": Decimal(300),
        "IP/EQ/4.4.3": Decimal(1000),
        "IP/EQ/4.4.1": Decimal(25),
    }
    assert c.sources["issuer_utilised"] == "CME summary, Limits row 5"


def test_unknown_issuer_is_unconfirmed():
    c = read_cme(CME, issuer_label="Nobody Ltd", bank_industry=DEFENCE)
    assert c.issuer_utilised is None
    assert c.issuer_existing_holding is None
    assert c.confirmed["issuer_existing_holding"] is False
    assert "issuer_utilised" not in cme_values(c)
    assert "issuer_existing_holding" not in cme_values(c)


def test_cme_values_keys():
    v = cme_values(read_cme(CME, issuer_label="Tonbo", bank_industry=DEFENCE))
    assert v == {
        "industry_exposure_existing": Decimal(38),
        "annual_ipo_utilised": Decimal(212),
        "equity_cme_utilised": Decimal(742),
        "issuer_utilised": Decimal(0),
        "issuer_existing_holding": Decimal(0),
    }


def _edited(tmp_path, edit):
    import openpyxl

    wb = openpyxl.load_workbook(CME)
    edit(wb)
    out = tmp_path / "cme.xlsx"
    wb.save(out)
    return out


def _read(p, label="Tonbo"):
    return read_cme(p, issuer_label=label, bank_industry=DEFENCE)


def test_blank_or_text_cost_makes_exposure_unknown(tmp_path):
    for bad in (None, "n/a", "=1+1"):  # a formula without a cached value reads as blank too

        def edit(wb, bad=bad):
            wb["Holdings"]["G4"] = bad

        c = _read(_edited(tmp_path, edit))
        assert c.industry_exposure_existing is None
        assert "industry_exposure_existing" not in cme_values(c)


def test_missing_header_named(tmp_path):
    import pytest

    def edit(wb):
        wb["Holdings"]["C2"] = "Sector"

    with pytest.raises(ValueError, match="Industry"):
        _read(_edited(tmp_path, edit))


def test_row_skipped_only_when_every_cell_blank(tmp_path):
    def edit(wb):
        ws = wb["Holdings"]
        ws.append([None, "Group A", DEFENCE, "Equity", None, 1, 7])  # no issuer, still counts

    assert _read(_edited(tmp_path, edit)).industry_exposure_existing == Decimal(45)


def test_issuer_match_is_whole_label_and_duplicate_clause_rejected(tmp_path):
    import pytest

    assert _read(CME, "tonbo ").confirmed["issuer_existing_holding"] is True
    assert _read(CME, "Ton").confirmed["issuer_existing_holding"] is False

    def edit(wb):
        wb["Limits"].append(["Single issuer (Other)", "IP/EQ/4.4.1", 25, 0])

    with pytest.raises(ValueError, match="more than once"):
        _read(_edited(tmp_path, edit))


def _with_holding(tmp_path, issuer, cost=3):
    def edit(wb):
        wb["Holdings"].append([issuer, "Group Z", "Consumer", "Equity", None, 1, cost])

    return _edited(tmp_path, edit)


def test_issuer_name_variants_sum_and_lookalikes_are_unconfirmed(tmp_path):
    c = _read(_with_holding(tmp_path, "Tonbo Imaging India Limited"), "Tonbo Imaging India Ltd")
    assert c.confirmed["issuer_existing_holding"] is False  # no Limits row for this label
    c = read_cme(
        _with_holding(tmp_path, "TONBO imaging india, Limited"),
        issuer_label="Tonbo", bank_industry=DEFENCE,
    )  # fmt: skip
    assert c.issuer_existing_holding is None
    assert "possible issuer holding" in c.sources["issuer_existing_holding"]
    assert c.confirmed["issuer_existing_holding"] is False


def test_equal_after_normalisation_is_summed(tmp_path):
    def edit(wb):
        wb["Holdings"].append(
            ["Tonbo Imaging India Limited", "G", "Consumer", "Equity", None, 1, 3]
        )
        wb["Limits"]["A5"] = "Single issuer (Tonbo Imaging India Ltd)"

    c = _read(_edited(tmp_path, edit), "Tonbo Imaging India Ltd")
    assert c.confirmed["issuer_existing_holding"] is True
    assert c.issuer_existing_holding == Decimal(3)


def test_lookalike_issuer_unconfirmed_and_unrelated_is_zero(tmp_path):
    def edit(wb):
        wb["Holdings"].append(["Tonbo Imaging Holdings", "G", "Consumer", "Equity", None, 1, 3])
        wb["Limits"]["A5"] = "Single issuer (Tonbo Imaging India Ltd)"

    c = _read(_edited(tmp_path, edit), "Tonbo Imaging India Ltd")
    assert c.confirmed["issuer_existing_holding"] is False
    assert c.issuer_existing_holding is None
    assert c.sources["issuer_existing_holding"] == "possible issuer holding: Tonbo Imaging Holdings"
    assert "issuer_existing_holding" not in cme_values(c)

    def edit2(wb):
        wb["Holdings"].append(["Acme Corp", "G", "Consumer", "Equity", None, 1, 3])

    c = _read(_edited(tmp_path, edit2))
    assert c.confirmed["issuer_existing_holding"] is True and c.issuer_existing_holding == 0
