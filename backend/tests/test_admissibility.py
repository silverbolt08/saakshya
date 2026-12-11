from datetime import date, datetime
from pathlib import Path

from saakshya.analyse.admissibility import document_admissible, is_stale, load_admissibility
from saakshya.domain import (
    Confidentiality,
    DocType,
    IssueProfile,
    LifecycleStage,
    ParseStatus,
)  # fmt: skip
from saakshya.models import Case, Document

RULES = load_admissibility(Path(__file__).resolve().parents[2] / "config" / "admissibility.yaml")
AS_OF = datetime(2026, 10, 14, 12, 30)


def _case(stage=LifecycleStage.post_anchor):
    return Case(slug="t", issuer_name="T", issue_profile=IssueProfile.mainboard,
                lifecycle_stage=stage, as_of=AS_OF)  # fmt: skip


def _doc(doc_type=DocType.rhp, retrieved_at=None, doc_date=None):
    return Document(case_id=1, doc_type=doc_type, file_name="d.pdf", source_owner="x",
                    confidentiality=Confidentiality.public, sha256="0" * 64, storage_path="p",
                    parse_status=ParseStatus.parsed, retrieved_at=retrieved_at,
                    doc_date=doc_date)  # fmt: skip


def test_rules_load():
    assert RULES.stale_after_hours == 24
    assert RULES.changeable_categories == {"market"}
    assert DocType.anchor_filing in RULES.stage_doc_types[LifecycleStage.post_anchor]
    assert DocType.anchor_filing not in RULES.stage_doc_types[LifecycleStage.pre_anchor]


def test_snapshot_after_as_of_is_inadmissible():
    doc = _doc(DocType.exchange_filing, retrieved_at=datetime(2026, 10, 14, 23, 2))
    ok, reason = document_admissible(doc, _case(), RULES)
    assert not ok and reason.startswith("retrieved after as_of")


def test_doc_type_not_admitted_at_stage():
    doc = _doc(DocType.market_snapshot, retrieved_at=datetime(2026, 10, 14, 9))
    ok, reason = document_admissible(doc, _case(), RULES)
    assert not ok and "post_anchor" in reason
    assert document_admissible(doc, _case(LifecycleStage.bidding), RULES) == (True, None)


def test_doc_date_after_as_of_is_inadmissible():
    ok, reason = document_admissible(_doc(doc_date=date(2026, 10, 15)), _case(), RULES)
    assert not ok and "after as_of" in reason
    assert document_admissible(_doc(doc_date=date(2026, 10, 14)), _case(), RULES)[0]


def test_rhp_without_times_is_admissible():
    assert document_admissible(_doc(), _case(), RULES) == (True, None)


def test_stale_after_24h():
    assert is_stale(datetime(2026, 10, 13, 12, 29), AS_OF, RULES)[0] is True
    assert is_stale(datetime(2026, 10, 13, 12, 31), AS_OF, RULES) == (False, None)


def test_unknown_retrieval_is_stale():
    assert is_stale(None, AS_OF, RULES) == (True, "retrieval time unknown")


def test_duplicate_and_unparsed_documents_are_inadmissible():
    d = _doc()
    d.duplicate_of = 7
    ok, reason = document_admissible(d, _case(), RULES)
    assert not ok and reason == "duplicate of document 7"
    d = _doc()
    d.parse_status = ParseStatus.failed
    assert document_admissible(d, _case(), RULES) == (False, "not parsed")


def test_every_lifecycle_stage_is_required(tmp_path):
    import pytest

    p = tmp_path / "a.yaml"
    p.write_text("stale_after_hours: 24\nchangeable_categories: [market]\n"
                 "stage_doc_types:\n  pre_anchor: [rhp]\n", encoding="utf-8")  # fmt: skip
    with pytest.raises(ValueError, match="post_anchor"):
        load_admissibility(p)
