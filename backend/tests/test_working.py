import re
from datetime import datetime
from decimal import Decimal

import openpyxl
import pytest
from pycel import ExcelCompiler

from saakshya.analyse.cme import cme_values
from saakshya.analyse.exceptions import ExceptionItem
from saakshya.analyse.metrics import compute_metrics
from saakshya.analyse.policy import evaluate_policy, policy_thresholds
from saakshya.models import AnalysisRun
from saakshya.output_map import load_output_map
from saakshya.pipeline.analyse_job import LoadedAnalysis
from saakshya.render.recalc import quote_address, verify_recalc
from saakshya.render.style import BANNER
from saakshya.render.working import Lookups, build_working, write_working
from tests.test_policy_engine import (
    AS_OF,
    CATALOG,
    CFG,
    CME,
    CONFIG,
    PERIODS,
    RULES,
    SPECS,
    base_facts,
)

TABS = [
    "Summary",
    "Extracted Data",
    "Financial Analysis",
    "Valuation",
    "Anchor Analysis",
    "Limits & Policy Tests",
    "Exceptions & Sources",
]
OMAP = load_output_map(CONFIG / "output_map.yaml", CATALOG, RULES)


def facts_for(over=None):
    extra = {
        ("financial.revenue_from_operations", "FY2024"): "362.648",
        ("financial.ebitda", "FY2024"): "95.1313",
        ("financial.revenue_from_operations", "FY2026"): "500",
        ("financial.ebitda", "FY2026"): "120",
        ("financial.finance_costs", "FY2026"): "0",
        ("financial.finance_costs", "FY2024"): "8",
    }
    extra.update(over or {})
    return base_facts(extra)


def analysis(facts=None, bid="10"):
    facts = facts if facts is not None else facts_for()
    thr, units = policy_thresholds(RULES)
    metrics = compute_metrics(
        SPECS, facts, PERIODS, cme=cme_values(CME), bid=None if bid is None else Decimal(bid),
        thresholds=thr, doc_labels={1: "RHP"}, threshold_units=units,
    )  # fmt: skip
    policy = evaluate_policy(RULES, facts, metrics, CME, CFG, AS_OF)
    run = AnalysisRun(id="a1", case_id=1, extraction_run_id="r", as_of=AS_OF, bid_amount=bid,
                      conclusion=policy.conclusion, provisional=policy.provisional)  # fmt: skip
    exc = [(1, ExceptionItem("conflict", "high", True, "field", "x", None, "x conflict"))]
    return LoadedAnalysis(run, facts, metrics, policy, exc)


def build(a, synthetic=True):
    return build_working(
        a, OMAP, SPECS, PERIODS, synthetic=synthetic, rules=RULES,
        lookups=Lookups({1: "RHP"}, {1: "rhp.pdf"}, {}),
    )  # fmt: skip


def written(tmp_path, a=None, synthetic=True):
    a = a or analysis()
    path = tmp_path / "w.xlsx"
    expected = write_working(build(a, synthetic), path)
    return path, expected, a


def find(ws, ref, col=3, nth=0):
    hits = [r for r in range(4, ws.max_row + 1) if ws.cell(r, 2).value == ref]
    return ws.cell(hits[nth], col)


def test_seven_tabs_in_order_with_banner(tmp_path):
    path, _, _ = written(tmp_path)
    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == TABS
    for ws in wb:
        assert ws["A1"].value == BANNER
        assert ws.freeze_panes == "A4"
        if ws.title == "Exceptions & Sources":
            assert ws["A3"].value is None  # its tables carry their own headers
            continue
        assert [c.value for c in ws[3]][:3] == ["Item", "Ref", "Value"]
        assert [c.value for c in ws[3]][3:7] == ["FY2024", "FY2025", "FY2026", "Q1FY2027"]
    path2 = tmp_path / "plain.xlsx"
    write_working(build(analysis(), synthetic=False), path2)
    assert openpyxl.load_workbook(path2)["Summary"]["A1"].value is None


