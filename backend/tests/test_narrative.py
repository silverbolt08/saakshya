import pytest

from saakshya.db import utc_now
from saakshya.domain import Confidentiality, DocType, IssueProfile, LifecycleStage, ParseStatus
from saakshya.index.page_index import PageIndex
from saakshya.llm import FakeProvider
from saakshya.models import Case, Document, Page, SectionSpan
from saakshya.render.narrative import (
    FALLBACK_TEXT,
    NARRATIVE_SCHEMA,
    NarrativeSentence,
    allowed_facts,
    critic,
    draft_narrative,
)
from tests.test_working import OMAP, analysis

SECTIONS = {s.name: s for s in OMAP.note_sections}
PAGE = {3: "The company designs thermal imaging cameras and night vision systems for defence customers."}
ALLOWED = {"metric:pe_at_upper", "field:financial.pat@FY2026"}


def S(text, ids=(), pages=()):
    return NarrativeSentence(text, list(ids), list(pages))


# --- critic ----------------------------------------------------------------------------------


def test_no_citation():
    assert critic(S("The company is a defence supplier."), ALLOWED, PAGE) == "no citation"


def test_bare_number():
    s = S("The company supplies 12 thermal imaging cameras.", pages=[3])
    assert critic(s, ALLOWED, PAGE) == "bare number"


def test_fact_not_allowed_placeholder_and_id():
    s = S("Profit was {{field:financial.ebitda@FY2026}} for defence cameras.", pages=[3])
    assert critic(s, ALLOWED, PAGE) == "fact not allowed: field:financial.ebitda@FY2026"
    s = S("Thermal imaging cameras for defence.", ids=["rule:IP/EQ/4.3.1"])
    assert critic(s, ALLOWED, PAGE) == "fact not allowed: rule:IP/EQ/4.3.1"


def test_page_not_supplied():
    s = S("Thermal imaging cameras for defence customers.", pages=[9])
    assert critic(s, ALLOWED, PAGE) == "page not supplied: 9"


def test_unsupported_by_cited_page():
    s = S("Quarterly dividends reward patient shareholders handsomely.", pages=[3])
    assert critic(s, ALLOWED, PAGE) == "unsupported by cited page"


def test_accepted():
    s = S("The company designs thermal imaging cameras for defence customers.", pages=[3])
    assert critic(s, ALLOWED, PAGE) is None


def test_placeholder_digits_are_fine():
    assert not any(c.isdigit() for c in "metric:pe_at_upper")
    s = S("Profit was {{field:financial.pat@FY2026}} in the year.", ids=["metric:pe_at_upper"])
    assert critic(s, ALLOWED, {}) is None
    s = S("Profit was {{field:financial.pat@FY2026}} in FY2026.", ids=["field:financial.pat@FY2026"])
    assert critic(s, ALLOWED, {}) is None


def test_period_tokens_are_not_bare_numbers_but_other_digits_are():
    ok = S("Profit in FY2026 and Q1FY2027 improved.", ids=["field:financial.pat@FY2026"])
    assert critic(ok, ALLOWED, {}) is None
    bad = S("Profit in FY26 improved.", ids=["field:financial.pat@FY2026"])
    assert critic(bad, ALLOWED, {}) == "bare number"
    bad = S("Profit in FY2026 improved by 5 times.", ids=["field:financial.pat@FY2026"])
    assert critic(bad, ALLOWED, {}) == "bare number"


# --- residency -------------------------------------------------------------------------------


def test_allowed_facts_excludes_confidential():
    a = analysis(bid="10")
    allowed = allowed_facts(SECTIONS["Compliance Status"], a)
    assert not any(k.startswith("rule:") for k in allowed)
    for bad in ("metric:industry_exposure_after_bid", "metric:industry_headroom",
                "metric:bank_holding_pct", "metric:policy_conclusion"):
        assert bad not in allowed
    assert "field:rating.rating" in allowed
    val = allowed_facts(SECTIONS["Valuation"], a)
    assert not any(k.startswith("rule:") for k in val)


def test_transitive_confidential_metric_excluded():
    a = analysis(bid="10")
    ids = allowed_facts(SECTIONS["Compliance Status"], a)
    # headroom metrics depend on the confidential metrics, not directly on cme/proposal
    assert not [k for k in ids if "headroom" in k or "after_bid" in k]


