"""`python -m ia ...` (used by the scheduled tasks via pythonw.exe: no console window).

Under pythonw there is no stdout/stderr; output then goes to data/logs/<command>-<date>.log.
"""

from __future__ import annotations

import sys


def _ensure_streams() -> None:
    if sys.stdout is not None and sys.stderr is not None:
        return
    from datetime import date

    from ia.core.config import get_config

    logs = get_config().data_dir / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    name = next((a for a in sys.argv[1:] if not a.startswith("-")), "ia").replace("/", "_")
    f = open(logs / f"{name}-{date.today():%Y%m%d}.log", "a", encoding="utf-8")  # noqa: SIM115
    sys.stdout = sys.stdout or f
    sys.stderr = sys.stderr or f


_ensure_streams()

from ia.cli import app  # noqa: E402

app(prog_name="ia")
