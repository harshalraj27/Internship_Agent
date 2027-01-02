"""Answers for an application form, each with its kind and source.

  fact       copied from the owner's resume, scoring.yaml or data/candidate/application.toml
  written    free text from confirmed claims (a PERSONAL Claude Code batch, `application_answers`)
  sensitive  work authorisation, visas, demographics, legal statements, pay: never answered,
             never suggested, never reused. The owner answers on the form itself. One exception
             the owner asked for (decision 043): `authorized_only_in_india`.
  unknown    nothing on file. The owner's answer is reused when the same question comes up again.

application.toml (optional, written by the owner only):

    phone = "+91 ..."
    city = "Roorkee"
    authorized_only_in_india = true   # jobs abroad: not authorized to work, needs sponsorship
    [answers]                      # question text (or a part of it) = your answer
    "How did you hear about" = "Company careers page"
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.ai.schemas import (
    ApplicationAnswersInput,
    ApplicationAnswersOutput,
    ComposePage,
    FormQuestion,
)
from ia.core.config import Config
from ia.core.models import (
    Application,
    ApplicationAnswer,
    Company,
    CompanyPage,
    Opportunity,
    OpportunitySource,
    utcnow,
)
from ia.opportunities import roles
from ia.outreach import compose, style, validate
from ia.profile import resume_tex, variants

TASK = "application_answers"
OWNER = "you"  # the `source` of an answer the owner typed
WORDS = 120

# Checked first, on purpose: a question that touches any of these is never answered.
SENSITIVE = re.compile(
    r"authori[sz]|right to work|work (permit|eligib)|eligib\w* to work|legally|sponsor|\bvisa|"
    r"immigra|citizen|national(ity| origin)|\b(F-?1|CPT|OPT|H-?1B)\b|gender|pronoun|\bsex\b|"
    r"\brac(e|ial)\b|ethnic|hispanic|latin[oax]|veteran|military|disab|accommodat|religio|"
    r"sexual|orientation|lgbt|transgender|date of birth|birth ?date|\bage\b|criminal|convict|"
    r"felony|certif(y|ication that)|acknowledg|privacy|consent|\bagree|i (understand|confirm|"
    r"declare|attest)|signature|terms (and|of|&)|export|sanction|clearance|salary|"
    r"compensation|background check|drug|complian|contact your (current|previous)|"
    r"social security|passport|aadhaar|\bpan\b|marital|pregnan|family member|relative",
    re.I)  # fmt: skip

# The two plain yes/no questions `authorized_only_in_india` answers, for a job abroad. Anything
# worded differently stays with the owner.
_MAY_WORK = re.compile(
    r"^(are|do) you (currently |legally |have (the |a )?(valid )?(legal )?)*"
    r"(authori[sz]ed|eligible|permitted|right|permission) to work (full-time |lawfully |legally )*"
    r"in\b", re.I)  # fmt: skip
_NEEDS_VISA = re.compile(r"^(do|will|would) you\b[^?]*\b(require|need)\b[^?]*"
                         r"\b(sponsor|visa\b|work permit)", re.I)  # fmt: skip
_TWO_WAYS = re.compile(r"\b(india|not|unless|without|already|other than|reside|live|located|"
                       r"you are (now|currently)|(and|or) (are|can|do|have)|and will)\b", re.I)

_FACTS: list[tuple[str, re.Pattern[str]]] = [
    (k, re.compile(p, re.I))
    for k, p in (
        ("", r"if different|previous employer|current employer|referr|emergency|\bscale\b"),
        ("first_name", r"^(legal |given )?first name|^given name"),
        ("last_name", r"^(legal )?last name|surname|^family name"),
        ("preferred_name", r"preferred (first )?name"),
        ("name", r"^(your |full |legal |candidate )*(full )?name$"),
        ("email", r"^(your |personal |contact )?e-?mail( address)?$"),
        ("phone", r"^(your |mobile |contact )*(phone|mobile|telephone|cell)( ?(number|no\.?))?$"),
        ("linkedin", r"linkedin"),
        ("github", r"git ?hub"),
        ("website", r"^(personal )?(website|portfolio|blog)( url| link)?$"),
        ("country", r"^country( of residence)?$|country (where|in which) you (currently )?(reside|"
                    r"live)|^(please select )?your country of residence"),
        ("city", r"^(current |your )?(city|location)( \(city\))?$|where are you (currently )?"
                 r"(based|located)|^current location"),
        ("graduation", r"graduat\w+ (date|month|year)|(expect|anticipate)\w* (to )?graduat|"
                       r"when (do|will) you graduat|year of graduation|complete your program"),
        ("cgpa", r"\bc?gpa\b"),
        ("discipline", r"^(your )?(discipline|major|field of study|area of study|branch)$|"
                       r"^what is your major"),
        ("degree", r"^(your )?degree( type)?$|what degree are you|^level of (education|study)"),
        ("school", r"^(your |current )?(school|university|college|institution)( name)?$|"
                   r"(which|what) (school|university|college) (do|are) you"),
    )
]  # fmt: skip
_FREE_TEXT = re.compile(r"\b(why|describe|tell us|explain|what (excites|interests|motivates)|"
                        r"share (a|an) (project|example)|cover letter)\b", re.I)  # fmt: skip
_RELATIVE = re.compile(r"\b(before|prior|after|earlier|later|or|not|other|between|beyond)\b", re.I)
_MONTHS = "January February March April May June July August September October November December"


class FactsError(Exception):
    pass


@dataclass
class Facts:
    values: dict[str, tuple[str, str]] = field(default_factory=dict)  # key -> (value, source)
    answers: dict[str, str] = field(default_factory=dict)  # the owner's own question -> answer
    no_permit: bool = False  # the owner said so, and this job is outside India

    def put(self, key: str, value: str | None, source: str) -> None:
        if value and value.strip():
            self.values[key] = (value.strip(), source)


@dataclass
class Question:
    text: str
    required: bool = False
    options: list[str] = field(default_factory=list)
    kind: str = "text"  # text | long | select | file


# ---------------------------------------------------------------------------- owner's facts


def facts(cfg: Config, variant_id: str, location: str = "") -> Facts:
    """Identity and education exactly as the owner's own resume states them, then the owner's
    application.toml on top. Anything not found stays missing. `location`: of the job."""
    f = Facts()
    v = variants.get_variant(cfg, variant_id)
    tex = (cfg.resumes_dir / v.file).read_text(encoding="utf-8").replace("\r\n", "\n")
    src = f"your resume ({v.file})"
    head = tex.split(r"\begin{document}", 1)[-1].split(r"\section", 1)[0]
    if m := re.search(r"\\scshape\s+([^}\\]+)", head):
        name = m.group(1).strip()
        f.put("name", name, src)
        first, _, last = name.partition(" ")
        f.put("first_name", first, src)
        f.put("last_name", last, src)
    for key, pattern in (("email", r"\\href\{mailto:([^}]+)\}"),
                         ("linkedin", r"\\href\{(https?://(?:www\.)?linkedin\.com/[^}]+)\}"),
                         ("github", r"\\href\{(https?://github\.com/[^}]+)\}")):  # fmt: skip
        if m := re.search(pattern, head):
            f.put(key, m.group(1).replace(r"\_", "_"), src)
    for line in head.split("\n"):
        plain = re.sub(r"\\\\.*$|\\vspace\{[^}]*\}|\\small", "", line).strip()
        if m := re.fullmatch(r"([A-Z][\w .'-]+), (?:[A-Z][\w .'-]+, )?([A-Z][\w .'-]+)", plain):
            f.put("city", m.group(1), src)
            f.put("country", m.group(2), src)
    edu = re.search(r"\\section\{Education\}.*?\\resumeSubheading\s*"
                    r"\{([^{}]*)\}\s*\{([^{}]*)\}\s*\{((?:[^{}]|\{[^{}]*\})*)\}",
                    tex, re.S)  # fmt: skip
    if edu:
        school, dates, degree = (resume_tex.clean(x) for x in edu.groups())
        f.put("school", school, src)
        if m := re.search(r"([A-Z][a-z]+ 20\d\d)\s*$", dates):
            f.put("graduation", m.group(1), src)
        if m := re.search(r"CGPA:?\s*([\d.]+\s*/\s*[\d.]+)", degree):
            f.put("cgpa", m.group(1), src)
        title = re.split(r"\s*CGPA|\s*\\hfill", degree)[0].strip(" |,")
        if m := re.fullmatch(r"(.+?) in (.+)", title):
            f.put("degree", m.group(1), src)
            f.put("discipline", m.group(2), src)
    path = cfg.candidate_dir / "application.toml"
    if path.exists():
        try:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as e:
            raise FactsError(f"application.toml is not valid TOML: {e}") from None
        for k, val in raw.items():
            if isinstance(val, str):
                f.put(k, val, "application.toml")
        f.no_permit = raw.get("authorized_only_in_india") is True and bool(location) and not (
            roles.is_india(location) or roles.is_remote_unspecified(location))  # fmt: skip
        f.answers = {str(k): str(val) for k, val in raw.get("answers", {}).items()}
    return f


# ------------------------------------------------------------------------------- deciding


def _option(key: str, value: str, options: list[str]) -> str | None:
    """The one option that says exactly the fact, or None. Never the nearest one."""
    if hit := next((o for o in options if o.strip().lower() == value.lower()), None):
        return hit
    plain = [o for o in options if not _RELATIVE.search(o)]
    if key == "graduation":
        month, _, year = value.partition(" ")
        exact = [o for o in plain if year in o and re.search(rf"\b{month[:3]}", o, re.I)]
        year_only = [o for o in plain if o.strip() == year]
        found = exact or year_only
    elif key == "degree" and re.match(r"B\.?\s?(Tech|E|Sc|S)\b", value):
        found = [o for o in plain if re.search(r"\bbachelor", o, re.I)]
    else:
        return None
    return found[0] if len(found) == 1 else None


def decide(q: Question, f: Facts, remembered: dict[str, str] | None = None) -> tuple[
        str, str | None, str | None]:  # fmt: skip
    """(kind, answer, source)."""
    label = " ".join(q.text.split()).strip(" *:")
    if f.no_permit and not _TWO_WAYS.search(label) and (
            not q.options or sorted(o.strip().lower() for o in q.options) == ["no", "yes"]):
        said = "No" if _MAY_WORK.search(label) else "Yes" if _NEEDS_VISA.search(label) else None
        if said:
            chosen = next((o for o in q.options if o.strip().lower() == said.lower()), said)
            return "fact", chosen, "you: authorized to work only in India"
    if SENSITIVE.search(label) or any(SENSITIVE.search(o) for o in q.options):
        return "sensitive", None, None
    if q.kind == "file":
        return "unknown", None, "a file: attach it on the form yourself"
    low = label.lower()
    for text, answer in f.answers.items():
        if text.lower() in low and (not q.options or answer in q.options):
            return "fact", answer, "application.toml"
    key = next((k for k, p in _FACTS if p.search(label)), "") if q.kind != "long" else ""
    if key and key in f.values:
        value, source = f.values[key]
        if not q.options:
            return "fact", value, source
        if chosen := _option(key, value, q.options):
            return "fact", chosen, source
    if remembered and (answer := remembered.get(low)) and (not q.options or answer in q.options):
        return "fact", answer, "your earlier answer to the same question"
    if not q.options and not key and (q.kind == "long" or _FREE_TEXT.search(label)):
        return "written", None, None
    return "unknown", None, None


# -------------------------------------------------------------------------------- the form

_GH_KINDS = {"textarea": "long", "input_file": "file", "multi_value_single_select": "select",
             "multi_value_multi_select": "select"}  # fmt: skip


def greenhouse(token: str, job_id: str, http: httpx.Client) -> list[Question]:
    """The real form of a Greenhouse job, from its public API."""
    r = http.get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{job_id}",
                 params={"questions": "true"})  # fmt: skip
    r.raise_for_status()
    data = r.json()
    out = []
    for q in [*(data.get("questions") or []), *(data.get("location_questions") or [])]:
        fields = q.get("fields") or [{}]
        if fields[0].get("type") == "input_hidden":
            continue
        label = " ".join((q.get("label") or "").split())
        if not label or re.match(r"(resume|cv)\b", label, re.I):
            continue  # the resume is attached separately
        out.append(Question(label, bool(q.get("required")),
                            [str(v["label"]) for v in fields[0].get("values") or []],
                            _GH_KINDS.get(fields[0].get("type", ""), "text")))  # fmt: skip
    for block in data.get("compliance") or []:
        out += [Question(" ".join(q["label"].split()), bool(q.get("required")), [], "select")
                for q in block.get("questions") or [] if q.get("label")]  # fmt: skip
    return out


# What other portals usually ask; the real form is read when it is opened (fill.py).
USUAL = [Question("First name", True), Question("Last name", True), Question("Email", True),
         Question("Phone", True), Question("LinkedIn"), Question("GitHub"),
         Question("University"), Question("Degree"), Question("Graduation date"),
         Question("Why are you interested in this role?", kind="long")]  # fmt: skip


def remembered(session: Session) -> dict[str, str]:
    """Short answers the owner typed before, by question. Free text is written per company."""
    rows = session.scalars(select(ApplicationAnswer).where(
        ApplicationAnswer.source == OWNER, ApplicationAnswer.answer.is_not(None),
        ApplicationAnswer.kind == "unknown").order_by(ApplicationAnswer.id))  # fmt: skip
    return {" ".join(r.question.split()).strip(" *:").lower(): r.answer or "" for r in rows}


def questions_for(session: Session, app: Application, http: httpx.Client | None) -> tuple[
        list[Question], str | None]:  # fmt: skip
    """(questions, a note when the real form could not be read)."""
    row = session.execute(select(OpportunitySource, Company).join(
        Opportunity, Opportunity.id == OpportunitySource.opportunity_id).join(
        Company, Company.id == Opportunity.company_id).where(
        OpportunitySource.opportunity_id == app.opportunity_id,
        OpportunitySource.source == "greenhouse")).first()  # fmt: skip
    if row is None or http is None or not row[1].ats_token:
        return USUAL, None
    token, job_id = row[1].ats_token, row[0].external_id
    session.commit()  # no lock during the request
    try:
        return greenhouse(token, job_id, http), None
    except (httpx.HTTPError, ValueError, KeyError) as e:
        return USUAL, f"the form's questions could not be read ({type(e).__name__})"


def store(session: Session, app: Application, questions: Iterable[Question], f: Facts) -> int:
    """Add the questions this application does not have yet. Existing answers are kept."""
    have = set(session.scalars(select(ApplicationAnswer.question).where(
        ApplicationAnswer.application_id == app.id)))  # fmt: skip
    old, n = remembered(session), 0
    for q in questions:
        if q.text in have:
            continue
        have.add(q.text)
        kind, answer, source = decide(q, f, old)
        session.add(ApplicationAnswer(
            application_id=app.id, question=q.text, kind=kind, required=q.required,
            options_json=json.dumps(q.options), answer=answer, source=source))  # fmt: skip
        n += 1
    session.flush()
    return n


def set_answer(session: Session, answer_id: int, text: str | None) -> ApplicationAnswer:
    """The owner's own answer. Sensitive questions are answered on the form, never stored."""
    a = session.get(ApplicationAnswer, answer_id)
    if a is None:
        raise ValueError(f"no answer {answer_id}")
    if a.kind == "sensitive":
        raise ValueError("sensitive questions are answered on the form itself and never stored")
    text = (text or "").strip()
    options = json.loads(a.options_json)
    if text and options and text not in options:
        raise ValueError(f"not one of the options: {options}")
    a.answer, a.source, a.updated_at = text or None, OWNER if text else None, utcnow()
    return a


