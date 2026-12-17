from saakshya.analyse.policy import CaseAnalysisConfig, load_case_config
from saakshya.case_config import BANK_POLICY, case_config_path, write_case_config


def test_data_dir_config_wins(settings):
    d = settings.data_dir / "cases" / "x"
    d.mkdir(parents=True)
    (d / "analysis.yaml").write_text(
        "cme_issuer_label: X\nbank_industry: Energy\noffer_structure: fresh_only\n", encoding="utf-8"
    )
    assert case_config_path(settings, "x") == d / "analysis.yaml"


def test_storage_config_used_when_no_data_dir(settings):
    cfg = CaseAnalysisConfig(
        cme_issuer_label="Acme", bank_industry="Energy", offer_structure="fresh_only"
    )
    p = write_case_config(settings, "acme", cfg)
    assert p == settings.storage_dir / "cases" / "acme" / "analysis.yaml"
    assert case_config_path(settings, "acme") == p
    assert load_case_config(p) == cfg


def test_bank_policy_is_committed():
    from saakshya.settings import Settings

    s = Settings(_env_file=None, gemini_api_key=None, jwt_secret=None, dev=True)
    assert (s.data_dir / BANK_POLICY).is_file()
