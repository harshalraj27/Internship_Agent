"""Deterministic title -> role family, intern and India detection.

How a title is classified, in order:
1. Hard exclusions: the role itself is not engineering (sales/solutions/forward-deployed
   engineer, customer-facing architect, success manager, PM, designer, recruiter, ...).
2. Does the title name an engineering role ("engineer", "developer", "scientist", "MTS", ...)?
   If not, soft exclusions apply: team or domain words such as marketing, finance, people,
   legal, content. These only decide when there is no engineering role noun, so
   "Software Engineer, Stripe Tax" is still SWE but "Tax Intern" is excluded.
3. Engineering families in priority order (more specific first). A title with neither a role
   noun nor "intern" is "other": "AI Deployment Strategist" is not an ML role.

Tested on real titles from public boards (tests/fixtures/board_titles.tsv).
"""

from __future__ import annotations

import re


def _rx(body: str) -> re.Pattern[str]:
    return re.compile(rf"\b({body})\b", re.I)


# 1. the role itself is not engineering, whatever team it sits in
_HARD: list[tuple[str, re.Pattern[str]]] = [
    (
        "customer_facing",
        _rx(
            r"sales (engineer\w*|executive|representative|development|manager|director|"
            r"specialist|lead|intern\w*|associate|analytics|operations|enablement|strategy)|"
            r"pre-?sales|"
            r"solutions? (engineer\w*|architects?|consultant|specialist|lead|strategist)|"
            r"(enterprise|customer|ecosystem|field|partner|deployment|cloud|ai|applied ai|"
            r"technical|enablement) architects?|architect, ai|"
            r"forward[- ]deploy\w*|sales engineer\w*|field engineer\w*|customer engineer\w*|"
            r"support engineer\w*|(account|partner) engineer\w*|technical services|"
            r"(customer|technical|ai) success|success manager|"
            r"technical account|account (executive|manager|director)|"
            r"consult(ant|ing)|professional services|implementation (engineer|consultant|"
            r"manager|specialist)|developer (advoca\w*|relations|engagement|evangel\w*|gtm)|"
            r"devrel|community engineer|gtm|sdr|bdr|adr"
        ),
    ),
    (
        "non_engineering",
        _rx(
            r"product manag\w*|program manag\w*|project manag\w*|associate product manager|apm|"
            r"product design\w*|designer|content design|"
            r"(ux|user|market|product)( \w+)? research\w*|"
            r"technical writ\w*|technical documentation|business systems|people systems|"
            r"salesforce|workday|servicenow|netsuite|sap|enterprise (systems|applications)|"
            r"financial data analyst|product finance|finance director"
        ),
    ),
    ("marketing", _rx(r"(technical|product|developer) marketing")),
    ("recruiting_hr", _rx(r"recruit\w*|talent (acquisition|partner)|sourcer|hrbp|compensation")),
]

_ROLE_NOUN = re.compile(
    r"\b(engineer\w*|backendengineer|developer(?!\s+(platform|community|experience|foundations|"
    r"and|advocate|relations|ecosystem|tools|productivity|programs?|marketing|content|success)"
    r"\b)|scientist|science|programmer|member of (the )?technical staff|mts|sde|swe|"
    r"data analyst|researcher|research|software development|web development|full[- ]?stack|"
    r"tech lead)\b",
    re.I,
)

# 2. team / domain words: exclude only when no engineering role noun is present
_SOFT: list[tuple[str, re.Pattern[str]]] = [
    (
        "recruiting_hr",
        _rx(
            r"people|human resources|hr|benefits|payroll|candidate experience|employer brand|"
            r"learning & development|employee"
        ),
    ),
    (
        "marketing",
        _rx(
            r"marketing|brand|communications|pr|social media|demand gen\w*|events?|copywriter|"
            r"community"
        ),
    ),
    (
        "customer_facing",
        _rx(
            r"sales|customer\w*|accounts?|partner\w*|channel|support|enablement|"
            r"business development|technical services"
        ),
    ),
    (
        "non_engineering",
        _rx(
            r"finance|financial|accounting|accountant|legal|counsel|paralegal|tax|treasury|"
            r"procurement|sourcing|audit|controller|risk|compliance|regulatory|privacy|"
            r"affairs|government|policy|strategy|operations|investment|investor|ventures|"
            r"capital markets|content|executive assistant|office|facilities|workplace|"
            r"corporate development|translator|annotation"
        ),
    ),
]

# 3. engineering families, most specific first
_FAMILIES: list[tuple[str, re.Pattern[str]]] = [
    ("genai", _rx(r"gen ?ai|generative ai|llms?|large language models?")),
    (
        "ml_systems",
        _rx(
            r"(ml|machine learning|ai) (infra\w*|platform|systems?|ops)|mlops|inference|"
            r"model serving|training infra\w*|gpu|cuda|(ml|ai) compiler\w*"
        ),
    ),
    (
        "ml",
        _rx(
            r"machine learning|ml|deep learning|ai engineer\w*|ai (scientist|research\w*|"
            r"intern\w*|software|developer)|applied (ai|scien\w*)|artificial intelligence|"
            r"computer vision|nlp|research (engineer\w*|scientist|science|intern\w*)|"
            r"researcher|research|perception|recommend\w*|search relevance|ranking"
        ),
    ),
    ("data_eng", _rx(r"data engineer\w*|analytics engineer\w*|data platform|etl")),
    (
        "data_science",
        _rx(r"data scien\w*|data analyst|analytics|quantitative|statistic\w*|decision scien\w*"),
    ),
    ("security", _rx(r"security|appsec|infosec|detection|threat")),
    ("mobile", _rx(r"ios|android|mobile")),
    ("frontend", _rx(r"front-?end|ui|ux engineer|web engineer\w*")),
    ("ml", _rx(r"ai")),  # any other AI title with an engineering role noun
    (
        "infra",
        _rx(
            r"site reliability|sre|devops|infrastructure|platform engineer\w*|"
            r"cloud engineer\w*|systems engineer\w*|network engineer\w*|"
            r"production engineer\w*|release engineer\w*|kubernetes"
        ),
    ),
    (
        "backend",
        _rx(
            r"back-?end|backendengineer|apis?|distributed systems?|server|databases?|storage|"
            r"core (engineer\w*|services?)"
        ),
    ),
    (
        "sde",
        _rx(
            r"software (engineer\w*|developer|development)|sde|swe|developer|"
            r"engineering intern\w*|programmer|full[- ]?stack|member of technical staff|mts"
        ),
    ),
]

