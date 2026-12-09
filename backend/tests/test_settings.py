def test_settings_paths_derive_from_repo_root(tmp_path, monkeypatch):
    monkeypatch.setenv("PRAMAAN_REPO_ROOT", str(tmp_path))
    from pramaan.settings import Settings
    s = Settings()
    assert s.config_dir == tmp_path / "config"
    assert s.storage_dir == tmp_path / "storage"
    assert s.db_url == f"sqlite:///{(tmp_path / 'storage' / 'pramaan.db').as_posix()}"
