import re
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from saakshya.access import MASKED_TEXT
from saakshya.api.app import create_app
from saakshya.domain import Confidentiality, DocType, ParseStatus
from saakshya.models import Document, Page
from saakshya.pipeline.analyse_job import run_analysis
from tests.conftest import login
from tests.test_analyse_job import analysed_db, real_cfg  # noqa: F401  (fixtures)

REV = "financial.revenue_from_operations"


@pytest.fixture
def ws(analysed_db):  # noqa: F811
    """(app settings, session, TestClient factory) over a Tonbo-like DB analysed at bid 10."""
    session, cfg, case = analysed_db
    (cfg.storage_dir / "policy.md").write_text("synthetic policy", encoding="utf-8")
    policy = Document(case_id=case.id, doc_type=DocType.investment_policy, file_name="policy.md",
                      source_owner="Bank", confidentiality=Confidentiality.confidential,
                      sha256="2" * 64, storage_path="policy.md", page_count=1,
                      parse_status=ParseStatus.parsed, hierarchy_rank=4,
                      source_url="https://internal.example/policy")  # fmt: skip
    session.add(policy)
    session.flush()
    cme = next(d for d in case.documents if d.doc_type == DocType.cme_summary)
    for d in (policy, cme):
        session.add(Page(document_id=d.id, page_no=1, width_pt=612, height_pt=792, text="synthetic"))
    session.commit()
    run_analysis(session, "tonbo", bid=Decimal(10), settings=cfg)
    with TestClient(create_app(cfg)) as client:
        yield client, session, case, {"cme": cme.id, "policy": policy.id}


def _walk(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)
    else:
        yield obj


_HASH = re.compile(r"[0-9a-f]{64}")
_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}:\d{2}|Z)?")


def _sweepable(obj, keep=()):
    """The strings of a response body to sweep for forbidden text. A 64-hex string is an audit
    hash and an ISO timestamp carries microseconds: both are random, so either can contain
    "212" or "742" by chance, and both are skipped unless one of `keep`."""
    return [x for x in _walk(obj) if isinstance(x, str)
            and (x in keep or not (_HASH.fullmatch(x) or _STAMP.fullmatch(x)))]  # fmt: skip


def test_sweepable_skips_hashes_but_not_kept_values():
    h = "0212" + "a" * 60
    assert _sweepable({"hash": h, "t": "ok", "n": 3}) == ["ok"]
    assert _sweepable([h], keep=(h,)) == [h]
    assert _sweepable(["2026-12-18T12:05:31.742318+00:00", "742 crore"]) == ["742 crore"]


def test_unknown_case_404(ws):
    client, *_ = ws
    login(client, "asha.analyst")
    for path in ("summary", "facts", "metrics", "policy", "exceptions", "audit", "audit/verify",
                 f"facts/{REV}"):  # fmt: skip
        assert client.get(f"/cases/nope/{path}").status_code == 404, path


def test_cases_list(ws):
    client, _s, case, _ = ws
    login(client, "nina.viewer")
    [c] = client.get("/cases").json()
    assert c["id"] == case.id and c["slug"] == "tonbo"
    assert c["conclusion"] == "BLOCKED" and c["provisional"] is False
    assert c["latest_analysis_id"].endswith("-analysis")
    assert c["latest_version"] is None and c["latest_state"] is None
    assert c["as_of"].endswith("+00:00") and c["lifecycle_stage"] == "post_anchor"


def test_summary(ws):
    client, *_ = ws
    login(client, "asha.analyst")
    s = client.get("/cases/tonbo/summary").json()
    assert s["slug"] == "tonbo" and s["documents"]["parsed"] == 4
    assert sum(s["facts"].values()) > 100 and s["facts"]["OK"] >= 1
    assert sum(s["metrics"].values()) > 10
    assert s["exceptions"]["open_hard_blocks"] > 0
    assert s["exceptions"]["by_category"]["policy_breach"]["high"] >= 1
    assert s["pipeline"]["extraction_run_finished"]["id"] > 0
    assert s["pipeline"]["analysis_finished"]["ts"].endswith("+00:00")
    assert s["pipeline"]["output_rendered"] is None
    v = TestClient(client.app)
    login(v, "nina.viewer")
    assert v.get("/cases/tonbo/summary").json()["metrics"].get("MASKED", 0) > 0


