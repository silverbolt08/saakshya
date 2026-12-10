"""`run_extraction`: rules, LLM, re-anchoring, field values, gap hunt, audit; and the CLI."""

import json
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select
from typer.testing import CliRunner

from saakshya.audit import verify_chain
from saakshya.cli import app
from saakshya.domain import IssueProfile, LifecycleStage
from saakshya.llm import FakeProvider, ReplayMiss
from saakshya.models import AuditEvent, Case, FieldCandidate, FieldValue
from saakshya.pipeline.extract_job import ExtractionReport, run_extraction
from tests.test_llm_extract import TOTAL, _doc, _item

ROOT = Path(__file__).resolve().parents[2]
QUOTE = "The Offer is of up to 12,174,046 Equity Shares"


@pytest.fixture
def cfg(settings):
    return settings.model_copy(update={"config_dir": ROOT / "config"})


@pytest.fixture
def case(session):
    c = Case(slug="t", issuer_name="T", issue_profile=IssueProfile.mainboard,
             lifecycle_stage=LifecycleStage.post_anchor, as_of=datetime(2026, 10, 14, 12, 30))  # fmt: skip
    session.add(c)
    session.commit()
    return c


def _events(session, case_id):
    return list(
        session.scalars(
            select(AuditEvent).where(AuditEvent.case_id == case_id).order_by(AuditEvent.id)
        )
    )


def _values(session, run_id):
    rows = session.scalars(select(FieldValue).where(FieldValue.run_id == run_id))
    return {(v.field_id, v.period): v for v in rows}


def _cands(session, run_id):
    return list(session.scalars(select(FieldCandidate).where(FieldCandidate.run_id == run_id)))


def test_provider_none_gives_rule_only_values_and_audit_events(session, case, cfg):
    doc = _doc(session, case, [f"THE OFFER\n{QUOTE} of face value of Rs. 2 each"],
               spans=[("the_offer", 1, 1)])  # fmt: skip
    rep = run_extraction(session, cfg, "t", "none")
    assert isinstance(rep, ExtractionReport)
    assert rep.run_id.endswith("-none") and rep.seconds >= 0 and rep.gap_hunt_found == 0
    cands = _cands(session, rep.run_id)
    assert cands and all(c.extractor.startswith("rule:") for c in cands)
    assert rep.candidates_by_extractor == {"rule:the_offer": len(cands)}
    vals = _values(session, rep.run_id)
    v = vals[(TOTAL, None)]
    assert v.value == "12174046" and v.status in ("usable", "review")
    assert sum(rep.counts_by_status.values()) == len(vals)
    assert rep.counts_by_status["missing"] > 0

    events = _events(session, case.id)
    actions = [e.action for e in events]
    assert actions == [
        "extraction.run_started", "extraction.candidates_written", "extraction.values_built",
        "extraction.run_finished",
    ]  # fmt: skip
    assert all(e.actor == "system" and e.entity_id == rep.run_id for e in events)
    written = json.loads(events[1].after_json)
    assert written["document_id"] == doc.id and written["phase"] == "rules"
    assert written["counts"] == {"rule:the_offer": {"found": len(cands)}}
    built = json.loads(events[2].after_json)
    assert built["phase"] == "first_pass" and built["run_id"] == rep.run_id
    assert built["counts_by_status"] == rep.counts_by_status
    finished = json.loads(events[3].after_json)
    assert finished["counts_by_status"] == rep.counts_by_status
    assert finished["gap_hunt_found"] == 0
    report = verify_chain(session)
    assert report.ok and report.checked == 4


def test_llm_run_reanchors_and_gap_hunts(session, case, cfg):
    doc = _doc(session, case, [
        "THE OFFER\nThe following table summarises the Offer details.",
        "Risk factors about the market.",
        f"Capital structure.\n{QUOTE}\nof face value Rs. 1 each.",
    ], spans=[("the_offer", 1, 1), ("introduction", 1, 1)])  # fmt: skip

    def answer(system, prompt, schema):
        ids = schema["properties"]["items"]["items"]["properties"]["field_id"]["enum"]
        if TOTAL in ids and f"[DOCUMENT {doc.id} PAGE 3]" in prompt:
            # the model reorders the sentence: gate 1 fails, the page line re-anchors it
            return {"items": [_item(TOTAL, document_id=doc.id, page=3,
                                    value_as_written="12,174,046",
                                    verbatim_quote="up to 12,174,046 Equity Shares The Offer is of")]}  # fmt: skip
        return {"items": []}

    fake = FakeProvider(answer)
    rep = run_extraction(session, cfg, "t", None, provider=fake)
    assert rep.run_id.endswith("-fake")
    cands = [c for c in _cands(session, rep.run_id) if c.field_id == TOTAL and c.status == "found"]
    by = {c.extractor: c for c in cands}
    assert set(by) == {"llm:fake:fake+gap", "llm:fake:fake+gap+anchored"}
    assert by["llm:fake:fake+gap+anchored"].quote == QUOTE
    assert rep.gap_hunt_found == 1  # (field, period) pairs the gap hunt found a value for
    assert rep.candidates_by_extractor["llm:fake:fake+gap+anchored"] == 1
    v = _values(session, rep.run_id)[(TOTAL, None)]
    assert v.value == "12174046" and v.candidate_id == by["llm:fake:fake+gap+anchored"].id
    assert v.status in ("usable", "review")
    phases = [json.loads(e.after_json)["phase"] for e in _events(session, case.id)
              if e.action == "extraction.candidates_written"]  # fmt: skip
    assert phases == ["rules", "llm", "gap_hunt"]  # rules: one event per document, even if 0
    built = [json.loads(e.after_json)["phase"] for e in _events(session, case.id)
             if e.action == "extraction.values_built"]  # fmt: skip
    assert built == ["first_pass", "after_gap_hunt"]
    assert verify_chain(session).ok


