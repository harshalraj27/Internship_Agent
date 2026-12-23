"""Test fixtures: every test gets its own temp data dir + migrated SQLite DB and no API keys.

Strings in these tests labelled SYNTHETIC are minimal unit-test inputs, not fixtures of
real job descriptions (real, owner-approved JDs live in tests/fixtures/).
"""

from __future__ import annotations

import shutil
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from ia.core.config import Config, ProviderConfig, load_config
from ia.core.db import get_engine, session_scope, upgrade_to_head

KEY_VARS = (
    "GROQ_API_KEY",
    "GEMINI_API_KEY",
    "IA_OWNER_ADDRESS",
    "IA_TEST_SENDER",
    "GITHUB_TOKEN",
    "GH_TOKEN",
)


@pytest.fixture(scope="session")
def migrated_db(tmp_path_factory) -> Path:
    """One database taken through every migration. Each test gets its own copy, which is much
    faster than migrating again."""
    folder = tmp_path_factory.mktemp("migrated")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("IA_DATA_DIR", str(folder))
        mp.setenv("IA_ENV_FILE", str(folder / "no.env"))
        c = load_config()
    upgrade_to_head(c)
    src, dst = sqlite3.connect(c.db_path), sqlite3.connect(folder / "copy.db")
    src.backup(dst)  # includes what is still in the write-ahead log
    src.close()
    dst.close()
    return folder / "copy.db"


@pytest.fixture
def cfg(tmp_path, monkeypatch, migrated_db) -> Iterator[Config]:
    for var in KEY_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("IA_DATA_DIR", str(tmp_path / "data dir with space"))
    monkeypatch.setenv("IA_ENV_FILE", str(tmp_path / "no.env"))
    c = load_config()
    # Fixed test providers so tests don't depend on the owner's settings.toml.
    c.free_api.providers = [
        ProviderConfig(
            name="groq",
            base_url="https://groq.test/v1",
            key_env="GROQ_API_KEY",
            model="g-model",
            requests_per_minute=6000,
        ),
        ProviderConfig(
            name="gemini",
            base_url="https://gemini.test/v1",
            key_env="GEMINI_API_KEY",
            model="m-model",
            requests_per_minute=6000,
        ),
    ]
    c.data_dir.mkdir(parents=True)
    shutil.copyfile(migrated_db, c.db_path)
    yield c
    get_engine(c).dispose()  # an open connection keeps Windows from deleting the file


@pytest.fixture(autouse=True)
def _fresh_rate_limiter() -> Iterator[None]:
    """Spacing and 429 cool-downs are per-process state; no test may inherit another's."""
    from ia.core.ai import free_api

    free_api._last_call.clear()
    free_api._cooldown_until.clear()
    yield
    free_api._cooldown_until.clear()


@pytest.fixture
def session(cfg) -> Iterator[Session]:
    with session_scope(cfg) as s:
        yield s


FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# Real, owner-approved public JDs (see tests/fixtures/README.md).
JD_001 = load_fixture("jd_public_001.txt")  # MongoDB SWE Intern 2027, US
JD_002 = load_fixture("jd_public_002.txt")  # Cloudflare SWE Intern 2027, Lisbon
