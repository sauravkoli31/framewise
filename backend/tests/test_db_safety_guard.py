"""The conftest DB-safety guard must keep the suite off any non-test database.

`backend/.env` points FRAMEWISE_DATABASE_URL at the live Postgres `framewise`
DB; `pytest_configure` (in conftest) redirects the session to a throwaway
SQLite when the effective URL is not a test DB. These tests verify both the
predicate and that the redirect actually took effect for this session."""
import pytest

from conftest import _db_name, _is_safe_test_db


@pytest.mark.parametrize(
    "url,safe",
    [
        ("postgresql+psycopg://u:p@h:5432/framewise", False),  # the live DB
        ("postgresql+psycopg://u:p@h:5432/framewise_test", True),
        ("postgresql://u@h/myapp_test", True),
        ("postgresql://u@h/framewise?sslmode=require", False),
        ("sqlite:////tmp/x.db", True),
        ("sqlite:///:memory:", True),
        ("", True),
    ],
)
def test_is_safe_test_db(url, safe):
    assert _is_safe_test_db(url) is safe


def test_db_name_strips_query():
    assert _db_name("postgresql://u@h/framewise?sslmode=require") == "framewise"


def test_guard_redirected_session_off_live_db():
    """Whatever .env says, the effective DB the app resolves during the test
    session must be a safe throwaway (the guard ran in pytest_configure)."""
    from framewise.config import get_settings

    effective = get_settings().database_url or ""
    assert _is_safe_test_db(effective), (
        f"DB-safety guard failed: effective test DB is {effective!r}"
    )
