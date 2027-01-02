"""`ia daily` (Phase 4 step 6, Phase 5): one unattended pass. It never sends an email to anyone but
the owner and never submits an application.

  1 sync      Gmail replies/bounces; due follow-ups are queued (skipped if Gmail isn't set up)
  2 mail      emails about applications -> the right application's status (apply/mail.py)
              then internships named in job-alert emails (opportunities/alerts.py)
  3 discover  yc-oss (weekly), HN "Who is hiring?" (monthly), public internship list (daily)
  4 scout     boards -> opportunities -> extraction -> eligibility -> score -> targets
  5 enrich    pages + board probes for at most `limit` companies
  6 contacts  verbatim-address proposals for the same companies
  7 applications  prepare the applications the owner started and, only with `[apply] enabled`, the
              best new jobs (apply/pipeline.py); their emails are queued before speculative ones
  8 queue     follow-ups first (already queued by sync), then speculative targets with
              score >= speculative.fit_threshold, best first, while the day's total
              (sent today + live outreach) stays <= outreach.daily_cap. Companies already
              contacted in any way are skipped. Two gates (owner, 2026-12-09):
                skill   >= auto_queue_min_skill_matches skills in the company's public text
                        that the owner has CONFIRMED claims for (points alone never qualify);
                        one skill is enough with a target domain (domains.py, classified just
                        before this step) or an address from the company's careers page
                contact the address's surrounding text is neutral or about hiring/founders
                        (discovery contacts.off_topic_terms); off-topic contacts are skipped
  9 batch     one Claude Code batch of every QUEUED email
 10 claude    only with `[apply] run_claude`: process the batches, push Gmail drafts, finish the
              applications (decision 033). Otherwise the owner processes the batches.
 11 owner_email  one email to the owner: what is ready, new, due, answered
 12 summary   stored in daily_runs; one row per local date: a second run that day only
              reports (use --force to run again). A run that died is continued after 3 hours.
`ia daily --dry-run` (plan): recompute scores, apply the context check, and list the top
candidates with reasons. No network, nothing queued, nothing stored (rolled back).
"""

from __future__ import annotations

import itertools
import json
import traceback
from datetime import datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import (
    Application,
    Company,
    CompanyTarget,
    Contact,
    ContactEvidence,
    DailyRun,
    DiscoveredCompany,
    Outreach,
    utcnow,
)
from ia.outreach import queue

LIVE = queue.LIVE
STALE = timedelta(hours=3)  # a run still "running" after this died (sleep, shutdown, crash)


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


def best_contact(session: Session, cfg: Config, company_id: str,
                 settings: dict[str, Any] | None = None,
                 skipped: list[str] | None = None) -> Contact | None:  # fmt: skip
    """Best sendable contact: not in cool-down and (auto contacts) not off-topic."""
    return next(iter(good_contacts(session, cfg, company_id, settings, skipped)), None)


def good_contacts(session: Session, cfg: Config, company_id: str,
                  settings: dict[str, Any] | None = None,
                  skipped: list[str] | None = None) -> list[Contact]:  # fmt: skip
    from ia.discovery import contacts_auto

    out = []
    rows = session.scalars(select(Contact).where(
        Contact.company_id == company_id, Contact.status == "active",
        Contact.email.is_not(None)).order_by(Contact.priority, Contact.id))  # fmt: skip
    for c in rows:
        if queue.in_cooldown(session, cfg, c.id) is not None:
            continue
        why = contacts_auto.low_reason(session, c, settings or {})
        if why is None:
            out.append(c)
        elif skipped is not None:
            skipped.append(f"{c.email}: {why}")
    return out


def target_domain(t: CompanyTarget) -> str | None:
    """The company's domain when it is one of the owner's target_domains."""
    d = json.loads(t.signals_json or "{}").get("_domain", {})
    return d.get("value") if d.get("target") else None


def domain_text(t: CompanyTarget) -> str:
    d = json.loads(t.signals_json or "{}").get("_domain")
    return f"domain {d['value']}" if d else "domain not classified"


def skills_matched(t: CompanyTarget) -> list[str]:
    return json.loads(t.signals_json or "{}").get("skill_overlap", {}).get("matched", [])


def raw_score(t: CompanyTarget) -> float:
    v = json.loads(t.signals_json or "{}").get("_raw_score", {}).get("value")
    return float(v if v is not None else t.score or 0)


