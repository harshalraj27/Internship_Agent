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

RULES_VERSION = "e3"
_ORDER = {"ELIGIBLE": 0, "UNCERTAIN": 1, "INELIGIBLE": 2}
_BRANCH = re.compile(
    r"\b(computer science|computer engineering|software engineering|electrical|"
    r"electronics|information technology|math\w*|statistics|cs|ece|eee)\b",
    re.I,
)
_NON_SUMMER = re.compile(r"\b(winter|fall|autumn|spring)\b", re.I)
_SUMMER = re.compile(r"\bsummer\b", re.I)


# ---- conditions read from the JD's own words (e2). The extractor drops or shortens many of them
# ("Must graduate before Summer 2028" came back as no year), so they are read here as well.
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_SEASONS = {"spring": (1, 6), "summer": (6, 8), "fall": (9, 12), "autumn": (9, 12),
            "winter": (12, 12)}  # fmt: skip
_DATE = re.compile(
    r"\b(?:(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?|"
    r"(spring|summer|fall|autumn|winter))?[\s,/-]*(?:of\s+)?(20[2-3]\d)\b", re.I)  # fmt: skip
# Not "graduate students" or "graduate program": there the word is a level, not a date.
_GRADUATE = re.compile(
    r"\bgraduat(?:es?|ing|ion)\b(?!\s+(?:stud|program|degree|school|level|research|intern))", re.I)
# "Summer 2027 internship" dates the job, not the graduation.
_JOB_DATE = re.compile(r"\s*(?:\w+\s+)?(?:intern|program|start|cohort|season|full.time)", re.I)
_STUDIES = re.compile(r"\b(pursuing|pursuit|enrolled|graduat\w*|working towards?)\b", re.I)
_HIGHER = re.compile(r"\b(master'?s?|m\.?s\.?c?|ph\.?\s?d|doctoral|doctorate|mba)\b", re.I)
_LOWER = re.compile(r"\b(bachelor'?s?|undergrad\w*|b\.?\s?s\.?c?|b\.?tech|b\.?a|ba/bs|"
                    r"associate'?s?|or higher|or above|(?:college|university) or)\b", re.I)
_PLACES = {
    "the US": r"united states|u\.s\.a?|USA?|american", "Canada": r"canad(?:a|ian)",
    "the UK": r"united kingdom|u\.k\.|UK|british", "Serbia": r"serbian?", "Spain": r"spain|spanish",
    "Germany": r"german(?:y)?", "France": r"france|french", "Ireland": r"ireland|irish",
    "Singapore": r"singapore(?:an)?", "Poland": r"poland|polish", "Israel": r"israeli?",
    "Australia": r"australian?", "the Netherlands": r"netherlands|dutch",
    "Switzerland": r"switzerland|swiss", "Japan": r"japan(?:ese)?", "China": r"china|chinese",
    "Brazil": r"brazil(?:ian)?", "Mexico": r"mexic(?:o|an)", "Europe": r"europe(?:an)?|EU",
}  # fmt: skip
_OPTIONAL = re.compile(r"\b(preferred|nice to have|is a plus|bonus|ideally)\b", re.I)
_SCHOOL = r"(?:universit(?:y|ies)|colleges?|institutions?|schools?|degree program(?:me)?s?)"
_OFFERS_VISA = re.compile(
    r"(?:visa|immigration|relocation and visa) (?:sponsorship|support)[^.\n]{0,40}"
    r"\b(?:available|provided|offered)|"
    r"\b(?:we|will|can|do|happy to|able to) (?:also )?(?:provide |offer )?sponsor(?:ship)?\b"
    r"[^.\n]{0,30}\bvisas?\b|"
    r"\b(?:we|will|can) (?:provide|offer) (?:visa|immigration) (?:sponsorship|support)", re.I)
# A quote the extractor filed under work authorization counts only if it speaks of permission,
# residence or status ("Ability to work onsite in Pittsburgh" was filed there and rejected the job).
_PERMISSION = re.compile(
    r"authori[sz]|\bvisas?\b|permit|permission|citizen|resid(?:ent|en[ct])|national|sponsor|"
    r"eligib|right to work|legal|\bbased\b|(?:US|U\.S\.) persons?|immigra|clearance|green card",
    re.I)  # fmt: skip
_NO = re.compile(r"\b(not|no|unable|cannot|can't|won't|without)\b", re.I)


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


def _when(month: str | None, season: str | None, year: str) -> tuple[int, int]:
    """First and last month a date can mean, as months since year 0."""
    if month:
        a = b = _MONTHS.index(month[:3].lower()) + 1
    else:
        a, b = _SEASONS[season.lower()] if season else (1, 12)
    return int(year) * 12 + a, int(year) * 12 + b


def _show(m: int) -> str:
    y, mo = divmod(m - 1, 12)
    return f"{_MONTHS[mo].title()} {y}"


