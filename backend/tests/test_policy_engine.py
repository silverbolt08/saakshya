from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from saakshya.analyse.cme import CmeInputs, cme_values
from saakshya.analyse.facts import Fact
from saakshya.analyse.metrics import load_metrics
from saakshya.analyse.policy import (
    CaseAnalysisConfig,
    analyse_policy,
    load_case_config,
)
from saakshya.catalog import load_field_catalog
from saakshya.domain import Unit
from saakshya.policy.rules import load_policy_rules

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config"
CASE = ROOT / "data" / "cases" / "tonbo"
CATALOG = load_field_catalog(CONFIG / "field_catalog.yaml", CONFIG / "rhp_sections.yaml")
SPECS = load_metrics(CONFIG / "metrics.yaml", CATALOG)
RULES = load_policy_rules(CONFIG / "policy_rules.yaml", CASE, CONFIG)
PERIODS = ["Q1FY2027", "FY2026", "FY2025", "FY2024"]
AS_OF = datetime(2026, 10, 14, 12, tzinfo=UTC)
CFG = CaseAnalysisConfig(
    cme_issuer_label="Tonbo",
    bank_industry="Defence & Aerospace Electronics",
    industry_mapping_confirmed_by="Risk Management (synthetic)",
    rating_licence_cleared=False,
    offer_structure="ofs_only",
)
CME = CmeInputs(
    as_on=date(2026, 9, 30),
    issuer_existing_holding=Decimal(0),
    issuer_utilised=Decimal(0),
    industry_exposure_existing=Decimal(38),
    annual_ipo_utilised=Decimal(212),
    equity_cme_utilised=Decimal(742),
    limits={"IP/EQ/4.4.2": Decimal(300), "IP/EQ/4.4.3": Decimal(1000), "IP/EQ/4.4.1": Decimal(25)},
    confirmed={"issuer_existing_holding": True},
)


def fact(fid, period, value, status="OK", basis="auto"):
    unit = Unit.date if fid == "rating.rating_date" else CATALOG.get(fid).unit
    if status in ("MISSING", "CONFLICT", "INADMISSIBLE"):
        return Fact(fid, period, status, None, unit)
    if basis == "auto":
        basis = "consolidated" if fid.startswith("financial.") and period else None
    return Fact(fid, period, status, str(value), unit, basis=basis, document_id=1, page_no=10)


def base_facts(over=None):
    fs = {
        ("issue.price_band_upper", None): "500",
        ("issue.post_issue_share_capital", None): "50000000",
        ("issuer.promoter_group_holding_post_issue", None): "60",
        ("rating.rating", None): "BBB+",
        ("rating.rating_outlook", None): "Stable",
        ("rating.rating_agency", None): "Crisil",
        ("rating.rating_date", None): "2026-06-01",
        ("financial.pat", "FY2026"): "80",
        ("financial.pat", "FY2025"): "70",
        ("financial.pat", "FY2024"): "68.543",
        ("financial.pat", "Q1FY2027"): "-17.737",
    }
    fs.update(over or {})
    return [
        fact(k[0], k[1], v)
        if not isinstance(v, str) or not v.startswith("!")
        else fact(k[0], k[1], None, v[1:])
        for k, v in fs.items()
    ]


def run(facts=None, bid="10", cme=CME, cfg=CFG, rules=RULES, as_of=AS_OF):
    return analyse_policy(
        rules, SPECS, facts if facts is not None else base_facts(), PERIODS, cme,
        None if bid is None else Decimal(bid), cfg, as_of,
    )  # fmt: skip


def by(rep):
    return {r.rule_id: r for r in rep.results}


def test_demo_bid_15_fails_4_3_1():
    r = by(run(bid="15"))["IP/EQ/4.3.1"]
    assert r.status == "FAIL"
    assert "38 + bid 15" in " ".join(r.reasons)
    assert r.near_limit is False


def test_demo_bid_10_passes_with_near_limit():
    r = by(run(bid="10"))["IP/EQ/4.3.1"]
    assert r.status == "PASS" and r.near_limit is True
    assert r.measure_display == "48.00" and r.threshold == "50"


def test_missing_input_manual_review():
    facts = base_facts({("issue.price_band_upper", None): "!MISSING"})
    rep = run(facts)
    r = by(rep)
    for rid in ("IP/EQ/4.2.2", "IP/EQ/4.2.5"):
        assert r[rid].status == "MANUAL_REVIEW"
        assert "issue.price_band_upper" in " ".join(r[rid].reasons)
    assert rep.conclusion == "BLOCKED"


