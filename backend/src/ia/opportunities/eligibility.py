"""Deterministic eligibility: ELIGIBLE / INELIGIBLE / UNCERTAIN, with per-rule reasons.

Every rule returns a verdict, a reason, and (when it fired on the JD) the exact JD quote.
The overall verdict is the worst one: INELIGIBLE > UNCERTAIN > ELIGIBLE. Rules never guess:
missing information is UNCERTAIN with what to check. Candidate facts come from
config/scoring.yaml `candidate:` (graduation year, home country) - SPEC §2.2.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from ia.core.ai import rules as jd_rules
from ia.core.ai.schemas import JdExtractOutput
from ia.opportunities import roles

RULES_VERSION = "e1"
_ORDER = {"ELIGIBLE": 0, "UNCERTAIN": 1, "INELIGIBLE": 2}
_BRANCH = re.compile(
    r"\b(computer science|computer engineering|software engineering|electrical|"
    r"electronics|information technology|math\w*|statistics|cs|ece|eee)\b",
    re.I,
)
_NON_SUMMER = re.compile(r"\b(winter|fall|autumn|spring)\b", re.I)
_SUMMER = re.compile(r"\bsummer\b", re.I)


@dataclass
class Reason:
    rule: str
    verdict: str
    reason: str
    quote: str | None = None


@dataclass
class Eligibility:
    verdict: str
    reasons: list[Reason]
    is_research: bool

    def reasons_dicts(self) -> list[dict]:
        return [asdict(r) for r in self.reasons]


def _grad_quote(jd_text: str, year: int) -> str | None:
    for s in jd_rules._sentences(jd_text):
        if str(year) in s:
            return s
    return None


def evaluate(
    *,
    title: str,
    location: str,
    jd_text: str,
    ex: JdExtractOutput | None,
    grad_year: int,
    home_country: str = "India",
) -> Eligibility:
    out: list[Reason] = []
    add = out.append

    # 1. programme the owner can't join (title says PhD / MBA / High School)
    deg = roles.degree_only_title(title)
    if deg:
        add(Reason("degree_program", "INELIGIBLE", f"title is for {deg} students", title))

    # 2. location + work authorization
    locs = " | ".join([location, *(ex.locations if ex else [])])
    # An export-licence clause is not a work-authorization requirement, even if the extractor
    # filed it there (seen live: Cloudflare 8245197). Rule 5 makes it UNCERTAIN instead.
    auth = [
        q for q in (ex.work_authorization if ex else []) if not jd_rules.EXPORT_CONTROL.search(q)
    ]
    in_home = roles.is_india(locs) if home_country == "India" else home_country in locs
    if in_home:
        add(Reason("location", "ELIGIBLE", f"located in {home_country}"))
    elif auth:
        add(
            Reason(
                "work_authorization",
                "INELIGIBLE",
                f"outside {home_country} and the JD requires work authorization",
                auth[0],
            )
        )
    elif roles.is_remote_unspecified(locs):
        add(Reason("location", "UNCERTAIN", "remote; check which countries can apply"))
    else:
        add(
            Reason(
                "location",
                "UNCERTAIN",
                f"outside {home_country} ({location or 'location not stated'}); "
                "work authorization not stated - check before applying",
            )
        )

    # 3. graduation window
    years = ex.graduation_years if ex else []
    if years and grad_year not in years:
        add(
            Reason(
                "graduation_year",
                "INELIGIBLE",
                f"JD accepts graduation years {years}, not {grad_year}",
                _grad_quote(jd_text, years[0]),
            )
        )
    elif years:
        add(Reason("graduation_year", "ELIGIBLE", f"{grad_year} is accepted"))
    else:
        add(Reason("graduation_year", "UNCERTAIN", "graduation year not stated - check"))

    # 4. branch / degree restriction: never auto-decided
    for q in ex.degree_requirements if ex else []:
        if _BRANCH.search(q):
            add(Reason("branch", "UNCERTAIN", "degree field named; owner's branch is PIE", q))
            break

    # 5. export control: extractor quotes, plus a regex backstop over the raw JD
    quotes = list(ex.export_control) if ex else []
    quotes += [s for s in jd_rules.export_control_sentences(jd_text) if s not in quotes]
    if quotes:
        add(Reason("export_control", "UNCERTAIN", "export-control / technology-access clause",
                   quotes[0]))  # fmt: skip

    # 6. season
    if _NON_SUMMER.search(title) and not _SUMMER.search(title):
        m = _NON_SUMMER.search(title)
        add(Reason("season", "UNCERTAIN", f"title says {m.group(0)}, target is summer", title))

    # Title only: the extractor's is_research_role marked "Machine Learning Engineer Intern"
    # (Coinbase, live run) as research; hiding a real engineering role on a model's guess costs
    # more than showing a research one.
    research = bool(re.search(r"\bresearch", title, re.I))
    verdict = max((r.verdict for r in out), key=_ORDER.__getitem__, default="UNCERTAIN")
    return Eligibility(verdict, out, research)
