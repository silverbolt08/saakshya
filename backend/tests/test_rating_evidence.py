from saakshya.analyse import policy
from saakshya.extract import rating
from saakshya.extract.rating import rating_evidence_ok
from tests.test_llm_extract import _doc, _item, _run, case  # noqa: F401 (fixture)

RISK = (
    "A downgrade in credit ratings or poor credit rating in the future could lead to an "
    "inability to attract customers, increase in borrowing costs, and will give the right to "
    "our lenders to review the facilities availed by us under our financing arrangements and "
    "adversely affect our access to capital and debt markets."
)
RATED = (
    "Our bank facilities are rated CRISIL BBB+/Stable (long term) and CRISIL A2 (short term) "
    "by Crisil Ratings Limited."
)


def test_rating_evidence():
    assert rating_evidence_ok("CRISIL BBB+/Stable", RATED)
    assert rating_evidence_ok("BBB+", "…rated CRISIL BBB+/Stable by Crisil Ratings Limited…")
    assert not rating_evidence_ok(RISK, RISK)  # no grade
    assert not rating_evidence_ok("BBB+", "Ratings are by Crisil Ratings Limited. We hold BBB+/Stable.")
    assert not rating_evidence_ok("Stable", RATED)
    assert rating_evidence_ok("AA-", "CareEdge Ratings has assigned AA-/Stable to the facilities.")
    assert not rating_evidence_ok("BBB+", "")
    # an abbreviation's full stop does not end the sentence
    assert rating_evidence_ok("BBB+", "Rated by Crisil Ratings Ltd. as BBB+/Stable for loans.")
    # "IND AS" is not the agency
    assert not rating_evidence_ok("A", "Under IND AS, A, B accounts are restated.")


def test_grade_pattern_matches_policy():
    assert rating.GRADE_RE.pattern == policy._RATING_RE.pattern


def test_rating_without_evidence_stored_not_found(session, case):  # noqa: F811
    from saakshya.llm import FakeProvider

    doc = _doc(session, case, [RISK], spans=[("risk_factors", 1, 1)])
    fake = FakeProvider([{"items": [
        _item("rating.rating", document_id=doc.id, page=1, value_as_written=RISK,
              verbatim_quote=RISK),
    ]}])  # fmt: skip
    out = [c for c in _run(session, case, fake, ["rating.rating"]) if c.field_id == "rating.rating"]
    assert [(c.status, c.error) for c in out] == [
        ("not_found", "no rating grade beside an agency name")
    ]
    assert out[0].value is None


def test_rating_with_evidence_is_kept(session, case):  # noqa: F811
    from saakshya.llm import FakeProvider

    doc = _doc(session, case, [RATED], spans=[("risk_factors", 1, 1)])
    fake = FakeProvider([{"items": [
        _item("rating.rating", document_id=doc.id, page=1, value_as_written="CRISIL BBB+/Stable",
              verbatim_quote=RATED),
    ]}])  # fmt: skip
    out = [c for c in _run(session, case, fake, ["rating.rating"]) if c.field_id == "rating.rating"]
    assert [(c.status, c.value) for c in out] == [("found", "CRISIL BBB+/Stable")]