# --------------------------------------------------------------------------- written answers


def build_input(session: Session, cfg: Config, app: Application) -> ApplicationAnswersInput | None:
    """The batch task for the free-text questions without an answer, or None."""
    rows = session.scalars(select(ApplicationAnswer).where(
        ApplicationAnswer.application_id == app.id, ApplicationAnswer.kind == "written",
        ApplicationAnswer.answer.is_(None)).order_by(ApplicationAnswer.id)).all()  # fmt: skip
    opp = session.get(Opportunity, app.opportunity_id)
    assert opp is not None
    jd = Path(opp.jd_path).read_text(encoding="utf-8") if Path(opp.jd_path).exists() else ""
    if not rows or not jd.strip():
        return None
    pages = session.scalars(select(CompanyPage).where(
        CompanyPage.company_id == opp.company_id, CompanyPage.status == "approved")
        .order_by(CompanyPage.fetched_at.desc()).limit(3)).all()  # fmt: skip
    return ApplicationAnswersInput(
        application_id=app.id, company=opp.company_name, role_title=opp.title, jd_text=jd,
        questions=[FormQuestion(id=r.id, question=r.question, word_limit=WORDS) for r in rows],
        pages=[ComposePage(page_id=p.id, url=p.url, text=p.text[:4000]) for p in pages],
        claims=compose._claims(session, set()), skills_taxonomy=compose._taxonomy(cfg),
        banned_phrases=validate.load_list(cfg.config_dir / "banned_phrases.txt"),
        comparison_terms=validate.load_list(cfg.config_dir / "comparison_terms.txt"))  # fmt: skip


