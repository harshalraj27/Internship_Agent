"""Test fixtures: every test gets its own temp data dir + migrated SQLite DB and no API keys.

Strings in these tests labelled SYNTHETIC are minimal unit-test inputs, not fixtures of
real job descriptions (real, owner-approved JDs live in tests/fixtures/).
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from sqlalchemy.orm import Session

from ia.core.config import Config, ProviderConfig, load_config
from ia.core.db import session_scope, upgrade_to_head

KEY_VARS = ("GROQ_API_KEY", "GEMINI_API_KEY", "IA_OWNER_ADDRESS", "IA_TEST_SENDER")


@pytest.fixture
def cfg(tmp_path, monkeypatch) -> Config:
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
    upgrade_to_head(c)
    return c


@pytest.fixture
def session(cfg) -> Iterator[Session]:
    with session_scope(cfg) as s:
        yield s


# SYNTHETIC unit-test JD (not a real posting).
SYNTHETIC_JD = """Software Engineering Intern - Summer 2027
Location: Bengaluru, India
This is a hybrid role. Duration: 10-12 weeks.
Requirements:
- Pursuing a degree in Computer Science or a related field, graduating in 2028.
- Strong Python and SQL skills.
- You must be authorized to work in India.
Nice to have: experience with PyTorch.
"""