def test_conflict_input_manual_review():
    facts = base_facts({("issue.price_band_upper", None): "!CONFLICT"})
    rep = run(facts)
    r = by(rep)["IP/EQ/4.2.2"]
    assert r.status == "MANUAL_REVIEW" and "conflict" in " ".join(r.reasons)
    assert rep.conclusion == "BLOCKED"


def test_review_input_manual_review():
    facts = [
        replace(f, status="REVIEW") if f.field_id == "issue.price_band_upper" else f
        for f in base_facts()
    ]
    assert by(run(facts))["IP/EQ/4.2.2"].status == "MANUAL_REVIEW"


def test_profitability_three_fy_pass_and_interim_loss_flag():
    rep = run()
    assert by(rep)["IP/EQ/4.2.3"].status == "PASS"
    assert "Q1FY2027" in rep.interim_loss and "-17.74" in rep.interim_loss


def test_profitability_loss_year_fails_and_short_history_reviews():
    r = by(run(base_facts({("financial.pat", "FY2025"): "-1"})))["IP/EQ/4.2.3"]
    assert r.status == "FAIL"
    facts = [f for f in base_facts() if (f.field_id, f.period) != ("financial.pat", "FY2024")]
    assert by(run(facts))["IP/EQ/4.2.3"].status == "MANUAL_REVIEW"


def test_rating_licence_not_cleared_manual_review():
    r = by(run())["IP/EQ/4.2.1"]
    assert r.status == "MANUAL_REVIEW"
    assert "rating licence not cleared" in r.reasons


@pytest.mark.parametrize(
    ("grade", "outlook", "want"),
    [("BBB-", "Stable", "PASS"), ("BB+", "Stable", "FAIL"), ("BBB+", "Negative", "FAIL"),
     ("AA+", "Stable", "PASS"), ("Crisil BBB+/Stable", "Stable", "PASS")],
)  # fmt: skip
def test_rating_scale(grade, outlook, want):
    cfg = CFG.model_copy(update={"rating_licence_cleared": True})
    facts = base_facts({("rating.rating", None): grade, ("rating.rating_outlook", None): outlook})
    assert by(run(facts, cfg=cfg))["IP/EQ/4.2.1"].status == want


def test_rating_missing_or_unparseable_reviews():
    cfg = CFG.model_copy(update={"rating_licence_cleared": True})
    r = by(run(base_facts({("rating.rating", None): "!MISSING"}), cfg=cfg))["IP/EQ/4.2.1"]
    assert r.status == "MANUAL_REVIEW" and "no rating" in r.reasons
    r = by(run(base_facts({("rating.rating", None): "unrated"}), cfg=cfg))["IP/EQ/4.2.1"]
    assert "rating not parseable" in r.reasons
    r = by(run(base_facts({("rating.rating", None): "A downgrade"}), cfg=cfg))["IP/EQ/4.2.1"]
    assert "rating not parseable" in r.reasons


def test_stop_loss_conditional():
    r = by(run())["IP/EQ/5.1.1"]
    assert r.status == "CONDITIONAL"
    assert r.measure_display == "475.00"  # 500 * (1 - 5/100)


def test_unconfirmed_industry_mapping():
    cfg = CFG.model_copy(update={"industry_mapping_confirmed_by": None})
    assert by(run(cfg=cfg))["IP/EQ/4.3.1"].status == "MANUAL_REVIEW"


def test_cme_limit_mismatch():
    cme = replace(CME, limits={**CME.limits, "IP/EQ/4.4.2": Decimal(250)})
    r = by(run(cme=cme))["IP/EQ/4.4.2"]
    assert r.status == "MANUAL_REVIEW"
    assert "CME limit differs from policy" in " ".join(r.reasons)


def test_unconfirmed_issuer_holding_blocks_4_2_5():
    cme = replace(CME, issuer_existing_holding=None, confirmed={"issuer_existing_holding": False})
    r = by(run(cme=cme))["IP/EQ/4.2.5"]
    assert r.status == "MANUAL_REVIEW"
    assert "not confirmed" in " ".join(r.reasons)
    assert "issuer_existing_holding" not in cme_values(cme)


def test_effective_date_after_as_of_blocks_all():
    rep = run(as_of=datetime(2026, 3, 1, tzinfo=UTC))
    assert {r.status for r in rep.results} == {"MANUAL_REVIEW"}
    assert rep.conclusion == "BLOCKED"


def test_no_bid_blocks_bid_dependent_rules():
    r = by(run(bid=None))
    assert r["IP/EQ/4.3.1"].status == "MANUAL_REVIEW"
    assert r["IP/EQ/4.2.4"].status == "PASS"