def check(inp: ApplicationAnswersInput, out: ApplicationAnswersOutput) -> list[str]:
    """The email validator's sentence rules and the style check, for each answer. Style counts as
    an error here: an answer that still sounds like an AI after one retry is left to the owner."""
    errors = []
    want = {q.id: q for q in inp.questions}
    if sorted(a.id for a in out.answers) != sorted(want):
        errors.append(f"answer each question once: {sorted(want)}")
    claims = {c.id: c for c in inp.claims}
    terms = [(t, validate.term_pattern(t)) for t in inp.comparison_terms]
    for a in out.answers:
        where = f"answer {a.id}"
        if a.id not in want:
            continue
        if bool(a.sentences) == bool(a.needs_owner):
            errors.append(f"{where}: give either sentences or needs_owner")
        for i, s in enumerate(a.sentences):
            if s.kind not in ("candidate_fact", "opportunity_fact", "company_fact", "connective"):
                errors.append(f"{where} sentences[{i}]: kind {s.kind} is for emails only")
                continue
            errors += [f"{where} sentences[{i}]: {e}" for e in validate.check_sentence(inp, s)]
        errors += [f"{where}: style: {w}" for w in style.warnings(
            "", [s.model_dump() for s in a.sentences], inp.skills_taxonomy, [])
            if not w.endswith("list of three")]  # people do that too; the rest they rarely do
        text = " ".join(s.text for s in a.sentences)
        if len(text.split()) > want[a.id].word_limit:
            errors.append(f"{where}: more than {want[a.id].word_limit} words")
        if banned := [b for b in inp.banned_phrases if b.lower() in text.lower()]:
            errors.append(f"{where}: banned phrases {banned}")
        cited = [claims[c] for s in a.sentences for c in s.claim_ids if c in claims]
        if any(c.caveats for c in cited):
            own = " ".join(c.text for c in cited)
            if hits := [t for t, p in terms if p.search(text) and not p.search(own)]:
                errors.append(f"{where}: comparison terms {hits} next to a result with a caveat")
    return errors


def on_valid(session: Session, out: ApplicationAnswersOutput) -> None:
    """Store checked answers; one the owner has typed meanwhile is never overwritten."""
    for a in out.answers:
        row = session.get(ApplicationAnswer, a.id)
        if row is None or row.answer is not None:
            continue
        if a.needs_owner:
            row.kind, row.source = "unknown", f"only you can answer: {a.needs_owner}"
        else:
            ids = sorted({c for s in a.sentences for c in s.claim_ids})
            row.answer = " ".join(s.text.strip() for s in a.sentences)
            row.source = "written from claims " + ", ".join(ids) if ids else "written from the job"
        row.updated_at = utcnow()
