"""Status-driven wording rules for claims (and, from Phase 3, email sentences).

  in_progress      -> must say "in progress"; never "completed"/"finished"
  paused / ended   -> past tense: never "ongoing", "currently", "in progress", "completed",
                      and the claim must not open with an -ing verb ("Building ...")
  completed        -> never "ongoing" / "in progress"

Plain, deterministic checks: a sentence either passes or gets a reason it failed.
"""

from __future__ import annotations

import re

_IN_PROGRESS = re.compile(r"\bin[ -]progress\b", re.I)
_DONE = re.compile(r"\b(completed|finished)\b", re.I)
_ONGOING = re.compile(r"\b(ongoing|currently|presently|is being|are being)\b", re.I)
_LEADING_ING = re.compile(r"^\s*([A-Za-z]+ing)\b")
_NOT_GERUND = {"string", "bring", "spring", "during", "thing", "king", "ring", "sing"}


def check(text: str, status: str | None, kind: str) -> list[str]:
    errors: list[str] = []
    if status is None or kind in ("skill", "education", "achievement", "availability"):
        return errors
    if status == "in_progress":
        if not _IN_PROGRESS.search(text):
            errors.append('project is in progress: the claim must say "in progress"')
        if _DONE.search(text):
            errors.append('project is in progress: do not say "completed"/"finished"')
    elif status in ("paused", "ended"):
        for rx, what in (
            (_ONGOING, "ongoing/currently"),
            (_IN_PROGRESS, "in progress"),
            (_DONE, "completed/finished"),
        ):
            if rx.search(text):
                errors.append(f"project is {status}: use past tense, not {what!r}")
        m = _LEADING_ING.match(text)
        if m and m.group(1).lower() not in _NOT_GERUND:
            errors.append(f"project is {status}: use past tense, not {m.group(1)!r}")
    elif status == "completed":
        if _ONGOING.search(text) or _IN_PROGRESS.search(text):
            errors.append('project is completed: do not say "ongoing"/"in progress"')
    return errors