def test_replay_miss_does_not_abort_the_run(session, case, cfg):
    _doc(session, case, [f"THE OFFER\n{QUOTE}"], spans=[("the_offer", 1, 1)])

    def miss(system, prompt, schema):
        raise ReplayMiss("no recording")

    rep = run_extraction(session, cfg, "t", None, provider=FakeProvider(miss))
    llm = [c for c in _cands(session, rep.run_id) if c.extractor.startswith("llm:")]
    assert all(c.status in ("error", "not_found") and c.value is None for c in llm)
    assert all(c.error == "no recording" or c.error.startswith(("no pages to read", "gap hunt"))
               for c in llm)  # fmt: skip
    total = [c for c in llm if c.field_id == TOTAL]
    assert total and {c.error for c in total} == {"no recording"}  # first pass and gap hunt
    assert _values(session, rep.run_id)[(TOTAL, None)].value == "12174046"  # the rule read
    assert [e.action for e in _events(session, case.id)][-1] == "extraction.run_finished"


def test_unknown_case_raises(session, cfg):
    with pytest.raises(ValueError, match="nope"):
        run_extraction(session, cfg, "nope", "none")


def test_cli_extract_prints_table_and_summary(session, case, cfg, monkeypatch):
    _doc(session, case, [f"THE OFFER\n{QUOTE} of face value of Rs. 2 each"],
         spans=[("the_offer", 1, 1)])  # fmt: skip
    monkeypatch.setattr("saakshya.cli.get_settings", lambda: cfg)
    res = CliRunner().invoke(app, ["extract", "t", "--provider", "none"])
    assert res.exit_code == 0, res.output
    line = next(ln for ln in res.output.splitlines() if ln.startswith(TOTAL))
    assert "12174046" in line and "p.1" in line and "✓✓" in line
    assert "usable" in res.output and "missing" in res.output and "run " in res.output
    assert CliRunner().invoke(app, ["extract", "nope", "--provider", "none"]).exit_code == 2
    assert CliRunner().invoke(app, ["extract", "t", "--provider", "bogus"]).exit_code == 2


def test_gap_hunt_found_counts_only_values_the_gap_hunt_supplied(session, case, cfg):
    doc = _doc(session, case, [
        "THE OFFER\nThe following table summarises the Offer details.",
        f"Capital structure.\n{QUOTE}",
    ], spans=[("the_offer", 1, 1), ("introduction", 1, 1)])  # fmt: skip

    def answer(system, prompt, schema):
        ids = schema["properties"]["items"]["items"]["properties"]["field_id"]["enum"]
        if TOTAL in ids and f"[DOCUMENT {doc.id} PAGE 2]" in prompt:
            # a found read whose quote is not on the page and cannot be re-anchored
            return {"items": [_item(TOTAL, document_id=doc.id, page=2,
                                    value_as_written="99", verbatim_quote="99 shares")]}  # fmt: skip
        return {"items": []}

    rep = run_extraction(session, cfg, "t", None, provider=FakeProvider(answer))
    found = [c for c in _cands(session, rep.run_id) if c.extractor.endswith("+gap")
             and c.status == "found"]  # fmt: skip
    assert found and _values(session, rep.run_id)[(TOTAL, None)].status == "missing"
    assert rep.gap_hunt_found == 0


def test_cli_record_checks_the_resolved_provider(session, case, cfg, monkeypatch):
    monkeypatch.setattr("saakshya.cli.get_settings",
                        lambda: cfg.model_copy(update={"llm_provider": "none"}))  # fmt: skip
    res = CliRunner().invoke(app, ["extract", "t", "--record"])
    assert res.exit_code == 2 and "--record" in res.output
