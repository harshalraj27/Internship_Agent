"""Why a job was rejected, held back, not prepared, left uncertain or scored lower.

Computed from what the rules stored, so it cannot disagree with them: the eligibility reasons, the
score's dimensions, and `pipeline.holds`, the function that decides preparation. It adds no rule.

A finding's `state` says what is known about the requirement:
  confirmed          the posting states it and it is met
  failed             the posting states it and a fact on file contradicts it
  unknown            not stated, not clear, or nothing on file: neither passed nor failed
  not_a_requirement  your own preference or setting, not something the posting asks for
`evidence` holds the posting's own words. When there are none, `evidence_note` says why.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.apply import pipeline
from ia.core.ai import rules as jd_rules
from ia.core.config import Config
from ia.core.models import Application, EligibilityResult, MatchAssessment, Opportunity
from ia.opportunities import dates, eligibility, roles, scoring
from ia.opportunities.scout import stored_text
from ia.outreach import queue

State = Literal["confirmed", "failed", "unknown", "not_a_requirement"]
Effect = Literal["rejected", "held_back", "not_prepared", "uncertain", "downgraded", "none"]
_ORDER = ["rejected", "held_back", "not_prepared", "uncertain", "downgraded", "none"]
_STATE: dict[str, State] = {
    "ELIGIBLE": "confirmed", "INELIGIBLE": "failed", "UNCERTAIN": "unknown"}  # fmt: skip


class Finding(BaseModel):
    rule: str
    requirement: str
    state: State
    effect: Effect
    reason: str
    evidence: list[str]
    evidence_note: str | None
    action: str | None  # what would settle it; None when nothing would
    points: float | None = None  # lost from the 100-point score


class Decision(BaseModel):
    outcome: Literal["not_checked", "rejected", "held_back", "not_prepared", "uncertain", "clear",
                     "started"]  # fmt: skip
    eligibility: eligibility.Status  # from the posting only, never from preferences
    summary: str
    findings: list[Finding]  # the ones that decided the outcome first


# rule -> (what it is about, what settles it when unknown)
_RULES: dict[str, tuple[str, str]] = {
    "degree_program": ("Degree programme", "Ask the employer which degrees they accept."),
    "degree_level": ("Degree level", "Ask the employer which degree levels they accept."),
    "enrolment": ("University you study at",
                  "Ask the employer whether the other route they name is open to you."),
    "education_unclear": ("Studies the posting asks for",
                          "Read the sentence. If unsure, ask the employer whether a student of "
                          "your degree and university can apply."),
    "location": ("Permission to work there",
                 "Ask the employer whether they sponsor a visa or work permit for interns."),
    "work_authorization": ("Permission to work there",
                           "Ask the employer whether they sponsor a work permit for interns."),
    "no_sponsorship": ("Permission to work there", ""),
    "legal_status": ("Citizenship or residence", ""),
    "applicant_location": ("Where applicants must be", ""),
    "visa_possible": ("Permission to work there",
                      "Ask the employer whether they sponsor a work permit for this internship."),
    "permission_unclear": ("Permission to work there",
                           "Ask the employer whether they sponsor a work permit for interns."),
    "visa_offered": ("Permission to work there",
                     "Ask the employer whether the sponsorship covers interns."),
    "graduation_year": ("Graduation date",
                        "Ask the employer which graduation dates they accept."),
    "graduation_window": ("Graduation date",
                          "Ask the employer whether they accept your graduation month."),
    "graduation_inferred": ("Graduation date",
                            "Ask the employer which graduation dates they accept."),
    "branch_only": ("Field of study", "Ask the employer whether they accept your branch."),
    "cgpa": ("CGPA", "Compare the minimum with your own CGPA."),
    "branch": ("Field of study", "Ask the employer whether they accept your field of study."),
    "export_control": ("Export-control clause",
                       "Ask the employer whether this clause applies to your nationality."),
    "season": ("Internship dates", "Check that the dates fit your summer."),
}  # fmt: skip
_MENTIONS = {
    "location": re.compile(r"\bvisas?\b|\bsponsorship\b|work authori[sz]ation|work permit|"
                           r"authori[sz]ed to work|right to work|eligib\w+ to work|"
                           r"employment eligibility|\bcitizenship\b|"
                           r"\b(?:must|only|be an?)\b[^.;]{0,30}\bcitizens?\b", re.I),
    "graduation_year": eligibility._GRADUATE,
    "deadline": dates._CUE,
}  # fmt: skip
_NOT_STATED = {
    "location": "No sentence about visas, sponsorship or work permits was found.",
    "graduation_year": "No sentence about a graduation date was found.",
    "deadline": "No sentence about a deadline was found.",
}
_DISABILITY = re.compile(r"disabilit|accommodation|equal opportunity", re.I)  # legal boilerplate
_PERMISSION = ("Permission to work there", "Countries that can apply")
_NO_TEXT = "The description could not be read, so the posting may still say something about this."


def _evidence(rule: str, jd: str) -> tuple[list[str], str | None]:
    """The posting's sentences on this subject, or why there are none."""
    if not jd:
        return [], _NO_TEXT
    if rule not in _MENTIONS:
        return [], "The rule stored no sentence for this."
    hits = [s for s in jd_rules._sentences(jd) if _MENTIONS[rule].search(s)
            and not _DISABILITY.search(s)]  # fmt: skip
    return hits[:2], None if hits else _NOT_STATED[rule]


