"""`ia company import-yc <csv>`: add YC companies from a CSV the owner saved
(columns: company, batch, team_size, location, one_liner, website, yc_page, source).
Companies already present (by name or YC page) are skipped; the rest become speculative."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.discovery import buckets, registry


def read_csv(path: Path, settings: dict[str, Any]) -> list[registry.Found]:
    out: list[registry.Found] = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            name = (row.get("company") or "").strip()
            if not name:
                continue
            loc = (row.get("location") or "").strip()
            b, _ = buckets.bucket(loc, [], settings)
            page = (row.get("yc_page") or "").strip() or None
            size = (row.get("team_size") or "").strip()
            out.append(registry.Found(
                name=name, source="csv", website=(row.get("website") or "").strip() or None,
                yc_page=page, yc_slug=page.rstrip("/").rsplit("/", 1)[-1] if page else None,
                yc_batch=(row.get("batch") or "").strip() or None,
                team_size=int(size) if size.isdigit() else None, locations=loc,
                location_bucket=b, one_liner=(row.get("one_liner") or "").strip() or None,
                is_hiring=True))  # fmt: skip
    return out


def import_csv(session: Session, cfg: Config, path: Path, settings: dict[str, Any]) -> dict:
    return registry.add(session, cfg, read_csv(path, settings))
