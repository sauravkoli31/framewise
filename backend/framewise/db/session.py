from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool


def _apply_pragmas(dbapi_conn, read_only: bool) -> None:
    cur = dbapi_conn.cursor()
    try:
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA foreign_keys=ON")
        if read_only:
            cur.execute("PRAGMA query_only=ON")
    finally:
        cur.close()


def make_engine(url: str, *, read_only: bool = False) -> Engine:
    backend = make_url(url).get_backend_name()

    if backend == "sqlite":
        eng = create_engine(url, future=True,
                            connect_args={"check_same_thread": False})

        @event.listens_for(eng, "connect")
        def _on_connect(dbapi_conn, _record):  # noqa: ANN001
            _apply_pragmas(dbapi_conn, read_only)

        return eng

    # PostgreSQL (and any other server DB): connection pool, no SQLite PRAGMAs.
    # `read_only` is SQLite-only (query_only PRAGMA); server DBs need no such flag
    # here — the only read_only caller (diagnostics) issues SELECTs exclusively.
    return create_engine(
        url, future=True, poolclass=QueuePool,
        pool_size=5, max_overflow=5, pool_pre_ping=True, pool_recycle=1800,
    )


def make_session_factory(engine: Engine) -> sessionmaker:
    return sessionmaker(bind=engine, future=True, expire_on_commit=False)