def test_margin_cell_is_formula_and_recalcs(tmp_path):
    path, expected, a = written(tmp_path)
    ws = openpyxl.load_workbook(path)["Financial Analysis"]
    cell = find(ws, "metric:ebitda_margin", col=4)  # FY2024 is the oldest period column
    assert cell.value.startswith("=")
    engine = next(m for m in a.metrics if m.metric_id == "ebitda_margin" and m.period == "FY2024")
    xl = ExcelCompiler(filename=str(path))
    got = xl.evaluate(quote_address(f"Financial Analysis!{cell.coordinate}"))
    assert float(engine.result) == pytest.approx(got, rel=1e-9)
    assert float(engine.result) == pytest.approx(26.2324, abs=1e-3)
    rep = verify_recalc(path, expected)
    assert rep.checked == len(expected) > 20 and rep.mismatches == []


def test_refused_metric_is_text_not_formula(tmp_path):
    path, _, a = written(tmp_path)
    ws = openpyxl.load_workbook(path)["Financial Analysis"]
    m = next(x for x in a.metrics if x.metric_id == "interest_coverage" and x.period == "FY2026")
    assert m.status == "REFUSED" and m.refusal_code == "DIV_BY_ZERO"
    cell = find(ws, "metric:interest_coverage", col=6)  # FY2026
    assert cell.data_type == "s" and cell.value.startswith("N/M (DIV_BY_ZERO)")
    assert cell.fill.start_color.rgb.endswith("FFE8B0")
    # the same row's other (computable) period is still a formula
    assert find(ws, "metric:interest_coverage", col=4).value.startswith("=")


def formulas(wb):
    return [
        (ws.title, c.coordinate, c.value)
        for ws in wb
        for row in ws.iter_rows()
        for c in row
        if isinstance(c.value, str) and c.data_type == "f"
    ]


def test_blocked_dependents_are_text(tmp_path):
    facts = facts_for({("issue.price_band_upper", None): "!CONFLICT"})
    path, _, _ = written(tmp_path, analysis(facts))
    wb = openpyxl.load_workbook(path)
    blocked = []
    for ref in ("metric:market_cap_at_upper", "metric:pe_at_upper", "metric:bank_holding_pct"):
        cell = next(
            find(ws, ref)
            for ws in wb
            if any(ws.cell(r, 2).value == ref for r in range(4, ws.max_row + 1))
        )
        assert cell.data_type == "s" and cell.value.startswith(("Blocked", "Not available")), ref
        blocked.append((cell.parent.title, cell.coordinate))
    for sheet, coord in blocked:
        for fs, _, text in formulas(wb):
            pat = rf"(?<![A-Z$]){coord}(?!\d)"
            if fs == sheet:
                assert not re.search(pat, re.sub(r"'[^']+'![A-Z]+\d+", "", text)), (text, coord)
            else:
                assert f"'{sheet}'!{coord}" not in text
    # the price band itself has no value on Extracted Data
    ext = wb["Extracted Data"]
    assert find(ext, "field:issue.price_band_upper").value is None


def test_rule_row_live_if(tmp_path):
    path, expected, _ = written(tmp_path)
    wb = openpyxl.load_workbook(path)
    ws = wb["Limits & Policy Tests"]
    rule = find(ws, "rule:IP/EQ/4.3.1")
    assert (
        rule.value.startswith("=IF(")
        and expected[f"Limits & Policy Tests!{rule.coordinate}"] == "PASS"
    )
    bid = find(ws, "proposal:bid_amount")
    assert bid.value == 10
    xl = ExcelCompiler(filename=str(path))
    assert xl.evaluate(quote_address(f"Limits & Policy Tests!{rule.coordinate}")) == "PASS"
    bid.value = 15
    changed = path.with_name("w15.xlsx")
    wb.save(changed)
    xl2 = ExcelCompiler(filename=str(changed))
    assert xl2.evaluate(quote_address(f"Limits & Policy Tests!{rule.coordinate}")) == "FAIL"
    after = find(ws, "metric:industry_exposure_after_bid")
    assert xl2.evaluate(quote_address(f"Limits & Policy Tests!{after.coordinate}")) == 53


def test_repeat_bid_cells_link_to_the_first(tmp_path):
    path, _, _ = written(tmp_path)
    ws = openpyxl.load_workbook(path)["Limits & Policy Tests"]
    first, second = find(ws, "proposal:bid_amount"), find(ws, "proposal:bid_amount", nth=1)
    assert second.value == f"={first.coordinate}"


