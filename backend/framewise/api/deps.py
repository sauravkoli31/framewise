from functools import lru_cache
from sqlalchemy.engine import Engine
from framewise.config import get_settings
from framewise.db.session import make_engine


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Process-wide singleton engine for the data-volume DB.

    Cached so the api process reuses one engine. Tests that point at a temp
    data dir must call ``get_engine.cache_clear()`` after setting the env var.
    """
    s = get_settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    return make_engine(f"sqlite:///{s.data_dir}/framewise.db")