def _eligibility(opp: Opportunity, r: dict[str, Any], jd: str) -> Finding:
    rule, state = r["rule"], _STATE[r["verdict"]]
    requirement, action = _RULES.get(rule, (rule.replace("_", " "), "Ask the employer."))
    reason: str = r["reason"]
    if r["quote"]:
        evidence, missing = [r["quote"]], None
        if requirement == "Permission to work there":  # one sentence rarely tells the whole story
            evidence += [q for q in _evidence("location", jd)[0]
                         if q not in r["quote"] and r["quote"] not in q]  # fmt: skip
    else:
        evidence, missing = _evidence(rule, jd)
        if rule == "location" and state == "confirmed":
            requirement, evidence, missing = "Location", [opp.location], None
        elif state != "unknown" and not evidence:
            missing = "The AI reader found this in the posting but stored no sentence."
        elif state == "unknown" and evidence:
            reason = "the posting mentions this, but no clear condition could be read from it"
            missing = "Read these sentences yourself: no rule could decide from them."
    if rule == "location" and r["reason"].startswith("remote"):
        requirement, action = "Countries that can apply", "Check which countries can apply."
    if rule == "graduation_year" and r["quote"] and state == "unknown":
        action = "Read the sentence: two readings of it disagree. If unsure, ask the employer."
    effect: Effect = "none"
    if state == "failed":
        effect = "rejected"
    elif state == "unknown":
        effect = "held_back" if rule in pipeline.CONDITIONS else "uncertain"
    return Finding(rule=rule, requirement=requirement, state=state, effect=effect, reason=reason,
                   evidence=evidence, evidence_note=missing,
                   action=action if state == "unknown" or rule in eligibility.LIKELY
                   else None)  # fmt: skip


def _deadline(opp: Opportunity, jd: str, today: Any) -> Finding:
    f = Finding(rule="deadline", requirement="Application deadline", state="confirmed",
                effect="none", reason=f"open until {opp.deadline}", evidence=[],
                evidence_note=None, action=None)  # fmt: skip
    if opp.deadline is None:
        f.state, f.reason = "unknown", "the application deadline could not be verified"
        f.evidence, f.evidence_note = _evidence("deadline", jd)
        f.action = "Check the date on the job page, and apply early."
        return f
    f.evidence = [opp.deadline_quote] if opp.deadline_quote else []
    f.evidence_note = None if f.evidence else "The date comes from the job board, not the text."
    if opp.deadline < today:
        f.state, f.effect, f.reason = "failed", "not_prepared", f"closed on {opp.deadline}"
    return f


