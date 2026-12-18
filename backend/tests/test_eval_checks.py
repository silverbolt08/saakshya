"""The scorecard's checks (saakshya.eval.checks), each on a small DB fixture."""

# ruff: noqa: F811
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import Workbook

from saakshya.analyse.exceptions import ExceptionItem
from saakshya.analyse.facts import Fact
from saakshya.analyse.metrics import CrossCheck, MetricResult
from saakshya.analyse.policy import PolicyReport, RuleResult
from saakshya.audit import append_event
from saakshya.domain import (
    Confidentiality,
    DocType,
    IssueProfile,
    LifecycleStage,
    ParseStatus,
    Unit,
)
from saakshya.eval.checks import (
    DEFAULT_CONFIG,
    EvalConfig,
    audit_item,
    citation_item,
    completeness_item,
    content_fingerprint,
    cross_check_item,
    extraction_item,
    gate_calibration_item,
    maker_checker_item,
    policy_coverage_item,
    productivity_item,
    productivity_pct,
    recalc_item,
    residency_item,
    traceability_item,
)
from saakshya.eval.extraction import ExtractionScore
from saakshya.models import (
    AnalysisRun,
    Case,
    Document,
    OutputTransition,
    OutputVersion,
    Page,
)
from saakshya.pipeline.analyse_job import run_analysis
from tests.test_analyse_job import analysed_db, real_cfg  # noqa: F401  (fixtures)

QUOTE = "Revenue from operations 362.648"


@pytest.fixture
def case(session):
    c = Case(slug="t", issuer_name="T", issue_profile=IssueProfile.mainboard,
             lifecycle_stage=LifecycleStage.post_anchor, as_of=datetime(2026, 10, 14, 12, 30))  # fmt: skip
    session.add(c)
    session.flush()
    return c


def _doc(session, case, conf=Confidentiality.public, doc_type=DocType.rhp, text=QUOTE):
    d = Document(case_id=case.id, doc_type=doc_type, file_name="d.pdf", source_owner="x",
                 confidentiality=conf, sha256="0" * 64, storage_path="p",
                 parse_status=ParseStatus.parsed, hierarchy_rank=1)  # fmt: skip
    session.add(d)
    session.flush()
    session.add(Page(document_id=d.id, page_no=1, width_pt=1, height_pt=1, text=text))
    session.flush()
    return d


def _fact(doc, quote=QUOTE, status="OK", field_id="fin.revenue", period="FY2026", **kw):
    return Fact(field_id, period, status, "362.648", Unit.INR_crore, document_id=doc.id,
                page_no=1, quote=quote, **kw)  # fmt: skip


def _analysis(**kw):
    ns = {"facts": [], "metrics": [], "exceptions": [],
          "policy": PolicyReport((), "BLOCKED", True),
          "run": SimpleNamespace(id="a1")}  # fmt: skip
    return SimpleNamespace(**(ns | kw))


# --- plain items ----------------------------------------------------------------------------


def test_extraction_item_info_when_unverified():
    sc = ExtractionScore(run_id="r", n=10, correct=9)
    it = extraction_item(sc, verified=False)
    assert it.status == "info" and "UNVERIFIED GOLD" in it.label and it.value.startswith("90.0%")
    assert extraction_item(sc, verified=True).status == "fail"  # 90% < 95%
    assert extraction_item(ExtractionScore("r", n=20, correct=19), verified=True).status == "pass"


def test_gate_calibration_item_uses_the_score(session):
    sc = ExtractionScore("r", n=5, usable_n=4, usable_correct=4, wrong_usable=0,
                         review_n=2, review_correct=1)  # fmt: skip
    it = gate_calibration_item(session, "t", None, score=sc)
    assert it.status == "pass" and it.value == "100.0% (4/4)" and "review values correct 50.0% (1/2)" in it.detail
    bad = gate_calibration_item(
        session, "t", None,
        score=ExtractionScore("r", usable_n=4, usable_correct=3, wrong_usable=1),
    )
    assert bad.status == "fail"


def test_recalc_item():
    ok = {"recalc": {"checked": 10, "mismatches": 0}, "recalc_internal": {"checked": 8, "mismatches": 0}}
    assert recalc_item(ok).status == "pass"
    bad = {**ok, "recalc_internal": {"checked": 8, "mismatches": 2}}
    it = recalc_item(bad)
    assert it.status == "fail" and "masked" in it.detail
    assert recalc_item({"recalc": {"checked": 1, "mismatches": 0}}).status == "fail"  # no masked tier


