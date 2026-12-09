"""`ia daily` (Phase 4 step 6): one unattended pass, never sends anything.

  1 sync      Gmail replies/bounces; due follow-ups are queued (skipped if Gmail isn't set up)
  2 scout     boards -> opportunities -> extraction -> eligibility -> score -> targets
  3 discover  yc-oss hiring.json (+ all.json weekly) and HN "Who is hiring?" (monthly)
  4 enrich    pages + board probes for at most `limit` companies
  5 contacts  verbatim-address proposals for the same companies
  6 queue     follow-ups first (already queued by sync), then speculative targets with
              score >= speculative.fit_threshold, best first, while the day's total
              (sent today + live outreach) stays <= outreach.daily_cap. Companies already
              contacted in any way are skipped.
  7 batch     one Claude Code batch of everything QUEUED (the owner processes it)
  8 summary   stored in daily_runs; one row per local date: a second run that day only
              reports (use --force to run again).
"""

from __future__ import annotations

import json
import traceback
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import (
    Company,
    CompanyTarget,
    Contact,
    DailyRun,
    DiscoveredCompany,
    Outreach,
    utcnow,
)
from ia.outreach import queue

LIVE = queue.LIVE


def local_date(cfg: Config, now: datetime | None = None) -> str:
    return queue.local_day_start(cfg, now).strftime("%Y-%m-%d")


def contacted_companies(session: Session) -> set[str]:
    """Companies with any outreach (any kind, any contact, CANCELLED too: a cancelled email
    was the owner's decision) or hidden by the owner (`ia company hide`)."""
    out: set[str] = set()
    for cid, name in session.execute(select(Outreach.company_id, Outreach.company_name)):
        out.add((cid or "").lower())
        out.add((name or "").lower())
    for cid in session.scalars(select(DiscoveredCompany.company_id).where(
            DiscoveredCompany.hidden.is_(True))):  # fmt: skip
        out.add(cid.lower())
    return out - {""}


def best_contact(session: Session, cfg: Config, company_id: str) -> Contact | None:
    rows = session.scalars(select(Contact).where(
        Contact.company_id == company_id, Contact.status == "active",
        Contact.email.is_not(None)).order_by(Contact.priority, Contact.id))  # fmt: skip
    for c in rows:
        if queue.in_cooldown(session, cfg, c.id) is None:
            return c
    return None


def room(session: Session, cfg: Config) -> int:
    live = len(session.scalars(select(Outreach.id).where(Outreach.status.in_(LIVE))).all())
    return max(0, cfg.outreach.daily_cap - queue.sent_today(session, cfg) - live)


def queue_targets(session: Session, cfg: Config, threshold: float) -> dict[str, Any]:
    out: dict[str, Any] = {"queued": [], "no_contact": [], "below_threshold": 0, "room": 0}
    n = out["room"] = room(session, cfg)
    done = contacted_companies(session)
    rows = session.execute(select(CompanyTarget, Company).join(
        Company, Company.id == CompanyTarget.company_id).where(
        CompanyTarget.flag == "speculative", Company.removed_at.is_(None),
        CompanyTarget.score.is_not(None))).all()  # fmt: skip

    def raw(t: CompanyTarget) -> float:
        v = json.loads(t.signals_json or "{}").get("_raw_score", {}).get("value")
        return float(v if v is not None else t.score or 0)

    for t, c in sorted(rows, key=lambda r: -raw(r[0])):
        if n <= 0:
            break
        if (t.score or 0) < threshold:
            out["below_threshold"] += 1
            continue
        if c.id.lower() in done or c.name.lower() in done:
            continue
        who = best_contact(session, cfg, c.id)
        if who is None:
            out["no_contact"].append(c.id)
            continue
        try:
            o = queue.queue(session, cfg, contact_id=who.id, kind="speculative",
                            company_id=c.id, actor="system")  # fmt: skip
        except queue.QueueError as e:
            out.setdefault("refused", []).append(f"{c.id}: {e}")
            continue
        out["queued"].append(f"{o.id}: {c.id} -> {who.email} (score {t.score})")
        done.add(c.id.lower())
        n -= 1
    return out


