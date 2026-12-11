# ruff: noqa: F811, RUF059
import csv
import json

from sqlalchemy import select

from saakshya.analyse.exceptions import dismiss_exceptions
from saakshya.models import AnalysisException
from saakshya.pipeline.analyse_job import load_analysis, run_analysis
from saakshya.render.reports import (
    AUDIT_COLUMNS,
    load_dismissals,
    write_audit_csv,
    write_audit_json,
    write_exception_json,
    write_exception_pdf,
)
from tests.test_analyse_job import analysed_db, real_cfg  # noqa: F401


def _analysis(analysed_db):
    session, cfg, case = analysed_db
    run = run_analysis(session, "tonbo", settings=cfg)
    return session, case, load_analysis(session, run.id)


def test_exception_json_schema_and_counts(analysed_db, tmp_path):
    session, case, a = _analysis(analysed_db)
    hard = next(i for i, e in a.exceptions if e.hard_block)
    dismiss_exceptions(session, [hard], actor="ana", reason="accepted for the prototype")
    session.commit()
    p = tmp_path / "e.json"
    write_exception_json(a, p, case="tonbo", dismissals=load_dismissals(session, a))
    doc = json.loads(p.read_text(encoding="utf-8"))
    assert set(doc) == {"case", "analysis_id", "generated_at", "counts", "items"}
    assert doc["case"] == "tonbo" and doc["analysis_id"] == a.run.id
    assert len(doc["items"]) == len(a.exceptions)
    assert set(doc["items"][0]) == {
        "id", "category", "severity", "hard_block", "entity_type", "entity_id", "period",
        "message", "dismissal",
    }
    total = sum(n for sev in doc["counts"].values() for n in sev.values())
    assert total == len(a.exceptions)
    assert all(set(v) == {"high", "medium", "low"} for v in doc["counts"].values())
    assert doc["items"][0]["hard_block"] is True  # hard blocks first
    d = next(i for i in doc["items"] if i["id"] == hard)["dismissal"]
    assert d["actor"] == "ana" and d["reason"] == "accepted for the prototype" and d["ts"]
    assert sum(i["dismissal"] is not None for i in doc["items"]) == 1


def test_exception_pdf_has_banner_and_hard_blocks_first(analysed_db, tmp_path):
    import pymupdf as fitz

    session, case, a = _analysis(analysed_db)
    p = tmp_path / "e.pdf"
    write_exception_pdf(a, p, synthetic=True, case="Tonbo")
    pages = [pg.get_text() for pg in fitz.open(p)]
    assert all("SYNTHETIC" in t for t in pages)
    text = "\n".join(pages)
    assert "HARD BLOCK" in text
    first_hard = text.index("HARD BLOCK")
    non_hard = [e for _, e in a.exceptions if not e.hard_block]
    assert non_hard, "fixture should also have soft exceptions"
    assert all(first_hard < text.rindex(e.entity_id) for e in non_hard[:1])
    q = tmp_path / "plain.pdf"
    write_exception_pdf(a, q, synthetic=False)
    assert "SYNTHETIC" not in "\n".join(pg.get_text() for pg in fitz.open(q))


def test_audit_export_chain_ok_and_columns(analysed_db, tmp_path):
    session, case, a = _analysis(analysed_db)
    write_audit_csv(session, case.id, tmp_path / "a.csv")
    write_audit_json(session, case.id, tmp_path / "a.json")
    with open(tmp_path / "a.csv", newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert tuple(rows[0]) == AUDIT_COLUMNS
    assert any(r["action"] == "analysis.finished" for r in rows)
    assert rows[0]["ts"].endswith("+00:00")
    doc = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    assert doc["chain_ok"] is True and doc["case"] == "tonbo"
    assert len(doc["events"]) == len(rows) and set(doc["events"][0]) == set(AUDIT_COLUMNS)
    assert [e["id"] for e in doc["events"]] == sorted(e["id"] for e in doc["events"])
    assert session.scalars(select(AnalysisException)).first() is not None
