"""Fit-first order for speculative companies (owner, 2026-12-10): domain + skills, then contact
quality, then hiring signals; at equal fit, India/remote before abroad-onsite. A founder from
IIT Roorkee comes before everything else, another IIT breaks ties (decision 039). No posting or
"hiring" flag is ever required."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import Company, CompanyTarget, DiscoveredCompany
from ia.discovery import iit

READ_ORDER = {"INDIA": 0, "ABROAD_ONSITE": 2}  # remote or unknown: 1 (decision 039)
MAX_SKILLS = 3  # beyond this, more skills only mean more job text (large companies' boards)


def signals(t: CompanyTarget) -> dict[str, Any]:
    return json.loads(t.signals_json or "{}")


def points(sig: dict[str, Any]) -> tuple[int, int]:
    """(1 if its domain is a target, matched skills up to MAX_SKILLS); higher is better."""
    n = len(sig.get("skill_overlap", {}).get("matched", []))
    return int(bool(sig.get("_domain", {}).get("target"))), min(n, MAX_SKILLS)


def abroad_onsite(sig: dict[str, Any]) -> bool:
    return any(p.get("name") == "location" and p.get("note") == "ABROAD_ONSITE"
               for p in sig.get("_discovery", {}).get("items", []))  # fmt: skip


def key(t: CompanyTarget, contact_priority: int | None = None) -> tuple:
    """Sort key, best first: a Roorkee founder, then fit, then India/remote-friendly before
    abroad-onsite (owner, 2026-12-11), then a founder from another IIT, then the best contact's
    priority (lower is better; no contact last), then the hiring-signal score."""
    sig = signals(t)
    raw = sig.get("_raw_score", {}).get("value")
    domain, skills = points(sig)
    founder = sig.get("_iit", {}).get("value")
    return (founder != iit.ROORKEE, -domain, -skills, abroad_onsite(sig), founder is None,
            999 if contact_priority is None else contact_priority,
            -(raw if raw is not None else t.score or 0), t.company_id)  # fmt: skip


def order(session: Session) -> list[str]:
    """Every speculative company id, best fit first."""
    ts = session.scalars(select(CompanyTarget).where(CompanyTarget.flag == "speculative"))
    return [t.company_id for t in sorted(ts, key=key)]


def above_cutoff(t: CompanyTarget, threshold: float) -> bool:
    """The score cutoff applies only outside the owner's target domains (2026-12-10): the score
    is mostly India/hiring signals, so it must not outrank a good domain fit."""
    return bool(signals(t).get("_domain", {}).get("target")) or (t.score or 0) >= threshold


def passes_skill_gate(sig: dict[str, Any], min_skills: int) -> bool:
    """The gate `ia daily` applies, without the careers-page exception (needs a contact)."""
    n = len(sig.get("skill_overlap", {}).get("matched", []))
    return n >= min_skills or (n >= 1 and bool(sig.get("_domain", {}).get("target")))


def reading_order(session: Session) -> dict[str, tuple[int, int]]:
    """Sort key per discovered company for reading pages and finding contacts: India first, then
    best fit first. An unread company has no skills yet, so fit alone left Indian companies
    behind for weeks."""
    pos = {cid: i for i, cid in enumerate(order(session))}
    return {cid: (READ_ORDER.get(bucket or "", 1), pos.get(cid, len(pos))) for cid, bucket in
            session.execute(select(DiscoveredCompany.company_id,
                                   DiscoveredCompany.location_bucket))}  # fmt: skip


def without_contact(session: Session, cfg: Config, settings: dict[str, Any], *,
                    threshold: float, min_skills: int,
                    ) -> Iterator[tuple[CompanyTarget, Company]]:  # fmt: skip
    """Companies that would be queued if we had an address, best fit first."""
    from ia.discovery import daily, snooze
    from ia.outreach import queue

    done = daily.contacted_companies(session) | snooze.ids(
        session, queue.local_day_start(cfg).date())
    rows = session.execute(select(CompanyTarget, Company).join(
        Company, Company.id == CompanyTarget.company_id).where(
        CompanyTarget.flag == "speculative", Company.removed_at.is_(None),
        CompanyTarget.score.is_not(None))).all()  # fmt: skip
    for t, c in sorted(rows, key=lambda r: key(r[0])):
        if not above_cutoff(t, threshold) or c.id.lower() in done or c.name.lower() in done:
            continue
        if abroad_onsite(signals(t)):  # not queued either, so no address is needed
            continue
        if passes_skill_gate(signals(t), min_skills) and not daily.good_contacts(
                session, cfg, c.id, settings):  # fmt: skip
            yield t, c
