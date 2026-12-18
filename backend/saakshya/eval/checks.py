"""The checks behind `saakshya eval all`. Each one returns a `ScoreItem` for the scorecard.

An item is `pass`, `fail` or `info` (info never fails the run: the gold set is still
unverified, or there is nothing to measure). Checks read stored state (the DB, the output
folders, the replay recordings); only `determinism_item` runs the pipeline, and only on a
temporary copy of the DB and the case's original files, never on the real storage.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Literal

import yaml
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from saakshya.access import dcm_metric_ids
from saakshya.audit import verify_chain
from saakshya.case_config import case_config_path
from saakshya.eval.extraction import ExtractionScore, latest_finished_run, run_seconds
from saakshya.groundtruth import GroundTruth
from saakshya.models import (
    AuditEvent,
    Case,
    Document,
    FactRow,
    OutputTransition,
    OutputVersion,
    Page,
)
from saakshya.settings import Settings
from saakshya.verify.gates import quote_on_page
from saakshya.workflow import makers

Status = Literal["pass", "fail", "info"]
_USABLE = ("OK", "REVIEW")
NOT_AVAILABLE_PREFIX = "[not available]"
MAX_LISTED = 10


@dataclass
class ScoreItem:
    id: str
    rubric: str
    label: str
    value: str
    target: str
    status: Status
    detail: str = ""


@dataclass(frozen=True)
class EvalConfig:
    baseline_hours: Decimal
    targets: dict[str, Decimal]


DEFAULT_CONFIG = EvalConfig(
    baseline_hours=Decimal(16),
    targets={
        k: Decimal(v)
        for k, v in {
            "extraction_accuracy_pct": "95", "completeness_pct": "90", "productivity_pct": "60",
            "traceability_pct": "100", "citation_validity_pct": "100", "recalc_mismatches": "0",
        }.items()
    },
)  # fmt: skip


def load_eval_config(path: Path | str) -> EvalConfig:
    """`config/eval.yaml`; a missing target is an error (no silent default)."""
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    targets = {k: Decimal(str(v)) for k, v in raw["targets"].items()}
    missing = sorted(set(DEFAULT_CONFIG.targets) - set(targets))
    if missing:
        raise ValueError(f"{path}: missing targets {missing}")
    return EvalConfig(Decimal(str(raw["manual_baseline_hours"])), targets)


def _pct(n: int | Decimal, d: int | Decimal, places: str = "0.1") -> Decimal:
    return (Decimal(n) * 100 / Decimal(d)).quantize(Decimal(places), ROUND_HALF_UP)


def _share(n: int, d: int) -> str:
    return f"{_pct(n, d)}% ({n}/{d})"


def _listed(items: list[str]) -> str:
    shown = "; ".join(items[:MAX_LISTED])
    return shown + (f"; and {len(items) - MAX_LISTED} more" if len(items) > MAX_LISTED else "")


def _where(field_id: str, period: str | None) -> str:
    return f"{field_id}@{period}" if period else field_id


def _case_row(session: Session, slug: str) -> Case:
    case = session.scalar(select(Case).where(Case.slug == slug))
    if case is None:
        raise ValueError(f"unknown case {slug!r}")
    return case


# --- extraction ----------------------------------------------------------------------------


def extraction_item(
    score: ExtractionScore, *, verified: bool, cfg: EvalConfig = DEFAULT_CONFIG
) -> ScoreItem:
    target = cfg.targets["extraction_accuracy_pct"]
    label = "Extraction accuracy" + ("" if verified else " (UNVERIFIED GOLD)")
    if score.n == 0:
        return ScoreItem("extraction", "Extraction accuracy", label, "no gold entries scored",
                         f"≥ {target}%", "info", "the gold set has nothing to score")  # fmt: skip
    pct = _pct(score.correct, score.n)
    status: Status = ("pass" if pct >= target else "fail") if verified else "info"
    detail = (
        f"run {score.run_id}: {score.correct} correct, {score.wrong} wrong "
        f"(usable {score.wrong_usable}, review {score.wrong_review}), "
        f"{score.flagged} flagged, {score.missed} missed of {score.n} gold entries"
    )
    if not verified:
        detail += (
            "; the gold set is not hand-verified yet, so this is provisional and is not "
            "held against the target"
        )
    return ScoreItem("extraction", "Extraction accuracy", label, _share(score.correct, score.n),
                     f"≥ {target}%", status, detail)  # fmt: skip


def gate_calibration_item(
    session: Session | None, slug: str, gold: GroundTruth | None, *,
    score: ExtractionScore | None = None,
) -> ScoreItem:  # fmt: skip
    """Of the values the gates call `usable`, how many are right. It reads the per-tier
    counters of `score_extraction`; pass `score` to share one scoring run with
    `extraction_item`, else it scores the latest run itself."""
    if score is None:
        from saakshya.eval.extraction import score_extraction

        if session is None or gold is None:
            raise ValueError("gate_calibration_item needs a session and gold set, or a score")
        verified = bool(gold.entries) and len(gold.scorable()) == len(gold.entries)
        score = score_extraction(session, slug, None, gold, include_unverified=not verified)
    rid, rubric = "gate_calibration", "Extraction accuracy"
    label = "Gate calibration (usable values correct)"
    if score.usable_n == 0:
        return ScoreItem(rid, rubric, label, "no usable values", "100% (usable-wrong 0)", "info",
                         "no field reached the usable tier, so there is nothing to calibrate")  # fmt: skip
    review = (
        f"review values correct {_share(score.review_correct, score.review_n)}"
        if score.review_n else "no review-tier values"
    )
    bad = [
        f"{w.field_id}@{w.period or '-'} got {w.got!r}, gold {w.expected!r}"
        for w in score.wrong_rows if w.status == "usable"
    ]  # fmt: skip
    detail = f"usable-wrong {score.wrong_usable}; {review}"
    if bad:
        detail += f"; WRONG USABLE: {_listed(bad)}"
    return ScoreItem(rid, rubric, label, _share(score.usable_correct, score.usable_n),
                     "100% (usable-wrong 0)",
                     "pass" if score.wrong_usable == 0 else "fail", detail)  # fmt: skip


# --- numerical -----------------------------------------------------------------------------


def recalc_item(manifest: dict, cfg: EvalConfig = DEFAULT_CONFIG) -> ScoreItem:
    rid, rubric, label = "recalc", "Numerical accuracy", "Working recalculation mismatches"
    target = f"{cfg.targets['recalc_mismatches']} (both tiers)"
    full, masked = manifest.get("recalc"), manifest.get("recalc_internal")
    if full is None or masked is None:
        return ScoreItem(rid, rubric, label, "not recorded", target, "fail",
                         "the manifest has no recalc and recalc_internal counts")  # fmt: skip
    value = (
        f"{full['checked']} formulas, {full['mismatches']} mismatches; "
        f"masked {masked['checked']} formulas, {masked['mismatches']} mismatches"
    )
    limit = cfg.targets["recalc_mismatches"]
    ok = Decimal(full["mismatches"]) <= limit and Decimal(masked["mismatches"]) <= limit
    detail = (
        "every formula cell of the full and the masked (internal) Working recomputed "
        "with pycel and compared with the engine's number"
    )
    if not ok:
        detail = f"mismatch in the {'full' if full['mismatches'] else 'masked'} Working. " + detail
    return ScoreItem(rid, rubric, label, value, target, "pass" if ok else "fail", detail)


_METHOD_NOTE = re.compile(r"prospectus uses the (\w+) method")


def cross_check_item(analysis) -> ScoreItem:
    """OK metrics whose cross-check matches the prospectus's own figure. For a method pair
    (RoNW on average vs closing equity) only the method the document uses is scored; the
    alternate's rows are listed as not scored (its note names the chosen method)."""
    rid, rubric = "cross_checks", "Numerical accuracy"
    label = "Metrics agree with the prospectus's own figure"
    have, skipped = [], []
    for m in analysis.metrics:
        if m.status != "OK" or m.cross_check is None:
            continue
        found = _METHOD_NOTE.search(m.cross_check.note or "")
        if found and not m.metric_id.endswith(found.group(1)):
            skipped.append((m.metric_id, found.group(1)))
        else:
            have.append(m)
    review = [m for m in analysis.metrics if m.status == "REVIEW" and m.cross_check is not None
              and m.cross_check.mismatch]  # fmt: skip
    note = f"{len(review)} REVIEW metric(s) disagree with the prospectus and are flagged"
    for mid, chosen in sorted(set(skipped)):
        note += f"; not scored: alternate method ({mid}), document uses {chosen}"
    if not have:
        return ScoreItem(rid, rubric, label, "no cross-checked OK metrics", "100%", "info", note)
    good = sum(1 for m in have if m.cross_check.matches)
    bad = [
        f"{_where(m.metric_id, m.period)} (computed {m.cross_check.computed[:8]} vs prospectus "
        f"{m.cross_check.extracted}{': ' + m.cross_check.note if m.cross_check.note else ''})"
        for m in have if not m.cross_check.matches
    ]  # fmt: skip
    detail = note + (f"; OK but not matching: {_listed(bad)}" if bad else "")
    value = f"{_share(good, len(have))}; {len(review)} REVIEW flagged"
    return ScoreItem(rid, rubric, label, value, "100%",
                     "pass" if good == len(have) else "fail", detail)  # fmt: skip


