"""`ia discover`: yc-oss + HN, then pages and board probes for new companies.

Each source is committed with its own "already read" row before the next request, so the write
lock is not held while waiting and a stopped run never skips a source it did not finish."""

from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import utcnow
from ia.discovery import contacts_auto, enrich, hn, listings, portfolios, yc
from ia.discovery import settings as dsettings


def discover(session: Session, cfg: Config, http: httpx.Client, *, hn_on: bool = True,
             enrich_on: bool = True, limit: int | None = None,
             **kw: Any) -> dict[str, Any]:  # fmt: skip
    hn_on = kw.pop("hn", hn_on)
    enrich_on = kw.pop("enrich", enrich_on)
    st = dsettings.load(cfg)
    day = utcnow().strftime("%Y-%m-%d")
    out: dict[str, Any] = {"yc": yc.discover(session, cfg, http, st, day=day)}
    session.commit()
    if hn_on:
        try:
            out["hn"] = hn.discover(session, cfg, http, st)
        except httpx.HTTPError as e:
            out["hn"] = {"status": f"error: {type(e).__name__}"}
        session.commit()
    out["lists"] = portfolios.discover(session, cfg, http, st)
    out["listings"] = listings.discover(session, cfg, http, st, day=day)
    if enrich_on:
        out["enrich"] = enrich.enrich(session, cfg, http, st, limit=limit)
        out["contacts"] = contacts_auto.propose_due(session, cfg, st, http, limit=limit)
    return out
