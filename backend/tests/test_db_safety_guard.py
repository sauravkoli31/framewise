import pytest

from conftest import _is_safe_test_db


@pytest.mark.parametrize(
    "url,safe",
    [
        ("postgresql+psycopg://u:p@h:5432/framewise", False),
        ("postgresql+psycopg://u:p@h:5432/framewise_test", True),
        ("postgresql://u:p@h:5432/framewise_test", False),
        ("mysql://u:p@h:5432/framewise_test", False),
        ("", False),
    ],
)
def test_only_psycopg_test_database_urls_are_safe(url, safe):
    assert _is_safe_test_db(url) is safe


def test_each_test_runs_in_an_isolated_schema(test_schema_url):
    from sqlalchemy import text

    from framewise.db.session import make_engine

    engine = make_engine(test_schema_url)
    with engine.connect() as connection:
        schema = connection.execute(text("SELECT current_schema()"))
        assert schema.scalar_one().startswith("fw_test_")


def test_required_extensions_are_available(test_schema_url):
    from sqlalchemy import text

    from framewise.db.session import make_engine

    engine = make_engine(test_schema_url)
    with engine.connect() as connection:
        names = set(
            connection.execute(
                text("SELECT extname FROM pg_extension WHERE extname IN ('vector', 'pg_trgm')")
            ).scalars()
        )
    assert names == {"vector", "pg_trgm"}