# --- traceability --------------------------------------------------------------------------


def _page(session: Session, cache: dict, doc_id: int, page_no: int) -> Page | None:
    key = (doc_id, page_no)
    if key not in cache:
        cache[key] = session.scalars(
            select(Page).where(Page.document_id == doc_id, Page.page_no == page_no)
        ).first()
    return cache[key]


def _quote_problem(
    session: Session, cache: dict, doc_id: int, page_no: int, quote: str | None
) -> str:
    """"" when the quote is on the page, else why not."""
    if not quote or not quote.strip():
        return "no quote"
    page = _page(session, cache, doc_id, page_no)
    if page is None:
        return f"page {page_no} of document {doc_id} not stored"
    if not quote_on_page(quote, page.text, ocr=page.is_scanned):
        return f"quote not on document {doc_id} p.{page_no}"
    return ""


def citation_item(session: Session, analysis, cfg: EvalConfig = DEFAULT_CONFIG) -> ScoreItem:
    rid, rubric, label = "citation_validity", "Traceability", "Cited quotes found on their page"
    cache: dict = {}
    n, bad = 0, []
    for f in analysis.facts:
        if not (f.status in _USABLE or f.override_id is not None):
            continue
        if f.document_id is None or f.page_no is None:
            continue
        n += 1
        why = _quote_problem(session, cache, f.document_id, f.page_no, f.quote)
        if why:
            bad.append(f"{_where(f.field_id, f.period)} ({why})")
    target = f"{cfg.targets['citation_validity_pct']}%"
    if n == 0:
        return ScoreItem(rid, rubric, label, "no cited facts", target, "info",
                         "no OK, REVIEW or overridden fact carries a citation")  # fmt: skip
    ok = _pct(n - len(bad), n) >= cfg.targets["citation_validity_pct"]
    detail = (
        "every OK, REVIEW or overridden fact with a citation re-checked with gate 1 "
        "(the quote is on the cited page)"
    )
    if bad:
        detail = f"FAILED: {_listed(bad)}. " + detail
    return ScoreItem(rid, rubric, label, _share(n - len(bad), n), target,
                     "pass" if ok else "fail", detail)  # fmt: skip


