"""AI output cache.

key = sha256(task_type, prompt_version, output-schema hash, canonical input).
Backend and model are stored as columns but are NOT part of the key, so a JD extracted
once by any backend is never sent out again (docs/decisions/001-cache-key.md).

Rules-fallback results are stored with provisional=True: they are returned when nothing
better exists, but the next run still tries the free API and overwrites them on success.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel
from sqlalchemy.orm import Session

from ia.core.ai.base import TaskSpec
from ia.core.hashing import canonical_json, hash_json, sha256_hex
from ia.core.models import AiCache, utcnow


def input_hash(inp: BaseModel) -> str:
    return sha256_hex(canonical_json(inp.model_dump(mode="json")))


def cache_key(spec: TaskSpec, inp: BaseModel) -> str:
    return hash_json(
        {
            "task_type": spec.name,
            "prompt_version": spec.prompt_version,
            "schema_hash": spec.schema_hash,
            "input_hash": input_hash(inp),
        }
    )


@dataclass
class CacheHit:
    output: BaseModel
    backend: str
    provider: str | None
    model: str | None
    provisional: bool


def get(
    session: Session, spec: TaskSpec, inp: BaseModel, *, allow_provisional: bool
) -> CacheHit | None:
    row = session.get(AiCache, cache_key(spec, inp))
    if row is None or (row.provisional and not allow_provisional):
        return None
    row.hits += 1
    return CacheHit(
        output=spec.output_model.model_validate_json(row.output_json),
        backend=row.backend,
        provider=row.provider,
        model=row.model,
        provisional=row.provisional,
    )


def put(
    session: Session,
    spec: TaskSpec,
    inp: BaseModel,
    output: BaseModel,
    *,
    backend: str,
    provider: str | None = None,
    model: str | None = None,
    provisional: bool = False,
) -> None:
    key = cache_key(spec, inp)
    row = session.get(AiCache, key)
    if row is not None and not row.provisional and provisional:
        return  # never downgrade a real result to a provisional one
    if row is None:
        row = AiCache(key=key, hits=0, created_at=utcnow())
        session.add(row)
    row.task_type = spec.name
    row.prompt_version = spec.prompt_version
    row.schema_hash = spec.schema_hash
    row.input_hash = input_hash(inp)
    row.backend = backend
    row.provider = provider
    row.model = model
    row.output_json = output.model_dump_json()
    row.provisional = provisional
    row.updated_at = utcnow()