def reasons(t: CompanyTarget) -> str:
    """One line from the stored breakdown: skill overlap first, then signals, then points."""
    sig = json.loads(t.signals_json or "{}")
    parts = []
    so = sig.get("skill_overlap")
    parts.append(f"skills {so['note']}" if so else "skills: no data")
    for k in ("india_presence", "ft_roles_india", "intern_history"):
        if k in sig:
            parts.append(f"{k} {sig[k]['value']} ({sig[k].get('note', '')})")
    if "_size_stage" in sig:
        parts.append(f"{sig['_size_stage']['value']:+g} {sig['_size_stage']['note']}")
    for p in sig.get("_discovery", {}).get("items", []):
        parts.append(f"{p['value']:+g} {p['note']}")
    if "_domain" in sig:
        parts.insert(1, f"domain {sig['_domain']['value']}"
                     + ("" if sig["_domain"]["target"] else " (not a target)"))  # fmt: skip
    else:
        parts.insert(1, "domain not classified")
    if "_iit" in sig:
        parts.insert(0, f"{sig['_iit']['value']} founder: \"{sig['_iit']['quote']}\" "
                        f"({sig['_iit']['url']})")  # fmt: skip
    return " · ".join(parts)


def room(session: Session, cfg: Config) -> int:
    live = len(session.scalars(select(Outreach.id).where(Outreach.status.in_(LIVE))).all())
    return max(0, cfg.outreach.daily_cap - queue.sent_today(session, cfg) - live)


def queue_targets(session: Session, cfg: Config, threshold: float, *, min_skills: int = 1,
                  settings: dict[str, Any] | None = None, dry_run: bool = False,
                  top: int = 10) -> dict[str, Any]:  # fmt: skip
    """Queue the best speculative targets (or, with dry_run, list the top `top` that would
    pass both gates, with reasons; `within_cap` says which fit today's room)."""
    from ia.discovery import contacts_auto, fit

    out: dict[str, Any] = {"queued": [], "no_contact": [], "below_threshold": 0,
                           "no_skill_match": 0, "one_skill_only": [],
                           "off_topic_contact": [], "abroad_onsite": 0,
                           "room": 0}  # fmt: skip
    if dry_run:
        out["candidates"] = []
    n = out["room"] = room(session, cfg)
    from ia.discovery import snooze

    # snoozed by the owner: skipped until the date (decision 028)
    done = contacted_companies(session) | snooze.ids(session, queue.local_day_start(cfg).date())
    rows = session.execute(select(CompanyTarget, Company).join(
        Company, Company.id == CompanyTarget.company_id).where(
        CompanyTarget.flag == "speculative", Company.removed_at.is_(None),
        CompanyTarget.score.is_not(None))).all()  # fmt: skip

    ranked = []
    for t, c in rows:
        if not fit.above_cutoff(t, threshold):
            out["below_threshold"] += 1
            continue
        if c.id.lower() in done or c.name.lower() in done:
            continue
        if fit.abroad_onsite(fit.signals(t)):
            out["abroad_onsite"] += 1  # never queued by itself (decision 039); the owner still can
            continue
        n_skills = len(skills_matched(t))
        if n_skills == 0 < min_skills:
            out["no_skill_match"] += 1
            continue
        off: list[str] = []
        people = good_contacts(session, cfg, c.id, settings, off)
        if off:
            out["off_topic_contact"] += [f"{c.id}: {x}" for x in off]
        ranked.append((fit.key(t, people[0].priority if people else None), t, c, people))
    # Fit (domain + skills), then contact quality, then hiring signals.
    for _, t, c, people in sorted(ranked, key=lambda r: r[0]):
        if (n <= 0 and not dry_run) or (dry_run and len(out["candidates"]) >= top):
            break
        if not people:
            out["no_contact"].append(c.id)
            continue
        n_skills = len(skills_matched(t))
        # Skill gate: min_skills, or one skill plus a target domain, or one skill plus an
        # address from the company's careers page.
        dom = target_domain(t)
        if n_skills >= min_skills:
            who, gate = people[0], f"{n_skills} skills"
        elif dom:
            who, gate = people[0], f"1+ skill and target domain {dom}"
        else:
            who = next((p for p in people if contacts_auto.on_careers_page(session, p)), None)
            gate = "1+ skill and a careers-page address"
            if who is None:
                out["one_skill_only"].append(
                    f"{c.id}: {', '.join(skills_matched(t))}; {domain_text(t)}; {people[0].email}")
                continue
        if dry_run:
            ev = session.scalar(select(ContactEvidence).where(
                ContactEvidence.contact_id == who.id).limit(1))  # fmt: skip
            out["candidates"].append({
                "company": c.id, "name": c.name, "score": t.score, "raw": raw_score(t),
                "skills": skills_matched(t), "reasons": reasons(t), "gate": gate,
                "contact": f"{who.name} <{who.email}>", "contact_source": who.source_url,
                "quote": ev.quote if ev else None,
                "within_cap": len(out["candidates"]) < out["room"]})  # fmt: skip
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