def _m(mid, status="OK", cc=None):
    return MetricResult(mid, "FY2026", status, Decimal(1), "1", Unit.ratio, "f", "h", cross_check=cc)


def test_cross_check_item():
    good = CrossCheck("f", "1", "1", True)
    bad = CrossCheck("f", "1", "2", False, mismatch=True)
    a = _analysis(metrics=[_m("a", cc=good), _m("b"), _m("c", "REVIEW", cc=bad)])
    it = cross_check_item(a)
    assert it.status == "pass" and it.value == "100.0% (1/1); 1 REVIEW flagged" and "1 REVIEW" in it.detail
    assert cross_check_item(_analysis(metrics=[_m("a", cc=bad)])).status == "fail"
    assert cross_check_item(_analysis(metrics=[_m("b")])).status == "info"


def test_citation_item_flags_bad_quote(session, case):
    d = _doc(session, case)
    good = _fact(d)
    bad = _fact(d, quote="Revenue from operations 999.999", field_id="fin.pat")
    skipped = _fact(d, status="MISSING", quote="nonsense", field_id="fin.x")
    uncited = Fact("fin.y", None, "OK", "1", Unit.count)
    assert citation_item(session, _analysis(facts=[good, skipped, uncited])).status == "pass"
    it = citation_item(session, _analysis(facts=[good, bad]))
    assert it.status == "fail" and it.value == "50.0% (1/2)" and "fin.pat@FY2026" in it.detail


def test_citation_item_counts_overridden_facts(session, case):
    d = _doc(session, case)
    f = _fact(d, quote="not on the page", status="MISSING", override_id=3)
    assert citation_item(session, _analysis(facts=[f])).status == "fail"


def _note(*sections):
    return {"analysis_id": "a1", "sections": [{"name": n, "lines": ls} for n, ls in sections]}


def _line(tag="EXTRACTED", exception=False, **kw):
    return {"tag": tag, "label": "l", "text": "t", "citations": [], "refs": [], "fact_ref": None,
            "exception": exception, "grey": False} | kw  # fmt: skip


def test_completeness_excludes_recommendation():
    class S(SimpleNamespace):
        pass

    omap = SimpleNamespace(note_sections=[S(name="A"), S(name="B"), S(name="Recommendation")])
    note = _note(("A", [_line()]), ("B", [_line("IC"), _line(exception=True)]),
                 ("Recommendation", [_line("IC")]))  # fmt: skip
    it = completeness_item(note, omap)
    assert it.value == "50.0% (1/2)" and it.status == "fail"  # B has only IC/exception lines
    note2 = _note(("A", [_line()]), ("B", [_line("CALCULATED")]), ("Recommendation", []))
    it2 = completeness_item(note2, omap)
    assert it2.value == "100.0% (2/2)" and it2.status == "pass"


def _rule(rid, status):
    return RuleResult(rid, "t", status, None, None, ">=")


def test_policy_coverage_needs_exception_per_manual_review():
    rules = SimpleNamespace(rules=[SimpleNamespace(id="R1"), SimpleNamespace(id="R2"),
                                   SimpleNamespace(id="R3")])  # fmt: skip
    results = (_rule("R1", "PASS"), _rule("R2", "MANUAL_REVIEW"), _rule("R3", "FAIL"))
    exc = (1, ExceptionItem("policy_breach", "medium", False, "rule", "R2", None, "m"))
    exc3 = (2, ExceptionItem("policy_breach", "high", True, "rule", "R3", None, "m"))
    pol = PolicyReport(results, "BREACH", True)
    it = policy_coverage_item(_analysis(policy=pol, exceptions=[exc]), rules, IssueProfile.mainboard)
    assert it.status == "fail" and "R3" in it.detail
    ok = policy_coverage_item(_analysis(policy=pol, exceptions=[exc, exc3]), rules,
                              IssueProfile.mainboard)  # fmt: skip
    assert ok.status == "pass" and ok.value == "3/3 rules, 2/2 flagged have an exception"
    missing = SimpleNamespace(rules=[SimpleNamespace(id="R9")])
    assert policy_coverage_item(_analysis(policy=pol), missing, IssueProfile.sme).status == "fail"


