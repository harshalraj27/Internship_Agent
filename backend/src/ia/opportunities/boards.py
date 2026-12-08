"""Public job-board APIs (Greenhouse, Lever, Ashby): fetch, snapshot, normalize.

All three are unauthenticated, read-only JSON endpoints that the companies publish for their
own careers pages. Only the board token goes out. Each fetch is saved gzipped under
data/raw/boards/ so a run can be re-checked later without fetching again.
"""

from __future__ import annotations

import gzip
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.orm import Session

from ia.core.hashing import sha256_hex
from ia.core.models import BoardFetch, utcnow
from ia.opportunities import roles
from ia.opportunities.web import html_to_text

URLS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{token}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{token}",
}


@dataclass
class Posting:
    source: str  # greenhouse | lever | ashby
    external_id: str
    title: str
    location: str
    url: str | None
    employment_type: str = ""
    text: str = ""  # plain-text JD
    extra_locations: list[str] = field(default_factory=list)

    @property
    def all_locations(self) -> str:
        return " | ".join([self.location, *self.extra_locations])

    @property
    def india(self) -> bool:
        return roles.is_india(self.all_locations)

    @property
    def intern(self) -> bool:
        return roles.is_intern(self.title, self.employment_type)

    @property
    def family(self) -> str:
        return roles.classify(self.title)


# ------------------------------------------------------------------------------ normalize


def _greenhouse(data: dict[str, Any]) -> list[Posting]:
    out = []
    for j in data.get("jobs", []):
        text, _ = html_to_text(j.get("content") or "")
        out.append(
            Posting(
                source="greenhouse",
                external_id=str(j["id"]),
                title=(j.get("title") or "").strip(),
                location=((j.get("location") or {}).get("name") or "").strip(),
                url=j.get("absolute_url"),
                text=text,
                extra_locations=[
                    o.get("name", "") for o in j.get("offices") or [] if o.get("name")
                ],
            )
        )
    return out


def _lever(data: list[dict[str, Any]]) -> list[Posting]:
    out = []
    for j in data:
        cats = j.get("categories") or {}
        parts = [j.get("descriptionPlain") or ""]
        for lst in j.get("lists") or []:
            items, _ = html_to_text(lst.get("content") or "")
            parts.append(f"{lst.get('text', '')}\n{items}")
        parts.append(j.get("additionalPlain") or "")
        out.append(
            Posting(
                source="lever",
                external_id=str(j["id"]),
                title=(j.get("text") or "").strip(),
                location=(cats.get("location") or "").strip(),
                url=j.get("hostedUrl"),
                employment_type=cats.get("commitment") or "",
                text="\n\n".join(p.strip() for p in parts if p and p.strip()),
                extra_locations=[x for x in cats.get("allLocations") or [] if x],
            )
        )
    return out


def _ashby(data: dict[str, Any]) -> list[Posting]:
    out = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        out.append(
            Posting(
                source="ashby",
                external_id=str(j["id"]),
                title=(j.get("title") or "").strip(),
                location=(j.get("location") or "").strip(),
                url=j.get("jobUrl"),
                employment_type=j.get("employmentType") or "",
                text=(j.get("descriptionPlain") or "").strip(),
                extra_locations=[
                    s.get("location", "") for s in j.get("secondaryLocations") or [] if s
                ],
            )
        )
    return out


NORMALIZE = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby}


def normalize(kind: str, data: Any) -> list[Posting]:
    return NORMALIZE[kind](data)


# --------------------------------------------------------------------------------- fetch


@dataclass
class FetchResult:
    kind: str
    token: str
    status: str  # ok | http_error | error
    http_status: int | None
    raw: bytes | None
    postings: list[Posting]
    error: str | None = None


def fetch(kind: str, token: str, client: httpx.Client) -> FetchResult:
    url = URLS[kind].format(token=token)
    try:
        r = client.get(url, follow_redirects=True)
    except httpx.HTTPError as e:
        return FetchResult(kind, token, "error", None, None, [], type(e).__name__)
    if r.status_code != 200:
        return FetchResult(
            kind, token, "http_error", r.status_code, None, [], f"HTTP {r.status_code}"
        )
    try:
        postings = normalize(kind, r.json())
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return FetchResult(kind, token, "error", 200, r.content, [], f"bad payload: {e!r}")
    return FetchResult(kind, token, "ok", 200, r.content, postings)


def summarize(postings: list[Posting]) -> dict[str, Any]:
    """Counts kept on every board_fetch row; the speculative signals read these."""
    india = [p for p in postings if p.india]
    interns = [p for p in postings if p.intern]
    return {
        "total": len(postings),
        "india": len(india),
        "interns": [
            {"title": p.title, "location": p.all_locations, "family": p.family} for p in interns
        ],
        "relevant_ft_india": sum(1 for p in india if not p.intern and roles.is_target(p.family)),
        "relevant_ft_india_ids": [
            p.external_id for p in india if not p.intern and roles.is_target(p.family)
        ],
    }


def snapshot(raw: bytes, boards_dir: Path, kind: str, token: str, at: datetime) -> tuple[str, str]:
    """Write the raw response gzipped; returns (path, sha256 of the raw bytes)."""
    boards_dir.mkdir(parents=True, exist_ok=True)
    path = boards_dir / f"{kind}-{token}-{at.strftime('%Y%m%dT%H%M%SZ')}.json.gz"
    path.write_bytes(gzip.compress(raw))
    return str(path), sha256_hex(raw)


def load_snapshot(path: str | Path, kind: str) -> list[Posting]:
    return normalize(kind, json.loads(gzip.decompress(Path(path).read_bytes())))


def record(session: Session, company_id: str, res: FetchResult, boards_dir: Path) -> BoardFetch:
    now = utcnow()
    path = digest = None
    if res.raw is not None and res.status == "ok":
        path, digest = snapshot(res.raw, boards_dir, res.kind, res.token, now)
    row = BoardFetch(
        company_id=company_id,
        ats_kind=res.kind,
        fetched_at=now,
        status=res.status,
        http_status=res.http_status,
        job_count=len(res.postings),
        snapshot_path=path,
        snapshot_hash=digest,
        summary_json=json.dumps(summarize(res.postings)) if res.status == "ok" else None,
        error=res.error,
    )
    session.add(row)
    return row


def posting_dict(p: Posting) -> dict[str, Any]:
    return asdict(p)
