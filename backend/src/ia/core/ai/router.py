"""The one entry point for AI work: run_task(task_type, input) -> validated output.

Order of operations:
  1. Validate input with the task's Pydantic model.
  2. Check EVERY backend in the plan against the task's data class (before any I/O).
  3. Return a non-provisional cache hit if there is one.
  4. Try backends in order. free_api failing over to rules gives a provisional result.
     claude_code_batch is asynchronous: run_task reports PENDING and the owner exports
     a batch (`ia batch export`); the import fills the cache, so the next run_task hits it.
Every attempt is logged in ai_calls (hashes only, no prompt text).
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ia.core.ai import cache, free_api, quota, rules
from ia.core.ai.base import Backend, TaskSpec, check_allowed, get_spec
from ia.core.config import Config
from ia.core.models import AiCall


@dataclass
class TaskResult:
    status: str  # ok | provisional | pending
    output: BaseModel | None
    backend: str | None
    provider: str | None = None
    model: str | None = None
    cache_hit: bool = False


def _log(session: Session, spec: TaskSpec, ihash: str, backend: str, status: str, **kw) -> None:
    session.add(
        AiCall(
            task_type=spec.name,
            data_class=spec.data_class.value,
            backend=backend,
            input_hash=ihash,
            status=status,
            cache_hit=status == "cache_hit",
            **kw,
        )
    )


def run_task(
    session: Session,
    cfg: Config,
    task_type: str,
    input: BaseModel | dict,
    *,
    backends: tuple[Backend, ...] | None = None,
    client: httpx.Client | None = None,
    rotate: int = 0,
) -> TaskResult:
    """`rotate`: which free provider goes first (bulk work shares the load between them)."""
    spec = get_spec(task_type)
    inp = (
        input
        if isinstance(input, spec.input_model)
        else spec.input_model.model_validate(
            input.model_dump() if isinstance(input, BaseModel) else input
        )
    )
    plan = backends or spec.backends
    for b in plan:
        check_allowed(spec, b)  # raises DataClassViolation before anything leaves the process

    ihash = cache.input_hash(inp)
    hit = cache.get(session, spec, inp, allow_provisional=False)
    if hit:
        _log(session, spec, ihash, hit.backend, "cache_hit", provider=hit.provider, model=hit.model)
        return TaskResult("ok", hit.output, hit.backend, hit.provider, hit.model, cache_hit=True)

    for backend in plan:
        if backend is Backend.FREE_API:

            def on_attempt(a: free_api.Attempt) -> None:
                _log(
                    session,
                    spec,
                    ihash,
                    Backend.FREE_API.value,
                    a.status,
                    provider=a.provider,
                    model=a.model,
                    http_status=a.http_status,
                    latency_ms=a.latency_ms,
                    error=a.error,
                )

            over = {n for n, why in quota.blocked(session, cfg).items() if why == "daily_quota"}
            try:
                res = free_api.run(cfg, spec, inp, client=client, on_attempt=on_attempt,
                                   skip=over, rotate=rotate)  # fmt: skip
            except free_api.FreeApiUnavailable:
                continue
            cache.put(
                session,
                spec,
                inp,
                res.output,
                backend=backend.value,
                provider=res.provider,
                model=res.model,
            )
            return TaskResult("ok", res.output, backend.value, res.provider, res.model)

        if backend is Backend.RULES:
            prev = cache.get(session, spec, inp, allow_provisional=True)
            if prev and prev.provisional:
                _log(session, spec, ihash, backend.value, "cache_hit")
                return TaskResult("provisional", prev.output, backend.value, cache_hit=True)
            try:
                output = rules.run(spec, inp, skills_path=cfg.config_dir / "skills.yaml")
            except rules.NoRulesForTask:
                continue
            _log(session, spec, ihash, backend.value, "ok")
            cache.put(session, spec, inp, output, backend=backend.value, provisional=True)
            return TaskResult("provisional", output, backend.value)

        if backend is Backend.CLAUDE_BATCH:
            _log(session, spec, ihash, backend.value, "pending")
            return TaskResult("pending", None, backend.value)

    return TaskResult("pending", None, None)
