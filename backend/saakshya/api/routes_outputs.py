"""Output routes: versions and their workflow state, regenerate, transitions with
maker-checker, tier-aware file downloads, the note as JSON, and the version diff.

A `dcm_only` user gets the full pack (`v<N>/<name>`); everyone else gets the masked pack
(`v<N>/internal/<name>`). Only names listed in the version's manifest are served, which also
rules out path traversal. Every refusal rolls back, so it writes no row and no event.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, StrictStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.access import can_see
from saakshya.api.app import get_session
from saakshya.auth import CurrentUser, require
from saakshya.db import iso_utc
from saakshya.diff import diff_versions
from saakshya.models import Case, OutputTransition, OutputVersion
from saakshya.pipeline.render_job import INTERNAL_DIR, RenderError, render_outputs
from saakshya.settings import Settings
from saakshya.workflow import (
    MakerCheckerError,
    StateError,
    get_version,
    output_state,
    transition,
    transitions,
)

router = APIRouter(tags=["outputs"])
_MEDIA = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pdf": "application/pdf",
    ".json": "application/json",
    ".csv": "text/csv",
}


def _case_or_404(session: Session, slug: str) -> Case:
    case = session.scalar(select(Case).where(Case.slug == slug))
    if case is None:
        raise HTTPException(404, "Case not found")
    return case


def _version_or_404(session: Session, slug: str, version: int) -> tuple[Case, OutputVersion]:
    try:
        return get_version(session, slug, version)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None


def _folder(settings: Settings, slug: str, version: int) -> Path:
    return settings.storage_dir / "outputs" / slug / f"v{version}"


def _tiers(settings: Settings, slug: str, ov: OutputVersion) -> dict[str, list[str]]:
    """The manifest's tier lists, kept only where the version row lists the file too."""
    path = _folder(settings, slug, ov.version) / "manifest.json"
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"dcm_only": [], "internal": []}
    stored = {e["name"] for e in json.loads(ov.files_json)}
    tiers = manifest.get("tiers") or {}
    return {
        t: [n for n in tiers.get(t, []) if isinstance(n, str) and n in stored]
        for t in ("dcm_only", "internal")
    }


def _resolve(
    settings: Settings, slug: str, ov: OutputVersion, user: CurrentUser, name: str,
    tier: str | None,
) -> Path:  # fmt: skip
    """The file a user gets for `name`: the full one for `dcm_only` (unless `tier=internal`),
    else the masked one. 404 for any name the manifest does not list for that tier."""
    if tier == "dcm_only" and not can_see(user.clearance, "dcm_only"):
        raise HTTPException(403, "the full pack is DCM-only")
    want = tier or ("dcm_only" if can_see(user.clearance, "dcm_only") else "internal")
    listed = _tiers(settings, slug, ov)
    key = name if want == "dcm_only" else f"{INTERNAL_DIR}/{name}"
    if "/" in name or "\\" in name or key not in listed[want]:
        raise HTTPException(404, f"no file {name!r} in v{ov.version}")
    path = _folder(settings, slug, ov.version) / key
    if not path.is_file():
        raise HTTPException(404, f"no file {name!r} in v{ov.version}")
    return path


def transition_json(t: OutputTransition, version: int) -> dict:
    return {
        "id": t.id,
        "version": version,
        "action": t.action,
        "from_state": t.from_state,
        "to_state": t.to_state,
        "actor": t.actor,
        "reason": t.reason,
        "created_at": iso_utc(t.created_at),
    }


# --- versions ----------------------------------------------------------------------------------


