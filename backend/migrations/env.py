"""Alembic environment. Uses the app's config for the DB URL unless one was set programmatically."""

from alembic import context
from sqlalchemy import engine_from_config, pool

from ia.core.config import load_config
from ia.core.models import Base

config = context.config
if not config.get_main_option("sqlalchemy.url"):
    cfg = load_config()
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    config.set_main_option("sqlalchemy.url", cfg.db_url)

target_metadata = Base.metadata


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        # render_as_batch lets future migrations ALTER tables on SQLite.
        context.configure(
            connection=connection, target_metadata=target_metadata, render_as_batch=True
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
