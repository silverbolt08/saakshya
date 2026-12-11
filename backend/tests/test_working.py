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
