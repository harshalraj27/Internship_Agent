"""The data-class guard: PERSONAL data must never reach a hosted free API."""

import pytest
import respx

from ia.core.ai import claude_batch, free_api
from ia.core.ai.base import ALLOWED_BACKENDS, Backend, DataClass, DataClassViolation, get_spec
from ia.core.ai.router import run_task

PERSONAL_INPUT = {
    "scope": "profile",
    "resume_file": "synthetic.tex",
    "cover_lines": [1],
    "sources": [{"source_id": "R", "kind": "resume", "ref": "resume:synthetic.tex", "text": "x"}],
    "skills_taxonomy": {},
}


def test_allowed_table_is_exactly_as_specified():
    assert Backend.FREE_API not in ALLOWED_BACKENDS[DataClass.PERSONAL]
    assert ALLOWED_BACKENDS[DataClass.PERSONAL] == {Backend.CLAUDE_BATCH, Backend.RULES}


@respx.mock(assert_all_mocked=True)
def test_personal_task_to_free_api_raises_via_router(session, cfg, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    with pytest.raises(DataClassViolation):
        run_task(session, cfg, "claim_extract", PERSONAL_INPUT, backends=(Backend.FREE_API,))
    assert respx.calls.call_count == 0  # nothing left the process


@respx.mock(assert_all_mocked=True)
def test_guard_runs_before_cache_or_other_backends(session, cfg):
    # FREE_API listed after an allowed backend still raises up front.
    with pytest.raises(DataClassViolation):
        run_task(
            session,
            cfg,
            "claim_extract",
            PERSONAL_INPUT,
            backends=(Backend.CLAUDE_BATCH, Backend.FREE_API),
        )


@respx.mock(assert_all_mocked=True)
def test_free_api_module_rechecks_data_class(cfg, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    spec = get_spec("claim_extract")
    with pytest.raises(DataClassViolation):
        free_api.run(cfg, spec, spec.input_model.model_validate(PERSONAL_INPUT))
    assert respx.calls.call_count == 0


def test_personal_task_default_plan_is_batch_only(session, cfg):
    res = run_task(session, cfg, "claim_extract", PERSONAL_INPUT)
    assert res.status == "pending" and res.backend == "claude_code_batch"


def test_personal_task_may_be_exported_as_batch(session, cfg):
    batch = claude_batch.export_batch(session, cfg, "claim_extract", [PERSONAL_INPUT])
    assert batch.status == "EXPORTED"


def test_jd_extract_input_rejects_extra_fields():
    # The PUBLIC_JD input model forbids extra keys, so owner data can't be smuggled in.
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        get_spec("jd_extract").input_model.model_validate(
            {"jd_text": "x" * 30, "candidate_name": "someone"}
        )