def graduation(jd_text: str, year: int, month: int) -> Reason | None:
    """The JD's own graduation window against the candidate's month. None: no date is stated."""
    mine = year * 12 + month
    for s in jd_rules._sentences(jd_text):
        g = _GRADUATE.search(s)
        # "If you graduate in 2027, apply to the full-time role" is not a condition of this one
        if g is None or re.search(r"\bapply (?:to|for)\b", s, re.I):
            continue
        near = [d for d in _DATE.finditer(s) if not _JOB_DATE.match(s, d.end())]
        dates = [d for d in near if d.start() >= g.end()] or [
            d for d in near if g.start() - d.end() <= 25]  # fmt: skip
        if not dates:
            continue
        spans = [_when(*d.groups()) for d in dates]
        lo: float = min(a for a, _ in spans)
        hi: float = max(b for _, b in spans)
        lead = s[max(0, dates[0].start() - 25) : dates[0].start()]
        if re.search(r"\bbefore\s*(?:the\s*)?$", lead, re.I):
            lo, hi = float("-inf"), spans[0][0] - 1
        elif re.search(r"\b(?:by|until|no later than)\s*(?:the\s*)?(?:end of\s*)?$", lead, re.I):
            lo = float("-inf")
        if re.search(r"\b(?:or|and) (?:later|after|beyond)\b|\bonwards?\b", s[dates[-1].end() :]
                     ) or re.search(r"\b(?:after|from)\s*$", lead, re.I):  # fmt: skip
            hi = float("inf")
        window = (f"{_show(int(lo)) if lo > 0 else 'any time'} to "
                  f"{_show(int(hi)) if hi != float('inf') else 'any time'}")  # fmt: skip
        me = f"you graduate in {_show(mine)}"
        if lo <= mine <= hi:
            return Reason("graduation_year", "ELIGIBLE", f"accepts {window}; {me}", s)
        off = int(min(abs(mine - lo), abs(mine - hi)))
        if off == 1:  # stated and not met, but close enough that only the employer can say
            why = f"accepts {window}; {me}, one month outside: ask the employer"
            return Reason("graduation_window", "UNCERTAIN", why, s)
        return Reason("graduation_year", "INELIGIBLE", f"accepts {window}; {me}", s)
    return None


def studies(jd_text: str, home_country: str) -> list[Reason]:
    """Degree level and country of enrolment, when the JD limits them."""
    out: dict[str, Reason] = {}
    for s in jd_rules._sentences(jd_text):
        if not _STUDIES.search(s) or _OPTIONAL.search(s):
            continue
        if "degree_level" not in out and _HIGHER.search(s) and not _LOWER.search(s) and re.search(
                r"\b(degree|program|student|ph\.?\s?d|candidate|pursuing)\b", s, re.I):  # fmt: skip
            out["degree_level"] = Reason("degree_level", "INELIGIBLE",
                                         "names only postgraduate degrees", s)  # fmt: skip
        if "enrolment" in out or home_country.lower() in s.lower():
            continue
        for place, pat in _PLACES.items():
            in_place = (rf"\b{_SCHOOL}\b[^.;\n]{{0,25}}\b(?:in|within|across)\s+(?:the\s+)?"
                        rf"(?:{pat})(?!\w)|(?<!\w)(?:{pat})\s+(?:\w+\s+)?{_SCHOOL}\b")  # fmt: skip
            if re.search(in_place, s, re.I):
                other = re.search(r"\bor\b[^.;]{0,20}\bself-taught\b|\bor equivalent\b", s, re.I)
                out["enrolment"] = Reason(
                    "enrolment", "UNCERTAIN" if other else "INELIGIBLE",
                    f"asks for a student of a university in {place}"
                    + ("; it also names another route" if other else ""), s)  # fmt: skip
                break
    return list(out.values())


def visa_offer(jd_text: str) -> str | None:
    return next((s for s in jd_rules._sentences(jd_text)
                 if _OFFERS_VISA.search(s) and not _NO.search(s)), None)  # fmt: skip


def evaluate(
    *,
    title: str,
    location: str,
    jd_text: str,
    ex: JdExtractOutput | None,
    grad_year: int,
    grad_month: int = 6,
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
    # filed it there (seen live: Cloudflare 8245197). Rule 5 makes it UNCERTAIN instead. An offer
    # of sponsorship is not a requirement either.
    auth = [
        q for q in (ex.work_authorization if ex else [])
        if not jd_rules.EXPORT_CONTROL.search(q) and _PERMISSION.search(q) and not visa_offer(q)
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
    elif offer := visa_offer(jd_text):
        add(Reason("visa_offered", "UNCERTAIN", f"outside {home_country}, but the JD offers visa "
                   "sponsorship - check that it covers interns", offer))  # fmt: skip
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

    # 3. graduation window: the JD's own sentence first, then the extractor's years
    years = ex.graduation_years if ex else []
    window = graduation(jd_text, grad_year, grad_month)
    if window and window.verdict == "INELIGIBLE" and grad_year in years:
        window.verdict = "UNCERTAIN"  # two readings of one JD disagree: the owner decides
        window.reason += f"; but {grad_year} was also read as accepted - check"
    if window:
        add(window)
    elif years and grad_year not in years:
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
    out += studies(jd_text, home_country)

    # 4. branch / degree restriction: never decided against the owner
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
