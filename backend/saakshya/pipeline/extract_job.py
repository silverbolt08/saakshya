"""One extraction run for a case: rules, LLM, re-anchoring, field values, gap hunt, audit.

`run_extraction` is append-only: it writes new candidates and field values under a fresh run id
and never touches an earlier run's rows. Steps:

1. `run_id = <UTC timestamp>-<provider>`; audit `extraction.run_started`.
2. Rule extractors on every parsed, non-duplicate document of the case.
3. The LLM extractor over every catalog field (unless the provider is "none"), plus a
   re-anchored copy of each found read whose quote is not on its page (`extract.anchor`).
4. Field values (`verify.score.build_field_values`).
5. Gap hunt for the critical fields still missing or in exception (not with provider "none").
6. Field values rebuilt; audit `extraction.run_finished` with the status counts.

Each build of field values is audited (`extraction.values_built`, phase first_pass or
after_gap_hunt, with the status counts) in the same commit as the rows.

Each phase's candidates are committed with one `extraction.candidates_written` audit event per
document (the rules phase writes one for every document it read, even with no candidate). A
recorded run replayed with no recording for some group does not abort: that group's fields get
error candidates ("no recording"). Any other failure is audited as `extraction.run_failed` and
re-raised.
"""

from __future__ import annotations

import logging
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.audit import append_event
from saakshya.catalog import FieldCatalog, load_field_catalog
from saakshya.db import utc_now
from saakshya.domain import ParseStatus
from saakshya.extract.anchor import reanchor
from saakshya.extract.gap_hunt import hunt_gaps
from saakshya.extract.llm_extract import extract_with_llm
from saakshya.extract.rules import RULE_EXTRACTORS
from saakshya.index.page_index import PageIndex
from saakshya.llm import LLMProvider, make_provider
from saakshya.models import Case, Document, FieldCandidate, FieldValue
from saakshya.settings import Settings
from saakshya.verify.gates_345 import load_validators
from saakshya.verify.score import build_field_values

log = logging.getLogger(__name__)
ACTOR = "system"
STATUSES = ("usable", "review", "exception", "missing")


Progress = Callable[[str, int, int], None]
"""`progress(phase, done, total)`; phase is rules, llm, gap_hunt or build. It may raise
`Cancelled` to stop the run (audited as extraction.run_failed)."""


class Cancelled(Exception):
    """Raised by a progress callback to stop a run."""

    def __init__(self, message: str = "cancelled") -> None:
        super().__init__(message)


@dataclass
class ExtractionReport:
    run_id: str
    counts_by_status: dict[str, int]
    candidates_by_extractor: dict[str, int]
    seconds: float
    gap_hunt_found: int  # final usable/review values whose chosen candidate came from the gap hunt


def _new_run_id(session: Session, label: str) -> str:
    base = f"{utc_now():%Y%m%dT%H%M%SZ}-{label}"
    run_id, n = base, 1
    while session.scalar(
        select(FieldCandidate.id).where(FieldCandidate.run_id == run_id).limit(1)
    ) is not None or session.scalar(
        select(FieldValue.id).where(FieldValue.run_id == run_id).limit(1)
    ) is not None:  # fmt: skip
        n += 1
        run_id = f"{base}-{n}"
    return run_id


def _documents(session: Session, case_id: int) -> list[Document]:
    return list(
        session.scalars(
            select(Document)
            .where(
                Document.case_id == case_id,
                Document.parse_status == ParseStatus.parsed,
                Document.duplicate_of.is_(None),
            )
            .order_by(Document.id)
        )
    )


