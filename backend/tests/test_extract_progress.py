"""`run_extraction(progress=...)`: per-call progress, and cancellation through the callback."""

import pytest

from saakshya.llm import FakeProvider
from saakshya.pipeline.extract_job import Cancelled, run_extraction
from tests.test_extract_job import _events, case, cfg  # noqa: F401  (fixtures)
from tests.test_llm_extract import _doc


def _setup(session, case):  # noqa: F811
    _doc(session, case, [
        "THE OFFER\nThe following table summarises the Offer details.",
        "Risk factors about the market.",
        "Capital structure.\nThe Offer is of up to 12,174,046 Equity Shares",
    ], spans=[("the_offer", 1, 1), ("introduction", 1, 1)])  # fmt: skip


def test_progress_reports_each_llm_call(session, case, cfg):  # noqa: F811
    _setup(session, case)
    calls = []
    run_extraction(session, cfg, "t", None, provider=FakeProvider(lambda *a: {"items": []}),
                   progress=lambda p, d, t: calls.append((p, d, t)))  # fmt: skip
    llm = [c for c in calls if c[0] == "llm"]
    assert llm and llm[-1][1] == llm[-1][2]
    assert [c[1] for c in llm] == list(range(1, llm[-1][2] + 1))
    assert calls[0][0] == "rules" and calls[-1][0] == "build"


def test_cancel_from_progress_stops_and_audits(session, case, cfg):  # noqa: F811
    _setup(session, case)

    def stop(p, d, t):
        if p == "llm":
            raise Cancelled()

    with pytest.raises(Cancelled):
        run_extraction(session, cfg, "t", None, provider=FakeProvider(lambda *a: {"items": []}),
                       progress=stop)  # fmt: skip
    assert _events(session, case.id)[-1].action == "extraction.run_failed"


def test_no_progress_keeps_behaviour(session, case, cfg):  # noqa: F811
    _setup(session, case)
    rep = run_extraction(session, cfg, "t", None, provider=FakeProvider(lambda *a: {"items": []}))
    assert rep.run_id.endswith("-fake")