@router.get("/cases/{slug}/outputs")
def list_outputs(
    slug: str,
    request: Request,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> list[dict]:
    case = _case_or_404(session, slug)
    settings: Settings = request.app.state.settings
    dcm = can_see(user.clearance, "dcm_only")
    out = []
    for ov in session.scalars(
        select(OutputVersion).where(OutputVersion.case_id == case.id).order_by(OutputVersion.version)
    ):
        tiers = _tiers(settings, slug, ov)
        files = (
            tiers["dcm_only"] if dcm
            else [n.removeprefix(f"{INTERNAL_DIR}/") for n in tiers["internal"]]
        )  # fmt: skip
        out.append({
            "version": ov.version, "analysis_id": ov.analysis_id, "provider": ov.provider,
            "created_at": iso_utc(ov.created_at), "state": output_state(session, ov.id),
            "files": files,
        })  # fmt: skip
    return out


class RegenerateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bid_amount: StrictStr | None = None


@router.post("/cases/{slug}/regenerate", status_code=201)
def regenerate(
    slug: str,
    body: RegenerateIn,
    request: Request,
    user: CurrentUser = Depends(require("run")),
    session: Session = Depends(get_session),
) -> dict:
    """A new analysis (the latest finished extraction; the given bid, else the latest
    analysis' bid) and a new output version from it."""
    from saakshya.eval.extraction import finished_runs
    from saakshya.pipeline.analyse_job import latest_analysis, parse_bid, run_analysis

    settings: Settings = request.app.state.settings
    _case_or_404(session, slug)
    bid: Decimal | None = None
    try:
        if body.bid_amount is not None:
            bid = parse_bid(body.bid_amount)
        else:
            prev = latest_analysis(session, slug)
            if prev is not None and prev.bid_amount is not None:
                bid = parse_bid(prev.bid_amount)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if not finished_runs(session, slug):
        raise HTTPException(409, f"case {slug!r} has no finished extraction run; run extract first")
    session.rollback()  # end the read transaction: run_analysis commits its own work
    run = run_analysis(session, slug, bid=bid, actor=user.username, settings=settings)
    try:
        ov = render_outputs(
            session, slug, analysis_id=run.id, provider_name=settings.render_provider,
            actor=user.username, settings=settings,
        )  # fmt: skip
    except RenderError as exc:
        raise HTTPException(409, f"analysis {run.id} written; render refused: {exc}") from None
    return {"version": ov.version, "analysis_id": ov.analysis_id}


# --- workflow ----------------------------------------------------------------------------------


class TransitionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["submit", "return", "approve"]
    reason: StrictStr | None = None


@router.post("/cases/{slug}/outputs/{version}/transitions", status_code=201)
def post_transition(
    slug: str,
    version: int,
    body: TransitionIn,
    user: CurrentUser = Depends(require("submit")),
    session: Session = Depends(get_session),
) -> dict:
    try:
        t = transition(session, slug, version, body.action, user=user, reason=body.reason)
        session.commit()
    except LookupError as exc:
        session.rollback()
        raise HTTPException(404, str(exc)) from None
    except PermissionError as exc:
        session.rollback()
        raise HTTPException(403, str(exc)) from None
    except (StateError, MakerCheckerError) as exc:
        session.rollback()
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        session.rollback()
        raise HTTPException(422, str(exc)) from None
    return transition_json(t, version)


@router.get("/cases/{slug}/outputs/{version}/transitions")
def list_transitions(
    slug: str,
    version: int,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> list[dict]:
    _, ov = _version_or_404(session, slug, version)
    return [transition_json(t, version) for t in transitions(session, ov.id)]


# --- files -------------------------------------------------------------------------------------


@router.get("/cases/{slug}/outputs/{version}/files/{name}")
def get_file(
    slug: str,
    version: int,
    name: str,
    request: Request,
    tier: Literal["dcm_only", "internal"] | None = Query(None),
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> FileResponse:
    _, ov = _version_or_404(session, slug, version)
    path = _resolve(request.app.state.settings, slug, ov, user, name, tier)
    return FileResponse(
        path, media_type=_MEDIA.get(path.suffix, "application/octet-stream"), filename=path.name
    )


@router.get("/cases/{slug}/outputs/{version}/note")
def get_note(
    slug: str,
    version: int,
    request: Request,
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> dict:
    _, ov = _version_or_404(session, slug, version)
    path = _resolve(request.app.state.settings, slug, ov, user, f"IC_Note_v{version}.json", None)
    return json.loads(path.read_text(encoding="utf-8"))


# --- diff --------------------------------------------------------------------------------------


@router.get("/cases/{slug}/diff")
def get_diff(
    slug: str,
    request: Request,
    from_: int = Query(..., alias="from"),
    to: int = Query(...),
    user: CurrentUser = Depends(require("read")),
    session: Session = Depends(get_session),
) -> dict:
    try:
        return diff_versions(
            session, slug, from_, to, clearance=user.clearance,
            settings=request.app.state.settings,
        )  # fmt: skip
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
