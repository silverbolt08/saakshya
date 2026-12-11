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
from saakshya.index.page_index import PageIndex
from saakshya.llm import make_provider
from saakshya.models import AnalysisRun, Case, Document
from saakshya.output_map import load_output_map
from saakshya.pipeline.analyse_job import load_analysis
from saakshya.policy.rules import load_policy_rules
from saakshya.render.narrative import draft_narrative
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
    provider = None if args.provider == "none" else make_provider(settings, args.provider)
    engine = make_engine(settings.db_url)
    with make_session_factory(engine)() as session:
        case = session.scalar(select(Case).where(Case.slug == args.slug))
        run = session.scalars(
            select(AnalysisRun).where(AnalysisRun.case_id == case.id).order_by(AnalysisRun.created_at.desc())
        ).first()
        analysis = load_analysis(session, run.id)
        rhp = session.scalars(
            select(Document).where(Document.case_id == case.id, Document.doc_type == "rhp")
        ).first()
        index = PageIndex.build(session, case.id)
        for sec in omap.note_sections:
            if not sec.narrative_topics:
                continue
            r = draft_narrative(
                sec, analysis, rhp, index, provider, session=session, catalog=catalog, specs=specs
            )
            print(f"== {sec.name}: {r.status} attempts={r.attempts}")
            for why in r.rejections:
                print(f"   rejected: {why}")
            for s in r.sentences:
                print(f"   - {s.text.splitlines()[0]}  {s.fact_ids[:4]} p{s.source_pages}")
            sys.stdout.flush()
    engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