def test_conclusion_values():
    cleared = CFG.model_copy(update={"rating_licence_cleared": True})
    ok = run(bid="10", cfg=cleared)
    assert ok.conclusion == "CLEAR" and ok.provisional is False  # the repo rules are signed off
    assert {r.status for r in ok.results} <= {"PASS", "CONDITIONAL"}
    breach = run(bid="15", cfg=cleared)
    assert breach.conclusion == "BREACH"
    assert any("IP/EQ/4.3.1 FAIL" in x for x in breach.reasons)
    blocked = run(bid="15")  # licence not cleared -> 4.2.1 MANUAL_REVIEW, plus the FAIL
    assert blocked.conclusion == "BLOCKED"
    assert any("IP/EQ/4.3.1 FAIL" in x for x in blocked.reasons)
    unsigned = RULES.model_copy(update={"signed_off_by": None, "signed_off_at": None})
    assert run(bid="10", cfg=cleared, rules=unsigned).provisional is True


def test_load_case_config():
    c = load_case_config(CASE / "analysis.yaml")
    assert c.cme_issuer_label == "Tonbo" and c.rating_licence_cleared is False
    assert c.industry_mapping_confirmed_by


CLEARED = CFG.model_copy(update={"rating_licence_cleared": True})


def rating_status(over, cfg=CLEARED, drop=()):
    facts = [f for f in base_facts(over) if f.field_id not in drop]
    r = by(run(facts, cfg=cfg))["IP/EQ/4.2.1"]
    return r.status, " | ".join(r.reasons)


def test_rating_outlook_must_be_exactly_one_word():
    assert rating_status({("rating.rating_outlook", None): "Unstable"})[0] == "MANUAL_REVIEW"
    assert (
        rating_status({("rating.rating_outlook", None): "Stable / Negative"})[0] == "MANUAL_REVIEW"
    )
    assert rating_status({("rating.rating_outlook", None): "Positive"})[0] == "FAIL"


def test_rating_watch_or_two_grades_reviews():
    assert rating_status({("rating.rating", None): "BBB+ on watch"})[0] == "MANUAL_REVIEW"
    assert (
        rating_status({("rating.rating_outlook", None): "Stable, rating watch"})[0]
        == "MANUAL_REVIEW"
    )
    assert rating_status({("rating.rating", None): "BBB+ and AA"})[0] == "MANUAL_REVIEW"


@pytest.mark.parametrize("st", ["CONFLICT", "REVIEW", "INADMISSIBLE"])
def test_rating_outlook_fact_not_ok_reviews_without_text_fallback(st):
    facts = [
        fact("rating.rating", None, "BBB+/Stable"),
        fact("rating.rating_outlook", None, "Stable", st),
        fact("rating.rating_agency", None, "Crisil"),
        fact("rating.rating_date", None, "2026-06-01"),
    ]
    assert by(run(facts, cfg=CLEARED))["IP/EQ/4.2.1"].status == "MANUAL_REVIEW"


def test_rating_outlook_missing_falls_back_to_rating_text():
    facts = [
        fact("rating.rating", None, "BBB+/Stable"),
        fact("rating.rating_outlook", None, None, "MISSING"),
        fact("rating.rating_agency", None, "Crisil"),
        fact("rating.rating_date", None, "2026-06-01"),
    ]
    assert by(run(facts, cfg=CLEARED))["IP/EQ/4.2.1"].status == "PASS"


def test_rating_agency_missing_or_not_ok_reviews():
    st, why = rating_status({}, drop=("rating.rating_agency",))
    assert st == "MANUAL_REVIEW" and "rating agency not available" in why
    facts = [
        f if f.field_id != "rating.rating_agency" else replace(f, status="REVIEW")
        for f in base_facts()
    ]
    assert by(run(facts, cfg=CLEARED))["IP/EQ/4.2.1"].status == "MANUAL_REVIEW"


def test_rating_date_rules():
    assert rating_status({})[0] == "PASS"
    st, why = rating_status({}, drop=("rating.rating_date",))
    assert st == "MANUAL_REVIEW" and "rating date not available" in why
    st, why = rating_status({("rating.rating_date", None): "2025-06-01"})
    assert st == "MANUAL_REVIEW" and "older than 12 months" in why
    # without a cleared licence the missing date is not what blocks it
    assert (
        "rating date not available"
        not in rating_status({}, cfg=CFG, drop=("rating.rating_date",))[1]
    )


def test_rating_unicode_minus():
    assert rating_status({("rating.rating", None): "BBB\u2212"})[0] == "PASS"