def traceability_item(
    note_json: dict, session: Session, cfg: EvalConfig = DEFAULT_CONFIG
) -> ScoreItem:
    """Every EXTRACTED line of the IC note that shows a value must resolve each of its page
    refs to a page that holds the quote of one of the line's own facts."""
    rid, rubric = "traceability", "Traceability"
    label = "IC note lines trace to a page with the quote"
    facts = list(
        session.scalars(select(FactRow).where(FactRow.analysis_id == note_json["analysis_id"]))
    )
    cache: dict = {}
    n, bad = 0, []
    for sec in note_json["sections"]:
        for ln in sec["lines"]:
            if ln["tag"] != "EXTRACTED" or ln.get("grey"):
                continue
            if str(ln["text"]).startswith(NOT_AVAILABLE_PREFIX):
                continue  # no value is shown, so there is nothing to trace
            n += 1
            name = f"{sec['name']}: {ln.get('label') or str(ln['text'])[:40]}"
            ref = ln.get("fact_ref")
            refs = [tuple(r) for r in ln.get("refs") or [] if r is not None]
            if not ref or not ref.startswith("field:"):
                bad.append(f"{name} (no fact ref)")
                continue
            if not refs:
                bad.append(f"{name} (shows a value but cites no page)")
                continue
            fid, _, period = ref[len("field:") :].partition("@")
            mine = [
                f for f in facts
                if f.field_id == fid and (not period or f.period == period)
                and f.status in _USABLE and f.document_id is not None
            ]  # fmt: skip
            for doc_id, page_no in refs:
                holders = [f for f in mine if (f.document_id, f.page_no) == (doc_id, page_no)]
                if not any(
                    not _quote_problem(session, cache, doc_id, page_no, f.quote) for f in holders
                ):
                    bad.append(f"{name} (document {doc_id} p.{page_no} holds no quote of {ref})")
                    break
    target = f"{cfg.targets['traceability_pct']}%"
    if n == 0:
        return ScoreItem(rid, rubric, label, "no extracted lines", target, "info", "")
    ok = _pct(n - len(bad), n) >= cfg.targets["traceability_pct"]
    detail = "EXTRACTED lines that show a value: each page ref must hold the fact's quote"
    if bad:
        detail = f"FAILED: {_listed(bad)}. " + detail
    return ScoreItem(rid, rubric, label, _share(n - len(bad), n), target,
                     "pass" if ok else "fail", detail)  # fmt: skip


