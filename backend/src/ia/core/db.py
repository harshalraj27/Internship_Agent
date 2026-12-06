"""SQLite engine, sessions, and Alembic helpers.

Every connection gets: WAL journal (CLI and API can read/write concurrently),
foreign keys ON (SQLite defaults to OFF), and a busy timeout instead of instant
'database is locked' errors.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from ia.core.config import Config

BACKEND_DIR = Path(__file__).resolve().parents[3]  # .../backend
MIGRATIONS_DIR = BACKEND_DIR / "migrations"


@lru_cache(maxsize=8)
def _engine_for(url: str) -> Engine:
    engine = create_engine(url)

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn, _record):  # noqa: ANN001
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

    return engine


def get_engine(cfg: Config) -> Engine:
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    return _engine_for(cfg.db_url)


@contextmanager
def session_scope(cfg: Config) -> Iterator[Session]:
    """Commit on success, roll back on error."""
    session = sessionmaker(get_engine(cfg), expire_on_commit=False)()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def alembic_config(cfg: Config) -> AlembicConfig:
    ac = AlembicConfig()
    ac.set_main_option("script_location", str(MIGRATIONS_DIR))
    ac.set_main_option("sqlalchemy.url", cfg.db_url)
    return ac


def upgrade_to_head(cfg: Config) -> None:
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    command.upgrade(alembic_config(cfg), "head")


def migration_status(cfg: Config) -> tuple[str | None, str | None]:
    """Return (current_revision, head_revision). current is None if the DB is empty/missing."""
    head = ScriptDirectory.from_config(alembic_config(cfg)).get_current_head()
    if not cfg.db_path.exists():
        return None, head
    with get_engine(cfg).connect() as conn:
        current = MigrationContext.configure(conn).get_current_revision()
    return current, head
