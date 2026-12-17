import dataclasses
import json
import re
from decimal import Decimal

from saakshya.access import (
    MASKED_TEXT,
    can_see,
    dcm_metric_ids,
    doc_tier,
    mask_analysis,
    mask_audit_event,
)
from saakshya.analyse.metrics import load_metrics
from saakshya.catalog import load_field_catalog
from saakshya.domain import Confidentiality
from saakshya.models import AnalysisRun, Document
from saakshya.pipeline.analyse_job import load_analysis, run_analysis
from tests.test_analyse_job import analysed_db, real_cfg  # noqa: F401  (fixtures)

CFG = __import__("pathlib").Path(__file__).resolve().parents[2] / "config"
SPECS = load_metrics(
    CFG / "metrics.yaml", load_field_catalog(CFG / "field_catalog.yaml", CFG / "rhp_sections.yaml")
)
DCM_NUMBERS = re.compile(r"(?<![\w.\-])(38|48|742|212|10|50)(?![\w.\-:])")


def test_masked_text_is_exact():
    assert MASKED_TEXT == "Masked \u2013 DCM-only"


def test_tiers_and_clearance():
    for conf, tier in (("public", "public"), ("internal", "internal"),
                       ("confidential", "dcm_only")):  # fmt: skip
        assert doc_tier(Document(confidentiality=Confidentiality(conf))) == tier
    assert can_see("internal", "public") and can_see("internal", "internal")
    assert not can_see("internal", "dcm_only")
    assert all(can_see("dcm_only", t) for t in ("public", "internal", "dcm_only"))


def test_dcm_metric_ids():
    ids = dcm_metric_ids(SPECS)
    for want in ("bank_holding_pct", "industry_headroom", "stop_loss_level",
                 "issuer_exposure_after_bid"):  # fmt: skip
        assert want in ids
    for not_want in ("ebitda_margin", "market_cap_at_upper"):
        assert not_want not in ids


def test_dcm_metric_ids_follow_metric_refs_at_depth():
    from saakshya.analyse.metrics import MetricSpec

    a = MetricSpec(id="a", label="a", formula="cme:x", unit="ratio", periods="none")
    b = MetricSpec(id="b", label="b", formula="metric:a * 2", unit="ratio", periods="none")
    c = MetricSpec(id="c", label="c", formula="metric:b + 1", unit="ratio", periods="none")
    d = MetricSpec(id="d", label="d", formula="1 + 1", unit="ratio", periods="none")
    assert dcm_metric_ids([a, b, c, d]) == {"a", "b", "c"}


def test_mask_analysis_viewer(analysed_db):  # noqa: F811
    session, cfg, _ = analysed_db
    run = run_analysis(session, "tonbo", bid=Decimal(10), settings=cfg)
    full = load_analysis(session, run.id)
    before = json.dumps(dataclasses.asdict(dataclasses.replace(full, run=None)), default=str)
    assert DCM_NUMBERS.search(before), "the unmasked analysis does hold the DCM numbers"
    masked = mask_analysis(full, SPECS, "internal")
    assert masked is not full
    dump = json.dumps(
        {
            "metrics": [dataclasses.asdict(m) for m in masked.metrics],
            "policy": dataclasses.asdict(masked.policy),
            "exceptions": [dataclasses.asdict(e) for _, e in masked.exceptions],
            "bid": masked.run.bid_amount,
        },
        default=str,
    )
    m_ = DCM_NUMBERS.search(dump)
    assert not m_, dump[max(0, m_.start() - 150) : m_.end() + 50]
    assert masked.run.bid_amount is None
    assert [(r.rule_id, r.status) for r in masked.policy.results] == [
        (r.rule_id, r.status) for r in full.policy.results
    ]
    for r in masked.policy.results:
        assert r.measure_display == MASKED_TEXT and r.threshold == MASKED_TEXT
        assert r.reasons == (MASKED_TEXT,) and r.inputs == ()
    assert masked.policy.reasons == (MASKED_TEXT,)
    assert masked.policy.conclusion == full.policy.conclusion
    dcm = dcm_metric_ids(SPECS)
    for m in masked.metrics:
        if m.metric_id in dcm:
            assert (m.status, m.result, m.display, m.inputs) == ("MASKED", None, MASKED_TEXT, ())
            assert m.reason is None and m.cross_check is None
        else:
            assert m.status != "MASKED"
    breach = [e for _, e in masked.exceptions if e.category == "policy_breach"]
    assert breach and all("details masked (DCM-only)" in e.message for e in breach)
    assert any(e.message.startswith("IP/EQ/") and " needs manual review \u2013 " in e.message for e in breach)
    assert any(e.message.startswith("conclusion BLOCKED \u2013 ") for e in breach)
    # the input is untouched: the live run row keeps its bid and nothing is dirty
    assert full.run.bid_amount == "10" and not session.dirty
    assert session.get(AnalysisRun, run.id).bid_amount == "10"
    assert full.policy.reasons != (MASKED_TEXT,)


def test_mask_analysis_dcm_identity(analysed_db):  # noqa: F811
    session, cfg, _ = analysed_db
    run = run_analysis(session, "tonbo", bid=Decimal(10), settings=cfg)
    full = load_analysis(session, run.id)
    assert mask_analysis(full, SPECS, "dcm_only") is full


def test_mask_audit_event():
    ev = {"id": 1, "action": "policy.what_if", "before": None,
          "after": {"bid_amount": "15", "statuses": {}}, "reason": None}  # fmt: skip
    out = mask_audit_event(ev, "internal")
    assert out["after"] == {"masked": "DCM-only"} and out["before"] is None
    assert ev["after"]["bid_amount"] == "15"  # input untouched
    assert mask_audit_event(ev, "dcm_only") == ev
    other = {"id": 2, "action": "analysis.finished", "before": None,
             "after": {"bid_amount": "10", "inputs": {"a": {"bid_amount": "10"}}, "x": 1},
             "reason": None}  # fmt: skip
    out = mask_audit_event(other, "internal")
    assert out["after"]["bid_amount"] == MASKED_TEXT
    assert out["after"]["inputs"]["a"]["bid_amount"] == MASKED_TEXT and out["after"]["x"] == 1
    plain = {"id": 3, "action": "parse_interrupted", "before": {"status": "parsing"}, "after": None}
    assert mask_audit_event(plain, "internal") == plain


def test_fact_gates_roundtrip(analysed_db):  # noqa: F811
    session, cfg, _ = analysed_db
    run = run_analysis(session, "tonbo", settings=cfg)
    facts = load_analysis(session, run.id).facts
    rev = next(f for f in facts if f.field_id == "financial.revenue_from_operations"
               and f.period == "FY2026")  # fmt: skip
    assert [g["gate"] for g in rev.gates] == [1, 2, 3, 4, 5]
    assert all(set(g) == {"gate", "result", "detail"} for g in rev.gates)
    assert all(g["result"] in ("pass", "fail", "n/a") for g in rev.gates)
    assert rev.gates[0]["result"] == "pass" and rev.gates[1]["result"] == "pass"
    missing = next(f for f in facts if f.status == "MISSING")
    assert missing.gates == ()