def test_extracted_cell_comment_has_source(tmp_path):
    path, _, _ = written(tmp_path)
    ws = openpyxl.load_workbook(path)["Extracted Data"]
    cell = find(ws, "field:issuer.promoter_group_holding_post_issue")
    assert cell.value == 60 and cell.data_type == "n"
    assert cell.comment.text.startswith("RHP p.10 \u00b7 gates")
    assert "/5" in cell.comment.text
    # other tabs link to it with a formula
    link = find(openpyxl.load_workbook(path)["Summary"], "field:issue.price_band_upper")
    assert link.value.startswith("='Extracted Data'!")


def test_stale_and_review_inputs_are_marked(tmp_path):
    facts = facts_for()
    facts = [
        f if f.field_id != "issue.price_band_upper" else type(f)(**{**f.__dict__, "stale": True,
            "retrieved_at": datetime(2026, 10, 13), "status": "REVIEW", "gates_passed": 4})
        for f in facts
    ]  # fmt: skip
    path, _, _ = written(tmp_path, analysis(facts))
    cell = find(openpyxl.load_workbook(path)["Extracted Data"], "field:issue.price_band_upper")
    assert cell.fill.start_color.rgb.endswith("FFE8B0")
    assert "STALE (retrieved 2026-10-13" in cell.comment.text


def test_exceptions_and_sources_tab(tmp_path):
    path, _, _ = written(tmp_path)
    ws = openpyxl.load_workbook(path)["Exceptions & Sources"]
    vals = [[c.value for c in row] for row in ws.iter_rows(min_row=4)]
    assert ["Category", "Severity", "Hard block", "Entity", "Period", "Message"] in [
        v[:6] for v in vals
    ]
    assert any(v[0] == "conflict" and v[2] == "yes" for v in vals)
    assert any(v[:2] == ["rhp.pdf", "RHP"] and v[2] == 10 for v in vals)


def test_verify_recalc_reports_mismatch(tmp_path):
    path, expected, _ = written(tmp_path)
    wb = openpyxl.load_workbook(path)
    ws = wb["Financial Analysis"]
    cell = find(ws, "metric:ebitda_margin", col=4)
    cell.value = cell.value.replace("*100", "*101")
    assert "*101" in cell.value
    wb.save(path)
    rep = verify_recalc(path, expected)
    assert [m[0] for m in rep.mismatches] == [f"Financial Analysis!{cell.coordinate}"]


def test_no_formula_for_missing_metrics_and_no_bid(tmp_path):
    path, _, _ = written(tmp_path, analysis(bid=None))
    ws = openpyxl.load_workbook(path)["Limits & Policy Tests"]
    after = find(ws, "metric:industry_exposure_after_bid")
    assert after.data_type == "s" and after.value.startswith("Not available")
    rule = find(ws, "rule:IP/EQ/4.3.1")
    assert rule.data_type == "s" and rule.value == "MANUAL_REVIEW"


LIM = "Limits & Policy Tests"


def recalc_with_bid(tmp_path, bid_value):
    path, _, _ = written(tmp_path)
    wb = openpyxl.load_workbook(path)
    ws = wb[LIM]
    find(ws, "proposal:bid_amount").value = bid_value
    out = tmp_path / "edited.xlsx"
    wb.save(out)
    xl = ExcelCompiler(filename=str(out))

    def ev(ref):
        return xl.evaluate(quote_address(f"{LIM}!{find(ws, ref).coordinate}"))

    return ev


def test_bid_cell_has_validation(tmp_path):
    path, _, _ = written(tmp_path)
    ws = openpyxl.load_workbook(path)[LIM]
    bid = find(ws, "proposal:bid_amount")
    dvs = [d for d in ws.data_validations.dataValidation if bid.coordinate in d.sqref]
    assert dvs and dvs[0].type == "decimal" and dvs[0].operator == "greaterThan"
    assert dvs[0].formula1 == "0" and dvs[0].allow_blank is False and dvs[0].showErrorMessage


@pytest.mark.parametrize("bad", [None, -5, 0, "abc"])
def test_bad_bid_shows_check_bid(tmp_path, bad):
    ev = recalc_with_bid(tmp_path, bad)
    assert ev("rule:IP/EQ/4.3.1") == "CHECK BID"
    assert ev("metric:industry_exposure_after_bid") == "CHECK BID"
    assert ev("metric:industry_headroom") == "CHECK BID"
    assert ev("rule:IP/EQ/4.4.1") == "CHECK BID"