def test_facts_list_and_filters(ws):
    client, *_ = ws
    login(client, "nina.viewer")
    facts = client.get("/cases/tonbo/facts").json()
    rev = next(f for f in facts if f["field_id"] == REV and f["period"] == "FY2026")
    assert set(rev) == {"field_id", "label", "category", "period", "status", "value", "unit",
                        "basis", "gates", "gates_passed", "citation", "alternatives",
                        "suggested_candidate_id", "reasons", "stale", "retrieved_at",
                        "review_state", "override_id"}  # fmt: skip
    assert (rev["review_state"], rev["override_id"]) == ("extracted", None)
    assert rev["value"] == "362.648" and rev["unit"] == "INR_crore"
    assert rev["category"] == "financial" and rev["label"]
    assert rev["citation"]["page_no"] == 1 and rev["citation"]["doc_label"] == "RHP"
    assert rev["citation"]["quote"].startswith("Revenue from Operations")
    assert len(rev["gates"]) == 5
    ok = client.get("/cases/tonbo/facts?status=OK").json()
    assert ok and all(f["status"] == "OK" for f in ok)
    fin = client.get("/cases/tonbo/facts?category=financial").json()
    assert fin and all(f["category"] == "financial" for f in fin)
    assert client.get("/cases/tonbo/facts?status=BOGUS").json() == []
    miss = next(f for f in facts if f["status"] == "MISSING")
    assert miss["citation"] is None and miss["value"] is None


def test_fact_detail_has_highlight_and_candidates(ws):
    client, *_ = ws
    login(client, "nina.viewer")
    d = client.get(f"/cases/tonbo/facts/{REV}", params={"period": "FY2026"}).json()
    assert d["field_id"] == REV and d["period"] == "FY2026"
    assert d["page"] == {"width_pt": 612.0, "height_pt": 792.0, "printed_page_no": None}
    assert d["highlight"] and all(set(b) == {"x0", "y0", "x1", "y1"} for b in d["highlight"])
    [cand] = d["candidates"]
    assert cand["id"] == d["suggested_candidate_id"] or cand["value"] == "362.648"
    assert set(cand) == {"id", "extractor", "value", "document_id", "page_no", "quote", "status",
                         "gates"}  # fmt: skip
    assert cand["extractor"] == "rule:restated_summary" and len(cand["gates"]) == 5
    assert client.get(f"/cases/tonbo/facts/{REV}", params={"period": "FY1999"}).status_code == 404
    assert client.get("/cases/tonbo/facts/nope.field").status_code == 404


def test_amounts_are_strings(ws):
    client, *_ = ws
    login(client, "asha.analyst")
    for path in ("/cases/tonbo/metrics", "/cases/tonbo/facts", "/cases/tonbo/policy"):
        body = client.get(path).json()
        floats = [v for v in _walk(body) if isinstance(v, float)]
        assert floats == [], (path, floats[:3])
    ms = client.get("/cases/tonbo/metrics").json()
    by = {(m["metric_id"], m["period"]): m for m in ms}
    exp = by[("issuer_exposure_after_bid", None)]
    assert exp["status"] in ("OK", "REVIEW") and isinstance(exp["result"], str)
    assert {"ref", "value", "status", "source"} <= set(exp["inputs"][0])


def test_viewer_policy_masked_reviewer_full(ws):
    client, *_ = ws
    login(client, "nina.viewer")
    r = client.get("/cases/tonbo/policy")
    assert r.status_code == 200
    text = r.text
    assert MASKED_TEXT in text.replace("\\u2013", "\u2013")
    for bad in ("38 + bid", "742", "212", "headroom"):
        assert bad not in text
    assert all(x["threshold"] == MASKED_TEXT for x in r.json()["results"])
    rev = TestClient(client.app)
    login(rev, "vikram.reviewer")
    full = rev.get("/cases/tonbo/policy").json()
    r431 = next(x for x in full["results"] if x["rule_id"] == "IP/EQ/4.3.1")
    assert any("existing 38 + bid 10 = 48" in reason for reason in r431["reasons"]), r431["reasons"]


def test_viewer_metrics_and_exceptions_and_cases_hide_dcm(ws):
    client, *_ = ws
    login(client, "nina.viewer")
    ms = client.get("/cases/tonbo/metrics").json()
    masked = [m for m in ms if m["status"] == "MASKED"]
    assert masked and all(m["display"] == MASKED_TEXT and m["result"] is None
                          and m["inputs"] == [] for m in masked)  # fmt: skip
    ex = client.get("/cases/tonbo/exceptions").json()
    assert all(set(e) == {"id", "category", "severity", "hard_block", "entity_type", "entity_id",
                          "period", "message", "dismissal"} for e in ex)  # fmt: skip
    assert any("details masked (DCM-only)" in e["message"] for e in ex)
    assert all(e["dismissal"] is None for e in ex)