def test_traceability_item(session, case):
    d = _doc(session, case)
    a = _fact(d)
    run = AnalysisRun(id="a1", case_id=case.id, extraction_run_id="r", as_of=case.as_of,
                      lifecycle_stage=LifecycleStage.post_anchor)  # fmt: skip
    session.add(run)
    session.flush()
    from saakshya.models import FactRow

    session.add(FactRow(analysis_id="a1", field_id=a.field_id, period=a.period, status="OK",
                        value=a.value, unit=a.unit, document_id=d.id, page_no=1, quote=QUOTE))
    session.flush()
    ref = f"field:{a.field_id}@FY2026"
    good = _line(fact_ref=ref, refs=[[d.id, 1]])
    na = _line(fact_ref=ref, text="[not available] \u2013 MISSING", exception=True)
    calc = _line("CALCULATED")
    assert traceability_item(_note(("S", [good, na, calc])), session).status == "pass"
    wrong_page = _line(fact_ref=ref, refs=[[d.id, 2]])
    no_ref = _line(fact_ref=ref, refs=[])
    it = traceability_item(_note(("S", [good, wrong_page, no_ref])), session)
    assert it.status == "fail" and it.value == "33.3% (1/3)"


# --- audit / maker-checker -----------------------------------------------------------------


def _version(session, case, actor="vikram.reviewer"):
    session.add(AnalysisRun(id="a1", case_id=case.id, extraction_run_id="r",
                            as_of=case.as_of, lifecycle_stage=LifecycleStage.post_anchor))  # fmt: skip
    session.flush()
    ov = OutputVersion(case_id=case.id, version=1, analysis_id="a1", provider="none")
    session.add(ov)
    session.flush()
    append_event(session, case_id=case.id, actor=actor, action="output.rendered",
                 entity_type="output_version", entity_id="t/v1", after={"version": 1})  # fmt: skip
    return ov


def test_audit_item_ok_and_broken(session, case):
    _version(session, case)
    session.commit()
    assert audit_item(session, case.id).status == "pass"
    from sqlalchemy import text

    session.execute(text("UPDATE audit_events SET actor = 'mallory' WHERE id = 1"))
    session.commit()
    assert audit_item(session, case.id).status == "fail"


def test_maker_checker_item_fails_on_seeded_violation(session, case):
    ov = _version(session, case, actor="vikram.reviewer")
    session.add(OutputTransition(output_version_id=ov.id, action="approve", from_state="in_review",
                                 to_state="approved", actor="meera.approver"))  # fmt: skip
    session.commit()
    it = maker_checker_item(session, case.id)
    assert it.status == "pass" and it.value == "1 approved version checked, 0 violations"
    # tamper: the renderer approved their own version, bypassing `transition`
    session.add(OutputTransition(output_version_id=ov.id, action="approve", from_state="in_review",
                                 to_state="approved", actor="vikram.reviewer"))  # fmt: skip
    session.commit()
    bad = maker_checker_item(session, case.id)
    assert bad.status == "fail" and "vikram.reviewer" in bad.detail and "t/v1" in bad.detail


def test_maker_checker_item_with_nothing_approved(session, case):
    _version(session, case)
    session.commit()
    it = maker_checker_item(session, case.id)
    assert it.status == "pass" and it.value.startswith("0 approved versions")


# --- productivity ---------------------------------------------------------------------------


def test_productivity_math():
    cfg = EvalConfig(baseline_hours=Decimal(16), targets=dict(DEFAULT_CONFIG.targets))
    assert productivity_pct(cfg, Decimal(1800)) == Decimal("96.88")  # 0.5 h of 16 h
    assert productivity_pct(cfg, Decimal(1800)) >= cfg.targets["productivity_pct"]


def test_productivity_item_adds_the_three_timings(session, case):
    _version(session, case)
    append_event(session, case_id=case.id, actor="cli", action="extraction.run_started",
                 entity_type="extraction_run", entity_id="run1", after={"provider": "replay"})  # fmt: skip
    append_event(session, case_id=case.id, actor="cli", action="extraction.run_finished",
                 entity_type="extraction_run", entity_id="run1", after={"seconds": 1700.0})  # fmt: skip
    append_event(session, case_id=case.id, actor="cli", action="analysis.started",
                 entity_type="analysis", entity_id="a1")  # fmt: skip
    append_event(session, case_id=case.id, actor="cli", action="analysis.finished",
                 entity_type="analysis", entity_id="a1", after={})  # fmt: skip
    # the render event written by _version has no seconds; add one for the version's entity
    append_event(session, case_id=case.id, actor="cli", action="output.rendered",
                 entity_type="output_version", entity_id="t/v1", after={"seconds": 100.0, "version": 1})  # fmt: skip
    session.commit()
    it = productivity_item(session, "t", DEFAULT_CONFIG)
    assert it.status == "pass" and it.value.startswith("96.8")
    assert "replay" in it.detail and "1700" in it.detail.replace(".0", "")


