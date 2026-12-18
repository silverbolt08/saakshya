from datetime import date
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from saakshya.domain import DocType, Unit
from saakshya.groundtruth import GroundTruth, GroundTruthEntry, load_ground_truth

REPO = Path(__file__).resolve().parents[2]


def entry(**kw):
    base = {
        "field_id": "issue.price_band_upper",
        "value": "500",
        "unit": "INR_per_share",
        "period": None,
        "doc_type": "rhp",
        "page": 10,
        "quote": "Price Band: Rs 500",
    }
    base.update(kw)
    return GroundTruthEntry(**base)


def test_duplicate_field_period_rejected():
    with pytest.raises(ValidationError, match="duplicate"):
        GroundTruth(case="tonbo", entries=[entry(), entry(value="501")])


def test_same_field_different_period_ok():
    gt = GroundTruth(
        case="tonbo",
        entries=[
            entry(field_id="fin.revenue", unit="INR_crore", period="FY2025"),
            entry(field_id="fin.revenue", unit="INR_crore", period="FY2024"),
        ],
    )
    assert len(gt.entries) == 2


def test_scorable_excludes_unverified():
    a = entry()
    b = entry(
        field_id="issue.lot_size",
        unit="shares",
        value="30",
        verified_by="me",
        verified_at=date(2026, 10, 15),
    )
    gt = GroundTruth(case="tonbo", entries=[a, b])
    assert gt.scorable() == [b]


def test_missing_entries_have_no_page_required():
    e = entry(expected_status="missing", value=None, page=None, quote=None)
    assert e.page is None and e.reason is None


def test_missing_rejects_page_or_quote():
    with pytest.raises(ValidationError):
        entry(expected_status="missing", value=None, page=3, quote=None)
    with pytest.raises(ValidationError):
        entry(expected_status="missing", value=None, page=None, quote="x")


def test_found_requires_page_and_quote():
    with pytest.raises(ValidationError):
        entry(page=None)
    with pytest.raises(ValidationError):
        entry(quote=None)
    with pytest.raises(ValidationError):
        entry(page=0)


def test_verified_pair_must_be_together():
    with pytest.raises(ValidationError):
        entry(verified_by="me")
    with pytest.raises(ValidationError):
        entry(verified_at=date(2026, 10, 15))


@pytest.mark.parametrize("fid", ["Issue.x", "issue", "issue.X", "a.b.c", "1a.b"])
def test_bad_field_id_rejected(fid):
    with pytest.raises(ValidationError):
        entry(field_id=fid)


@pytest.mark.parametrize("period", ["2025", "FY25", "Q5FY2025", "fy2025"])
def test_bad_period_rejected(period):
    with pytest.raises(ValidationError):
        entry(period=period)


def test_good_periods():
    entry(period="FY2025")
    entry(period="Q2FY2026")


def test_indian_grouped_shares_rejected():
    with pytest.raises(ValidationError):
        entry(value="1,21,74,046", unit="shares")


@pytest.mark.parametrize(
    "unit,value",
    [("shares", "abc"), ("percent", ""), ("date", "15-10-2026"), ("INR_crore", "NaN")],
)
def test_invalid_values_rejected(unit, value):
    with pytest.raises(ValidationError):
        entry(unit=unit, value=value)


def test_valid_values():
    entry(unit="INR_crore", value="1217.40")
    entry(unit="date", value="2026-10-15")
    entry(unit="text", value="Defence & Aerospace, Ltd.")


def test_unknown_unit_rejected():
    with pytest.raises(ValidationError):
        entry(unit="USD")


def test_unit_enum_is_canonical():
    assert {u.value for u in Unit} == {
        "INR_crore",
        "INR_per_share",
        "shares",
        "percent",
        "ratio",
        "count",
        "date",
        "text",
    }
    assert DocType.rhp == entry().doc_type


