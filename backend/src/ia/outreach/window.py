"""When approved emails may go out: the send window (approvals.send_window, IST) and the undo
grace period (approvals.undo_seconds). One rule for every way of approving (owner, 2026-12-13):
dashboard, bulk, email reply and the CLI all approve; `send.send_due` sends."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ia.core.config import Config
from ia.discovery import settings as dsettings

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def _cfg(cfg: Config) -> dict:
    try:
        return dsettings.load(cfg).get("approvals", {})
    except dsettings.SettingsError:
        return {}


def bounds(cfg: Config) -> tuple[str, str]:
    w0, w1 = _cfg(cfg).get("send_window", ["09:00", "21:00"])
    return w0, w1


def undo_seconds(cfg: Config) -> int:
    return int(_cfg(cfg).get("undo_seconds", 60))


def _utc(d: datetime) -> datetime:
    from datetime import UTC

    return d if d.tzinfo else d.replace(tzinfo=UTC)


def in_window(cfg: Config, now: datetime) -> bool:
    w0, w1 = bounds(cfg)
    hm = _utc(now).astimezone(IST).strftime("%H:%M")
    return w0 <= hm < w1


def next_open(cfg: Config, now: datetime) -> datetime:
    """`now` if inside the window, else the next window start (an aware datetime)."""
    if in_window(cfg, now):
        return _utc(now)
    w0, _ = bounds(cfg)
    local = _utc(now).astimezone(IST)
    h, m = map(int, w0.split(":"))
    start = local.replace(hour=h, minute=m, second=0, microsecond=0)
    if start <= local:
        start += timedelta(days=1)
    return start


def eta(cfg: Config, approved_at: datetime, now: datetime) -> datetime:
    """Earliest time an email approved at `approved_at` can go out (ignoring the daily cap)."""
    after_grace = _utc(approved_at) + timedelta(seconds=undo_seconds(cfg))
    return next_open(cfg, max(after_grace, _utc(now)))


def label(when: datetime, now: datetime) -> str:
    """'sends 09:00' / 'sends tomorrow 09:00' / 'sends in a moment' (IST)."""
    w, n = _utc(when).astimezone(IST), _utc(now).astimezone(IST)
    if (w - n).total_seconds() <= 90:
        return "sends in a moment"
    day = "" if w.date() == n.date() else "tomorrow " if (w.date() - n.date()).days == 1 else (
        f"{w:%a} ")  # fmt: skip
    return f"sends {day}{w:%H:%M}"
