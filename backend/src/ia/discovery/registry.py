"""Adding discovered companies: the tool-written config/companies.discovered.yaml plus one
`discovered_companies` row of metadata. The owner's companies.yaml is never written; a
company that is already there (same name) only gets the metadata row."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import Company, DiscoveredCompany, utcnow
from ia.opportunities import companies


@dataclass
class Found:
    """One company as a discovery source saw it."""

    name: str
    source: str  # yc_oss | hn | csv | x | listings | seed
    website: str | None = None
    yc_page: str | None = None
    yc_slug: str | None = None
    yc_batch: str | None = None
    team_size: int | None = None
    locations: str | None = None
    location_bucket: str = "ABROAD_ONSITE"
    one_liner: str | None = None
    description: str | None = None
    tags: list[str] = field(default_factory=list)
    is_hiring: bool = False
    link: str | None = None  # where the owner saw it (e.g. an X post), if no site/YC page


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "company"


def _https(url: str | None) -> str | None:
    if not url:
        return None
    url = url.strip()
    if url.startswith("http://"):
        url = "https://" + url[len("http://"):]
    return url if url.startswith("https://") else None


def read_file(cfg: Config) -> list[dict[str, Any]]:
    p = companies.discovered_path(cfg)
    if not p.exists():
        return []
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("companies", [])


def write_file(cfg: Config, entries: list[dict[str, Any]]) -> None:
    entries = sorted(entries, key=lambda e: e["id"])
    companies.CompaniesFile.model_validate({"companies": entries})  # never write a bad file
    head = ("# Written by `ia discover` / `ia company import-yc` (Phase 4). Do not edit: put\n"
            "# your own entries in companies.yaml, which wins over this file.\n")  # fmt: skip
    body = yaml.safe_dump({"companies": entries}, sort_keys=False, allow_unicode=True)
    companies.discovered_path(cfg).write_text(head + body, encoding="utf-8")


def existing_id(session: Session, name: str, yc_slug: str | None = None) -> str | None:
    """A company already known by name (any origin), or by its YC slug."""
    row = session.scalar(select(Company.id).where(func.lower(Company.name) == name.lower()))
    if row:
        return row
    if yc_slug:
        return session.scalar(
            select(DiscoveredCompany.company_id).where(DiscoveredCompany.yc_slug == yc_slug)
        )
    return None


def _free_id(taken: set[str], name: str) -> str:
    base = slugify(name)
    cid, n = base, 2
    while cid in taken:
        cid, n = f"{base}-{n}", n + 1
    return cid


def add(session: Session, cfg: Config, found: list[Found]) -> dict[str, list[str]]:
    """Add new companies to the discovered file and record metadata for all. Then mirror the
    merged list into the DB (companies.sync_db). Returns {"added", "known"} company ids."""
    out: dict[str, list[str]] = {"added": [], "known": [], "skipped": []}
    entries = read_file(cfg)
    taken = {e["id"] for e in entries} | set(session.scalars(select(Company.id)))
    by_name = {e["name"].lower(): e["id"] for e in entries}
    changed = False
    meta: dict[str, Found] = {}
    for f in found:
        cid = existing_id(session, f.name, f.yc_slug) or by_name.get(f.name.lower())
        if cid is None:
            if not (_https(f.yc_page) or _https(f.website) or _https(f.link)):
                out["skipped"].append(f"{f.name}: no https page or website")
                continue
            cid = _free_id(taken, f.name)
            taken.add(cid)
            page = _https(f.yc_page)
            entry: dict[str, Any] = {"id": cid, "name": f.name, "mode": "speculative_only"}
            if _https(f.website):
                entry["website"] = _https(f.website)
            entry["careers_url"] = page or _https(f.website) or _https(f.link)
            if page:
                entry["public_pages"] = [{"url": page, "kind": "product"}]
            entries.append(entry)
            by_name[f.name.lower()] = cid
            out["added"].append(cid)
            changed = True
        else:
            out["known"].append(cid)
        meta[cid] = f
    if changed:
        write_file(cfg, entries)
    companies.sync_db(session, companies.load(cfg))
    session.flush()
    for cid, f in meta.items():
        if session.get(Company, cid) is None:
            continue
        upsert_meta(session, cid, f)
    session.flush()
    return out


def upsert_meta(session: Session, cid: str, f: Found) -> DiscoveredCompany:
    row = session.get(DiscoveredCompany, cid)
    now = utcnow()
    if row is None:
        row = DiscoveredCompany(company_id=cid, source=f.source, first_seen_at=now,
                                location_bucket=f.location_bucket)  # fmt: skip
        session.add(row)
    # Richer sources fill gaps; they never blank a known value.
    for k in ("yc_slug", "yc_batch", "team_size", "locations", "one_liner", "description",
              "website", "yc_page"):  # fmt: skip
        v = getattr(f, k)
        if v not in (None, "") and (f.source == "yc_oss" or getattr(row, k) in (None, "")):
            setattr(row, k, v)
    if f.tags:
        row.tags_json = json.dumps(sorted(set(json.loads(row.tags_json or "[]")) | set(f.tags)))
    if f.source == "yc_oss" or row.location_bucket is None:
        row.location_bucket = f.location_bucket
    row.is_hiring = f.is_hiring if f.source == "yc_oss" else (row.is_hiring or f.is_hiring)
    row.last_seen_at = now
    return row


def set_boards(cfg: Config, boards: dict[str, tuple[str, str]]) -> list[str]:
    """Like set_board for many companies at once: {company id: (kind, token)}. A company that
    already has a board keeps it. Returns the ids that were changed."""
    entries = read_file(cfg)
    changed = []
    for e in entries:
        if e["id"] in boards and not e.get("ats"):
            kind, token = boards[e["id"]]
            e["ats"], e["mode"] = {"kind": kind, "token": token}, "auto"
            changed.append(e["id"])
    if changed:
        write_file(cfg, entries)
    return changed


def set_board(cfg: Config, cid: str, kind: str, token: str) -> bool:
    """Record a verified board in the discovered file (mode auto). False if the company is
    not a discovered one (the owner's entries are never written), or if the token is one we
    cannot scan ("Protex%20AI"): one bad link must not stop the run for every other company."""
    try:
        companies.Ats(kind=kind, token=token)  # type: ignore[arg-type]
    except ValueError:
        return False
    entries = read_file(cfg)
    for e in entries:
        if e["id"] == cid:
            e["ats"] = {"kind": kind, "token": token}
            e["mode"] = "auto"
            write_file(cfg, entries)
            return True
    return False