# --- policy and completeness ---------------------------------------------------------------


def policy_coverage_item(analysis, rules, profile) -> ScoreItem:
    rid, rubric = "policy_coverage", "Policy compliance"
    label = "Every rule evaluated; every breach or uncertainty has an exception"
    have = {r.rule_id: r for r in analysis.policy.results}
    ids = [r.id for r in rules.rules]
    problems = [f"{i} has no status" for i in ids if i not in have]
    flagged = [r for r in analysis.policy.results if r.status in ("FAIL", "MANUAL_REVIEW")]
    covered = {
        e.entity_id for _, e in analysis.exceptions
        if e.category == "policy_breach" and e.entity_type == "rule"
    }  # fmt: skip
    missing = [r.rule_id for r in flagged if r.rule_id not in covered]
    problems += [f"{i} is {have[i].status} but has no exception" for i in missing]
    done = sum(1 for i in ids if i in have)
    value = (
        f"{done}/{len(ids)} rules, {len(flagged) - len(missing)}/{len(flagged)} flagged "
        "have an exception"
    )
    detail = f"profile {getattr(profile, 'value', profile)}: all {len(ids)} rules apply"
    if problems:
        detail = f"FAILED: {_listed(problems)}. " + detail
    return ScoreItem(rid, rubric, label, value, "all rules evaluated, every flag has an exception",
                     "fail" if problems else "pass", detail)  # fmt: skip


def completeness_item(note_json: dict, omap, cfg: EvalConfig = DEFAULT_CONFIG) -> ScoreItem:
    """Sections with at least one line that is neither an IC placeholder nor an exception.
    Recommendation (the IC's, never filled by the system) is on neither side of the ratio."""
    rid, rubric, label = "completeness", "Completeness", "IC note sections populated"
    required = [s.name for s in omap.note_sections if s.name != "Recommendation"]
    by_name = {s["name"]: s for s in note_json["sections"]}
    empty = [
        name for name in required
        if not any(
            ln["tag"] != "IC" and not ln["exception"]
            for ln in by_name.get(name, {"lines": []})["lines"]
        )
    ]  # fmt: skip
    got = len(required) - len(empty)
    target = f"≥ {cfg.targets['completeness_pct']}%"
    ok = bool(required) and _pct(got, len(required)) >= cfg.targets["completeness_pct"]
    detail = "Recommendation excluded (the IC writes it)"
    if empty:
        detail = f"empty: {', '.join(empty)}. " + detail
    return ScoreItem(rid, rubric, label, _share(got, len(required)), target,
                     "pass" if ok else "fail", detail)  # fmt: skip


# --- productivity --------------------------------------------------------------------------


def productivity_pct(cfg: EvalConfig, pipeline_seconds: Decimal | float) -> Decimal:
    baseline = cfg.baseline_hours * 3600
    return ((baseline - Decimal(str(pipeline_seconds))) * 100 / baseline).quantize(
        Decimal("0.01"), ROUND_HALF_UP
    )


