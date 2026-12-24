"""Dates in job sources and descriptions. Deterministic: a date is read only where the source or
the JD states it. "Rolling basis" or no date means None, never a guess."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

_MONTHS = {m: i for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}  # fmt: skip
_MON = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
        r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")  # fmt: skip
_DATE = re.compile(
    rf"(?P<iso>\b20\d\d-\d\d-\d\d\b)|"
    rf"\b(?P<m1>{_MON})\s+(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y1>20\d\d)\b|"
    rf"\b(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<m2>{_MON}),?\s+(?P<y2>20\d\d)\b", re.I)
_CUE = re.compile(
    r"\b(deadline|apply (?:by|before|until|no later than)|appl(?:y|ications?)[^.\n]{0,40}"
    r"\b(?:close[sd]?|due|accepted (?:until|through)|by|until)\b|closing date|last date|"
    r"(?:posting|role|position|job) (?:closes|will close|expires))", re.I)  # fmt: skip


def _make(y: str, m: int, d: str) -> date | None:
    try:
        return date(int(y), m, int(d))
    except ValueError:
        return None


def _of(m: re.Match[str]) -> date | None:
    if m["iso"]:
        return _make(m["iso"][:4], int(m["iso"][5:7]), m["iso"][8:])
    y, mon, d = (m["y1"], m["m1"], m["d1"]) if m["y1"] else (m["y2"], m["m2"], m["d2"])
    return _make(y, _MONTHS[mon[:3].lower()], d)


def parse(value: object) -> date | None:
    """A date from an ISO string, "December 14, 2026", or a Unix time in s or ms."""
    if value in (None, ""):
        return None
    if isinstance(value, int | float):
        return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, UTC).date()
    m = _DATE.search(str(value)[:10] if re.match(r"20\d\d-\d\d-\d\dT", str(value)) else str(value))
    return _of(m) if m else None


def deadline_in(text: str) -> tuple[date, str] | None:
    """(date, its line) when a line names an application deadline with a full date after the cue."""
    for line in text.splitlines():
        cue = _CUE.search(line)
        if cue is None:
            continue
        m = _DATE.search(line, cue.start())
        # The date belongs to the cue only when it is close to it, in the same sentence.
        between = line[cue.end():m.start()] if m else ""
        if m and len(between) <= 60 and not re.search(r"[.!?]\s", between):
            d = _of(m)
            if d:
                return d, line.strip()[:300]
    return None
