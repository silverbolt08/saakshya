"""Scoring a run's field values against the gold set; and `saakshya eval extraction`."""

from datetime import date, datetime
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from saakshya.audit import append_event
from saakshya.cli import app
from saakshya.domain import DocType, IssueProfile, LifecycleStage, Unit
from saakshya.eval.extraction import latest_finished_run, score_extraction
from saakshya.groundtruth import GroundTruth, GroundTruthEntry
from saakshya.models import Case, FieldValue

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def case(session):
    c = Case(slug="t", issuer_name="T", issue_profile=IssueProfile.mainboard,
             lifecycle_stage=LifecycleStage.post_anchor, as_of=datetime(2026, 10, 14, 12, 30))  # fmt: skip
    session.add(c)
    session.commit()
    return c


def _gold(field_id, value, unit=Unit.INR_crore, status="found", period="FY2026", verified=True):
    kw = {}
    if status == "found":
        kw = {"page": 1, "quote": "q"}
    if status == "not_applicable":
        kw = {"reason": "r"}
    if verified:
        kw |= {"verified_by": "me", "verified_at": date(2026, 12, 11)}
    return GroundTruthEntry(field_id=field_id, value=value, unit=unit, period=period,
                            doc_type=DocType.rhp, expected_status=status, **kw)  # fmt: skip


def _fv(session, case, run, field_id, status, value, unit=Unit.INR_crore, period="FY2026"):
    session.add(FieldValue(case_id=case.id, field_id=field_id, period=period, run_id=run,
                           status=status, value=value, unit=unit))  # fmt: skip
    session.commit()


def _finish(session, case, run):
    append_event(session, case_id=case.id, actor="extract", action="extraction.run_finished",
                 entity_type="extraction_run", entity_id=run, after={"seconds": 1.5})  # fmt: skip
    session.commit()


R = "20261211T100000Z-none"


def test_counts_correct_wrong_flagged_missed(session, case):
    _fv(session, case, R, "a.ok", "usable", "10.50")
    _fv(session, case, R, "a.rev_ok", "review", "3")
    _fv(session, case, R, "a.bad_use", "usable", "11")
    _fv(session, case, R, "a.bad_rev", "review", "12")
    _fv(session, case, R, "a.exc", "exception", "9")
    _fv(session, case, R, "a.gone", "missing", None)
    gold = GroundTruth(case="t", entries=[
        _gold("a.ok", "10.5"), _gold("a.rev_ok", "3.00"), _gold("a.bad_use", "10"),
        _gold("a.bad_rev", "10"), _gold("a.exc", "9"), _gold("a.gone", "5"),
    ])  # fmt: skip
    s = score_extraction(session, "t", R, gold, include_unverified=False)
    assert (s.n, s.correct, s.wrong, s.flagged, s.missed) == (6, 2, 2, 1, 1)
    assert s.wrong_usable == 1 and s.wrong_review == 1
    assert s.accuracy == pytest.approx(2 / 6)
    assert {w.field_id for w in s.wrong_rows} == {"a.bad_use", "a.bad_rev"}
    assert s.by_category["a"]["n"] == 6


def test_missing_and_not_applicable_correct_iff_missing(session, case):
    _fv(session, case, R, "a.m", "missing", None)
    _fv(session, case, R, "a.n", "usable", "1")
    _fv(session, case, R, "a.n2", "missing", None)
    gold = GroundTruth(case="t", entries=[
        _gold("a.m", None, status="missing"), _gold("a.n", None, status="not_applicable"),
        _gold("a.n2", None, status="not_applicable"),
    ])  # fmt: skip
    s = score_extraction(session, "t", R, gold, include_unverified=False)
    assert (s.n, s.correct, s.wrong) == (3, 2, 1)


def test_text_and_date_comparison(session, case):
    _fv(session, case, R, "a.t", "usable", "Tower-II, 1st C Main", Unit.text, None)
    _fv(session, case, R, "a.d", "usable", "2026-10-14", Unit.date, None)
    gold = GroundTruth(case="t", entries=[
        _gold("a.t", "Tower-II\n1st C Main", Unit.text, period=None),
        _gold("a.d", "2026-10-15", Unit.date, period=None),
    ])  # fmt: skip
    s = score_extraction(session, "t", R, gold, include_unverified=False)
    assert (s.correct, s.wrong) == (1, 1)


