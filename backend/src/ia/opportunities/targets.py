"""company_targets: computed "posting open" / "speculative" flag + hiring-signal score.

Flag (recomputed on every scout, never written to companies.yaml):
  ignored       mode: ignore
  posting_open  >=1 relevant intern opportunity (target family, not CLOSED) not INELIGIBLE
  speculative   otherwise, or mode: speculative_only (owner override)

Hiring-signal score (speculative ranking), each signal 0..1, weights in config/scoring.yaml.
Signals with no data are left out and the remaining weights renormalized, so a company is
never penalized for data we don't have; the breakdown says which ones were used.
  ft_roles_india   relevant full-time roles in India on its board, n / saturation (cap 1)
  india_presence   any board posting located in India (1/0); pages if there is no board
  intern_history   target-family intern postings seen in any of our snapshots
                   (1.0 in India, 0.5 elsewhere, 0 none)
  skill_overlap    taxonomy skills (rules, no AI) found in its relevant India FT JDs and
                   approved pages: share the owner has confirmed claims for
Then the size/stage adjustment (profiles.py): additive points (startup bonus, large-company
penalty) on that score, clamped to 0..100. It is not a renormalized signal: a bonus or a
penalty has to move the score, and no data adds 0. A company with no signal data at all stays
unscored. Stored in signals_json as `_size_stage`.
Discovered companies (Phase 4) also get `_discovery` points (discovery/rank.py): location
bucket, recent YC batch, intern mention; YC team size stands in for size when nothing better
exists; their yc-oss description counts toward skill overlap.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.ai.rules import find_skills, load_skills
from ia.core.config import Config
from ia.core.models import (
    BoardFetch,
    Company,
    CompanyPage,
    CompanyTarget,
    DiscoveredCompany,
    EligibilityResult,
    Opportunity,
    utcnow,
)
from ia.discovery import domains, iit, rank
from ia.opportunities import boards, profiles, roles, scoring

SIGNALS = ("ft_roles_india", "india_presence", "intern_history", "skill_overlap")


def signals_for(
    session: Session, cfg: Config, c: Company, owner_skills: set[str], settings: dict
) -> dict[str, dict[str, Any]]:
    sig: dict[str, dict[str, Any]] = {}
    fetches = session.scalars(
        select(BoardFetch)
        .where(BoardFetch.company_id == c.id, BoardFetch.status == "ok")
        .order_by(BoardFetch.fetched_at.desc())
    ).all()
    latest = fetches[0] if fetches else None
    summary = json.loads(latest.summary_json) if latest and latest.summary_json else None
    pages = session.scalars(
        select(CompanyPage).where(CompanyPage.company_id == c.id, CompanyPage.status == "approved")
    ).all()

    if summary is not None:
        n = summary["relevant_ft_india"]
        sat = float(settings["speculative"].get("ft_roles_saturation", 10))
        sig["ft_roles_india"] = {
            "value": min(n / sat, 1.0),
            "note": f"{n} relevant FT roles in India",
        }
        sig["india_presence"] = {
            "value": 1.0 if summary["india"] else 0.0,
            "note": f"{summary['india']} of {summary['total']} postings in India",
        }
    elif pages:
        hit = any(roles.is_india(p.text) for p in pages)
        sig["india_presence"] = {"value": 1.0 if hit else 0.0,
                                 "note": "India named on an approved page" if hit else
                                 "India not named on approved pages"}  # fmt: skip

    if fetches:
        india = other = 0
        for f in fetches:
            for i in json.loads(f.summary_json or "{}").get("interns", []):
                if roles.is_target(i["family"]):
                    india += roles.is_india(i["location"])
                    other += not roles.is_india(i["location"])
        v = 1.0 if india else 0.5 if other else 0.0
        sig["intern_history"] = {
            "value": v,
            "note": f"{india} in India, {other} elsewhere, over {len(fetches)} snapshot(s)",
        }

    texts = [p.text for p in pages]
    desc = rank.description_text(session, c.id)
    if desc:
        texts.append(desc)
    if summary and summary.get("relevant_ft_india_ids") and latest and latest.snapshot_path:
        ids = set(summary["relevant_ft_india_ids"])
        texts += [p.text for p in boards.load_snapshot(latest.snapshot_path, latest.ats_kind)
                  if p.external_id in ids]  # fmt: skip
    if texts:
        found = set(find_skills("\n".join(texts), load_skills(cfg.config_dir / "skills.yaml")))
        if found:
            both = sorted(found & owner_skills)
            sig["skill_overlap"] = {
                "value": len(both) / len(found),
                "note": f"{len(both)}/{len(found)} skills: {', '.join(both[:8]) or '-'}",
                "found": sorted(found),
                "matched": both,
            }
    return sig


def score(sig: dict[str, dict[str, Any]], weights: dict[str, float]) -> float | None:
    used = {k: weights[k] for k in SIGNALS if k in sig and weights.get(k)}
    if not used:
        return None
    total = sum(used.values())
    for k, w in used.items():
        sig[k]["weight"] = w
        sig[k]["share"] = round(w / total, 3)
        sig[k]["value"] = round(float(sig[k]["value"]), 3)
    return round(100 * sum(w * sig[k]["value"] for k, w in used.items()) / total, 1)


def compute(session: Session, cfg: Config) -> dict[str, int]:
    settings = scoring.load_settings(cfg)
    spec = settings["speculative"]
    wv = scoring.weights_version(spec, "s")
    owner = scoring.load_profile(session, cfg).skills
    disc = spec.get("discovery", {})
    year = utcnow().year
    flags: Counter = Counter()
    founders = iit.by_company(session)
    for c in session.scalars(select(Company).where(Company.removed_at.is_(None))).all():
        verdicts = session.scalars(
            select(EligibilityResult.verdict)
            .join(Opportunity, Opportunity.id == EligibilityResult.opportunity_id)
            .where(
                Opportunity.company_id == c.id,
                Opportunity.status != "CLOSED",
                Opportunity.role_family.in_(roles.TARGET_FAMILIES),
                EligibilityResult.verdict != "INELIGIBLE",
            )
        ).all()
        if c.mode == "ignore":
            flag = "ignored"
        elif c.mode == "speculative_only" or not verdicts:
            flag = "speculative"
        else:
            flag = "posting_open"
        sig = signals_for(session, cfg, c, owner, settings) if flag != "ignored" else {}
        meta = session.get(DiscoveredCompany, c.id)
        if meta is not None and meta.location_bucket == "REMOTE_FRIENDLY" and sig.get(
                "india_presence", {}).get("value") == 0.0:  # fmt: skip
            # Remote work needs no Indian office: no India presence is "no data", not 0.
            sig.pop("india_presence")
        dom = domains.signal(session, c, spec.get("domain_fit", {}))
        if dom is None and (old := session.get(CompanyTarget, c.id)) is not None:
            # New page text not classified yet: the last answer stands until it is.
            dom = json.loads(old.signals_json or "{}").get("_domain")
        if dom is not None and flag == "speculative":
            sig["_domain"] = dom  # daily's skill gate; not part of the score
        if c.id in founders and flag != "ignored":
            sig["_iit"] = founders[c.id]  # order only (discovery/fit.py); not part of the score
        sig["_open_relevant_interns"] = {"value": len(verdicts)}
        val = score({k: v for k, v in sig.items() if not k.startswith("_")}, spec["weights"])
        raw = val
        ss = profiles.effective(session, c)
        if ss is None and meta and meta.team_size and disc.get("yc_team_size_as_size", True):
            ss = profiles.SizeStage(meta.team_size, None, "YC directory")
        adj = profiles.adjustment(ss, spec.get("size_stage", {}))
        if adj is not None and flag != "ignored":
            sig["_size_stage"] = {"value": adj[0], "note": adj[1]}
            if raw is not None:
                raw += adj[0]
        if meta is not None and flag != "ignored":
            pts = rank.points(session, meta, disc, year)
            if pts:
                sig["_discovery"] = {"value": sum(p["value"] for p in pts), "items": pts}
                if raw is not None:
                    raw += sig["_discovery"]["value"]
        if raw is not None:
            # Shown score is clamped to 0..100; the unclamped total orders ties (e.g. two 100s).
            sig["_raw_score"] = {"value": round(raw, 1)}
            val = round(min(100.0, max(0.0, raw)), 1)
        row = session.get(CompanyTarget, c.id) or CompanyTarget(company_id=c.id)
        row.flag = flag
        row.eligibility = "ELIGIBLE" if "ELIGIBLE" in verdicts else "UNCERTAIN"
        row.eligibility_reason = None
        if flag == "speculative":
            row.eligibility = "UNCERTAIN"  # no posting: never decided by rule
            if meta is not None:
                row.eligibility_reason = rank.ELIGIBILITY_REASON.get(meta.location_bucket)
        row.score, row.signals_json = val, json.dumps(sig)
        row.weights_version, row.computed_at = wv, utcnow()
        session.add(row)
        flags[flag] += 1
    session.flush()
    return dict(flags)
