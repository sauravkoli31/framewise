from framewise.config import Settings


def test_database_url_defaults_to_sqlite_under_data_dir(monkeypatch, tmp_path):
    monkeypatch.delenv("FRAMEWISE_DATABASE_URL", raising=False)
    s = Settings(data_dir=tmp_path)
    assert s.database_url == f"sqlite:///{tmp_path}/framewise.db"


def test_database_url_env_override_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", "postgresql+psycopg://u:p@h:5432/db")
    s = Settings(data_dir=tmp_path)
    assert s.database_url == "postgresql+psycopg://u:p@h:5432/db"
