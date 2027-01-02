"""Selection before writing (decision 038): which area, projects and lines a speculative first
email uses. Plain rules over facts discovery stored, each with its source; no AI, no page fetch.

The result is saved in the task input (`selection`, `shape`). Every line is approved text from
the config, so tailoring never becomes a claim about the company.
Settings: config/discovery.yaml `compose.selection`.
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.ai.schemas import EmailSelection, EmailSentence, SelectionFact
from ia.core.models import Claim, CompanyPage, DiscoveredCompany, Project

MIN_MATCHES = 2  # fewer distinct matching terms than this = low confidence


def facts(session: Session, company_id: str | None) -> list[tuple[str, str]]:
    """(text, source) of what we collected: directory data, else the approved pages."""
    m = session.get(DiscoveredCompany, company_id) if company_id else None
    out: list[tuple[str, str]] = []
    if m is not None:
        src = m.yc_page or m.website or m.source
        out += [(f"tag: {t}", src) for t in json.loads(m.tags_json or "[]")]
        for text in (m.one_liner, m.description):
            out += [(x.strip(), src) for x in re.split(r"[\r\n]+|(?<=[.!?])\s", text or "")]
    if not out and company_id:
        q = select(CompanyPage).where(CompanyPage.company_id == company_id,
                                      CompanyPage.status == "approved")  # fmt: skip
        for p in session.scalars(q.order_by(CompanyPage.id)):
            out += [(x.strip(), p.url) for x in p.text[:3000].splitlines()]
    return [(t, s) for t, s in out if t]


def matches(terms: list[str], known: list[tuple[str, str]]) -> dict[str, SelectionFact]:
    """Term -> the first fact that contains it. Singular and plural count once."""
    out: dict[str, SelectionFact] = {}
    for term in terms:
        key = term.lower().removesuffix("s")
        rx = re.compile(rf"(?<![a-z0-9]){re.escape(key)}s?(?![a-z0-9])", re.I)
        hit = next(((t, s) for t, s in known if rx.search(t)), None)
        if hit and key not in out:
            out[key] = SelectionFact(term=term, text=hit[0][:200], source=hit[1])
    return out


def choose(session: Session, compose: dict[str, Any], company_id: str | None) -> EmailSelection:
    cfg = compose["selection"]
    known = facts(session, company_id)
    # max() keeps the first of equals, so the order in the config breaks ties.
    area, why = max(((a, matches(a["terms"], known)) for a in cfg["areas"]),
                    key=lambda x: len(x[1]))  # fmt: skip
    high = len(why) >= MIN_MATCHES
    rules = {r["project"]: r["terms"] for r in compose.get("lead_project", [])}
    default = cfg["default"]
    finished = [p for p in default["projects"]
                if p in cfg["project_lines"] and (row := session.get(Project, p)) is not None
                and row.status == "completed"
                and session.scalar(select(Claim.id).where(
                    Claim.project_id == p, Claim.status == "CONFIRMED").limit(1))]  # fmt: skip
    by_project = {p: matches(rules.get(p, []), known) if high else {} for p in finished}
    # Most matches first; a tie goes to the earlier `lead_project` rule, no matches to the default.
    order = list(rules)
    lead = sorted(finished, key=lambda p: (-len(by_project[p]),
                                           order.index(p) if by_project[p] else 0))[:2]  # fmt: skip
    current = matches(cfg["current"]["terms"], known) if high else {}
    wanted = bool(current) if high else default["mention_current"]
    ids = cfg["current"].get("claims") or []
    backed = bool(ids) and all(
        (c := session.get(Claim, i)) is not None and c.status == "CONFIRMED" for i in ids)

    used = list({f.term.lower(): f for d in (why, *by_project.values(), current)
                 for f in d.values()}.values()) if high else []  # fmt: skip
    if high:
        said = "; ".join(f'"{f.text[:70]}" ({f.source})' for f in list(why.values())[:2])
        rationale = f"Area from {said}."
        if lead and by_project[lead[0]]:
            terms = ", ".join(f.term for f in list(by_project[lead[0]].values())[:3])
            rationale += f" {lead[0]} first: matches {terms}."
    else:
        area = next(a for a in cfg["areas"] if a["phrase"] == default["area"])
        rationale = f"Default: only {len(why)} matching fact(s) in what we collected."
    if wanted and not backed:
        rationale += " Current project wanted, but it has no confirmed claim, so it is left out."
    return EmailSelection(
        area_phrase=area["phrase"], area_claim_ids=area["claims"], lead_projects=lead,
        mention_current=wanted and backed, rationale=rationale,
        confidence="high" if high else "low", facts=used,
    )  # fmt: skip


def shape(compose: dict[str, Any], sel: EmailSelection) -> list[EmailSentence]:
    """The whole email, from the config's approved lines."""
    cfg = compose["selection"]
    t = cfg["lines"]
    projects = [cfg["project_lines"][p] for p in sel.lead_projects]
    lines = [
        EmailSentence(text=t["intro"].format(area=sel.area_phrase), kind="candidate_fact",
                  claim_ids=[*compose.get("required_claims", []), *sel.area_claim_ids]),
        EmailSentence(text=t["ask"], kind="connective"),
        EmailSentence(text=t["lead_in"], kind="connective", new_paragraph=True),
        *(EmailSentence(text=f"- {p['text']}", kind="candidate_fact", claim_ids=p["claims"])
          for p in projects),
    ]  # fmt: skip
    if sel.mention_current:
        lines.append(EmailSentence(text=t["current"], kind="candidate_fact", new_paragraph=True,
                               claim_ids=cfg["current"]["claims"]))  # fmt: skip
    return lines + closing(compose)


def closing(compose: dict[str, Any]) -> list[EmailSentence]:
    """The last lines of every speculative email: where the code is, and the resume."""
    t = compose["selection"]["lines"]
    return [EmailSentence(text=t[k], kind="connective", new_paragraph=True)
            for k in ("code", "close")]  # fmt: skip
