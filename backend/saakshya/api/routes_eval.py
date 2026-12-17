"""`GET /eval/scorecard`: the scorecard `saakshya eval all` last wrote."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Request

from saakshya.auth import CurrentUser, require
from saakshya.eval.scorecard import SCORECARD_JSON

router = APIRouter(tags=["eval"])


@router.get("/eval/scorecard")
def get_scorecard(request: Request, _user: CurrentUser = Depends(require("read"))) -> dict:
    path = request.app.state.settings.storage_dir / "eval" / SCORECARD_JSON
    if not path.is_file():
        raise HTTPException(404, "no scorecard yet; run saakshya eval all")
    return json.loads(path.read_text(encoding="utf-8"))
