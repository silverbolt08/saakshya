"""The exception report (.json and .pdf) and the audit export (.csv and .json).

Exceptions are read from a `LoadedAnalysis`; their dismissals (a person's reasoned decision to
accept one) come from `load_dismissals`. The audit export lists every event of the case in chain
order with its hashes, so a reader can re-verify the chain.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import escape

from sqlalchemy import select

from saakshya.audit import verify_chain
from saakshya.db import iso_utc, utc_now
from saakshya.models import AuditEvent, Case, ExceptionDismissal
from saakshya.render.style import BANNER

SEVERITIES = ("high", "medium", "low")
SEVERITY_COLOURS = {"high": "B71C1C", "medium": "8A5A00", "low": "555555"}
AUDIT_COLUMNS = (
    "id", "ts", "actor", "action", "entity_type", "entity_id", "reason", "version",
    "prev_hash", "hash", "before_json", "after_json",
)  # fmt: skip


def load_dismissals(session, analysis) -> dict[int, dict]:
    """exception id -> {actor, reason, ts} for the analysis' dismissed exceptions."""
    ids = [eid for eid, _ in analysis.exceptions]
    if not ids:
        return {}
    rows = session.scalars(
        select(ExceptionDismissal).where(ExceptionDismissal.exception_id.in_(ids))
    )
    return {d.exception_id: {"actor": d.actor, "reason": d.reason, "ts": iso_utc(d.ts)} for d in rows}


def _ordered(analysis):
    """Exceptions as (id, item): hard blocks first, then by severity, category, id."""
    rank = {s: i for i, s in enumerate(SEVERITIES)}
    return sorted(
        analysis.exceptions,
        key=lambda p: (not p[1].hard_block, rank.get(p[1].severity, 9), p[1].category, p[0]),
    )


def exception_counts(analysis) -> dict[str, dict[str, int]]:
    counts: dict[str, Counter] = {}
    for _, e in analysis.exceptions:
        counts.setdefault(e.category, Counter())[e.severity] += 1
    return {
        cat: {s: c.get(s, 0) for s in SEVERITIES} for cat, c in sorted(counts.items())
    }


def write_exception_json(
    analysis, path: Path | str, *, case: str = "", dismissals: dict[int, dict] | None = None
) -> None:
    dismissals = dismissals or {}
    doc = {
        "case": case,
        "analysis_id": analysis.run.id,
        "generated_at": iso_utc(utc_now()),
        "counts": exception_counts(analysis),
        "items": [
            {
                "id": eid, "category": e.category, "severity": e.severity,
                "hard_block": e.hard_block, "entity_type": e.entity_type,
                "entity_id": e.entity_id, "period": e.period, "message": e.message,
                "dismissal": dismissals.get(eid),
            }
            for eid, e in _ordered(analysis)
        ],
    }  # fmt: skip
    Path(path).write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")


def write_exception_pdf(
    analysis, path: Path | str, *, synthetic: bool, case: str = "",
    dismissals: dict[int, dict] | None = None,
) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    from saakshya.render.note import pdf_symbols, register_pdf_font

    dismissals = dismissals or {}
    fam, bold, rupee = register_pdf_font()
    sym = pdf_symbols(rupee)

    def esc(s: str) -> str:
        return escape(sym(s))

    body = ParagraphStyle("body", fontName=fam, fontSize=9, leading=12, spaceAfter=3)
    h1 = ParagraphStyle("h1", fontName=bold, fontSize=12, leading=15, spaceBefore=10, spaceAfter=4, textColor="#1F3864")
    title = ParagraphStyle("title", fontName=bold, fontSize=17, leading=21, spaceAfter=6)
    items = _ordered(analysis)
    story = [
        Paragraph(esc(f"Exception report \u2013 {case}" if case else "Exception report"), title),
        Paragraph(
            esc(f"Analysis {analysis.run.id}; {len(items)} exceptions, "
                f"{sum(e.hard_block for _, e in items)} hard blocks, "
                f"{len(dismissals)} dismissed."),
            body,
        ),
    ]  # fmt: skip
    if not items:
        story.append(Paragraph("No exceptions.", body))
    cats = sorted({e.category for _, e in items}, key=lambda c: (
        not any(e.hard_block for _, e in items if e.category == c), c))
    for cat in cats:
        story.append(Paragraph(esc(cat.replace("_", " ").title()), h1))
        for eid, e in (p for p in items if p[1].category == cat):
            colour = SEVERITY_COLOURS.get(e.severity, "555555")
            tag = "HARD BLOCK " if e.hard_block else ""
            where = f"{e.entity_id}@{e.period}" if e.period else e.entity_id
            text = (
                f'<font color="#{colour}"><b>{esc(tag)}{esc(e.severity.upper())}</b></font> '
                f"<b>{esc(where)}</b> ({esc(e.entity_type)}): {esc(e.message)}"
            )
            d = dismissals.get(eid)
            if d:
                text += esc(f" [Dismissed by {d['actor']}: {d['reason']}]")
            story.append(Paragraph(text, body))
        story.append(Spacer(1, 2))

    def decorate(canvas, doc) -> None:
        w, _ = A4
        canvas.saveState()
        canvas.setFont(bold, 7.5)
        if synthetic:
            canvas.setFillColorRGB(0.54, 0.35, 0)
            canvas.drawCentredString(w / 2, 10 * mm, BANNER)
            canvas.setFillColorRGB(0, 0, 0)
        canvas.setFont(fam, 7.5)
        canvas.drawRightString(w - 18 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    SimpleDocTemplate(
        str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=18 * mm, bottomMargin=18 * mm, title="Exception report",
    ).build(story, onFirstPage=decorate, onLaterPages=decorate)  # fmt: skip


# --- audit export --------------------------------------------------------------------------


def _audit_rows(session, case_id: int) -> list[dict]:
    events = session.scalars(
        select(AuditEvent).where(AuditEvent.case_id == case_id).order_by(AuditEvent.id)
    )
    return [
        {
            "id": e.id, "ts": iso_utc(e.ts), "actor": e.actor, "action": e.action,
            "entity_type": e.entity_type, "entity_id": e.entity_id, "reason": e.reason,
            "version": e.version, "prev_hash": e.prev_hash, "hash": e.hash,
            "before_json": e.before_json, "after_json": e.after_json,
        }
        for e in events
    ]  # fmt: skip


Mask = Callable[[dict], dict]
MASKED_NOTE = (
    "Masked for the internal tier: DCM-only before/after values and reasons are replaced, so "
    "the hashes of masked events no longer re-verify from this file; chain_ok is the check of "
    "the unmasked chain in the database."
)


def write_audit_csv(session, case_id: int, path: Path | str, *, mask: Mask | None = None) -> None:
    """`mask` maps each row (the AUDIT_COLUMNS dict) to what the file's reader may see."""
    rows = _audit_rows(session, case_id)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=AUDIT_COLUMNS)
        w.writeheader()
        w.writerows([mask(r) for r in rows] if mask else rows)


def write_audit_json(
    session, case_id: int, path: Path | str, *, case: str = "", mask: Mask | None = None
) -> None:
    rows = _audit_rows(session, case_id)
    doc = {
        "case": case or session.scalar(select(Case.slug).where(Case.id == case_id)) or "",
        "chain_ok": verify_chain(session, case_id).ok,
        "masked": mask is not None,
        **({"masked_note": MASKED_NOTE} if mask else {}),
        "events": [mask(r) for r in rows] if mask else rows,
    }
    Path(path).write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
