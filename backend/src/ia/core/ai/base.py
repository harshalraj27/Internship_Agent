"""Task registry and the data-class rule.

Each AI task declares a DATA CLASS saying what kind of data its input contains.
The data class decides which backends may ever see that input:

    PUBLIC_JD  -> free_api, rules, claude_code_batch
    PUBLIC_COMPANY -> same: a company's own public text, contacts removed (decision 019)
    PERSONAL   -> claude_code_batch, rules          (never a hosted free API)

`check_allowed()` is the single gate. The router and each backend call it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from pydantic import BaseModel

from ia.core.ai import schemas
from ia.core.hashing import hash_json


class DataClass(StrEnum):
    PUBLIC_JD = "PUBLIC_JD"
    PUBLIC_COMPANY = "PUBLIC_COMPANY"
    PERSONAL = "PERSONAL"


class Backend(StrEnum):
    FREE_API = "free_api"
    CLAUDE_BATCH = "claude_code_batch"
    RULES = "rules"


ALLOWED_BACKENDS: dict[DataClass, frozenset[Backend]] = {
    DataClass.PUBLIC_JD: frozenset({Backend.FREE_API, Backend.RULES, Backend.CLAUDE_BATCH}),
    DataClass.PUBLIC_COMPANY: frozenset({Backend.FREE_API, Backend.RULES, Backend.CLAUDE_BATCH}),
    DataClass.PERSONAL: frozenset({Backend.CLAUDE_BATCH, Backend.RULES}),
}


class DataClassViolation(Exception):
    """Raised when a task would send data to a backend its data class forbids."""


# A semantic check run after schema validation: (input, output) -> list of error strings.
SemanticCheck = Callable[[BaseModel, BaseModel], list[str]]


@dataclass(frozen=True)
class TaskSpec:
    name: str
    data_class: DataClass
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    prompt_version: str
    instructions: str
    backends: tuple[Backend, ...]  # default preference order
    semantic_check: SemanticCheck | None = field(default=None)

    @property
    def schema_hash(self) -> str:
        return hash_json(self.output_model.model_json_schema())


def check_allowed(spec: TaskSpec, backend: Backend) -> None:
    if backend not in ALLOWED_BACKENDS[spec.data_class]:
        raise DataClassViolation(
            f"task {spec.name!r} has data class {spec.data_class} and may not use {backend}"
        )


def _ws(s: str) -> str:
    return " ".join(s.split())


def _jd_quotes_are_exact(inp: BaseModel, out: BaseModel) -> list[str]:
    """Quoted fields must be exact substrings of the JD (whitespace-insensitive)."""
    assert isinstance(inp, schemas.JdExtractInput) and isinstance(out, schemas.JdExtractOutput)
    jd = _ws(inp.jd_text)
    errors = []
    quotes = [("degree_requirements", q) for q in out.degree_requirements]
    quotes += [("work_authorization", q) for q in out.work_authorization]
    quotes += [("export_control", q) for q in out.export_control]
    quotes += [("skill_groups_one_of.quote", g.quote) for g in out.skill_groups_one_of]
    if out.duration_text:
        quotes.append(("duration_text", out.duration_text))
    for field_name, quote in quotes:
        if _ws(quote) not in jd:
            errors.append(f"{field_name}: quote not found verbatim in JD: {quote[:80]!r}")
    required = {s.lower() for s in out.skills_required}
    for g in out.skill_groups_one_of:
        both = sorted(o for o in g.options if o.lower() in required)
        if both:
            errors.append(f"skills_required repeats one-of options {both}; keep them in the group")
    return errors


def _claims_are_truthful(inp: BaseModel, out: BaseModel) -> list[str]:
    from ia.profile.validator import check_output  # profile layer owns the truth rules

    assert isinstance(inp, schemas.ClaimExtractInput)
    assert isinstance(out, schemas.ClaimExtractOutput)
    return check_output(inp, out)


def _email_is_valid(inp: BaseModel, out: BaseModel) -> list[str]:
    from ia.outreach.validate import check  # outreach layer owns the email rules (SPEC §4.3)

    assert isinstance(inp, schemas.EmailComposeInput)
    assert isinstance(out, schemas.EmailComposeOutput)
    return check(inp, out)


def _resume_is_truthful(inp: BaseModel, out: BaseModel) -> list[str]:
    from ia.profile.tailor import check  # profile layer owns the truth rules (SPEC §4.5)

    assert isinstance(inp, schemas.ResumeTailorInput)
    assert isinstance(out, schemas.ResumeTailorOutput)
    return check(inp, out)


def _answers_are_truthful(inp: BaseModel, out: BaseModel) -> list[str]:
    from ia.apply.answers import check  # the email sentence rules, per answer

    assert isinstance(inp, schemas.ApplicationAnswersInput)
    assert isinstance(out, schemas.ApplicationAnswersOutput)
    return check(inp, out)


def _domain_is_grounded(inp: BaseModel, out: BaseModel) -> list[str]:
    assert isinstance(inp, schemas.CompanyDomainInput)
    assert isinstance(out, schemas.CompanyDomainOutput)
    errors = []
    if out.domain not in inp.domains:
        errors.append(f"domain {out.domain!r} is not one of {sorted(inp.domains)}")
    if _ws(out.quote) not in _ws(inp.text):
        errors.append(f"quote not found verbatim in the text: {out.quote[:80]!r}")
    return errors


def domain_results(inp: BaseModel, out: BaseModel) -> dict[str, schemas.CompanyDomainOutput]:
    """The usable results of a batch, by company id. Each is checked exactly like a single
    classification (known domain, quote verbatim in that company's own text), so one bad answer
    costs one company, not the batch."""
    assert isinstance(inp, schemas.CompanyDomainBatchInput)
    assert isinstance(out, schemas.CompanyDomainBatchOutput)
    by_id = {c.id: c for c in inp.companies}
    good: dict[str, schemas.CompanyDomainOutput] = {}
    for r in out.results:
        c = by_id.get(r.id)
        if c is None or r.id in good:
            continue
        one = schemas.CompanyDomainInput(company=c.company, text=c.text, domains=inp.domains)
        ok, _ = validate_output(REGISTRY["company_domain"], one,
                                {"domain": r.domain, "quote": r.quote})  # fmt: skip
        if ok is not None:
            good[r.id] = ok  # type: ignore[assignment]
    return good


def _batch_is_mostly_grounded(inp: BaseModel, out: BaseModel) -> list[str]:
    assert isinstance(inp, schemas.CompanyDomainBatchInput)
    n = len(domain_results(inp, out))
    return [] if 2 * n >= len(inp.companies) else [
        f"only {n} of {len(inp.companies)} results are usable"]  # fmt: skip


REGISTRY: dict[str, TaskSpec] = {
    "company_domain_batch": TaskSpec(
        name="company_domain_batch",
        data_class=DataClass.PUBLIC_COMPANY,
        input_model=schemas.CompanyDomainBatchInput,
        output_model=schemas.CompanyDomainBatchOutput,
        prompt_version="domain-batch-v1",
        instructions=schemas.COMPANY_DOMAIN_BATCH_INSTRUCTIONS,
        backends=(Backend.FREE_API,),
        semantic_check=_batch_is_mostly_grounded,
    ),
    "company_domain": TaskSpec(
        name="company_domain",
        data_class=DataClass.PUBLIC_COMPANY,
        input_model=schemas.CompanyDomainInput,
        output_model=schemas.CompanyDomainOutput,
        prompt_version="domain-v1",
        instructions=schemas.COMPANY_DOMAIN_INSTRUCTIONS,
        backends=(Backend.FREE_API,),
        semantic_check=_domain_is_grounded,
    ),
    "jd_extract": TaskSpec(
        name="jd_extract",
        data_class=DataClass.PUBLIC_JD,
        input_model=schemas.JdExtractInput,
        output_model=schemas.JdExtractOutput,
        prompt_version="jd-v2",
        instructions=schemas.JD_EXTRACT_INSTRUCTIONS,
        backends=(Backend.FREE_API, Backend.RULES),
        semantic_check=_jd_quotes_are_exact,
    ),
    "claim_extract": TaskSpec(
        name="claim_extract",
        data_class=DataClass.PERSONAL,
        input_model=schemas.ClaimExtractInput,
        output_model=schemas.ClaimExtractOutput,
        prompt_version="claims-v1",
        instructions=schemas.CLAIM_EXTRACT_INSTRUCTIONS,
        backends=(Backend.CLAUDE_BATCH,),
        semantic_check=_claims_are_truthful,
    ),
    "email_compose": TaskSpec(
        name="email_compose",
        data_class=DataClass.PERSONAL,
        input_model=schemas.EmailComposeInput,
        output_model=schemas.EmailComposeOutput,
        prompt_version="email-v8",  # v7: open ask (032); v8: selection and fixed shape (033)
        instructions=schemas.EMAIL_COMPOSE_INSTRUCTIONS,
        backends=(Backend.CLAUDE_BATCH,),
        semantic_check=_email_is_valid,
    ),
    "resume_tailor": TaskSpec(
        name="resume_tailor",
        data_class=DataClass.PERSONAL,
        input_model=schemas.ResumeTailorInput,
        output_model=schemas.ResumeTailorOutput,
        prompt_version="resume-v1",
        instructions=schemas.RESUME_TAILOR_INSTRUCTIONS,
        backends=(Backend.CLAUDE_BATCH,),
        semantic_check=_resume_is_truthful,
    ),
    "application_answers": TaskSpec(
        name="application_answers",
        data_class=DataClass.PERSONAL,
        input_model=schemas.ApplicationAnswersInput,
        output_model=schemas.ApplicationAnswersOutput,
        prompt_version="answers-v1",
        instructions=schemas.APPLICATION_ANSWERS_INSTRUCTIONS,
        backends=(Backend.CLAUDE_BATCH,),
        semantic_check=_answers_are_truthful,
    ),
}


def get_spec(task_type: str) -> TaskSpec:
    try:
        return REGISTRY[task_type]
    except KeyError:
        raise ValueError(f"unknown task type {task_type!r}; known: {sorted(REGISTRY)}") from None


def validate_output(
    spec: TaskSpec, inp: BaseModel, raw: object
) -> tuple[BaseModel | None, list[str]]:
    """Schema-validate then semantic-check an output. Returns (model or None, errors)."""
    from pydantic import ValidationError

    try:
        out = spec.output_model.model_validate(raw)
    except ValidationError as e:
        errs = [f"{'.'.join(map(str, err['loc'])) or '<root>'}: {err['msg']}" for err in e.errors()]
        return None, errs
    errors = spec.semantic_check(inp, out) if spec.semantic_check else []
    return (None, errors) if errors else (out, [])
