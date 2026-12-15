"""The "Needs a contact" list (Today page + owner email): the best-fit companies we have no
sendable address for, with links the owner can follow. Links are shown, never fetched."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import Company, CompanyTarget, Contact, DiscoveredCompany
from ia.discovery import daily, fit

LABELS = {"yc": "YC", "website": "Website", "github": "GitHub", "x": "X", "linkedin": "LinkedIn"}


def _safe(url: str | None) -> bool:
    return bool(url) and str(url).startswith("https://")


def entry(session: Session, t: CompanyTarget, c: Company) -> dict[str, Any]:
    meta = session.get(DiscoveredCompany, c.id)
    info = json.loads(meta.links_json or "{}") if meta else {}
    sig = fit.signals(t)
    links = {"yc": meta.yc_page if meta else None, "website": meta.website if meta else None,
             **info.get("company", {})}  # fmt: skip
    founders = info.get("founders") or [
        {"name": n, "title": r or "", "links": {}} for n, r in session.execute(
            select(Contact.name, Contact.role).where(Contact.company_id == c.id,
                                                     Contact.status == "proposed"))]  # fmt: skip
    return {
        "company": c.id, "name": c.name, "one_liner": (meta.one_liner if meta else None) or "",
        "domain": sig.get("_domain", {}).get("value"),
        "location": meta.location_bucket if meta else None,
        "skills": sig.get("skill_overlap", {}).get("matched", []),
        "links": [{"label": LABELS[k], "url": links[k]} for k in LABELS if _safe(links.get(k))],
        "founders": [{"name": f["name"], "title": f.get("title") or "",
                      "links": [{"label": LABELS.get(k, k.title()), "url": u}
                                for k, u in f.get("links", {}).items() if _safe(u)]}
                     for f in founders],
        "elsewhere": info.get("elsewhere", []),
        "command": f'uv run ia contact add "NAME" {c.id} --email ADDRESS --source "where"',
    }  # fmt: skip


def top(session: Session, cfg: Config, settings: dict[str, Any], n: int = 5,
        ) -> list[dict[str, Any]]:  # fmt: skip
    out: list[dict[str, Any]] = []
    for t, c in fit.without_contact(session, cfg, settings, **daily.gates(cfg)):
        out.append(entry(session, t, c))
        if len(out) >= n:
            break
    return out


def render(items: list[dict[str, Any]]) -> str:
    """Plain text for the owner's email."""
    lines = [f"Needs a contact: the {len(items)} best-fit companies with no usable address."]
    for i, x in enumerate(items, 1):
        lines += ["", f"{i}. {x['name']}: {x['one_liner']}".rstrip(": "),
                  f"   domain: {x['domain'] or 'not classified'}; "
                  f"skills: {', '.join(x['skills']) or '-'}; {x['location'] or ''}".rstrip("; ")]
        lines += [f"   {ln['label']}: {ln['url']}" for ln in x["links"]]
        for f in x["founders"]:
            title = f" ({f['title']})" if f["title"] else ""
            lines.append(f"   {f['name']}{title}")
            lines += [f"      {ln['label']}: {ln['url']}" for ln in f["links"]]
        lines += [f"   seen, not used (other domain): {e['email']} at {e['url']}"
                  for e in x["elsewhere"]]  # fmt: skip
        lines.append(f"   add: {x['command']}")
    return "\n".join(lines)
