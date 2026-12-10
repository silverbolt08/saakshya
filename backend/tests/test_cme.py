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
