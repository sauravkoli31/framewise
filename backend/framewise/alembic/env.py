from logging.config import fileConfig
from alembic import context
from sqlalchemy import engine_from_config, pool
from framewise.db.models import Base

config = context.config

# allow `alembic -x url=sqlite:///... upgrade head` to override the URL
x = context.get_x_argument(as_dictionary=True)
if "url" in x:
    config.set_main_option("sqlalchemy.url", x["url"])

if config.config_file_name:
    fileConfig(config.config_file_name)
target_metadata = Base.metadata


def run_migrations_offline():
    context.configure(url=config.get_main_option("sqlalchemy.url"),
                      target_metadata=target_metadata, render_as_batch=True,
                      literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = engine_from_config(config.get_section(config.config_ini_section),
                                     prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata,
                          render_as_batch=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
