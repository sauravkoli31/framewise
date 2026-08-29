from logging.config import fileConfig
from alembic import context
from sqlalchemy import engine_from_config, pool
from framewise.db.models import Base
from framewise.config import get_settings

config = context.config

# URL precedence: `-x url=...` (tests/CLI override) > FRAMEWISE_DATABASE_URL.
# Percent signs are doubled for ConfigParser interpolation; SQLAlchemy receives
# the original URL when Alembic reads the option back.
x = context.get_x_argument(as_dictionary=True)
if "url" in x:
    database_url = x["url"]
elif "database_url" in config.attributes:
    database_url = config.attributes["database_url"]
else:
    database_url = get_settings().database_url
config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))

if config.config_file_name:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata


def run_migrations_offline():
    url = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata,
                      literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    external_connection = config.attributes.get("connection")
    if external_connection is not None:
        context.configure(connection=external_connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
        return

    connectable = engine_from_config(config.get_section(config.config_ini_section),
                                     prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