def test_load_ground_truth(tmp_path):
    p = tmp_path / "gt.yaml"
    p.write_text(
        yaml.safe_dump(
            {
                "case": "tonbo",
                "entries": [
                    {
                        "field_id": "issue.lot_size",
                        "value": "30",
                        "unit": "shares",
                        "doc_type": "rhp",
                        "page": 2,
                        "quote": "30 Equity Shares",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    gt = load_ground_truth(p)
    assert gt.case == "tonbo" and len(gt.entries) == 1
    assert gt.scorable() == []


def test_load_rejects_wrong_case(tmp_path):
    p = tmp_path / "gt.yaml"
    p.write_text("case: other\nentries: []\n", encoding="utf-8")
    with pytest.raises(ValueError, match="case"):
        load_ground_truth(p, case="tonbo")


def test_load_rejects_non_mapping(tmp_path):
    p = tmp_path / "gt.yaml"
    p.write_text("- a\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_ground_truth(p)


def test_repo_gold_is_hand_verified():
    gt = load_ground_truth(REPO / "data/cases/tonbo/ground_truth.yaml", case="tonbo")
    assert len(gt.scorable()) == len(gt.entries) == 148


@pytest.mark.parametrize("value", ["20261015", "2026-W42-4", "2026-10-15T00:00"])
def test_date_unit_requires_plain_iso_date(value):
    with pytest.raises(ValidationError, match="YYYY-MM-DD"):
        entry(unit="date", value=value)


@pytest.mark.parametrize("value", ["1_000", " 5", "5 ", "1e3", "+5", ".5"])
def test_numeric_unit_requires_plain_decimal_string(value):
    with pytest.raises(ValidationError, match="decimal"):
        entry(value=value)


@pytest.mark.parametrize("value", ["5", "-5", "852.18", "0.05"])
def test_numeric_unit_accepts_plain_decimals(value):
    assert entry(value=value).value == value


def test_verified_by_must_be_non_empty():
    with pytest.raises(ValidationError):
        entry(verified_by="", verified_at=date(2026, 10, 15))


def test_whitespace_only_quote_rejected():
    with pytest.raises(ValidationError, match="quote"):
        entry(quote="   ")


def test_case_must_be_non_empty():
    with pytest.raises(ValidationError):
        GroundTruth(case="", entries=[])


def test_malformed_yaml_is_value_error(tmp_path):
    p = tmp_path / "gt.yaml"
    p.write_text("case: tonbo\nentries: [unclosed\n", encoding="utf-8")
    with pytest.raises(ValueError, match="YAML"):
        load_ground_truth(p)


def test_missing_and_not_applicable_need_null_value():
    with pytest.raises(ValidationError):
        entry(expected_status="missing", page=None, quote=None)
    with pytest.raises(ValidationError):
        entry(expected_status="not_applicable", reason="OFS only", page=None, quote=None)
    with pytest.raises(ValidationError):
        entry(value=None)


def test_not_applicable_requires_reason():
    kw = {"expected_status": "not_applicable", "value": None, "page": None, "quote": None}
    with pytest.raises(ValidationError):
        entry(**kw)
    assert entry(**kw, reason="pure Offer for Sale").reason == "pure Offer for Sale"
    with pytest.raises(ValidationError):
        entry(**{**kw, "page": 3}, reason="x")


def test_same_text_value_ignores_commas_semicolons_and_line_breaks():
    from saakshya.groundtruth import same_text_value

    gold = "No.3 Chikkayellappa Tower-II, 1st C Main, Bengaluru 560 034, Karnataka, India"
    read = "No.3 Chikkayellappa Tower-II 1st C Main,\nBengaluru 560 034 Karnataka, India"
    assert same_text_value(read, gold)
    assert same_text_value("Ankit Kumar; Cecilia D’Souza", "ankit kumar, Cecilia D'Souza")
    assert not same_text_value("No.3 Tower-II", "No.4 Tower-II")
    assert not same_text_value("BSE", "BSE and NSE")
    assert not same_text_value(None, "x")
