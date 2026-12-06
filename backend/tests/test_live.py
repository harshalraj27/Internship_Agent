"""Live free-API tests. Run only on demand: `uv run pytest -m live`.

Uses the owner's real .env keys and the owner-approved public JD fixture.
"""

from pathlib import Path

import pytest

from ia.core.ai.router import run_task
from ia.core.config import load_config
from ia.core.db import session_scope, upgrade_to_head

FIXTURE = Path(__file__).parent / "fixtures" / "jd_public_001.txt"


@pytest.mark.live
def test_live_jd_extract_then_cache(tmp_path, monkeypatch):
    if not FIXTURE.exists():
        pytest.skip("approved public JD fixture not saved yet")
    monkeypatch.setenv("IA_DATA_DIR", str(tmp_path / "data"))
    cfg = load_config()
    upgrade_to_head(cfg)
    if not any(cfg.secret(p.key_env) for p in cfg.free_api.providers):
        pytest.skip("no free-API key in .env")
    jd = {"jd_text": FIXTURE.read_text(encoding="utf-8")}
    with session_scope(cfg) as s:
        first = run_task(s, cfg, "jd_extract", jd)
    with session_scope(cfg) as s:
        second = run_task(s, cfg, "jd_extract", jd)
    assert first.status == "ok" and first.backend == "free_api", first
    assert second.cache_hit and second.provider == first.provider
