from logging.config import fileConfig
from alembic import context
from sqlalchemy import engine_from_config, pool
from framewise.db.models import Base
from framewise.config import get_settings

config = context.config

# URL precedence: `-x url=...` (tests/CLI override) > FRAMEWISE_DATABASE_URL
# (settings, else data-dir SQLite). We ALWAYS override alembic.ini's hardcoded
# sqlalchemy.url so `alembic upgrade head` migrates the configured database.
x = context.get_x_argument(as_dictionary=True)
if "url" in x:
    config.set_main_option("sqlalchemy.url", x["url"])
else:
    config.set_main_option("sqlalchemy.url", get_settings().database_url)

if config.config_file_name:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata


def _is_sqlite(url: str | None) -> bool:
    return bool(url) and url.lower().startswith("sqlite")


def run_migrations_offline():
    url = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata,
                      render_as_batch=_is_sqlite(url), literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = engine_from_config(config.get_section(config.config_ini_section),
                                     prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          render_as_batch=connection.dialect.name == "sqlite")
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
