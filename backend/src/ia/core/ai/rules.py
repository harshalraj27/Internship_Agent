"""Rules backend: deterministic, always available, no network.

Quality is lower than an LLM but every quote it returns is copied from the JD, so its
output passes the same validator. Results are cached as provisional.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel

from ia.core.ai.base import Backend, TaskSpec, check_allowed
from ia.core.ai.schemas import JdExtractInput, JdExtractOutput, SkillGroup


class NoRulesForTask(Exception):
    pass


@lru_cache(maxsize=4)
def load_skills(path: Path) -> dict[str, list[str]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {str(k): [str(a) for a in v] for k, v in data.items()}


def find_skills(text: str, skills: dict[str, list[str]]) -> list[str]:
    found = []
    low = text.lower()
    for canonical, aliases in skills.items():
        for alias in aliases:
            if alias.lower() not in low:  # much cheaper than the regex, which decides
                continue
            # word-ish boundaries that also work for "c++" and "node.js"
            if re.search(rf"(?<![\w+#.]){re.escape(alias)}(?![\w+#])", text, re.IGNORECASE):
                found.append(canonical)
                break
    return found


# Sentence end, but not after "U.S." / "e.g." / "i.e." (the Cloudflare export clause says
# "U.S. Export Administration Regulations" and must stay one quote).
_SENTENCE_END = re.compile(r"(?<=[.!?])(?<!\b[A-Z]\.[A-Z]\.)(?<!\be\.g\.)(?<!\bi\.e\.)"
                           r"(?<!\bPh\.D\.)(?<!\b[BM]\.Tech\.)\s+")


def _sentences(text: str) -> list[str]:
    parts: list[str] = []
    for line in text.split("\n"):
        line = line.strip(" \t-*•")
        if line:
            parts.extend(p.strip() for p in _SENTENCE_END.split(line) if p.strip())
    return parts


_DEGREE = re.compile(
    r"\b(computer science|computer engineering|related (field|discipline|major)|degree in|"
    r"major in|majoring|branch|b\.?tech|bachelor'?s|master'?s|ph\.?d)\b",
    re.I,
)
# Bare "citizenship" / "sponsorship" are left out on purpose: real JDs use them in EEO
# boilerplate and export-licence text (seen in tests/fixtures/jd_public_002.txt).
_AUTH = re.compile(
    r"\b(work authori[sz]ation|authori[sz]ed to work|visas?|immigration|"
    r"(require|need|offer|provide)s?\s+(visa\s+)?sponsorship|"
    r"sponsorship\s+(for|of)\s+(an?\s+)?(work\s+|employment\s+)?visa)\b",
    re.I,
)
_DURATION = re.compile(r"\b\d{1,2}\s*(?:-|–|to)?\s*\d{0,2}\s*(?:weeks?|months?)\b", re.I)
_GRAD_SENTENCE = re.compile(r"\b(graduat\w*|class of|batch of)\b", re.I)
_YEAR = re.compile(r"\b(20[2-3]\d)\b")
_REMOTE_NEGATED = re.compile(r"\b(not|no)\b[^.\n]{0,40}\bremote\b", re.I)
# "remote" only counts in a work-arrangement phrase; jd_public_002 says "remote teams"
# about customers, which says nothing about the role.
_REMOTE_POSITIVE = re.compile(
    r"\b(fully remote|remote[- ](first|friendly|role|position|internship|work|option|"
    r"opportunit\w*|eligible)|work(ing)? remotely|(is|be|are) remote)\b|\(remote\)|:\s*remote\b",
    re.I,
)
_PREFERRED = re.compile(r"\b(preferred|nice to have|bonus|plus)\b", re.I)
_ONE_OF = re.compile(
    r"\b(any one of|one of the following|at least one of|one or more of the following)\b", re.I
)
_MENTIONED = re.compile(
    r"\b(technologies include|tech(nology)? stack|our stack( includes)?|tools include|"
    r"technologies we use|we use)\b",
    re.I,
)
# Export-control / controlled-technology clauses. Shared with the eligibility backstop, which
# runs it over the raw JD so the UNCERTAIN rule never depends on the extractor noticing.
EXPORT_CONTROL = re.compile(
    r"\bexport[- ](control|law|laws|administration|regulations?|licen[cs]es?)\b|"
    r"\bdeemed export|\bITAR\b|\bEAR\b|\bcontrolled (software|technology)\b|"
    r"\btechnology controlled\b",
    re.I,
)


def export_control_sentences(text: str) -> list[str]:
    return [s for s in _sentences(text) if EXPORT_CONTROL.search(s)]


def _work_mode(low: str) -> str:
    """hybrid > remote (unless only mentioned negatively) > onsite > unknown."""
    if "hybrid" in low:
        return "hybrid"
    if _REMOTE_POSITIVE.search(_REMOTE_NEGATED.sub(" ", low)):
        return "remote"
    if _REMOTE_NEGATED.search(low) or re.search(r"\b(on-?site|in office|in-office)\b", low):
        return "onsite"
    return "unknown"


def jd_extract(inp: JdExtractInput, skills_path: Path) -> JdExtractOutput:
    text = inp.jd_text
    low = text.lower()
    skills = load_skills(skills_path)
    sentences = _sentences(text)

    groups = []
    for s in sentences:
        if _ONE_OF.search(s):
            opts = find_skills(s, skills)
            if len(opts) >= 2:
                groups.append(SkillGroup(quote=s, options=opts))
    mentioned_sents = [s for s in sentences if _MENTIONED.search(s) and not _ONE_OF.search(s)]
    special = {g.quote for g in groups} | set(mentioned_sents)
    preferred_text = " ".join(s for s in sentences if _PREFERRED.search(s) and s not in special)
    required_text = " ".join(s for s in sentences if not _PREFERRED.search(s) and s not in special)
    required = find_skills(required_text, skills)
    preferred = [s for s in find_skills(preferred_text, skills) if s not in required]
    in_groups = {o for g in groups for o in g.options}
    mentioned = [
        s
        for s in find_skills(" ".join(mentioned_sents), skills)
        if s not in required and s not in preferred and s not in in_groups
    ]

    mode = _work_mode(low)
    grad_years = {int(y) for s in sentences if _GRAD_SENTENCE.search(s) for y in _YEAR.findall(s)}

    locations = []
    for line in text.split("\n"):
        m = re.match(r"\s*locations?\s*[:\-]\s*(.+)", line, re.I)
        if m:
            locations.append(m.group(1).strip())

    duration = _DURATION.search(text)
    title_text = (inp.title or "") + " " + low[:300]
    return JdExtractOutput(
        is_internship=bool(re.search(r"\bintern(ship)?s?\b", low)),
        role_title=inp.title,
        skills_required=[s for s in required if s not in in_groups],
        skill_groups_one_of=groups,
        skills_preferred=preferred,
        skills_mentioned=mentioned,
        export_control=[s for s in sentences if EXPORT_CONTROL.search(s)],
        graduation_years=sorted(grad_years),
        degree_requirements=[s for s in sentences if _DEGREE.search(s)],
        work_authorization=[s for s in sentences if _AUTH.search(s)],
        locations=locations,
        work_mode=mode,
        duration_text=duration.group(0) if duration else None,
        is_research_role=bool(
            re.search(r"\bresearch (intern|scientist|engineer)", title_text, re.I)
        ),
    )


def run(spec: TaskSpec, inp: BaseModel, *, skills_path: Path) -> BaseModel:
    check_allowed(spec, Backend.RULES)
    if spec.name == "jd_extract":
        assert isinstance(inp, JdExtractInput)
        return jd_extract(inp, skills_path)
    raise NoRulesForTask(f"no rules fallback for {spec.name}; enter it manually")
