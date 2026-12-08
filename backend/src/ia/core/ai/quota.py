"""Free-API budget: which providers may get a request right now.

A provider is unavailable when its key is missing, it is cooling down after a 429
(free_api keeps that in memory for the process), or it has sent `requests_per_day` requests
today. "Today" is the UTC day, counted from ai_calls rows that were real requests (not cache
hits, not missing keys). Providers reset on their own clock (Gemini: midnight Pacific), so
set `requests_per_day` a little under the published limit.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ia.core.ai import free_api
from ia.core.config import Config
from ia.core.models import AiCall

_NOT_A_REQUEST = ("cache_hit", "no_key")


def day_start() -> datetime:
    # Naive UTC: SQLite stores ai_calls.created_at without an offset.
    return datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)


def used_today(session: Session, provider: str) -> int:
    q = select(func.count(AiCall.id)).where(
        AiCall.backend == "free_api",
        AiCall.provider == provider,
        AiCall.status.not_in(_NOT_A_REQUEST),
        AiCall.created_at >= day_start(),
    )
    return int(session.scalar(q) or 0)


def blocked(session: Session, cfg: Config) -> dict[str, str]:
    """provider name -> why it can't take a request now (no_key | cooldown | daily_quota)."""
    out: dict[str, str] = {}
    for p in cfg.free_api.providers:
        if not cfg.secret(p.key_env):
            out[p.name] = "no_key"
        elif free_api.cooling(p.name):
            out[p.name] = "cooldown"
        elif p.requests_per_day is not None and used_today(session, p.name) >= p.requests_per_day:
            out[p.name] = "daily_quota"
    return out


def available(session: Session, cfg: Config) -> bool:
    return len(blocked(session, cfg)) < len(cfg.free_api.providers)


def exhausted(session: Session, cfg: Config) -> bool:
    """True when the free API is set up (some key) but every keyed provider is out of budget.
    With no keys at all the free API is simply not in use and rules apply, as before."""
    why = blocked(session, cfg)
    keyed = [p.name for p in cfg.free_api.providers if why.get(p.name) != "no_key"]
    return bool(keyed) and all(n in why for n in keyed)
