"""Draft the IC Note narrative for every section that has topics (Task 8 recording harness).

    python scripts/draft_narratives.py tonbo --provider ollama --record
    python scripts/draft_narratives.py tonbo --provider replay

Uses the latest analysis of the case and prints one block per section: status, attempts,
rejection reasons and the accepted sentences. It writes nothing but replay fixtures.
"""

import argparse
import sys

from sqlalchemy import select

from saakshya.analyse.metrics import load_metrics
from saakshya.catalog import load_field_catalog
from saakshya.db import make_engine, make_session_factory
from saakshya.models import AnalysisRun, Case
from saakshya.output_map import load_output_map
from saakshya.pipeline.analyse_job import load_analysis
from saakshya.pipeline.render_job import draft_all_narratives
from saakshya.policy.rules import load_policy_rules
from saakshya.settings import get_settings


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("slug")
    ap.add_argument("--provider", default="ollama")
    ap.add_argument("--record", action="store_true")
    args = ap.parse_args()
    settings = get_settings()
    if args.record:
        settings = settings.model_copy(update={"replay_mode": "record"})
    cfg = settings.config_dir
    catalog = load_field_catalog(cfg / "field_catalog.yaml", cfg / "rhp_sections.yaml")
    specs = load_metrics(cfg / "metrics.yaml", catalog)
    rules = load_policy_rules(cfg / "policy_rules.yaml", settings.data_dir / "cases" / args.slug, cfg)
    omap = load_output_map(cfg / "output_map.yaml", catalog, rules)
    engine = make_engine(settings.db_url)
    with make_session_factory(engine)() as session:
        case = session.scalar(select(Case).where(Case.slug == args.slug))
        run = session.scalars(
            select(AnalysisRun).where(AnalysisRun.case_id == case.id).order_by(AnalysisRun.created_at.desc())
        ).first()
        analysis = load_analysis(session, run.id)
        results = draft_all_narratives(
            session, settings, case, analysis, omap, catalog, specs, args.provider
        )
        for name, r in results.items():
            print(f"== {name}: {r.status} attempts={r.attempts}")
            for why in r.rejections:
                print(f"   rejected: {why}")
            for s in r.sentences:
                print(f"   - {s.text.splitlines()[0]}  {s.fact_ids} p{s.source_pages}")
        sys.stdout.flush()
    engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