def _counts(cands: list[FieldCandidate]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for c in cands:
        by = out.setdefault(c.extractor, {})
        by[c.status] = by.get(c.status, 0) + 1
    return out


def _write(
    session: Session,
    case_id: int,
    run_id: str,
    phase: str,
    cands: list[FieldCandidate],
    documents: list[int] | None = None,
) -> None:
    """Save a phase's candidates and audit one event per document; commit."""
    session.add_all(cands)
    session.flush()
    by_doc: dict[int, list[FieldCandidate]] = {d: [] for d in documents or []}
    for c in cands:
        by_doc.setdefault(c.document_id, []).append(c)
    for doc_id, cs in sorted(by_doc.items()):
        append_event(
            session, case_id=case_id, actor=ACTOR, action="extraction.candidates_written",
            entity_type="extraction_run", entity_id=run_id,
            after={"phase": phase, "document_id": doc_id, "candidates": len(cs),
                   "counts": _counts(cs)},
        )  # fmt: skip
    session.commit()


def _status_counts(values: list[FieldValue]) -> dict[str, int]:
    counts = Counter(v.status for v in values)
    return {s: counts.get(s, 0) for s in STATUSES}


def _built(session: Session, case_id: int, run_id: str, phase: str, values: list[FieldValue]):
    """Audit the field values just built (before they are committed); commit."""
    append_event(
        session, case_id=case_id, actor=ACTOR, action="extraction.values_built",
        entity_type="extraction_run", entity_id=run_id,
        after={"run_id": run_id, "phase": phase, "counts_by_status": _status_counts(values)},
    )  # fmt: skip
    session.commit()


def _with_anchors(
    session: Session, cands: list[FieldCandidate], catalog: FieldCatalog
) -> list[FieldCandidate]:
    return cands + reanchor(session, cands, catalog)


def run_extraction(
    session: Session,
    settings: Settings,
    case_slug: str,
    provider_name: str | None,
    *,
    provider: LLMProvider | None = None,
    catalog: FieldCatalog | None = None,
    progress: Progress | None = None,
) -> ExtractionReport:
    """Run one extraction for the case (see the module docstring). `provider_name` is ollama,
    gemini, replay or none (None: `settings.llm_provider`); `provider` overrides it (tests)."""
    started = time.monotonic()
    case = session.scalar(select(Case).where(Case.slug == case_slug))
    if case is None:
        raise ValueError(f"unknown case {case_slug!r}")
    cfg = settings.config_dir
    cat = catalog or load_field_catalog(cfg / "field_catalog.yaml", cfg / "rhp_sections.yaml")
    validators = load_validators(cfg / "validators.yaml")
    if provider is None:
        name = provider_name or settings.llm_provider
        llm = None if name == "none" else make_provider(settings, name)
    else:
        name, llm = provider.name, provider
    run_id = _new_run_id(session, name)
    case_id = case.id
    append_event(
        session, case_id=case_id, actor=ACTOR, action="extraction.run_started",
        entity_type="extraction_run", entity_id=run_id,
        after={"provider": name, "model": getattr(llm, "model", None),
               "replay_mode": "replay" if name == "replay" else settings.replay_mode},
    )  # fmt: skip
    session.commit()
    all_cands: list[FieldCandidate] = []
    gap_found: set[tuple[str, str | None]] = set()
    try:
        docs = _documents(session, case_id)
        def report_progress(phase: str, done: int, total: int) -> None:
            if progress is None:
                return
            # End this session's read transaction first (WAL: a stale snapshot cannot write
            # after another connection commits, e.g. the caller's progress bookkeeping).
            if not (session.new or session.dirty or session.deleted):
                session.commit()
            progress(phase, done, total)

        report_progress("rules", 0, len(docs))
        rule_cands: list[FieldCandidate] = []
        for d in docs:
            for fn in RULE_EXTRACTORS.values():
                rule_cands += fn(session, case_id, d, catalog=cat, run_id=run_id)
        _write(session, case_id, run_id, "rules", rule_cands, [d.id for d in docs])
        all_cands += rule_cands

        index = PageIndex.build(session, case_id) if llm is not None else None
        if llm is not None:
            got = extract_with_llm(
                session, case_id, llm, cat, run_id=run_id, index=index, on_replay_miss="error",
                progress=lambda done, total: report_progress("llm", done, total),
            )
            got = _with_anchors(session, got, cat)
            _write(session, case_id, run_id, "llm", got)
            all_cands += got

        values = build_field_values(session, case_id, run_id, cat, validators=validators)
        _built(session, case_id, run_id, "first_pass", values)

        if llm is not None and index is not None:
            missing = [(v.field_id, v.period) for v in values
                       if v.status in ("missing", "exception")]  # fmt: skip
            gap = hunt_gaps(session, case_id, llm, cat, index, run_id, missing,
                            on_replay_miss="error",
                            progress=lambda done, total: report_progress("gap_hunt", done, total))  # fmt: skip
            gap = _with_anchors(session, gap, cat)
            if gap:
                _write(session, case_id, run_id, "gap_hunt", gap)
            all_cands += gap
            values = build_field_values(session, case_id, run_id, cat, validators=validators)
            _built(session, case_id, run_id, "after_gap_hunt", values)
            from_gap = {c.id for c in gap if c.status == "found"}
            gap_found = {
                (v.field_id, v.period) for v in values
                if v.status in ("usable", "review") and v.candidate_id in from_gap
            }  # fmt: skip
        report_progress("build", 1, 1)
    except Exception as exc:
        session.rollback()
        append_event(
            session, case_id=case_id, actor=ACTOR, action="extraction.run_failed",
            entity_type="extraction_run", entity_id=run_id,
            after={"error": f"{type(exc).__name__}: {exc}"[:500]},
        )  # fmt: skip
        session.commit()
        raise

    report = ExtractionReport(
        run_id=run_id,
        counts_by_status=_status_counts(values),
        candidates_by_extractor=dict(sorted(Counter(c.extractor for c in all_cands).items())),
        seconds=round(time.monotonic() - started, 1),
        gap_hunt_found=len(gap_found),
    )
    append_event(
        session, case_id=case_id, actor=ACTOR, action="extraction.run_finished",
        entity_type="extraction_run", entity_id=run_id,
        after={"counts_by_status": report.counts_by_status,
               "candidates_by_extractor": report.candidates_by_extractor,
               "gap_hunt_found": report.gap_hunt_found, "seconds": report.seconds},
    )  # fmt: skip
    session.commit()
    return report
