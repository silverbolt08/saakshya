"""GET /eval/scorecard: 404 until `saakshya eval all` has written one, then the stored JSON."""

import json

from tests.conftest import login


def test_eval_api_404_then_200(api_client, settings):
    assert api_client.get("/eval/scorecard").status_code == 401  # not an open route
    login(api_client, "nina.viewer")
    r = api_client.get("/eval/scorecard")
    assert r.status_code == 404 and r.json()["detail"] == "no scorecard yet; run saakshya eval all"
    card = {"generated_at": "2026-12-14T00:00:00+00:00", "gold_verified": {"tonbo": False},
            "cases": {"tonbo": {"items": []}}}  # fmt: skip
    out = settings.storage_dir / "eval"
    out.mkdir(parents=True)
    (out / "scorecard.json").write_text(json.dumps(card), encoding="utf-8")
    r = api_client.get("/eval/scorecard")
    assert r.status_code == 200 and r.json() == card
