def test_settings_paths_derive_from_repo_root(tmp_path, monkeypatch):
    monkeypatch.setenv("SAAKSHYA_REPO_ROOT", str(tmp_path))
    from saakshya.settings import Settings
    s = Settings()
    assert s.config_dir == tmp_path / "config"
    assert s.storage_dir == tmp_path / "storage"
    assert s.db_url == f"sqlite:///{(tmp_path / 'storage' / 'saakshya.db').as_posix()}"


def test_settings_tessdata_and_gemini_key(tmp_path, monkeypatch):
    from saakshya.settings import Settings

    monkeypatch.setenv("SAAKSHYA_REPO_ROOT", str(tmp_path))
    monkeypatch.setenv("SAAKSHYA_TESSDATA_DIR", str(tmp_path / "td"))
    monkeypatch.setenv("GEMINI_API_KEY", "k1")
    s = Settings(_env_file=None)
    assert s.tessdata_dir == tmp_path / "td"
    assert s.gemini_api_key.get_secret_value() == "k1"
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.setenv("SAAKSHYA_GEMINI_API_KEY", "k2")
    assert Settings(_env_file=None).gemini_api_key.get_secret_value() == "k2"
    monkeypatch.delenv("SAAKSHYA_GEMINI_API_KEY")
    assert Settings(_env_file=None).gemini_api_key is None


def test_settings_reads_gemini_key_from_env_file(tmp_path, monkeypatch):
    from saakshya.settings import Settings

    monkeypatch.setenv("SAAKSHYA_REPO_ROOT", str(tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("SAAKSHYA_GEMINI_API_KEY", raising=False)
    f = tmp_path / ".env"
    f.write_text("GEMINI_API_KEY=from-file\n", encoding="utf-8")
    assert Settings(_env_file=f).gemini_api_key.get_secret_value() == "from-file"


def test_gemini_key_is_secret_and_not_in_repr(tmp_path, monkeypatch):
    from pydantic import SecretStr

    from saakshya.settings import Settings

    monkeypatch.setenv("SAAKSHYA_REPO_ROOT", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "topsecret")
    s = Settings(_env_file=None)
    assert isinstance(s.gemini_api_key, SecretStr)
    assert s.gemini_api_key.get_secret_value() == "topsecret"
    assert "topsecret" not in repr(s) and "topsecret" not in str(s)


def test_settings_fixture_never_sees_a_key(settings, monkeypatch):
    # conftest pins gemini_api_key=None and ignores .env even if the environment has a key
    assert settings.gemini_api_key is None