# Engineering that is not software: "Mechanical Engineering Intern" is not an SDE role.
_NOT_SOFTWARE = _rx(
    r"mechanical|electrical|manufactur\w*|supplier|hardware|fpga|asic|rf|civil|chemical|"
    r"structural|industrial|thermal|materials|biomedical|simulation|avionics|propulsion|"
    r"process engineer\w*|quality engineer\w*|"
    r"social scien\w*|content research|clinical|biolog\w*|chemistry"
)
_SOFTWARE = _rx(
    r"software|ml|ai|machine learning|deep learning|data|backend|full[- ]?stack|developer|"
    r"computer|llms?|sde|swe|nlp|vision"
)

TARGET_FAMILIES = frozenset({"ml", "genai", "ml_systems", "data_science", "backend", "sde"})
EXCLUDED_FAMILIES = frozenset({"customer_facing", "non_engineering", "recruiting_hr", "marketing"})

# role-alignment score per family (scoring dimension "role alignment")
ALIGNMENT: dict[str, float] = {
    "ml": 1.0, "genai": 1.0, "ml_systems": 1.0, "backend": 1.0, "sde": 1.0,
    "data_science": 0.8, "data_eng": 0.7, "infra": 0.6,
    "frontend": 0.4, "mobile": 0.4, "security": 0.4, "other_eng": 0.3,
}  # fmt: skip

# which resume-variant role tags (variants.yaml role_families) suit each family
VARIANT_TAGS: dict[str, set[str]] = {
    "ml": {"ml"}, "genai": {"genai", "ml"}, "ml_systems": {"ml", "backend"},
    "data_science": {"data_science", "ml"}, "backend": {"backend", "sde"},
    "sde": {"sde", "backend"}, "data_eng": {"backend", "data_science"},
    "infra": {"backend", "sde"},
}  # fmt: skip

_INTERN = re.compile(r"\b(intern(ship)?s?|co-?op)\b", re.I)
_INDIA = re.compile(
    r"\b(india|bengaluru|bangalore|hyderabad|pune|mumbai|gurgaon|gurugram|noida|"
    r"(new )?delhi|chennai|ahmedabad|kolkata|jaipur|kochi|indore|chandigarh|"
    r"bombay|madras|calcutta|cochin|secunderabad|mysore|mysuru|coimbatore|trivandrum|"
    r"thiruvananthapuram|faridabad|ghaziabad|mohali)\b",
    re.I,
)
_NCR = re.compile(r"\bncr\b", re.I)  # also the name of Metro Manila region
_NOT_DELHI_NCR = re.compile(r"\b(philippines|manila|makati|taguig|quezon)\b", re.I)
_REMOTE = re.compile(r"\bremote\b", re.I)
_DEGREE_ONLY = re.compile(r"\b(phd|ph\.d|doctoral|mba|high school)\b", re.I)


def classify(title: str) -> str:
    """Role family of a job title: an excluded family, an engineering family, or "other"."""
    for name, pat in _HARD:
        if pat.search(title):
            return name
    noun = _ROLE_NOUN.search(title)
    if not noun:
        for name, pat in _SOFT:
            if pat.search(title):
                return name
        if not _INTERN.search(title):
            return "other"
    if _NOT_SOFTWARE.search(title) and not _SOFTWARE.search(title):
        return "other_eng"
    for name, pat in _FAMILIES:
        if pat.search(title):
            return name
    return "other_eng" if noun else "other"


def is_target(family: str) -> bool:
    return family in TARGET_FAMILIES


def is_intern(title: str, employment_type: str = "") -> bool:
    return bool(_INTERN.search(title)) or "intern" in employment_type.lower()


def is_india(location: str) -> bool:
    loc = location or ""
    return bool(_INDIA.search(loc)) or (
        bool(_NCR.search(loc)) and not _NOT_DELHI_NCR.search(loc))  # fmt: skip


_REMOTE_ONLY = re.compile(r"^(fully |100% )?(remote|anywhere|worldwide|global)( work)?$", re.I)


def is_remote_unspecified(location: str) -> bool:
    """Remote with no country: every location part is just "Remote"/"Anywhere". "US - Remote"
    or "Remote, Canada" names a country, so it is outside India, not unspecified."""
    parts = [p.strip(" -()") for p in re.split(r"[|;,/]", location or "") if p.strip(" -()")]
    return bool(parts) and all(_REMOTE_ONLY.match(p) for p in parts) and not is_india(location)


def degree_only_title(title: str) -> str | None:
    """'PhD', 'MBA' or 'High School' in the title: a program the owner can't apply to."""
    m = _DEGREE_ONLY.search(title)
    return m.group(0) if m else None
