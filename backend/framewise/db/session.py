from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

def make_engine(url: str, *, read_only: bool = False) -> Engine:
    del read_only  # retained for the diagnostics call-site API
    if make_url(url).drivername != "postgresql+psycopg":
        raise ValueError("Framewise requires a PostgreSQL psycopg database URL")
    return create_engine(
        url, future=True, poolclass=QueuePool,
        pool_size=5, max_overflow=5, pool_pre_ping=True, pool_recycle=1800,
    )


def make_session_factory(engine: Engine) -> sessionmaker:
    return sessionmaker(bind=engine, future=True, expire_on_commit=False)
