"""Where a case's analysis settings live, and the bank files shared by UI-made cases.

Seeded cases keep `analysis.yaml` in `data/cases/<slug>/` (committed). A case created from the
New IPO page has no data folder, so its settings are written to `storage/cases/<slug>/`.
"""

from pathlib import Path

import yaml

from saakshya.analyse.policy import CaseAnalysisConfig
from saakshya.settings import Settings

BANK_POLICY = "bank/investment_policy_scanned.pdf"  # relative to settings.data_dir


def case_storage_dir(settings: Settings, slug: str) -> Path:
    return settings.storage_dir / "cases" / slug


def case_config_path(settings: Settings, slug: str) -> Path:
    data = settings.data_dir / "cases" / slug / "analysis.yaml"
    if data.is_file():
        return data
    return case_storage_dir(settings, slug) / "analysis.yaml"


def write_case_config(settings: Settings, slug: str, cfg: CaseAnalysisConfig) -> Path:
    path = case_storage_dir(settings, slug) / "analysis.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(cfg.model_dump(), sort_keys=False, allow_unicode=True),
                    encoding="utf-8")  # fmt: skip
    return path