def test_viewer_audit_masks_what_if(ws):
    client, _session, _case, _ = ws
    login(client, "asha.analyst")
    assert client.post("/cases/tonbo/what-if", json={"bid_amount": "15"}).status_code == 200
    v = TestClient(client.app)
    login(v, "nina.viewer")
    events = v.get("/cases/tonbo/audit").json()
    wi = [e for e in events if e["action"] == "policy.what_if"]
    assert len(wi) == 1 and wi[0]["after"] == {"masked": "DCM-only"}
    assert wi[0]["ts"].endswith("+00:00")
    fin = next(e for e in events if e["action"] == "analysis.started")
    assert fin["after"]["bid_amount"] == MASKED_TEXT
    assert v.get("/cases/tonbo/audit/verify").json() == {
        "ok": True, "checked": len(events), "first_bad_event_id": None,
    }  # fmt: skip
    full = client.get("/cases/tonbo/audit").json()
    assert next(e for e in full if e["action"] == "policy.what_if")["after"]["bid_amount"] == "15"
    page = v.get("/cases/tonbo/audit", params={"limit": 2, "offset": 1}).json()
    assert [e["id"] for e in page] == [e["id"] for e in events[1:3]]
    assert v.get("/cases/tonbo/audit", params={"limit": 0}).status_code == 422


def test_viewer_cannot_open_confidential_doc(ws):
    client, _s, _c, ids = ws
    v = TestClient(client.app)
    login(v, "nina.viewer")
    login(client, "vikram.reviewer")
    for key in ("cme", "policy"):
        d = ids[key]
        for path in (f"/documents/{d}/file", f"/documents/{d}/pages/1",
                     f"/documents/{d}/pages/1/image", f"/documents/{d}/sections"):  # fmt: skip
            assert v.get(path).status_code == 403, path
        assert client.get(f"/documents/{d}/file").status_code == 200
        assert client.get(f"/documents/{d}/pages/1").status_code == 200
    assert v.get("/documents/99999/file").status_code == 404


def test_document_list_masks_hidden(ws):
    client, _s, case, ids = ws
    v = TestClient(client.app)
    login(v, "nina.viewer")
    login(client, "vikram.reviewer")
    docs = {d["id"]: d for d in v.get(f"/cases/{case.id}/documents").json()}
    assert len(docs) == 4
    for key in ("cme", "policy"):
        h = docs[ids[key]]
        assert h["masked"] is True and "source_url" not in h and "sha256" not in h
    pub = next(d for d in docs.values() if d["doc_type"] == "rhp")
    assert pub["masked"] is False and "sha256" in pub and pub["scanned_page_count"] == 0
    full = {d["id"]: d for d in client.get(f"/cases/{case.id}/documents").json()}
    assert full[ids["policy"]]["source_url"] == "https://internal.example/policy"
    assert full[ids["policy"]]["masked"] is False


def test_viewer_sees_no_dcm_number_anywhere(ws):
    import re

    client, *_ = ws
    login(client, "asha.analyst")
    client.post("/cases/tonbo/what-if", json={"bid_amount": "15"})
    v = TestClient(client.app)
    login(v, "nina.viewer")
    pattern = re.compile(r"(?<![\w.\-])(38|48|742|212|10|15|50)(?![\w.\-:])")
    for path in ("metrics", "policy", "exceptions", "audit"):
        text = "\n".join(x for x in _walk(v.get(f"/cases/tonbo/{path}").json()) if isinstance(x, str))
        m = pattern.search(text)
        assert m is None, (path, text[max(0, m.start() - 120) : m.end() + 40])
    full = "\n".join(x for x in _walk(client.get("/cases/tonbo/policy").json()) if isinstance(x, str))
    assert pattern.search(full)


def _dismiss(session, reason):
    from sqlalchemy import select

    from saakshya.analyse.exceptions import dismiss_exceptions
    from saakshya.models import AnalysisException

    exc = session.scalars(
        select(AnalysisException).where(AnalysisException.category == "policy_breach",
                                        AnalysisException.entity_id != "conclusion")
    ).first()
    dismiss_exceptions(session, [exc.id], actor="vikram.reviewer", reason=reason)
    session.commit()
    return exc


