import pytest

from saakshya.catalog import FieldSpec
from saakshya.db import utc_now
from saakshya.domain import Confidentiality, DocType, IssueProfile, LifecycleStage, ParseStatus
from saakshya.index.page_index import PageIndex, PageRef, route_pages
from saakshya.models import Case, Document, Page, SectionSpan


def _doc(session, case, doc_type, texts, status=ParseStatus.parsed, dup=None):
    d = Document(
        case_id=case.id, doc_type=doc_type, file_name="f.pdf", source_owner="x",
        confidentiality=Confidentiality.public, sha256="0" * 64, storage_path="p",
        parse_status=status, duplicate_of=dup,
    )
    session.add(d)
    session.flush()
    for i, t in enumerate(texts, 1):
        session.add(Page(document_id=d.id, page_no=i, width_pt=1.0, height_pt=1.0, text=t))
    session.flush()
    return d


@pytest.fixture
def case(session):
    c = Case(slug="t", issuer_name="T", issue_profile=IssueProfile.mainboard,
             lifecycle_stage=LifecycleStage.pre_anchor, as_of=utc_now())
    session.add(c)
    session.commit()
    return c


@pytest.fixture
def docs(session, case):
    rhp = _doc(session, case, DocType.rhp, [
        "cover page of the offer", "The Offer for Sale comprises 12,174,046 Equity Shares",
        "risk factors about quantum widgets", "capital structure table",
    ])
    pol = _doc(session, case, DocType.investment_policy, ["exposure limit single issuer 25 crore", "stop loss"])
    _doc(session, case, DocType.rhp, ["ignored failed doc"], status=ParseStatus.failed)
    _doc(session, case, DocType.rhp, ["duplicate text 12174046"], dup=rhp.id)
    session.add(SectionSpan(document_id=rhp.id, section_key="risk", title_as_found="Risk",
                            start_page=3, end_page=3, method="toc"))
    session.add(SectionSpan(document_id=rhp.id, section_key="capital", title_as_found="Cap",
                            start_page=4, end_page=4, method="toc"))
    session.commit()
    return rhp, pol


def test_index_covers_every_page(session, case, docs):
    idx = PageIndex.build(session, case.id)
    assert len(idx) == 6


def test_search_phrase_and_number_forms(session, case, docs):
    rhp, _ = docs
    idx = PageIndex.build(session, case.id)
    assert idx.search("quantum widgets")[0].ref == PageRef(rhp.id, 3)
    assert idx.search("12,174,046")[0].ref == PageRef(rhp.id, 2)
    assert idx.search("12174046")[0].ref == PageRef(rhp.id, 2)


def test_doc_type_and_pages_filter(session, case, docs):
    rhp, pol = docs
    idx = PageIndex.build(session, case.id)
    hits = idx.search("limit stop loss exposure", doc_types={DocType.investment_policy})
    assert hits and all(h.ref.document_id == pol.id for h in hits)
    assert idx.search("quantum", doc_types={DocType.investment_policy}) == []
    only = {PageRef(rhp.id, 4)}
    assert [h.ref for h in idx.search("offer capital structure", pages=only)] == [PageRef(rhp.id, 4)]


def test_ocr_b_text_is_indexed(session, case):
    d = _doc(session, case, DocType.rhp, ["blank"])
    p = session.query(Page).filter_by(document_id=d.id).one()
    p.is_scanned = True
    p.ocr_b_text = "zanzibar"
    session.commit()
    assert PageIndex.build(session, case.id).search("zanzibar")[0].ref == PageRef(d.id, 1)


def _spec(sections, doc_types):
    return FieldSpec(id="issue.b", label="l", category="issue", unit="text", periods="point_in_time",
                     mandatory="non_critical", applies_to=["mainboard"],
                     target_sections=sections, doc_types=doc_types)


def test_route_pages(session, case, docs):
    rhp, pol = docs
    r = route_pages(session, case.id, _spec(["risk", "capital"], ["rhp"]))
    assert r.pages == [PageRef(rhp.id, 3), PageRef(rhp.id, 4)] and r.missing_sections == []
    r = route_pages(session, case.id, _spec([], ["investment_policy"]))
    assert r.pages == [PageRef(pol.id, 1), PageRef(pol.id, 2)]


def test_route_pages_reports_missing_sections(session, case, docs):
    rhp, _ = docs
    r = route_pages(session, case.id, _spec(["nope"], ["rhp"]))
    assert r.pages == [] and r.missing_sections == ["nope"]
    r = route_pages(session, case.id, _spec(["risk", "nope"], ["rhp"]))
    assert r.pages == [PageRef(rhp.id, 3)] and r.missing_sections == ["nope"]


def test_devanagari_tokens():
    from saakshya.index.page_index import tokenise

    assert tokenise("मूल्य आईपीओ") == ["मूल्य", "आईपीओ"]


def test_stopword_only_overlap_not_returned(session, case):
    d = _doc(session, case, DocType.rhp, ["of the and", "quantum"])
    session.commit()
    idx = PageIndex.build(session, case.id)
    assert idx.search("of quantum")[0].ref == PageRef(d.id, 2)
    assert [h.ref for h in idx.search("of")] == []


def test_number_stripping_only_for_grouping():
    from saakshya.index.page_index import tokenise

    assert "23" not in tokenise("2,3")
    assert "12174046" in tokenise("12,174,046")
    assert "12174046" in tokenise("1,21,74,046")