def test_productivity_item_without_outputs_fails(session, case):
    session.commit()
    assert productivity_item(session, "t", DEFAULT_CONFIG).status == "fail"


# --- fingerprint ----------------------------------------------------------------------------


def _folder(root: Path, n: int, aid: str, ts: str, value: str = "362.648") -> Path:
    d = root / f"v{n}"
    d.mkdir(parents=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = f"analysis {aid} v{n}"
    ws["B2"] = value
    ws["C3"] = f"as of {ts}"
    wb.create_sheet("Second")["A1"] = "=Summary!B2*2"
    wb.save(d / f"IPO_Working_v{n}.xlsx")
    note = {"analysis_id": aid, "version": n, "header": f"x {aid} v{n}", "sections": [
        {"name": "S", "lines": [{"tag": "EXTRACTED", "text": f"rev {value}", "citations": ["RHP p.1"]}]}]}  # fmt: skip
    (d / f"IC_Note_v{n}.json").write_text(json.dumps(note), encoding="utf-8")
    exc = {"analysis_id": aid, "generated_at": ts, "items": [
        {"id": n * 100, "category": "c", "message": f"m {aid}", "dismissal": {"ts": ts}}]}  # fmt: skip
    (d / f"Exceptions_v{n}.json").write_text(json.dumps(exc), encoding="utf-8")
    return d


def test_determinism_fingerprint_ignores_ids_and_times(tmp_path):
    a = _folder(tmp_path / "a", 1, "20261214T161523Z-analysis", "2026-12-14T16:15:23Z")
    b = _folder(tmp_path / "b", 7, "20261215T090102Z-analysis-2", "2026-12-15T09:01:02.123456+00:00")
    assert content_fingerprint(a) == content_fingerprint(b)
    # a carried dismissal names a database row id; two renders number their rows differently
    for n, row in ((1, 482), (7, 765)):
        p = tmp_path / ("a" if n == 1 else "b") / f"v{n}" / f"Exceptions_v{n}.json"
        doc = json.loads(p.read_text(encoding="utf-8"))
        doc["items"][0]["dismissal"]["reason"] = f"carried from exception {row}: ok"
        p.write_text(json.dumps(doc), encoding="utf-8")
    assert content_fingerprint(a) == content_fingerprint(b)
    c = _folder(tmp_path / "c", 2, "20261214T161523Z-analysis", "2026-12-14T16:15:23Z", value="362.649")
    assert content_fingerprint(a) != content_fingerprint(c)


# --- residency ------------------------------------------------------------------------------


@pytest.fixture
def resdb(analysed_db):
    session, cfg, _case = analysed_db
    run_analysis(session, "tonbo", bid=Decimal(10), settings=cfg)
    return session, cfg


def test_residency_item_passes_on_clean_replay_dir(resdb):
    session, cfg = resdb
    cfg.replay_dir.mkdir(parents=True, exist_ok=True)
    (cfg.replay_dir / "x.json").write_text(json.dumps({"response": {"value": "hello"}}))
    it = residency_item(session, "tonbo", cfg)
    assert it.status == "pass", it.detail
    assert "1 non-public" in it.detail


def test_residency_item_detects_leak(resdb):
    session, cfg = resdb
    cfg.replay_dir.mkdir(parents=True, exist_ok=True)
    (cfg.replay_dir / "leak.json").write_text(
        json.dumps({"response": {"sentences": [{"text": "see IP/EQ/4.3.1"}]}}))  # fmt: skip
    it = residency_item(session, "tonbo", cfg)
    assert it.status == "fail" and "leak.json" in it.detail and "IP/EQ/" in it.detail


def test_residency_item_detects_a_cme_number_and_synthetic_marker(resdb):
    session, cfg = resdb
    cfg.replay_dir.mkdir(parents=True, exist_ok=True)
    (cfg.replay_dir / "n.json").write_text(json.dumps({"response": {"value": "742"}}))
    (cfg.replay_dir / "s.json").write_text(json.dumps({"response": {"t": "SYNTHETIC \u2013 FOR PROTOTYPE"}}))
    it = residency_item(session, "tonbo", cfg)
    assert it.status == "fail" and "n.json" in it.detail and "s.json" in it.detail
    assert "742" not in it.detail  # the detail is served to viewers: never the number itself
    assert "a CME holding/limit value" in it.detail
    # a number that is not a string value, and a key, are not leaks
    (cfg.replay_dir / "n.json").write_text(json.dumps({"742": 742}))
    (cfg.replay_dir / "s.json").unlink()
    assert residency_item(session, "tonbo", cfg).status == "pass"


def test_residency_item_ignores_a_cme_sized_count_read_from_a_public_page(resdb):
    """Tonbo's anchor letter lists 38 anchor investors; 38 is also a synthetic CME holding.
    The CME holds crore amounts only, so an answer for a count field cannot carry one."""
    session, cfg = resdb
    cfg.replay_dir.mkdir(parents=True, exist_ok=True)
    item = {"field_id": "anchor.anchor_investor_count", "value_as_written": "38"}
    (cfg.replay_dir / "a.json").write_text(json.dumps({"response": {"items": [item]}}))
    assert residency_item(session, "tonbo", cfg).status == "pass"
    item = {"field_id": "issue.total_issue_size_at_upper", "value_as_written": "742"}  # a crore amount
    (cfg.replay_dir / "a.json").write_text(json.dumps({"response": {"items": [item]}}))
    assert residency_item(session, "tonbo", cfg).status == "fail"


def _pair(chosen="average", alt_matches=False, chosen_matches=True):
    def cc(matches):
        return CrossCheck("financial.ronw", "9.2", "9.75", matches,
                          note=f"prospectus uses the {chosen} method")  # fmt: skip

    alt = "closing" if chosen == "average" else "average"
    return [_m(f"ronw_{chosen}", cc=cc(chosen_matches)), _m(f"ronw_{alt}", cc=cc(alt_matches)),
            _m("ebitda_margin", cc=CrossCheck("f", "1", "1", True))]  # fmt: skip


def test_cross_check_item_excludes_the_alternate_method():
    it = cross_check_item(_analysis(metrics=_pair()))
    assert it.status == "pass" and it.value == "100.0% (2/2); 0 REVIEW flagged"
    assert "not scored: alternate method (ronw_closing), document uses average" in it.detail


def test_cross_check_item_still_fails_when_the_chosen_method_mismatches():
    it = cross_check_item(_analysis(metrics=_pair(chosen_matches=False)))
    assert it.status == "fail" and it.value == "50.0% (1/2); 0 REVIEW flagged"
    assert "ronw_average@FY2026" in it.detail
    assert "not scored: alternate method (ronw_closing)" in it.detail


def test_residency_item_lists_unreadable_fixtures(resdb):
    session, cfg = resdb
    cfg.replay_dir.mkdir(parents=True, exist_ok=True)
    (cfg.replay_dir / "broken.json").write_text("{not json", encoding="utf-8")
    it = residency_item(session, "tonbo", cfg)
    assert it.status == "fail" and "broken.json (unreadable" in it.detail


def test_productivity_item_fails_without_render_seconds(session, case):
    _version(session, case)  # its output.rendered event has no `seconds`
    append_event(session, case_id=case.id, actor="cli", action="extraction.run_finished",
                 entity_type="extraction_run", entity_id="run1", after={"seconds": 5.0})  # fmt: skip
    append_event(session, case_id=case.id, actor="cli", action="analysis.started",
                 entity_type="analysis", entity_id="a1")  # fmt: skip
    append_event(session, case_id=case.id, actor="cli", action="analysis.finished",
                 entity_type="analysis", entity_id="a1", after={})  # fmt: skip
    session.commit()
    it = productivity_item(session, "t", DEFAULT_CONFIG)
    assert it.status == "fail" and "missing" in it.detail


def test_determinism_item_fails_when_the_db_is_missing(settings):
    from saakshya.eval.checks import determinism_item

    missing = settings.storage_dir / "nope.db"
    s = settings.model_copy(update={"db_url": f"sqlite:///{missing.as_posix()}"})
    it = determinism_item(s, "tonbo")
    assert it.status == "fail" and "does not exist" in it.detail
    assert not missing.exists()  # sqlite3.connect must not have created an empty file
