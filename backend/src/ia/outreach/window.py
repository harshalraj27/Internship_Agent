"""When approved emails may go out: the send window (approvals.send_window, IST) and the undo
grace period (approvals.undo_seconds). One rule for every way of approving (owner, 2026-12-13):
dashboard, bulk, email reply and the CLI all approve; `send.send_due` sends.

Inside the window an email also waits, for at most MAX_WAIT, for the recipient's morning when the
company's place is known (decision 039). That only ever delays: the window itself is unchanged."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import DiscoveredCompany
from ia.discovery import settings as dsettings

IST = timezone(timedelta(hours=5, minutes=30), "IST")
MORNING = range(8, 12)  # the recipient's local hours
MAX_WAIT = timedelta(hours=24)  # after approval; then it goes at the next open window
# shortcut: one zone per region; a wrong one only moves the time inside the window.
_ZONES = [(re.compile(p), ZoneInfo(z)) for p, z in (
    (r"\bIndia\b", "Asia/Kolkata"),
    (r"\b(?:CA|WA|OR|NV), USA|, BC, Canada", "America/Los_Angeles"),
    (r"\bUSA\b|United States|\bCanada\b", "America/New_York"),
    (r"United Kingdom|Ireland|Portugal", "Europe/London"),
    (r"Europe|Africa|Israel", "Europe/Berlin"),
    (r"Southeast Asia|Singapore", "Asia/Singapore"),
)]  # fmt: skip


def zone(session: Session, company_id: str | None) -> ZoneInfo | None:
    """The company's time zone from its directory entry: head office first, then the region."""
    m = session.get(DiscoveredCompany, company_id) if company_id else None
    if m is None:
        return None
    if m.location_bucket == "INDIA":
        return _ZONES[0][1]
    where = m.locations or ""
    return next((z for text in (re.split(r"[;|]", where)[0], where)
                 for p, z in _ZONES if p.search(text)), None)  # fmt: skip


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


def _morning(w0: str, w1: str, t: datetime, tz: ZoneInfo) -> bool:
    """Is `t` in the window and in the recipient's morning? Where their morning starts after the
    window closes (US west coast), the window's last hour counts: it is there when they wake."""
    local = _utc(t).astimezone(IST)
    if not w0 <= local.strftime("%H:%M") < w1:
        return False
    h, m = map(int, w1.split(":"))
    end = local.replace(hour=h, minute=m, second=0, microsecond=0)
    if end.astimezone(tz).hour < MORNING.start:
        return local >= end - timedelta(hours=1)
    return local.astimezone(tz).hour in MORNING


def eta(cfg: Config, approved_at: datetime, now: datetime,
        tz: ZoneInfo | None = None) -> datetime:  # fmt: skip
    """Earliest time an email approved at `approved_at` can go out (ignoring the daily cap)."""
    after_grace = _utc(approved_at) + timedelta(seconds=undo_seconds(cfg))
    first = t = next_open(cfg, max(after_grace, _utc(now)))
    last = _utc(approved_at) + MAX_WAIT
    w0, w1 = bounds(cfg)  # read once: the loop below takes up to 144 steps
    while tz is not None and t < last:
        if _morning(w0, w1, t, tz):
            return t
        t = t.replace(second=0, microsecond=0) + timedelta(minutes=10 - t.minute % 10)
    return first if tz is None else next_open(cfg, max(first, last))


def label(when: datetime, now: datetime) -> str:
    """'sends 09:00' / 'sends tomorrow 09:00' / 'sends in a moment' (IST)."""
    w, n = _utc(when).astimezone(IST), _utc(now).astimezone(IST)
    if (w - n).total_seconds() <= 90:
        return "sends in a moment"
    day = "" if w.date() == n.date() else "tomorrow " if (w.date() - n.date()).days == 1 else (
        f"{w:%a} ")  # fmt: skip
    return f"sends {day}{w:%H:%M}"