def _preparation(cfg: Config, opp: Opportunity, m: MatchAssessment | None, el: EligibilityResult,
                 jd: str, found: list[Finding]) -> list[Finding]:  # fmt: skip
    """What keeps the job from being prepared automatically, beyond eligibility."""
    out: list[Finding] = []

    def add(rule: str, requirement: str, reason: str, action: str | None,
            evidence: list[str] | None = None, state: State = "not_a_requirement") -> None:
        out.append(Finding(rule=rule, requirement=requirement, state=state, effect="not_prepared",
                           reason=reason, evidence=evidence or [], action=action,
                           evidence_note=None if evidence else
                           "This is your own setting, not a statement in the posting."))

    # Never suggested for a rejected job: preparing it would settle nothing.
    either = None if el.verdict == "INELIGIBLE" else \
        "Choose Prepare application to prepare it anyway."  # fmt: skip
    if opp.status == "CLOSED":
        add("status", "Open posting", "the job board no longer lists it", None)
    elif opp.status == "SKIPPED":
        add("status", "Your choice", "you skipped it", "Shortlist it to bring it back.")
    if not roles.is_target(opp.role_family):
        add("role_family", "Role type", "the title is not one of your target roles "
            f"({opp.role_family.replace('_', ' ')})",
            either, [opp.title])
    if not jd:
        add("description", "Job description", "the job description could not be read",
            "Open the posting and paste its text under Add a job.", state="unknown")
        out[-1].evidence_note = _NO_TEXT
    if m is None:
        add("score", "Match score", "it has no score yet", "The next daily run scores it.")
        out[-1].evidence_note = None
    for rule, why in pipeline.holds(cfg, opp, m, el) if m else []:
        if rule == "abroad":  # the open question about work permission is what holds it
            known = [f for f in found if f.requirement in _PERMISSION]
            for f in known:
                if f.state == "unknown":
                    f.effect, f.action = "not_prepared", " ".join(filter(None, (f.action, either)))
            if not known:
                add(rule, "Permission to work there", why, either, [opp.location], "unknown")
        elif rule == "min_score":
            add(rule, "Your minimum score", why, either)
        elif rule == "research":
            add(rule, "Role type", why, either, [opp.title])
        elif rule == "not_read":
            add(rule, "Skills you have", why,
                "The daily run reads it when the free AI limit allows, India and remote first.",
                state="unknown")  # fmt: skip
            out[-1].evidence_note = "Nothing has been read from the posting yet."
        elif rule == "no_skills":
            add(rule, "Skills you have", why, either and f"Read the posting. {either}",
                state="unknown")  # fmt: skip
            out[-1].evidence_note = "No sentence names a skill from your confirmed claims."
    return out


def _lost(cfg: Config, opp: Opportunity, m: MatchAssessment, jd: str) -> list[Finding]:
    """Where the score lost points. The numbers are the stored ones; nothing is scored here."""
    dims = json.loads(m.dims_json)
    total = sum(d["weight"] for d in dims.values()) or 1
    missing: list[str] = json.loads(m.missing_json)
    out = []
    for key, d in dims.items():
        points = round(100 * d["weight"] * (1 - d["score"]) / total, 1)
        if points <= 0:
            continue
        f = Finding(rule=key, requirement=key.replace("_", " ").capitalize(), state="unknown",
                    effect="downgraded", reason=d["note"], evidence=[], evidence_note=None,
                    action=None, points=points)  # fmt: skip
        if key == "skill_overlap":
            f.requirement = "Skills the posting asks for"
            if missing:
                f.reason = "no confirmed claim of yours shows: " + ", ".join(missing)
                f.evidence = _skill_sentences(cfg, missing, jd)
                f.action = ("If you have really used one of these, add a claim and confirm it. "
                            "Otherwise it stays a gap.")  # fmt: skip
            elif d["note"].endswith("units"):
                f.state, f.reason = "confirmed", (
                    "you match every skill that was read, but few were read, and thin evidence "
                    "counts for less")  # fmt: skip
            else:
                f.action = "Read the posting for the skills it wants."
            f.evidence_note = None if f.evidence else \
                "Skill names come from the requirements read from the posting."  # fmt: skip
        elif key == "project_relevance":
            f.requirement = "A project that shows these skills"
            f.state = "not_a_requirement"
            best = re.fullmatch(r"best: (.+) \((\d+%)\)", d["note"])
            f.reason = f"your closest project, {best[1]}, shows {best[2]} of the skills it names" \
                if best else "none of your projects shows a skill it names"  # fmt: skip
            f.evidence_note = "Compared with your confirmed claims, not with a sentence."
        elif key == "role_alignment":
            f.requirement, f.state, f.evidence = "Role type", "not_a_requirement", [opp.title]
            f.reason = f"{d['note'].replace('_', ' ')} roles are not your first choice"
        elif key == "experience":
            years = [s for s in jd_rules._sentences(jd) if scoring._YEARS.search(s)]
            f.evidence = years[:1] if d["note"].startswith("asks") else []
            if f.evidence:
                f.reason = f"{d['note']} of experience, and nothing on file shows that"
                f.action = "Ask the employer whether this applies to interns."
            else:
                f.reason = "the experience level is not stated"
                f.evidence_note = "No sentence asks for two or more years."
                f.action = "Read the posting for the level they expect."
        elif key == "preference":
            f.requirement, f.state, f.evidence = "Location", "not_a_requirement", [opp.location]
            f.reason = f"{d['note']}; you prefer India"
        out.append(f)
    return sorted(out, key=lambda f: -(f.points or 0))