def test_dismissal_reason_and_document_events_masked_for_viewer(ws):
    from saakshya.audit import append_event

    client, session, case, ids = ws
    reason = "accepted: existing 38 + bid 10 = 48 vs limit 50, see CME 742"
    exc = _dismiss(session, reason)
    append_event(session, case_id=case.id, actor="asha.analyst", action="register_document",
                 entity_type="document", entity_id=str(ids["cme"]),
                 after={"sha256": "2" * 64, "file_name": "cme_secret.xlsx",
                        "doc_type": "cme_summary", "duplicate_of": None})  # fmt: skip
    session.commit()
    v = TestClient(client.app)
    login(v, "nina.viewer")
    login(client, "vikram.reviewer")
    ex = next(e for e in v.get("/cases/tonbo/exceptions").json() if e["id"] == exc.id)
    assert ex["dismissal"]["reason"] == MASKED_TEXT and ex["dismissal"]["actor"] == "vikram.reviewer"
    assert next(e for e in client.get("/cases/tonbo/exceptions").json()
                if e["id"] == exc.id)["dismissal"]["reason"] == reason  # fmt: skip
    events = v.get("/cases/tonbo/audit?limit=1000").json()
    dis = next(e for e in events if e["action"] == "exception.dismissed")
    assert dis["reason"] == MASKED_TEXT
    reg = next(e for e in events if e["action"] == "register_document")
    assert reg["after"]["sha256"] == MASKED_TEXT and reg["after"]["file_name"] == MASKED_TEXT
    assert reg["after"]["doc_type"] == "cme_summary"
    full = client.get("/cases/tonbo/audit?limit=1000").json()
    assert next(e for e in full if e["action"] == "register_document")["after"]["file_name"] == "cme_secret.xlsx"
    # sweep every viewer channel for DCM text
    forbidden = ("742", "212", "38 + ", "48.00", "bid 10", "cme_secret", "2" * 64, "headroom 2")
    paths = ["/cases", "/cases/tonbo/summary", "/cases/tonbo/facts", "/cases/tonbo/metrics",
             "/cases/tonbo/policy", "/cases/tonbo/exceptions", "/cases/tonbo/audit?limit=1000",
             f"/cases/tonbo/facts/{REV}?period=FY2026", f"/cases/{case.id}/documents"]  # fmt: skip
    for path in paths:
        text = "\n".join(_sweepable(v.get(path).json(), keep=("2" * 64,)))
        for bad in forbidden:
            assert bad not in text, (path, bad)


def test_fact_view_fails_closed_for_unknown_document(ws):
    from saakshya.api.routes_workspace import _FactView

    view = object.__new__(_FactView)
    view.docs, view.user = {}, type("U", (), {"clearance": "internal"})()
    assert view.visible(None) is True
    assert view.visible(999) is False


def test_policy_limit_rules_carry_server_utilisation(ws):
    """R14: the gauge's utilisation is a server decimal string (measure / limit x 100, 2 dp), on
    every `<=` limit test only, and masked for a viewer; the browser never computes it."""
    client, *_ = ws
    login(client, "vikram.reviewer")
    full = {x["rule_id"]: x for x in client.get("/cases/tonbo/policy").json()["results"]}
    assert full["IP/EQ/4.3.1"]["utilisation_pct"] == "96.00"  # (38 + 10) / 50
    assert full["IP/EQ/4.4.2"]["utilisation_pct"] == "74.00"  # (212 + 10) / 300
    assert full["IP/EQ/4.4.3"]["utilisation_pct"] == "75.20"  # (742 + 10) / 1000
    assert full["IP/EQ/4.4.1"]["kind"] == "limit" and full["IP/EQ/4.3.1"]["kind"] == "check"
    for rid in ("IP/EQ/4.2.1", "IP/EQ/4.2.3", "IP/EQ/5.1.1"):
        assert full[rid]["utilisation_pct"] is None, rid
    v = TestClient(client.app)
    login(v, "nina.viewer")
    masked = {x["rule_id"]: x for x in v.get("/cases/tonbo/policy").json()["results"]}
    for rid in ("IP/EQ/4.3.1", "IP/EQ/4.4.1", "IP/EQ/4.4.2", "IP/EQ/4.4.3"):
        assert masked[rid]["utilisation_pct"] == MASKED_TEXT, rid
    assert masked["IP/EQ/4.2.1"]["utilisation_pct"] is None
    assert masked["IP/EQ/4.4.1"]["kind"] == "limit"


def test_alternative_carries_its_document_label(ws):
    """An alternative names its document the way a citation does (the Conflicts page shows it)."""
    from saakshya.analyse.facts import Alternative
    from saakshya.api.routes_workspace import _FactView
    from saakshya.auth import CurrentUser
    from saakshya.domain import Role
    from saakshya.pipeline.analyse_job import latest_analysis, load_analysis

    _, session, case, _ids = ws
    rhp = next(d for d in case.documents if d.doc_type == DocType.rhp)
    loaded = load_analysis(session, latest_analysis(session, "tonbo").id)
    user = CurrentUser("vikram.reviewer", "Vikram", Role.reviewer)
    view = _FactView(session, case, loaded, user)
    alt = view.alternative(Alternative("92.41", rhp.id, 1, 1, 999999))
    assert alt["doc_label"] == "RHP"
