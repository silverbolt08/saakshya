"""Render the output pack of a case: the Working, the IC Note, the exception report and the audit.

`render_outputs` writes everything into a temporary folder, recalculates the Working and refuses
(nothing stored) if any formula cell disagrees with the engine. Then, in one transaction, it
appends the `output.rendered` audit event, exports the audit (so the export holds its own render
event), writes the manifest, inserts the `OutputVersion` row and moves the folder to
`outputs/<slug>/v<N>/`. Any failure rolls the transaction back and removes the folders: no
version row, no event, no half-written folder. Versions are never overwritten.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import time
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from saakshya.analyse.metrics import load_metrics
from saakshya.audit import append_event
from saakshya.catalog import load_field_catalog
from saakshya.db import iso_utc, utc_now
from saakshya.extract.llm_extract import case_periods
from saakshya.index.page_index import PageIndex
from saakshya.llm import make_provider
from saakshya.models import Case, Document, OutputVersion
from saakshya.output_map import load_output_map
from saakshya.pipeline.analyse_job import latest_analysis, load_analysis
from saakshya.policy.rules import load_policy_rules
from saakshya.render.narrative import NarrativeResult, draft_narrative
from saakshya.render.note import build_note, write_docx, write_pdf
from saakshya.render.recalc import verify_recalc
from saakshya.render.reports import (
    load_dismissals,
    write_audit_csv,
    write_audit_json,
    write_exception_json,
    write_exception_pdf,
)
from saakshya.render.working import build_working, load_lookups, write_working
from saakshya.settings import Settings, get_settings

log = logging.getLogger(__name__)
STALE_TMP_SECONDS = 3600
AUDIT_NOTE = (
    "The audit files and this manifest are written after the output.rendered event, so that "
    "event and the manifest 'files' list the hashes of the other files only; the final hashes "
    "of the audit exports are in the output_versions row."
)


class RenderError(ValueError):
    """The render was refused (no analysis, version folder exists, or recalculation mismatch)."""


def draft_all_narratives(
    session: Session, settings: Settings, case: Case, analysis, omap, catalog, specs,
    provider_name: str,
) -> dict[str, NarrativeResult]:
    """Draft every section that has narrative topics with the named provider ("none" = no model:
    deterministic text and fallbacks only). Residency is enforced inside `draft_narrative`."""
    provider = None if provider_name == "none" else make_provider(settings, provider_name)
    rhp = session.scalars(
        select(Document).where(Document.case_id == case.id, Document.doc_type == "rhp")
    ).first()
    index = PageIndex.build(session, case.id)
    return {
        sec.name: draft_narrative(
            sec, analysis, rhp, index, provider, session=session, catalog=catalog, specs=specs
        )
        for sec in omap.note_sections
        if sec.narrative_topics
    }


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _file_entry(path: Path) -> dict:
    return {"name": path.name, "sha256": _sha(path), "bytes": path.stat().st_size}


def render_outputs(
    session: Session,
    case_slug: str,
    *,
    analysis_id: str | None = None,
    provider_name: str = "replay",
    record: bool = False,
    actor: str = "cli",
    settings: Settings | None = None,
) -> OutputVersion:
    settings = settings or get_settings()
    if record:
        settings = settings.model_copy(update={"replay_mode": "record"})
    owns_txn = not session.in_transaction()  # only then may a failure roll the session back
    case = session.scalar(select(Case).where(Case.slug == case_slug))
    if case is None:
        raise ValueError(f"unknown case {case_slug!r}")
    if analysis_id is None:
        run = latest_analysis(session, case_slug)
        if run is None:
            raise ValueError(f"case {case_slug!r} has no analysis; run analyse first")
        analysis_id = run.id
    analysis = load_analysis(session, analysis_id)
    if analysis.run.case_id != case.id:
        raise ValueError(f"analysis {analysis_id!r} does not belong to case {case_slug!r}")

    case_id, issuer = case.id, case.issuer_name
    base = settings.storage_dir / "outputs" / case_slug
    base.mkdir(parents=True, exist_ok=True)
    cutoff = time.time() - STALE_TMP_SECONDS
    for stale in base.glob(".tmp-*"):  # leftovers of a crashed render; a young one may be live
        try:
            if stale.stat().st_mtime < cutoff:
                shutil.rmtree(stale, ignore_errors=True)
        except OSError:
            continue
    on_disk = {
        int(p.name[1:]): p.name
        for p in base.iterdir()
        if p.is_dir() and re.fullmatch(r"v\d+", p.name)
    }
    in_db = set(
        session.scalars(select(OutputVersion.version).where(OutputVersion.case_id == case_id))
    )
    orphans = [name for n, name in sorted(on_disk.items()) if n not in in_db]
    version = max([0, *in_db, *on_disk]) + 1  # an orphan folder is never overwritten
    final = base / f"v{version}"
    tmp = base / f".tmp-v{version}-{uuid.uuid4().hex[:8]}"
    tmp.mkdir(parents=True)
    moved = False
    savepoint = None
    try:
        cfg = settings.config_dir
        catalog = load_field_catalog(cfg / "field_catalog.yaml", cfg / "rhp_sections.yaml")
        specs = load_metrics(cfg / "metrics.yaml", catalog)
        rules = load_policy_rules(cfg / "policy_rules.yaml", settings.data_dir / "cases" / case_slug, cfg)
        omap = load_output_map(cfg / "output_map.yaml", catalog, rules)
        docs = list(session.scalars(select(Document).where(Document.case_id == case_id)))
        synthetic = any(d.is_synthetic for d in docs)
        lookups = load_lookups(session, analysis)

        wb = tmp / f"IPO_Working_v{version}.xlsx"
        model = build_working(
            analysis, omap, specs, case_periods(session, case_id),
            synthetic=synthetic, rules=rules, lookups=lookups,
        )  # fmt: skip
        expected = write_working(model, wb)
        recalc = verify_recalc(wb, expected)
        if recalc.mismatches:
            shown = "; ".join(f"{a}: expected {e}, got {g}" for a, e, g in recalc.mismatches[:5])
            raise RenderError(
                f"recalculation mismatch in {len(recalc.mismatches)} of {recalc.checked} "
                f"formula cells ({shown}); nothing rendered"
            )

        narratives = draft_all_narratives(
            session, settings, case, analysis, omap, catalog, specs, provider_name
        )
        note = build_note(
            analysis, omap, narratives, version=version, synthetic=synthetic,
            case_name=issuer, lookups=lookups, catalog=catalog, specs=specs,
        )  # fmt: skip
        write_docx(note, tmp / f"IC_Note_v{version}.docx")
        write_pdf(note, tmp / f"IC_Note_v{version}.pdf")
        dismissals = load_dismissals(session, analysis)
        write_exception_json(
            analysis, tmp / f"Exceptions_v{version}.json", case=case_slug, dismissals=dismissals
        )
        write_exception_pdf(
            analysis, tmp / f"Exceptions_v{version}.pdf", synthetic=synthetic, case=issuer,
            dismissals=dismissals,
        )  # fmt: skip
        main = sorted(p for p in tmp.iterdir() if p.is_file())
        entries = [_file_entry(p) for p in main]

        # the render event first, so the audit export below includes it
        if not owns_txn:
            savepoint = session.begin_nested()  # undo only our own writes on failure
        append_event(
            session, case_id=case_id, actor=actor, action="output.rendered",
            entity_type="output_version", entity_id=f"{case_slug}/v{version}",
            after={
                "version": version, "analysis_id": analysis_id, "provider": provider_name,
                "files": {e["name"]: e["sha256"] for e in entries},
                "orphans": orphans,
            },
            version=version,
        )  # fmt: skip
        write_audit_csv(session, case_id, tmp / f"Audit_v{version}.csv")
        write_audit_json(session, case_id, tmp / f"Audit_v{version}.json", case=case_slug)
        audit_entries = [_file_entry(tmp / f"Audit_v{version}.{x}") for x in ("csv", "json")]
        created = utc_now()
        manifest = {
            "case": case_slug, "version": version, "analysis_id": analysis_id,
            "provider": provider_name, "created_at": iso_utc(created), "synthetic": synthetic,
            "recalc": {"checked": recalc.checked, "mismatches": len(recalc.mismatches)},
            "narratives": {
                n: {"status": r.status, "attempts": r.attempts} for n, r in narratives.items()
            },
            "note": AUDIT_NOTE,
            "files": entries,
            "audit_files": audit_entries,
        }  # fmt: skip
        (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        all_entries = [*entries, *audit_entries, _file_entry(tmp / "manifest.json")]
        row = OutputVersion(
            case_id=case_id, version=version, analysis_id=analysis_id, provider=provider_name,
            created_at=created, files_json=json.dumps(all_entries),
        )  # fmt: skip
        session.add(row)
        session.flush()
        try:
            tmp.rename(final)
        except OSError as exc:  # temp folder swept away, or the target appeared meanwhile
            raise RenderError("concurrent render; retry") from exc
        moved = True
        session.commit()
    except BaseException as exc:
        # Roll back only what render owns: the whole transaction if render opened it, else
        # just the savepoint taken before its first write.
        if owns_txn:
            session.rollback()
        elif savepoint is not None and savepoint.is_active:
            savepoint.rollback()
        shutil.rmtree(tmp, ignore_errors=True)
        if moved:
            shutil.rmtree(final, ignore_errors=True)
        if isinstance(exc, IntegrityError) or (
            isinstance(exc, OperationalError) and "locked" in str(exc).lower()
        ):
            raise RenderError("concurrent render; retry") from exc
        raise
    return row
