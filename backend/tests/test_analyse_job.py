import shutil
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select

from saakshya.audit import append_event, verify_chain
from saakshya.domain import (
    Confidentiality,
    DocType,
    IssueProfile,
    LifecycleStage,
    ParseStatus,
)
from saakshya.models import (
    AnalysisException,
    AnalysisRun,
    AuditEvent,
    Case,
    Document,
    FactRow,
    MetricRow,
    PolicyRow,
)
from saakshya.pipeline import analyse_job
from saakshya.pipeline.analyse_job import latest_analysis, load_analysis, run_analysis
from tests.test_facts import QUOTE, REV, _add, _doc

ROOT = Path(__file__).resolve().parents[2]
CME = ROOT / "data/cases/tonbo/synthetic/cme_summary_2026-09-30.xlsx"


@pytest.fixture
def real_cfg(settings):
    """Test storage and DB, the repo's real config and Tonbo's analysis.yaml."""
    return settings.model_copy(
        update={"config_dir": ROOT / "config", "data_dir": ROOT / "data"}
    )


@pytest.fixture
def analysed_db(session, real_cfg, tmp_path):
    case = Case(slug="tonbo", issuer_name="Tonbo", issue_profile=IssueProfile.mainboard,
                lifecycle_stage=LifecycleStage.post_anchor,
                as_of=datetime(2026, 10, 14, 12, 30))  # fmt: skip
    session.add(case)
    session.flush()
    rhp = _doc(session, case, DocType.rhp, "rhp.pdf")
    _doc(session, case, DocType.market_snapshot, "snap.pdf", datetime(2026, 10, 14, 23, 2))
    shutil.copy(CME, real_cfg.storage_dir / "cme.xlsx")
    session.add(Document(case_id=case.id, doc_type=DocType.cme_summary, file_name="cme.xlsx",
                         source_owner="Bank", confidentiality=Confidentiality.confidential,
                         sha256="1" * 64, storage_path="cme.xlsx",
                         parse_status=ParseStatus.parsed, hierarchy_rank=4))  # fmt: skip
    _add(session, case, rhp, REV, "FY2026", "362.648", QUOTE)
    append_event(session, case_id=case.id, actor="system", action="extraction.run_finished",
                 entity_type="extraction_run", entity_id="run1", after={})  # fmt: skip
    session.commit()
    return session, real_cfg, case


def _audit(session, action):
    return list(session.scalars(select(AuditEvent).where(AuditEvent.action == action)))


def test_run_analysis_persists_and_audits(analysed_db):
    session, cfg, _ = analysed_db
    run = run_analysis(session, "tonbo", settings=cfg)
    assert session.scalar(select(func.count()).select_from(AnalysisRun)) == 1
    for model in (FactRow, MetricRow, PolicyRow, AnalysisException):
        assert session.scalar(select(func.count()).select_from(model)) > 0, model
    assert run.extraction_run_id == "run1" and run.conclusion == "BLOCKED" and not run.provisional
    actions = [e.action for e in session.scalars(select(AuditEvent).order_by(AuditEvent.id))]
    assert actions.index("analysis.started") < actions.index("analysis.finished")
    fin = _audit(session, "analysis.finished")[0]
    assert '"conclusion":"BLOCKED"' in fin.after_json and '"facts"' in fin.after_json
    assert verify_chain(session).ok
    # a rule's inputs and the inadmissible snapshot came through
    assert any(e.entity_type == "document" for e in session.scalars(select(AnalysisException)))


def test_run_analysis_needs_finished_run(session, real_cfg):
    session.add(Case(slug="tonbo", issuer_name="T", issue_profile=IssueProfile.mainboard,
                     lifecycle_stage=LifecycleStage.post_anchor, as_of=datetime(2026, 10, 14)))  # fmt: skip
    session.commit()
    with pytest.raises(ValueError, match="tonbo"):
        run_analysis(session, "tonbo", settings=real_cfg)
    assert session.scalar(select(func.count()).select_from(AnalysisRun)) == 0
    with pytest.raises(ValueError, match="unknown case"):
        run_analysis(session, "nope", settings=real_cfg)


def test_named_run_must_be_finished(analysed_db):
    session, cfg, _ = analysed_db
    with pytest.raises(ValueError, match="other"):
        run_analysis(session, "tonbo", extraction_run="other", settings=cfg)