def _skill_sentences(cfg: Config, labels: list[str], jd: str) -> list[str]:
    """Up to three sentences that name the most of these skills between them."""
    taxonomy = jd_rules.load_skills(cfg.config_dir / "skills.yaml")
    want: dict[str, list[str]] = {}
    for label in labels:
        for n in label.removesuffix(" (preferred)").removeprefix("one of: ").split("/"):
            want[n] = [n, *taxonomy.get(n, [])]
    named = {s: set(jd_rules.find_skills(s, want)) for s in jd_rules._sentences(jd)}
    out: list[str] = []
    while named and len(out) < 3:
        best = max(named, key=lambda s: len(named[s]))
        if not named[best]:
            break
        out.append(best)
        hit = named.pop(best)
        named = {s: names - hit for s, names in named.items()}
    return out


def decision(session: Session, cfg: Config, opp: Opportunity) -> Decision:
    el = session.get(EligibilityResult, opp.id)
    m = session.get(MatchAssessment, opp.id)
    if el is None:
        return Decision(outcome="not_checked", eligibility="unknown", findings=[],
                        summary="Not checked yet. The next daily run checks it.")  # fmt: skip
    jd = stored_text(opp)
    found = [_eligibility(opp, r, jd) for r in json.loads(el.reasons_json)]
    found += [Finding(rule="education_note", requirement="Studies the posting mentions",
                      state="not_a_requirement", effect="none", reason=why, evidence=[s],
                      evidence_note=None, action=None)
              for why, s in eligibility.education_notes(jd)]  # fmt: skip
    found.append(_deadline(opp, jd, queue.local_day_start(cfg).date()))
    found += _preparation(cfg, opp, m, el, jd, found)
    found += _lost(cfg, opp, m, jd) if m else []
    found.sort(key=lambda f: _ORDER.index(f.effect))
    app = session.scalar(select(Application).where(Application.opportunity_id == opp.id))

    def names(effect: str) -> str:
        return ", ".join(dict.fromkeys(f.requirement.lower() for f in found if f.effect == effect))

    top = found[0].effect
    status = eligibility.status(el.verdict, json.loads(el.reasons_json))
    waits = (f"The daily run starts up to {cfg.apply.per_day} a day, best first, and none while "
             f"{cfg.apply.max_waiting} wait for you." if cfg.apply.enabled else
             "Automatic preparation is switched off in your settings.")  # fmt: skip
    if app is not None:
        open_ = names("rejected") or names("held_back")
        return Decision(outcome="started", eligibility=status, findings=found, summary=(
            f"Its application is {app.status.lower()}."
            + (f" Check first: {open_}." if open_ else "")))  # fmt: skip
    if top == "rejected":
        return Decision(outcome="rejected", eligibility=status, findings=found, summary=(
            f"Rejected: {names(top)}. If a sentence below was misread, mark the eligibility as "
            "wrong." if status == "ineligible" else
            f"Probably ruled out: {names(top)}. The posting asks for it and does not say whether "
            "there is another way, so only the employer can confirm it."))  # fmt: skip
    if top == "held_back":
        return Decision(outcome="held_back", eligibility=status, findings=found, summary=(
            f"Held back: the posting names a condition you may not meet ({names(top)}). It is not "
            "prepared unless you choose Prepare application."))  # fmt: skip
    if top == "not_prepared":
        return Decision(outcome="not_prepared", eligibility=status, findings=found,
                        summary=f"Not prepared automatically: {names(top)}.")  # fmt: skip
    if top == "uncertain":
        return Decision(outcome="uncertain", eligibility=status, findings=found, summary=(
            f"Not certain: {names(top)}. "
            + ("You shortlisted it, so it can" if opp.status == "SHORTLISTED" else "It can")
            + f" still be prepared. {waits}"))  # fmt: skip
    return Decision(outcome="clear", eligibility=status, findings=found,
                    summary=f"Nothing holds it back. {waits}")  # fmt: skip
