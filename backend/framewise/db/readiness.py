from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

EXPECTED_REVISION = "20260903_review_perf"
REQUIRED_EXTENSIONS = frozenset({"vector", "pg_trgm"})


class DatabaseNotReady(RuntimeError):
    """Raised when the configured database cannot safely serve Framewise."""


def check_database_readiness(engine: Engine) -> None:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            extensions = set(
                connection.execute(
                    text(
                        "SELECT extname FROM pg_extension "
                        "WHERE extname IN ('vector', 'pg_trgm')"
                    )
                ).scalars()
            )
            revision_table = connection.execute(
                text("SELECT to_regclass('alembic_version')")
            ).scalar_one_or_none()
            revision = (
                connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one_or_none()
                if revision_table is not None
                else None
            )
    except SQLAlchemyError as exc:
        raise DatabaseNotReady(f"database readiness query failed: {exc}") from exc

    missing = REQUIRED_EXTENSIONS - extensions
    if missing:
        raise DatabaseNotReady(
            f"database extensions missing: {', '.join(sorted(missing))}"
        )
    if revision != EXPECTED_REVISION:
        raise DatabaseNotReady(
            f"database revision {revision!r} is not {EXPECTED_REVISION!r}"
        )