def test_failed_analysis_writes_analysis_failed_and_no_rows(analysed_db, monkeypatch):
    session, cfg, _ = analysed_db

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(analyse_job, "build_exceptions", boom)
    with pytest.raises(RuntimeError, match="boom"):
        run_analysis(session, "tonbo", settings=cfg)
    for model in (AnalysisRun, FactRow, MetricRow, PolicyRow, AnalysisException):
        assert session.scalar(select(func.count()).select_from(model)) == 0, model
    failed = _audit(session, "analysis.failed")
    assert len(failed) == 1 and "boom" in failed[0].after_json
    assert not _audit(session, "analysis.finished")
    assert verify_chain(session).ok


def test_load_analysis_roundtrip(analysed_db, monkeypatch):
    session, cfg, _ = analysed_db
    seen = {}
    for name in ("resolve_facts", "compute_metrics", "evaluate_policy", "build_exceptions"):
        real = getattr(analyse_job, name)

        def spy(*a, _real=real, _name=name, **k):
            seen[_name] = _real(*a, **k)
            return seen[_name]

        monkeypatch.setattr(analyse_job, name, spy)
    run = run_analysis(session, "tonbo", bid=__import__("decimal").Decimal("10"), settings=cfg)
    loaded = load_analysis(session, run.id)
    assert loaded.facts == seen["resolve_facts"]
    assert loaded.metrics == seen["compute_metrics"]
    assert loaded.policy == seen["evaluate_policy"]
    assert [e for _, e in loaded.exceptions] == seen["build_exceptions"]
    assert loaded.run.bid_amount == "10"
    assert any(f.quote for f in loaded.facts)
    assert latest_analysis(session, "tonbo").id == run.id


def test_analyse_is_deterministic(analysed_db):
    session, cfg, _ = analysed_db
    a = load_analysis(session, run_analysis(session, "tonbo", settings=cfg).id)
    b = load_analysis(session, run_analysis(session, "tonbo", settings=cfg).id)
    assert a.run.id != b.run.id
    assert (a.facts, a.metrics, a.policy) == (b.facts, b.metrics, b.policy)
    assert [e for _, e in a.exceptions] == [e for _, e in b.exceptions]
    assert latest_analysis(session, "tonbo").id == b.run.id


def test_analysis_rows_are_append_only(analysed_db):
    from sqlalchemy import text
    from sqlalchemy.exc import DatabaseError

    session, cfg, _ = analysed_db
    run_analysis(session, "tonbo", settings=cfg)
    for table in ("metric_rows", "policy_rows", "analysis_exceptions", "analysis_runs"):
        with pytest.raises(DatabaseError, match="append-only"):
            session.execute(text(f"DELETE FROM {table}"))
        session.rollback()


def test_no_cme_document_blocks_bid_rules(analysed_db):
    session, cfg, _case = analysed_db
    session.delete(session.scalar(select(Document).where(Document.doc_type == DocType.cme_summary)))
    session.commit()
    run = run_analysis(session, "tonbo", settings=cfg)
    pol = {r.rule_id: r for r in load_analysis(session, run.id).policy.results}
    assert pol["IP/EQ/4.3.1"].status == "MANUAL_REVIEW"
    assert any("CME summary not registered" in x for x in pol["IP/EQ/4.3.1"].reasons), pol["IP/EQ/4.3.1"].reasons


def test_failed_write_does_not_mask_original_error(analysed_db, monkeypatch):
    session, cfg, _ = analysed_db

    def boom(*a, **k):
        raise RuntimeError("original")

    real = analyse_job.append_event

    def flaky(*a, **k):
        if k.get("action") == "analysis.failed":
            raise OSError("disk gone")
        return real(*a, **k)

    monkeypatch.setattr(analyse_job, "build_exceptions", boom)
    monkeypatch.setattr(analyse_job, "append_event", flaky)
    with pytest.raises(RuntimeError, match="original"):
        run_analysis(session, "tonbo", settings=cfg)


def test_latest_analysis_ties_break_by_numeric_id(analysed_db):
    session, _cfg, case = analysed_db
    for n in (2, 10, 9):  # string order would put "...-9" last; numeric order puts "-10" last
        session.add(AnalysisRun(id=f"20261211T000000Z-analysis-{n}", case_id=case.id,
                                extraction_run_id="r", lifecycle_stage=case.lifecycle_stage,
                                as_of=case.as_of, created_at=datetime(2026, 12, 11)))  # fmt: skip
    session.commit()
    assert latest_analysis(session, "tonbo").id.endswith("-10")
