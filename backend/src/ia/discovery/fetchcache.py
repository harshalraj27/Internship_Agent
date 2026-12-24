"""Fetch a discovery source once per key; keep the raw bytes (gzip) and skip work when the
content hash has not changed since the last successful fetch of that source."""

from __future__ import annotations

import gzip
from dataclasses import dataclass

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.hashing import sha256_hex
from ia.core.models import DiscoveryFetch, utcnow


@dataclass
class Got:
    status: str  # ok | unchanged | error
    raw: bytes | None
    row: DiscoveryFetch


def last_ok(session: Session, source: str) -> DiscoveryFetch | None:
    return session.scalar(
        select(DiscoveryFetch)
        .where(DiscoveryFetch.source == source, DiscoveryFetch.status.in_(("ok", "unchanged")))
        .order_by(DiscoveryFetch.fetched_at.desc(), DiscoveryFetch.id.desc())
    )


def fetch(session: Session, cfg: Config, http: httpx.Client, *, source: str, key: str,
          url: str, keep: bool = True) -> Got:  # fmt: skip
    """`keep=False`: large files that are fetched daily are not stored."""
    now = utcnow()
    try:
        r = http.get(url, follow_redirects=True)
        if r.status_code != 200:
            raise httpx.HTTPStatusError(f"HTTP {r.status_code}", request=r.request, response=r)
    except httpx.HTTPError as e:
        row = DiscoveryFetch(source=source, key=key, fetched_at=now, status="error",
                             error=str(e)[:300] or type(e).__name__)  # fmt: skip
        session.add(row)
        return Got("error", None, row)
    raw = r.content
    digest = sha256_hex(raw)
    prev = last_ok(session, source)
    status = "unchanged" if prev is not None and prev.content_hash == digest else "ok"
    path = None
    if status == "ok" and keep:
        d = cfg.raw_dir / "discovery"
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{source}-{now.strftime('%Y%m%dT%H%M%SZ')}.json.gz"
        p.write_bytes(gzip.compress(raw))
        path = str(p)
    row = DiscoveryFetch(source=source, key=key, fetched_at=now, status=status,
                         content_hash=digest, snapshot_path=path or (prev.snapshot_path if prev
                                                                       else None))  # fmt: skip
    session.add(row)
    return Got(status, raw, row)