def test_bid_at_the_limit_passes_with_zero_headroom(tmp_path):
    ev = recalc_with_bid(tmp_path, 12)
    assert ev("rule:IP/EQ/4.3.1") == "PASS"
    assert ev("metric:industry_headroom") == 0


def test_static_text_names_the_bid_it_was_analysed_at(tmp_path):
    path, _, _ = written(tmp_path)
    ws = openpyxl.load_workbook(path)[LIM]
    status = find(ws, "rule:IP/EQ/4.3.1", col=8)
    source = find(ws, "rule:IP/EQ/4.3.1", col=9)
    assert status.value == "LIVE \u2013 as analysed at bid 10: PASS"
    assert source.value.startswith("As analysed at bid 10: ")


def test_live_rule_with_review_input_is_amber_not_green(tmp_path):
    from dataclasses import replace

    a = analysis()
    a.metrics = [
        replace(m, status="REVIEW", reason="needs review")
        if m.metric_id == "industry_exposure_after_bid" else m
        for m in a.metrics
    ]  # fmt: skip
    path, _, _ = written(tmp_path, a)
    ws = openpyxl.load_workbook(path)[LIM]
    cell = find(ws, "rule:IP/EQ/4.3.1")
    assert cell.data_type == "f"
    assert cell.fill.start_color.rgb.endswith("FFE8B0")
    assert cell.font.color.rgb.endswith("8A5A00")


def test_cme_and_threshold_sources_name_file_and_sheet(tmp_path):
    a = analysis()
    lk = Lookups({1: "RHP"}, {1: "rhp.pdf"}, {}, cme_file="cme_summary.xlsx")
    path = tmp_path / "s.xlsx"
    write_working(
        build_working(a, OMAP, SPECS, PERIODS, synthetic=True, rules=RULES, lookups=lk), path
    )
    ws = openpyxl.load_workbook(path)[LIM]
    assert (
        find(ws, "cme:industry_exposure_existing", col=9).value
        == "synthetic CME cme_summary.xlsx \u00b7 Holdings"
    )
    assert (
        find(ws, "cme:annual_ipo_utilised", col=9).value
        == "synthetic CME cme_summary.xlsx \u00b7 Limits"
    )
    assert find(ws, "threshold:IP/EQ/4.3.1", col=9).value == "config/policy_rules.yaml IP/EQ/4.3.1"


def test_long_quote_ends_with_ellipsis_and_text_is_never_a_formula(tmp_path):
    from dataclasses import replace

    a = analysis()
    quotes = {"issuer.promoter_group_holding_post_issue": "=" + "x" * 300,
              "rating.rating_agency": "+SUM(1)", "rating.rating": "@cmd", "rating.rating_outlook": "-1+1"}  # fmt: skip
    a.facts = [replace(f, quote=quotes[f.field_id]) if f.field_id in quotes else f for f in a.facts]
    path, _, _ = written(tmp_path, a)
    ws = openpyxl.load_workbook(path)["Exceptions & Sources"]
    quotes_out = [ws.cell(r, 6) for r in range(4, ws.max_row + 1) if ws.cell(r, 4).value in {
        "issuer.promoter_group_holding_post_issue", "rating.rating_agency", "rating.rating",
        "rating.rating_outlook"}]  # fmt: skip
    assert len(quotes_out) == 4
    for c in quotes_out:
        assert c.data_type == "s"
    long = next(c for c in quotes_out if c.value.startswith("=x"))
    assert len(long.value) == 200 and long.value.endswith("\u2026")


def test_not_applicable_fact_is_grey_text_in_working(tmp_path):
    from dataclasses import replace

    fid = "financial.revenue_from_operations"
    a = analysis(facts=[
        replace(f, status="NOT_APPLICABLE", value=None, reasons=("not applicable to ofs_only",))
        if f.field_id == fid else f
        for f in facts_for()
    ])  # fmt: skip
    path, _, _ = written(tmp_path, a)
    ws = openpyxl.load_workbook(path)["Extracted Data"]
    cells = [c for row in ws.iter_rows() for c in row
             if c.value == "Not applicable \u2013 offer structure is ofs_only"]
    assert cells
    assert all(c.font.color.rgb.endswith("808080") for c in cells)
    assert all(c.fill.fgColor.rgb != "00FFE8B0" for c in cells)  # not an exception
