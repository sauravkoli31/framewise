import pytest
from pydantic import ValidationError

from framewise.config import Settings


def test_database_url_is_required(monkeypatch):
    monkeypatch.delenv("FRAMEWISE_DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="FRAMEWISE_DATABASE_URL"):
        Settings(_env_file=None)


def test_database_url_env_override_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", "postgresql+psycopg://u:p@h:5432/db")
    s = Settings(data_dir=tmp_path)
    assert s.database_url == "postgresql+psycopg://u:p@h:5432/db"


def test_database_url_rejects_other_dialects(monkeypatch):
    monkeypatch.setenv("FRAMEWISE_DATABASE_URL", "mysql://u:p@h/db")
    with pytest.raises(ValidationError, match=r"postgresql\+psycopg"):
        Settings(_env_file=None)