def test_no_row_at_all_counts_as_missed(session, case):
    gold = GroundTruth(case="t", entries=[_gold("a.x", "1")])
    s = score_extraction(session, "t", R, gold, include_unverified=False)
    assert (s.missed, s.n) == (1, 1)


def test_verified_only_by_default(session, case):
    _fv(session, case, R, "a.ok", "usable", "1")
    gold = GroundTruth(case="t", entries=[_gold("a.ok", "1", verified=False)])
    assert score_extraction(session, "t", R, gold, include_unverified=False).n == 0
    s = score_extraction(session, "t", R, gold, include_unverified=True)
    assert (s.n, s.correct) == (1, 1) and s.accuracy == 1.0


def test_latest_run_ignores_unfinished(session, case):
    for r in ("20261211T090000Z-none", "20261211T110000Z-ollama"):
        _fv(session, case, r, "a.ok", "usable", "1")
    _finish(session, case, "20261211T090000Z-none")
    assert latest_finished_run(session, "t") == "20261211T090000Z-none"
    _finish(session, case, "20261211T110000Z-ollama")
    assert latest_finished_run(session, "t") == "20261211T110000Z-ollama"
    gold = GroundTruth(case="t", entries=[_gold("a.ok", "1")])
    assert score_extraction(session, "t", None, gold, include_unverified=False).run_id.endswith(
        "ollama"
    )


def _cli(settings, monkeypatch, tmp_path, verified):
    d = tmp_path / "data" / "cases" / "t"
    d.mkdir(parents=True)
    e = {"field_id": "a.ok", "value": "1", "unit": "INR_crore", "period": "FY2026",
         "doc_type": "rhp", "page": 1, "quote": "q"}  # fmt: skip
    if verified:
        e |= {"verified_by": "me", "verified_at": "2026-12-11"}
    (d / "ground_truth.yaml").write_text(yaml.safe_dump({"case": "t", "entries": [e]}),
                                         encoding="utf-8")  # fmt: skip
    monkeypatch.setattr("saakshya.cli.get_settings",
                        lambda: settings.model_copy(update={"data_dir": tmp_path / "data"}))  # fmt: skip


def test_cli_default_says_no_verified_and_exits_0(settings, monkeypatch, tmp_path, session, case):
    _fv(session, case, R, "a.ok", "usable", "1")
    _finish(session, case, R)
    _cli(settings, monkeypatch, tmp_path, verified=False)
    res = CliRunner().invoke(app, ["eval", "extraction", "t"])
    assert res.exit_code == 0
    assert "no verified gold entries" in res.output and "--include-unverified" in res.output
    res = CliRunner().invoke(app, ["eval", "extraction", "t", "--include-unverified"])
    assert res.exit_code == 0 and "UNVERIFIED GOLD" in res.output
    assert "accuracy 100.0%" in res.output


def test_cli_errors(settings, monkeypatch, tmp_path, session, case):
    _cli(settings, monkeypatch, tmp_path, verified=True)
    # no finished run
    assert CliRunner().invoke(app, ["eval", "extraction", "t"]).exit_code == 2
    assert CliRunner().invoke(app, ["eval", "extraction", "nope"]).exit_code == 2


def test_unit_mismatch_is_wrong_not_equal(session, case):
    _fv(session, case, R, "a.u", "usable", "10", Unit.INR_per_share)
    gold = GroundTruth(case="t", entries=[_gold("a.u", "10", Unit.INR_crore)])
    s = score_extraction(session, "t", R, gold, include_unverified=False)
    assert (s.correct, s.wrong, s.wrong_usable) == (0, 1, 1)


def test_score_counts_usable_and_review_tiers(session, case):
    _fv(session, case, "r", "a.x", "usable", "1")
    _fv(session, case, "r", "a.y", "usable", "9")  # wrong, usable
    _fv(session, case, "r", "a.z", "review", "3")
    _fv(session, case, "r", "a.w", "review", "8")  # wrong, review
    _finish(session, case, "r")
    gold = GroundTruth(case="t", entries=[
        _gold("a.x", "1"), _gold("a.y", "2"), _gold("a.z", "3"), _gold("a.w", "4"),
    ])  # fmt: skip
    sc = score_extraction(session, "t", None, gold, include_unverified=False)
    assert (sc.usable_n, sc.usable_correct, sc.review_n, sc.review_correct) == (2, 1, 2, 1)
    assert (sc.wrong_usable, sc.wrong_review) == (1, 1)