def test_cme_staleness():
    old = by(run(as_of=datetime(2027, 1, 15, tzinfo=UTC)))
    assert old["IP/EQ/4.3.1"].status == "MANUAL_REVIEW"
    assert "CME as on 2026-09-30 older than 92 days" in " ".join(old["IP/EQ/4.3.1"].reasons)
    assert old["IP/EQ/4.2.4"].status == "PASS"  # no CME input
    future = by(run(as_of=datetime(2026, 9, 1, tzinfo=UTC)))
    assert "CME dated after as_of" in " ".join(future["IP/EQ/4.3.1"].reasons)
    assert by(run())["IP/EQ/4.3.1"].status == "PASS"  # 14 days old


def test_bid_exactly_on_limit():
    r = by(run(bid="12"))["IP/EQ/4.3.1"]
    assert r.status == "PASS" and r.near_limit is True
    assert r.measure_display == "50.00" and any("headroom 0.00" in x for x in r.reasons)


def pat_facts(extra=(), drop=(), over=None):
    fs = [f for f in base_facts(over) if (f.field_id, f.period) not in drop]
    return [*fs, *extra]


def test_profit_duplicate_gap_and_basis():
    dup = pat_facts([fact("financial.pat", "FY2025", "71")])
    r = by(run(dup))["IP/EQ/4.2.3"]
    assert r.status == "MANUAL_REVIEW" and "duplicate" in " ".join(r.reasons)
    gap = pat_facts([fact("financial.pat", "FY2023", "60")], drop={("financial.pat", "FY2025")})
    r = by(run(gap))["IP/EQ/4.2.3"]
    assert r.status == "MANUAL_REVIEW" and "consecutive" in " ".join(r.reasons)
    mixed = pat_facts(
        [fact("financial.pat", "FY2024", "68.543", basis="standalone")],
        drop={("financial.pat", "FY2024")},
    )
    r = by(run(mixed))["IP/EQ/4.2.3"]
    # 4.2.3 is a sign test: a mixed basis is reported, it does not block
    assert r.status == "PASS"
    assert any(
        "basis: FY2024 standalone, FY2025\u2013FY2026 consolidated (sign test unaffected)" == x
        for x in r.reasons
    ), r.reasons
    unknown = pat_facts(
        [fact("financial.pat", "FY2024", "68.543", basis=None)], drop={("financial.pat", "FY2024")}
    )
    r = by(run(unknown))["IP/EQ/4.2.3"]
    assert r.status == "PASS" and "basis unknown for FY2024" in " ".join(r.reasons)
    loss_mixed = pat_facts(
        [fact("financial.pat", "FY2024", "-1", basis="standalone")],
        drop={("financial.pat", "FY2024")},
    )
    r = by(run(loss_mixed))["IP/EQ/4.2.3"]
    assert r.status == "FAIL" and "basis" in " ".join(r.reasons)


def test_profit_rule_carries_interim_loss_reason():
    r = by(run())["IP/EQ/4.2.3"]
    assert r.status == "PASS"
    assert any("interim loss" in x and "Q1FY2027" in x for x in r.reasons), r.reasons
    no_stub = [f for f in base_facts() if (f.field_id, f.period) != ("financial.pat", "Q1FY2027")]
    r = by(run(no_stub))["IP/EQ/4.2.3"]
    assert not any("interim" in x for x in r.reasons)


def test_rating_date_after_as_of_reviews():
    st, why = rating_status({("rating.rating_date", None): "2026-12-01"})
    assert st == "MANUAL_REVIEW" and "rating date after as_of" in why


def test_possible_issuer_holding_reason_surfaces():
    cme = replace(
        CME, issuer_existing_holding=None, confirmed={"issuer_existing_holding": False},
        sources={"issuer_existing_holding": "possible issuer holding: Tonbo Imaging Holdings"},
    )  # fmt: skip
    r = by(run(cme=cme))["IP/EQ/4.2.5"]
    assert r.status == "MANUAL_REVIEW"
    assert "possible issuer holding: Tonbo Imaging Holdings" in r.reasons


def test_rating_measure_display_is_the_parsed_grade():
    facts = base_facts({("rating.rating", None): "CRISIL BBB+/Stable (long term bank facilities)"})
    assert by(run(facts, cfg=CLEARED))["IP/EQ/4.2.1"].measure_display == "BBB+"
    long_text = "The Offer has not been rated; the Company's bank lines are reviewed annually"
    r = by(run(base_facts({("rating.rating", None): long_text}), cfg=CLEARED))["IP/EQ/4.2.1"]
    assert r.measure_display == "unparsed rating text (see exception)"
    two = "BBB+/Stable (long term) and A2 (short term); also A (CE)"
    r = by(run(base_facts({("rating.rating", None): two}), cfg=CLEARED))["IP/EQ/4.2.1"]
    assert r.measure_display == "unparsed rating text (see exception)"
