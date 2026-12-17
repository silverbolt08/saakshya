"""`saakshya eval all`: the rubric scorecard over every seeded case.

`build_scorecard` runs the checks of `saakshya.eval.checks` for each case and returns plain
data; `write_scorecard` stores it as `scorecard.json` (served by `GET /eval/scorecard`) and
`scorecard.md` (one table per case). A check that crashes becomes a failed item, so one broken
case never hides the others.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.db import iso_utc, make_engine, make_session_factory, utc_now
from saakshya.eval import checks as c
from saakshya.eval.extraction import score_extraction
from saakshya.groundtruth import load_ground_truth
from saakshya.models import Case
from saakshya.settings import Settings

SCORECARD_JSON = "scorecard.json"
SCORECARD_MD = "scorecard.md"
UNVERIFIED_BANNER = (
    "UNVERIFIED GOLD: the answer key has not been hand-checked, so the extraction rows are "
    "provisional and are not held against their target."
)


def discover_cases(settings: Settings, *, include_ungolded: bool = False) -> list[str]:
    """Slugs under data/cases/ that have a ground_truth.yaml and are seeded in the DB; with
    `include_ungolded`, also every other case in the DB (UI-made cases have no answer key)."""
    root = settings.data_dir / "cases"
    candidates = sorted(
        p.name for p in root.iterdir() if p.is_dir() and (p / "ground_truth.yaml").is_file()
    ) if root.is_dir() else []  # fmt: skip
    if not candidates and not include_ungolded:
        return []
    engine = make_engine(settings.db_url)
    try:
        with make_session_factory(engine)() as session:
            seeded = set(session.scalars(select(Case.slug)))
    finally:
        engine.dispose()
    golded = [s for s in candidates if s in seeded]
    if not include_ungolded:
        return golded
    return golded + sorted(seeded - set(golded))


def _guard(rid: str, rubric: str, label: str, fn: Callable[[], c.ScoreItem]) -> c.ScoreItem:
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - report the crash as a failed item
        return c.ScoreItem(rid, rubric, label, "check crashed", "runs", "fail",
                           f"{type(exc).__name__}: {exc}")  # fmt: skip


def _case_items(
    session: Session, settings: Settings, slug: str, cfg: c.EvalConfig, determinism: bool
) -> tuple[bool, list[c.ScoreItem]]:
    from saakshya.catalog import load_field_catalog
    from saakshya.output_map import load_output_map
    from saakshya.pipeline.analyse_job import latest_analysis, load_analysis
    from saakshya.policy.rules import load_policy_rules

    case = session.scalar(select(Case).where(Case.slug == slug))
    if case is None:
        raise ValueError(f"unknown case {slug!r}")
    case_dir = settings.data_dir / "cases" / slug
    gold_path = case_dir / "ground_truth.yaml"
    gold = load_ground_truth(gold_path, slug) if gold_path.is_file() else None
    verified = gold is not None and bool(gold.entries) and len(gold.scorable()) == len(gold.entries)
    items: list[c.ScoreItem] = []

    # extraction and gate calibration share one scoring run
    if gold is None:
        note = "this case was created from the New IPO page; nobody has written its answer key"
        items += [
            c.ScoreItem("extraction", "Extraction accuracy", "Extraction accuracy",
                        "no answer key", "-", "info", note),
            c.ScoreItem("gate_calibration", "Extraction accuracy",
                        "Gate calibration (usable values correct)", "no answer key", "-", "info", note),
        ]  # fmt: skip
    else:
        try:
            score = score_extraction(session, slug, None, gold, include_unverified=not verified)
        except ValueError as exc:
            for rid, label in (("extraction", "Extraction accuracy"),
                               ("gate_calibration", "Gate calibration (usable values correct)")):  # fmt: skip
                items.append(c.ScoreItem(rid, "Extraction accuracy", label, "not scored", "-", "fail", str(exc)))
        else:
            items.append(c.extraction_item(score, verified=verified, cfg=cfg))
            items.append(c.gate_calibration_item(session, slug, gold, score=score))

    # everything below reads the latest analysis and the latest rendered version
    run = latest_analysis(session, slug)
    ov = c.latest_version_row(session, case.id)
    folder = None if ov is None else settings.storage_dir / "outputs" / slug / f"v{ov.version}"
    manifest = note = analysis = rules = omap = None
    load_problem = None
    try:
        if run is None:
            raise ValueError("no analysis; run saakshya analyse")
        if folder is None:
            raise ValueError("no rendered output; run saakshya render")
        analysis = load_analysis(session, run.id)
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        note = json.loads((folder / f"IC_Note_v{ov.version}.json").read_text(encoding="utf-8"))
        cf = settings.config_dir
        catalog = load_field_catalog(cf / "field_catalog.yaml", cf / "rhp_sections.yaml")
        rules = load_policy_rules(cf / "policy_rules.yaml", case_dir, cf)
        omap = load_output_map(cf / "output_map.yaml", catalog, rules)
    except (ValueError, OSError, KeyError) as exc:
        load_problem = str(exc)

    def need(rid, rubric, label, fn):
        if load_problem is not None:
            return c.ScoreItem(rid, rubric, label, "not measured", "-", "fail", load_problem)
        return _guard(rid, rubric, label, fn)

    items += [
        need("recalc", "Numerical accuracy", "Working recalculation mismatches",
             lambda: c.recalc_item(manifest, cfg)),
        need("cross_checks", "Numerical accuracy", "Metrics agree with the prospectus's own figure",
             lambda: c.cross_check_item(analysis)),
        need("citation_validity", "Traceability", "Cited quotes found on their page",
             lambda: c.citation_item(session, analysis, cfg)),
        need("traceability", "Traceability", "IC note lines trace to a page with the quote",
             lambda: c.traceability_item(note, session, cfg)),
        need("policy_coverage", "Policy compliance", "Every rule evaluated; every flag has an exception",
             lambda: c.policy_coverage_item(analysis, rules, case.issue_profile)),
        need("completeness", "Completeness", "IC note sections populated",
             lambda: c.completeness_item(note, omap, cfg)),
        _guard("productivity", "Productivity", "Time saved against a manual first draft",
               lambda: c.productivity_item(session, slug, cfg)),
        _guard("residency", "Data governance", "Confidential data never reaches a non-local model",
               lambda: c.residency_item(session, slug, settings)),
        _guard("audit_chain", "Usability & auditability", "Hash-chained audit log verifies",
               lambda: c.audit_item(session, case.id)),
        _guard("maker_checker", "Usability & auditability", "No version was approved by one of its makers",
               lambda: c.maker_checker_item(session, case.id)),
    ]  # fmt: skip
    if determinism:
        items.append(_guard("determinism", "Demo reliability", "Two replay runs produce the same content",
                            lambda: c.determinism_item(settings, slug)))  # fmt: skip
    return verified, items


def build_scorecard(
    session: Session, settings: Settings, slugs: list[str], *, determinism: bool = True
) -> dict:
    cfg_path = settings.config_dir / "eval.yaml"
    cfg = c.load_eval_config(cfg_path) if cfg_path.is_file() else c.DEFAULT_CONFIG
    card: dict = {"generated_at": iso_utc(utc_now()), "gold_verified": {}, "cases": {}}
    for slug in slugs:
        verified, items = _case_items(session, settings, slug, cfg, determinism)
        card["gold_verified"][slug] = verified
        card["cases"][slug] = {"items": [asdict(i) for i in items]}
    return card


def failed_items(card: dict) -> list[tuple[str, str]]:
    """(case, item id) of every failed item."""
    return [
        (slug, it["id"])
        for slug, body in card["cases"].items()
        for it in body["items"] if it["status"] == "fail"
    ]  # fmt: skip


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def scorecard_markdown(card: dict) -> str:
    out = ["# Saakshya evaluation scorecard", "", f"Generated {card['generated_at']}.", ""]
    marks = {"pass": "PASS", "fail": "FAIL", "info": "INFO"}
    for slug, body in card["cases"].items():
        out += [f"## Case: {slug}", ""]
        if not card["gold_verified"].get(slug):
            out += [f"> {UNVERIFIED_BANNER}", ""]
        out += ["| Rubric | Item | Value | Target | Status |", "|---|---|---|---|---|"]
        for it in body["items"]:
            out.append(
                f"| {_cell(it['rubric'])} | {_cell(it['label'])} | {_cell(it['value'])} | "
                f"{_cell(it['target'])} | {marks[it['status']]} |"
            )
        out += ["", "Details:", ""]
        out += [f"- **{_cell(it['label'])}**: {_cell(it['detail'])}" for it in body["items"]]
        out.append("")
    return "\n".join(out)


def write_scorecard(card: dict, out_dir: Path | str) -> tuple[Path, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    jpath, mpath = out / SCORECARD_JSON, out / SCORECARD_MD
    jpath.write_text(json.dumps(card, indent=2, ensure_ascii=False), encoding="utf-8")
    mpath.write_text(scorecard_markdown(card), encoding="utf-8")
    return jpath, mpath