@pytest.fixture
def world(session):
    c = Case(slug="t", issuer_name="T", issue_profile=IssueProfile.mainboard,
             lifecycle_stage=LifecycleStage.pre_anchor, as_of=utc_now())
    session.add(c)
    session.flush()
    d = Document(case_id=c.id, doc_type=DocType.rhp, file_name="r.pdf", source_owner="x",
                 confidentiality=Confidentiality.public, sha256="0" * 64, storage_path="p",
                 parse_status=ParseStatus.parsed)
    session.add(d)
    session.flush()
    for n, t in {1: "cover", 2: "intro", 3: PAGE[3], 4: "other page"}.items():
        session.add(Page(document_id=d.id, page_no=n, width_pt=1.0, height_pt=1.0, text=t))
    for key in ("our_business", "industry_overview"):
        session.add(SectionSpan(document_id=d.id, section_key=key, title_as_found=key,
                                start_page=3, end_page=3, method="toc"))
    session.commit()
    return d, PageIndex.build(session, c.id)


def run(world, session, provider, name="Strengths", **kw):
    d, idx = world
    return draft_narrative(SECTIONS[name], analysis(), d, idx, provider, session=session, **kw)


GOOD = {"sentences": [{"text": "The company designs thermal imaging cameras for defence customers.",
                       "fact_ids": [], "source_pages": [3]}]}
BARE = {"sentences": [{"text": "It sells 40 thermal imaging cameras.", "fact_ids": [],
                       "source_pages": [3]}]}


def test_prompt_has_no_cme_values(world, session):
    p = FakeProvider([GOOD])
    run(world, session, p, "Compliance Status")
    run(world, session, FakeProvider([GOOD]), "Valuation")
    prompts = [c[1] for c in p.calls]
    assert prompts
    for pr in prompts:
        assert "38" not in pr and "742" not in pr and "212" not in pr
        assert "rule:" not in pr and "cme:" not in pr and "proposal:" not in pr


def test_valuation_prompt_has_no_cme_values(world, session):
    p = FakeProvider([GOOD])
    run(world, session, p, "Valuation")
    for _, pr, _ in p.calls:
        assert "38" not in pr and "742" not in pr


# --- flow ------------------------------------------------------------------------------------


def test_ok_paragraph(world, session):
    p = FakeProvider([GOOD])
    r = run(world, session, p)
    assert (r.status, r.attempts, r.rejections) == ("ok", 1, [])
    assert r.sentences[0].source_pages == [3]
    assert p.calls[0][2] == NARRATIVE_SCHEMA
    assert "thermal imaging" in p.calls[0][1]  # page 3 excerpt supplied


def test_retry_then_ok(world, session):
    p = FakeProvider([BARE, GOOD])
    r = run(world, session, p)
    assert (r.status, r.attempts) == ("ok", 2)
    assert "bare number" in r.rejections[0]
    assert "bare number" in p.calls[1][1]  # reason fed back


def test_three_rejections_fallback(world, session):
    r = run(world, session, FakeProvider([BARE, BARE, BARE]))
    assert (r.status, r.attempts) == ("fallback", 3)
    assert len(r.rejections) == 3
    assert r.sentences[0].text.startswith(FALLBACK_TEXT)


def test_fallback_lists_allowed_facts(world, session):
    r = run(world, session, FakeProvider([BARE] * 3), "Valuation")
    assert r.sentences[0].text.startswith(FALLBACK_TEXT)
    assert r.sentences[0].fact_ids and all(f.startswith(("field:", "metric:")) for f in r.sentences[0].fact_ids)
    assert "{{" + r.sentences[0].fact_ids[0] + "}}" in r.sentences[0].text


def test_invalid_json_fallback(world, session):
    r = run(world, session, FakeProvider([{"nonsense": 1}]))
    assert r.status == "fallback" and "invalid" in r.rejections[0]


def test_llm_error_fallback(world, session):
    r = run(world, session, FakeProvider([]))  # no scripted responses -> LLMError
    assert r.status == "fallback" and r.attempts == 1 and r.rejections


def test_provider_none_fallback(world, session):
    r = run(world, session, None)
    assert (r.status, r.attempts) == ("fallback", 0)
    assert r.rejections == ["no provider"]


def test_non_local_provider_gets_only_public_doc(world, session):
    p = FakeProvider([GOOD], local=False)  # RHP is public, so this is allowed
    assert run(world, session, p).status == "ok"


def test_braced_fact_ids_are_normalised(world, session):
    resp = {"sentences": [{"text": "Profit was {{field:financial.pat@FY2026}} in the year.",
                           "fact_ids": ["{{field:financial.pat@FY2026}}"], "source_pages": []}]}
    r = run(world, session, FakeProvider([resp]), "Financial Analysis")
    assert r.status == "ok" and r.sentences[0].fact_ids == ["field:financial.pat@FY2026"]