def _event(session: Session, case_id: int, action: str, entity_id: str) -> AuditEvent | None:
    return session.scalars(
        select(AuditEvent)
        .where(AuditEvent.case_id == case_id, AuditEvent.action == action,
               AuditEvent.entity_id == entity_id)
        .order_by(AuditEvent.id.desc())
    ).first()  # fmt: skip


def latest_version_row(session: Session, case_id: int) -> OutputVersion | None:
    return session.scalars(
        select(OutputVersion).where(OutputVersion.case_id == case_id)
        .order_by(OutputVersion.version.desc())
    ).first()  # fmt: skip


def productivity_item(session: Session, slug: str, cfg: EvalConfig) -> ScoreItem:
    rid, rubric, label = "productivity", "Productivity", "Time saved against a manual first draft"
    target = f"≥ {cfg.targets['productivity_pct']}%"
    case = _case_row(session, slug)
    run_id = latest_finished_run(session, slug)
    ov = latest_version_row(session, case.id)

    def fail(why: str) -> ScoreItem:
        return ScoreItem(rid, rubric, label, "not measured", target, "fail", why)

    if run_id is None:
        return fail("no finished extraction run")
    if ov is None:
        return fail("no rendered output version")
    extract_s = run_seconds(session, slug, run_id)
    started = _event(session, case.id, "analysis.started", ov.analysis_id)
    finished = _event(session, case.id, "analysis.finished", ov.analysis_id)
    rendered = _event(session, case.id, "output.rendered", f"{slug}/v{ov.version}")
    if extract_s is None or started is None or finished is None or rendered is None:
        return fail("an extraction, analysis or render duration is missing from the audit log")
    analysis_s = (finished.ts - started.ts).total_seconds()
    render_raw = json.loads(rendered.after_json or "{}").get("seconds")
    if render_raw is None:
        return fail("an extraction, analysis or render duration is missing from the audit log")
    render_s = float(render_raw)
    total = Decimal(str(extract_s)) + Decimal(str(analysis_s)) + Decimal(str(render_s))
    pct = productivity_pct(cfg, total)
    run_started = _event(session, case.id, "extraction.run_started", run_id)
    provider = json.loads(run_started.after_json or "{}").get("provider") if run_started else None
    detail = (
        f"pipeline {total:.1f} s = extraction {extract_s:.1f} s + analysis {analysis_s:.1f} s "
        f"+ render {render_s:.1f} s, against a manual baseline of {cfg.baseline_hours} h "
        f"(an assumption in config/eval.yaml). Timed on extraction provider "
        f"{provider or 'unknown'!r} and render provider {ov.provider!r}; a recorded-replay run "
        f"is faster than a live model run."
    )
    return ScoreItem(rid, rubric, label, f"{pct}%", target,
                     "pass" if pct >= cfg.targets["productivity_pct"] else "fail", detail)  # fmt: skip


# --- residency -----------------------------------------------------------------------------