def run(cfg: Config, *, force: bool = False, limit: int = 40, gmail_ok: bool | None = None,
        http: httpx.Client | None = None,
        now: datetime | None = None) -> dict[str, Any]:  # fmt: skip
    """Returns the summary. Each step is isolated: one failing step is recorded and the
    rest still run (status `partial`)."""
    from ia.discovery import contacts_auto, enrich
    from ia.discovery import run as discover_mod
    from ia.discovery import settings as dsettings
    from ia.opportunities import scoring, scout, targets, web
    from ia.outreach import compose, gmail, personal, sync

    day = local_date(cfg, now)
    with session_scope(cfg) as s:
        prev = s.scalar(select(DailyRun).where(DailyRun.run_date == day))
        if prev is not None and not force:
            return {"date": day, "already": prev.status, **json.loads(prev.summary_json)}
        if prev is None:
            prev = DailyRun(run_date=day, status="running")
            s.add(prev)
        prev.status, prev.started_at, prev.finished_at = "running", utcnow(), None
    summary: dict[str, Any] = {"date": day, "steps": {}}
    errors: list[str] = []

    def step(name: str, fn) -> None:  # noqa: ANN001
        try:
            summary["steps"][name] = fn()
        except Exception as e:  # one step must not stop the others
            errors.append(f"{name}: {type(e).__name__}: {e}")
            summary["steps"][name] = {"error": f"{type(e).__name__}: {e}"}
            traceback.print_exc()

    own = http is None
    http = http or web.client()
    try:
        connected = gmail.token_info(cfg) is not None if gmail_ok is None else gmail_ok

        def do_sync() -> Any:
            if not connected:
                return {"skipped": "Gmail not connected"}
            with httpx.Client(timeout=30) as gh:
                return sync.sync(cfg, gmail.Gmail(cfg, gh)).__dict__

        def do_scout() -> Any:
            with session_scope(cfg) as s:
                rep = scout.scout(s, cfg, http=http)
                return {"boards": len(rep.boards),
                        "errors": [b["company"] for b in rep.boards if b["status"] != "ok"]}

        def do_discover() -> Any:
            with session_scope(cfg) as s:
                r = discover_mod.discover(s, cfg, http, hn=True, enrich=False)
                return {"yc": r["yc"]["sources"], "new": len(r["yc"].get("added", [])),
                        "hn": r.get("hn", {}).get("status")}  # fmt: skip

        st = dsettings.load(cfg)

        def do_enrich() -> Any:
            with session_scope(cfg) as s:
                r = enrich.enrich(s, cfg, http, st, limit=limit)
                return {"pages": r["pages"]["stored"], "probed": r["probed"],
                        "boards": r["boards"], "left": r.get("left", 0)}  # fmt: skip

        def do_contacts() -> Any:
            with session_scope(cfg) as s:
                r = contacts_auto.propose_due(s, cfg, st, http, limit=limit)
                return {"companies": r["companies"], "added": r["added"], "named": r["named"]}

        def do_queue() -> Any:
            with session_scope(cfg) as s:
                targets.compute(s, cfg)
                spec = scoring.load_settings(cfg).get("speculative", {})
                return queue_targets(s, cfg, float(spec.get("fit_threshold", 55)))

        def do_batch() -> Any:
            with session_scope(cfg) as s:
                if not personal.load(cfg).ready:
                    return {"skipped": "no signature yet (ia outreach setup)"}
                b, problems = compose.export(s, cfg)
                if b is not None:
                    summary["batch_id"] = b.id
                return {"batch": b.id if b else None, "problems": problems}

        step("sync", do_sync)
        step("scout", do_scout)
        step("discover", do_discover)
        step("enrich", do_enrich)
        step("contacts", do_contacts)
        step("queue", do_queue)
        step("batch", do_batch)
    finally:
        if own:
            http.close()
    summary["errors"] = errors
    with session_scope(cfg) as s:
        row = s.scalar(select(DailyRun).where(DailyRun.run_date == day))
        assert row is not None
        row.status = "partial" if errors else "ok"
        row.finished_at = utcnow()
        row.summary_json = json.dumps(summary, default=str)
        row.batch_id = summary.get("batch_id")
    return summary
