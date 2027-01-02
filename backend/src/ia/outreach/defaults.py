"""Phase 4 email defaults (config/discovery.yaml `compose`), all rules:

  subject   first emails: "<subject_prefix><hook><subject_suffix>", e.g.
            "Any opportunities at Bolna?". Follow-ups keep
            "Re: <original subject>" (decision A); X DMs have no subject.
  required  `required_claims` (e.g. the owner's education claim) are cited in every first
            email when they are CONFIRMED.
  lead      the project to lead with: first `lead_project` rule whose terms appear in the
            company's tags, one-liner and description (directory data), else its approved pages.
  variant   the resume variant for speculative emails, the same way (`variant` rules).
  support   `supporting.project` (the research internship) is never the lead: at most one
            supporting sentence after a lead-project sentence, no numbers, and only when the
            company matches `supporting.terms`; otherwise it is not cited.
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import CompanyPage, DiscoveredCompany, Project, ResumeVariant
from ia.outreach import selection

FIRST_KINDS = ("cold", "referral", "application", "speculative")


def settings(cfg: Config) -> dict[str, Any]:
    p = cfg.config_dir / "discovery.yaml"
    if not p.exists():
        return {}
    import yaml

    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("compose", {}) or {}


def company_text(session: Session, company_id: str | None) -> str:
    if not company_id:
        return ""
    m = session.get(DiscoveredCompany, company_id)
    if m is not None and (m.tags_json != "[]" or m.one_liner or m.description):
        # Directory data only: page footers ("Legal", "Careers") would match terms by accident.
        parts = json.loads(m.tags_json or "[]") + [m.one_liner or "", m.description or ""]
        return "\n".join(parts).lower()
    q = select(CompanyPage.text).where(CompanyPage.company_id == company_id,
                                       CompanyPage.status == "approved")  # fmt: skip
    return "\n".join(t[:3000] for t in session.scalars(q)).lower()


def _has(text: str, term: str) -> bool:
    return re.search(r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?![a-z0-9])", text) is not None


def pick(rules: list[dict[str, Any]], key: str, text: str) -> tuple[str | None, str | None]:
    """(value, matched term) of the first rule with a term in `text`."""
    for r in rules or []:
        for t in r.get("terms", []):
            if _has(text, t):
                return r.get(key), t
    return None, None


def lead_project(session: Session, cfg: Config, company_id: str | None) -> str | None:
    """The lead project's NAME (as claims carry it), or None."""
    s = settings(cfg)
    pid, _ = pick(s.get("lead_project", []), "project", company_text(session, company_id))
    pid = pid or s.get("default_project")
    p = session.get(Project, pid) if pid else None
    return p.name if p else None


def variant(session: Session, cfg: Config, company_id: str | None) -> str | None:
    s = settings(cfg)
    vid, _ = pick(s.get("variant", []), "variant", company_text(session, company_id))
    vid = vid or s.get("default_variant")
    return vid if vid and session.get(ResumeVariant, vid) is not None else None


def for_input(session: Session, cfg: Config, kind: str, company_id: str | None, *,
              has_pages: bool = False) -> dict:  # fmt: skip
    """Extra EmailComposeInput fields for a first email (empty for other kinds). A speculative
    email is written from the company's pages; without any it is the fixed shape (042)."""
    if kind not in FIRST_KINDS:
        return {}
    s = settings(cfg)
    if not s:
        return {}
    sup = s.get("supporting") or {}
    sp = session.get(Project, sup["project"]) if sup.get("project") else None
    text = company_text(session, company_id)
    extra: dict[str, Any] = {}
    if kind == "speculative" and s.get("selection"):
        sel = selection.choose(session, s, company_id)
        if has_pages:
            extra = {"closing": selection.closing(s)}
        elif sel.lead_projects:
            extra = {"selection": sel, "shape": selection.shape(s, sel)}
    return {
        **extra,
        "restricted_project": sp.name if sp else None,
        "restricted_allowed": bool(sp and any(_has(text, t) for t in sup.get("terms", []))),
        "subject_prefix": s.get("subject_prefix"),
        "subject_suffix": s.get("subject_suffix"),
        "required_claim_ids": list(s.get("required_claims", [])),
        "lead_project": lead_project(session, cfg, company_id),
    }