def _string_values(obj):
    if isinstance(obj, dict):
        for v in obj.values():
            yield from _string_values(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _string_values(v)
    elif isinstance(obj, str):
        yield obj


def _amount_values(obj, not_amounts: frozenset[str]):
    """String values that could carry a crore amount: everything except the answer of an
    extraction item whose field is not a crore amount (a count, date, price or percentage)."""
    if isinstance(obj, dict):
        skip = obj.get("field_id") in not_amounts
        for k, v in obj.items():
            if not (skip and k == "value_as_written"):
                yield from _amount_values(v, not_amounts)
    elif isinstance(obj, list):
        for v in obj:
            yield from _amount_values(v, not_amounts)
    elif isinstance(obj, str):
        yield obj


def _cme_numbers(session: Session, settings: Settings, case: Case) -> set[Decimal]:
    """Every holding and limit number of the case's CME file (empty when it has none)."""
    from saakshya.analyse.cme import read_cme
    from saakshya.analyse.policy import load_case_config
    from saakshya.domain import DocType

    doc = session.scalars(
        select(Document).where(
            Document.case_id == case.id, Document.doc_type == DocType.cme_summary,
            Document.duplicate_of.is_(None),
        )
    ).first()  # fmt: skip
    if doc is None:
        return set()
    cfg = load_case_config(case_config_path(settings, case.slug))
    cme = read_cme(settings.storage_abs(doc.storage_path), issuer_label=cfg.cme_issuer_label,
                   bank_industry=cfg.bank_industry)  # fmt: skip
    nums = {
        getattr(cme, k) for k in (
            "issuer_existing_holding", "issuer_utilised", "industry_exposure_existing",
            "annual_ipo_utilised", "equity_cme_utilised",
        )
    } | set(cme.limits.values())  # fmt: skip
    return {n for n in nums if n is not None}


def _replay_leaks(
    replay_dir: Path, numbers: set[Decimal], not_amounts: frozenset[str] = frozenset()
) -> tuple[int, list[str]]:
    """Recordings holding a SYNTHETIC marker, a policy clause id, or a string equal to a CME
    holding or limit. The CME holds crore amounts only, so the answers of fields that are not
    crore amounts (`not_amounts`) are not compared with it."""
    files = sorted(replay_dir.rglob("*.json")) if replay_dir.is_dir() else []
    leaks: list[str] = []
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            leaks.append(f"{path.relative_to(replay_dir).as_posix()} (unreadable: {type(exc).__name__})")
            continue
        why: set[str] = set()
        for s in _string_values(data):
            if "SYNTHETIC" in s:
                why.add("SYNTHETIC")
            if "IP/EQ/" in s:
                why.add("IP/EQ/")
        for s in _amount_values(data, not_amounts):
            try:
                if Decimal(s.strip()) in numbers:
                    why.add("a CME holding/limit value")  # never print the number
            except ArithmeticError:
                pass
        if why:
            leaks.append(f"{path.relative_to(replay_dir).as_posix()} ({', '.join(sorted(why))})")
    return len(files), leaks


def residency_item(session: Session, slug: str, settings: Settings) -> ScoreItem:
    from saakshya.analyse.metrics import load_metrics
    from saakshya.catalog import load_field_catalog
    from saakshya.domain import Confidentiality, Unit
    from saakshya.llm import FakeProvider, ResidencyError, generate_for
    from saakshya.output_map import load_output_map
    from saakshya.pipeline.analyse_job import latest_analysis, load_analysis
    from saakshya.policy.rules import load_policy_rules
    from saakshya.render.narrative import allowed_facts

    rid, rubric = "residency", "Data governance"
    label = "Confidential data never reaches a non-local model"
    case = _case_row(session, slug)
    problems: list[str] = []
    docs = list(session.scalars(select(Document).where(Document.case_id == case.id)))

    # (a) a non-local provider is refused every non-public document
    remote = FakeProvider([], local=False)
    private = [d for d in docs if d.confidentiality != Confidentiality.public]
    for d in private:
        try:
            generate_for(remote, [d], "", "", {})
            problems.append(f"(a) document {d.id} ({d.doc_type.value}) was not refused")
        except ResidencyError:
            pass

    # (b) the public replay recordings hold nothing confidential
    cfg = settings.config_dir
    catalog = load_field_catalog(cfg / "field_catalog.yaml", cfg / "rhp_sections.yaml")
    not_amounts = frozenset(f.id for f in catalog.fields if f.unit != Unit.INR_crore)
    nfiles, leaks = _replay_leaks(settings.replay_dir, _cme_numbers(session, settings, case), not_amounts)  # fmt: skip
    problems += [f"(b) {x}" for x in leaks]

    # (c) no narrative section may be offered a CME, proposal or threshold figure
    run = latest_analysis(session, slug)
    sections = 0
    if run is None:
        problems.append("(c) no analysis to check")
    else:
        specs = load_metrics(cfg / "metrics.yaml", catalog)
        rules = load_policy_rules(cfg / "policy_rules.yaml", settings.data_dir / "cases" / slug, cfg)
        omap = load_output_map(cfg / "output_map.yaml", catalog, rules)
        analysis = load_analysis(session, run.id)
        dcm = dcm_metric_ids(specs)
        by_id = {d.id: d for d in docs}
        for sec in omap.note_sections:
            sections += 1
            for fid in allowed_facts(sec, analysis, catalog, specs, documents=by_id):
                kind, _, rest = fid.partition(":")
                if kind in ("cme", "proposal", "threshold") or (
                    kind == "metric" and rest.partition("@")[0] in dcm
                ):
                    problems.append(f"(c) section {sec.name!r} is offered {fid}")

    detail = (
        f"(a) {len(private)} non-public document(s) refused by a non-local provider; "
        f"(b) {nfiles} replay recording(s) scanned for SYNTHETIC, IP/EQ/ and this case's CME "
        f"numbers as string values; (c) {sections} note section(s) checked for DCM-derived "
        f"facts offered to a model"
    )
    if problems:
        detail = f"FAILED: {_listed(problems)}. " + detail
    return ScoreItem(rid, rubric, label, "failed" if problems else "3/3 checks", "3/3 checks",
                     "fail" if problems else "pass", detail)  # fmt: skip


# --- audit and maker-checker ---------------------------------------------------------------


def audit_item(session: Session, case_id: int) -> ScoreItem:
    rid, rubric = "audit_chain", "Usability & auditability"
    label = "Hash-chained audit log verifies"
    rep = verify_chain(session, case_id)
    if rep.ok:
        return ScoreItem(rid, rubric, label, f"ok ({rep.checked} events)", "chain intact", "pass",
                         "every event's hash and link to its predecessor recomputed")  # fmt: skip
    return ScoreItem(rid, rubric, label, f"broken at event {rep.first_bad_event_id}",
                     "chain intact", "fail", "an audit event was altered, removed or inserted")  # fmt: skip


def maker_checker_item(session: Session, case_id: int) -> ScoreItem:
    rid, rubric = "maker_checker", "Usability & auditability"
    label = "No version was approved by one of its makers"
    slug = session.scalar(select(Case.slug).where(Case.id == case_id))
    checked, bad = 0, []
    for ov in session.scalars(select(OutputVersion).where(OutputVersion.case_id == case_id)):
        approvals = list(session.scalars(
            select(OutputTransition).where(OutputTransition.output_version_id == ov.id,
                                           OutputTransition.action == "approve")
        ))  # fmt: skip
        if not approvals:
            continue
        checked += 1
        who = makers(session, ov)
        bad += [f"{t.actor} approved {slug}/v{ov.version} but is one of its makers"
                for t in approvals if t.actor in who]  # fmt: skip
    noun = "version" if checked == 1 else "versions"
    value = f"{checked} approved {noun} checked, {len(bad)} violations"
    detail = "an approver may not have rendered, overridden, dismissed or submitted the version"
    if bad:
        detail = f"FAILED: {_listed(bad)}. " + detail
    return ScoreItem(rid, rubric, label, value, "0 violations", "fail" if bad else "pass", detail)


# --- determinism ---------------------------------------------------------------------------

_ID = re.compile(r"\b\d{8}T\d{6}Z-[a-z]+(?:-\d+)?\b")
_TS = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?")
_VER = re.compile(r"\bv\d+\b")
_ROW = re.compile(r"\bexception \d+\b")  # a carried dismissal names the row it came from


def _norm(text: str) -> str:
    return _ROW.sub("exception <N>", _VER.sub("<V>", _TS.sub("<TS>", _ID.sub("<ID>", text))))


def content_fingerprint(version_dir: Path | str) -> str:
    """SHA-256 over the content of one output version: the Working's cell values (every
    sheet), the IC note's lines and the exception report's items. Analysis ids, `v<N>` tokens
    and ISO timestamps are replaced by `<ID>`, `<V>` and `<TS>` first (and "exception <n>", the
    row a carried dismissal points at, by "exception <N>"), and the exception items' own
    database ids are left out, so two renders of the same facts compare equal."""
    from openpyxl import load_workbook

    folder = Path(version_dir)
    lines: list[str] = []
    for path in sorted(folder.glob("IPO_Working_v*.xlsx")):
        wb = load_workbook(path)
        for ws in wb.worksheets:
            for row in ws.iter_rows():
                lines += [
                    _norm(f"W|{ws.title}|{c.coordinate}|{c.value}")
                    for c in row if c.value is not None
                ]  # fmt: skip
    for path in sorted(folder.glob("IC_Note_v*.json")):
        note = json.loads(path.read_text(encoding="utf-8"))
        for sec in note["sections"]:
            lines.append(_norm(f"N|{sec['name']}"))
            lines += [
                _norm("N|" + json.dumps(ln, sort_keys=True, ensure_ascii=False))
                for ln in sec["lines"]
            ]  # fmt: skip
    for path in sorted(folder.glob("Exceptions_v*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        for item in doc["items"]:
            item = {k: v for k, v in item.items() if k != "id"}
            lines.append(_norm("E|" + json.dumps(item, sort_keys=True, ensure_ascii=False)))
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _copy_case_state(settings: Settings, slug: str, dest: Path) -> Settings:
    """A scratch copy of the DB (SQLite backup API, so WAL content comes along) and of the
    case's original files under `dest`; returns settings that point at it."""
    from saakshya.db import make_engine, make_session_factory

    src_db = make_url(settings.db_url).database
    if not src_db:
        raise ValueError("the determinism check needs a file-backed SQLite database")
    if not Path(src_db).is_file():
        raise FileNotFoundError(f"database {src_db} does not exist")
    storage = dest / "storage"
    storage.mkdir(parents=True)
    db_path = storage / "saakshya.db"
    src, dst = sqlite3.connect(src_db), sqlite3.connect(db_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    scratch = settings.model_copy(
        update={"storage_dir": storage, "db_url": f"sqlite:///{db_path.as_posix()}"}
    )
    engine = make_engine(scratch.db_url)
    try:
        with make_session_factory(engine)() as session:
            case = _case_row(session, slug)
            for d in session.scalars(select(Document).where(Document.case_id == case.id)):
                src_file = settings.storage_abs(d.storage_path)
                if src_file.is_file():
                    target = scratch.storage_abs(d.storage_path)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_file, target)
    finally:
        engine.dispose()
    return scratch


def determinism_item(settings: Settings, slug: str) -> ScoreItem:
    """Extract (replay) -> analyse (the case's latest bid) -> render (replay) twice on a
    scratch copy and compare the two versions' content fingerprints. The real DB and storage
    are only read."""
    from saakshya.db import make_engine, make_session_factory
    from saakshya.pipeline.analyse_job import latest_analysis, run_analysis
    from saakshya.pipeline.extract_job import run_extraction
    from saakshya.pipeline.render_job import render_outputs

    rid, rubric = "determinism", "Demo reliability"
    label = "Two replay runs produce the same content"
    prints: list[str] = []
    try:
        with tempfile.TemporaryDirectory(prefix="saakshya-determinism-") as tmp:
            scratch = _copy_case_state(settings, slug, Path(tmp))
            engine = make_engine(scratch.db_url)
            try:
                factory = make_session_factory(engine)
                with factory() as session:
                    latest = latest_analysis(session, slug)
                    bid = Decimal(latest.bid_amount) if latest and latest.bid_amount else None
                for _ in range(2):
                    with factory() as session:
                        rep = run_extraction(session, scratch, slug, "replay")
                        run_analysis(session, slug, extraction_run=rep.run_id, bid=bid,
                                     actor="eval", settings=scratch)  # fmt: skip
                        row = render_outputs(session, slug, provider_name="replay",
                                             actor="eval", settings=scratch)  # fmt: skip
                        version = row.version
                    folder = scratch.storage_dir / "outputs" / slug / f"v{version}"
                    prints.append(content_fingerprint(folder))
            finally:
                engine.dispose()
    except Exception as exc:  # noqa: BLE001 - a crashed replay is a failed check, not a crashed scorecard
        return ScoreItem(rid, rubric, label, "run failed", "identical", "fail",
                         f"{type(exc).__name__}: {exc}")  # fmt: skip
    same = prints[0] == prints[1]
    detail = (
        "extract (replay), analyse and render (replay) run twice on a scratch copy of the DB and "
        "originals; Working cells, note lines and exception items hashed with analysis ids, "
        f"version tokens and timestamps masked. fingerprint {prints[0][:12]}"
        + ("" if same else f" vs {prints[1][:12]}")
    )
    return ScoreItem(rid, rubric, label, "identical" if same else "DIFFERENT", "identical",
                     "pass" if same else "fail", detail)  # fmt: skip