def gates(cfg: Config) -> dict[str, Any]:
    from ia.opportunities import scoring

    spec = scoring.load_settings(cfg).get("speculative", {})
    return {"threshold": float(spec.get("fit_threshold", 55)),
            "min_skills": int(spec.get("auto_queue_min_skill_matches", 1))}  # fmt: skip


def plan(cfg: Config, top: int = 10) -> dict[str, Any]:
    """`ia daily --dry-run`: what the queue step would do now. Local data only; every change
    (recomputed scores, context marks) is rolled back."""
    from ia.discovery import contacts_auto
    from ia.discovery import settings as dsettings
    from ia.opportunities import targets

    st = dsettings.load(cfg)
    with session_scope(cfg) as s:
        targets.compute(s, cfg)
        low = contacts_auto.recheck_context(s, st)
        out = queue_targets(s, cfg, **gates(cfg), settings=st, dry_run=True, top=top)
        out["would_mark_low_priority"] = low
        s.rollback()
    return out


def run(cfg: Config, *, force: bool = False, limit: int = 40, gmail_ok: bool | None = None,
        http: httpx.Client | None = None,
        now: datetime | None = None) -> dict[str, Any]:  # fmt: skip
    """Returns the summary. Each step is isolated: one failing step is recorded and the
    rest still run (status `partial`)."""
    from ia.apply import digest, mail, pipeline
    from ia.core.ai import claude_run
    from ia.discovery import contact_sources, contacts_auto, domains, enrich, fit, needs_contact
    from ia.discovery import run as discover_mod
    from ia.discovery import settings as dsettings
    from ia.opportunities import alerts, scoring, scout, targets, web
    from ia.outreach import batch_mail, compose, gmail, personal, send, sync

    day = local_date(cfg, now)
    with session_scope(cfg) as s:
        prev = s.scalar(select(DailyRun).where(DailyRun.run_date == day))
        died = prev is not None and prev.status == "running" and (
            utcnow() - queue.as_utc(prev.started_at) > STALE)  # fmt: skip
        if prev is not None and not force and not died:
            return {"date": day, "already": prev.status, **json.loads(prev.summary_json)}
        if prev is None:
            prev = DailyRun(run_date=day, status="running")
            s.add(prev)
        prev.status, prev.started_at, prev.finished_at = "running", utcnow(), None
        # The "needs a contact" list of the last finished run (today's, with --force).
        last = s.scalar(select(DailyRun).where(DailyRun.summary_json != "{}")
                        .order_by(DailyRun.run_date.desc()).limit(1))  # fmt: skip
        since = queue.as_utc(last.finished_at) if last and last.finished_at else None
        shown_before = (json.loads(last.summary_json).get("steps", {}).get("needs_contact", {})
                        .get("top", []) if last else [])  # fmt: skip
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

        def do_mail() -> Any:
            if not connected:
                return {"skipped": "Gmail not connected"}
            with httpx.Client(timeout=30) as gh:
                return mail.scan(cfg, gmail.Gmail(cfg, gh)).__dict__

        def do_alerts() -> Any:
            if not connected:
                return {"skipped": "Gmail not connected"}
            with httpx.Client(timeout=30) as gh:
                return alerts.scan(cfg, gmail.Gmail(cfg, gh)).__dict__

        def do_applications() -> Any:
            # Off: nothing new is started, but what the owner started still moves on.
            with session_scope(cfg) as s:
                begun = s.scalar(select(Application.id).where(
                    Application.status.in_(pipeline.OPEN)).limit(1))  # fmt: skip
            if not cfg.apply.enabled and begun is None:
                return {"skipped": "off ([apply] enabled)"}
            return pipeline.advance(cfg, http, start_new=cfg.apply.enabled).__dict__

        def do_claude() -> Any:
            if not cfg.apply.run_claude:
                return {"skipped": "off ([apply] run_claude); process the batches by hand"}
            out: dict[str, Any] = {"run": claude_run.run(cfg).__dict__}
            if connected and personal.load(cfg).ready:
                with httpx.Client(timeout=30) as gh:
                    pushed = send.push_drafts(cfg, gmail.Gmail(cfg, gh))
                out["drafts"] = len(pushed["drafted"])
            out["applications"] = pipeline.advance(cfg, http, start_new=False).__dict__
            return out

        def do_scout() -> Any:
            with session_scope(cfg) as s:
                rep = scout.scout(s, cfg, http=http)
                return {"boards": len(rep.boards),
                        "errors": [b["company"] for b in rep.boards if b["status"] != "ok"]}

        def do_discover() -> Any:
            with session_scope(cfg) as s:
                r = discover_mod.discover(s, cfg, http, hn=True, enrich=False)
                return {"yc": r["yc"]["sources"], "new": len(r["yc"].get("added", [])),
                        "hn": r.get("hn", {}).get("status"),
                        "lists": r.get("lists", {})}  # fmt: skip

        st = dsettings.load(cfg)

        def do_enrich() -> Any:
            with session_scope(cfg) as s:
                r = enrich.enrich(s, cfg, http, st, limit=limit)
                return {"pages": r["pages"]["stored"], "probed": r["probed"],
                        "boards": r["boards"], "left": r.get("left", 0)}  # fmt: skip

        def do_contacts() -> Any:
            with session_scope(cfg) as s:
                r = contacts_auto.propose_due(s, cfg, st, http, limit=limit)
                low = contacts_auto.recheck_context(s, st)
                return {"companies": r["companies"], "added": r["added"], "named": r["named"],
                        "marked_low_priority": low}  # fmt: skip

        def do_rank() -> Any:  # new companies get a score, so the next steps take the best first
            with session_scope(cfg) as s:
                return targets.compute(s, cfg)

        def do_contacts_deep() -> Any:
            g = gates(cfg)
            n = int(st.get("contacts", {}).get("deep_per_run", 20))
            with session_scope(cfg) as s:
                targets.compute(s, cfg)
                s.commit()  # recomputed scores; the next lines wait for the network
                it = fit.without_contact(s, cfg, st, **g)
                ids = [c.id for _, c in itertools.islice(it, n)]
                return contact_sources.deepen_top(s, cfg, st, http, ids)

        def do_domains() -> Any:
            spec = scoring.load_settings(cfg)["speculative"].get("domain_fit", {})
            return domains.classify_due(cfg, spec)

        def do_queue() -> Any:
            with session_scope(cfg) as s:
                targets.compute(s, cfg)
                return queue_targets(s, cfg, **gates(cfg), settings=st)

        def do_batch() -> Any:
            with session_scope(cfg) as s:
                if not personal.load(cfg).ready:
                    return {"skipped": "no signature yet (ia outreach setup)"}
                b, problems = compose.export(s, cfg)
                if b is not None:
                    summary["batch_id"] = b.id
                return {"batch": b.id if b else None, "problems": problems}

        def do_needs_contact() -> Any:
            with session_scope(cfg) as s:
                return {"top": [x["company"] for x in needs_contact.top(s, cfg, st)]}

        def do_owner_email() -> Any:
            top = summary["steps"].get("needs_contact", {}).get("top", [])
            if top == shown_before:
                top = []  # the list is repeated only when it changes
            with session_scope(cfg) as s:
                news = digest.text(digest.build(s, cfg, since), cfg)
            batch = None if cfg.apply.run_claude else summary.get("batch_id")
            did = summary["steps"].get("claude", {})
            if why := did.get("error") or did.get("run", {}).get("stopped"):
                subject, body = news or ("[Internships] Claude stopped before finishing", "")
                news = subject, (f"Claude stopped before finishing: {why}\n"
                                 f"The next daily run continues.\n\n{body}")
            if not batch and not top and not news:
                return {"skipped": "nothing to compose, no new company needing a contact"}
            if not connected:
                return {"skipped": "Gmail not connected"}
            with httpx.Client(timeout=30) as gh, session_scope(cfg) as s:
                items = needs_contact.top(s, cfg, st) if top else []
                sent = batch_mail.notify(s, cfg, gmail.Gmail(cfg, gh),
                                         batch, items, news)  # fmt: skip
            return {"message": sent}

        step("sync", do_sync)
        step("mail", do_mail)
        step("alerts", do_alerts)
        step("discover", do_discover)  # first: today's new boards are read by today's scout
        step("scout", do_scout)
        step("rank", do_rank)
        step("enrich", do_enrich)
        step("domains", do_domains)
        step("contacts", do_contacts)
        step("contacts_deep", do_contacts_deep)
        step("applications", do_applications)
        step("queue", do_queue)
        step("batch", do_batch)
        step("claude", do_claude)
        step("needs_contact", do_needs_contact)
        step("owner_email", do_owner_email)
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
