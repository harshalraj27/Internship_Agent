"""Conflicts between sources. Detected deterministically, listed, never auto-resolved.

Detectors (per project with a synced repo):
  blocked_metric     a number in blocked_metrics appears in a repo source
  historical_metric  a number in historical_metrics appears in a repo source (stored as
                     historical only; never usable in outreach)
  number_mismatch    a number on a resume line of the project appears in no repo source
  test_count         the resume's "<N>-test" differs from the computed static test count
Owner-raised items (attribution, wording) are added with `add_manual`. Resolution is always an
owner action with a note; resolved conflicts stay listed.
"""

from __future__ import annotations

import json
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.config import Config
from ia.core.models import Conflict, EvidenceSource, Project, VariantBullet, utcnow
from ia.profile import projects as projects_mod
from ia.profile import validator


def _upsert(
    session: Session, key: str, project_id: str | None, kind: str, summary: str, details: dict
) -> tuple[Conflict, bool]:
    row = session.scalar(select(Conflict).where(Conflict.key == key))
    if row is None:
        row = Conflict(
            key=key,
            project_id=project_id,
            kind=kind,
            summary=summary,
            details_json=json.dumps(details, ensure_ascii=False),
            status="open",
        )
        session.add(row)
        session.flush()
        audit.record(
            session,
            actor="system",
            action="conflict_open",
            entity_type="conflict",
            entity_id=key,
            after="open",
        )
        return row, True
    row.summary = summary
    row.details_json = json.dumps(details, ensure_ascii=False)
    return row, False


def _sources(session: Session, project_id: str) -> list[tuple[EvidenceSource, str]]:
    from pathlib import Path

    out = []
    for s in session.scalars(
        select(EvidenceSource).where(
            EvidenceSource.project_id == project_id,
            EvidenceSource.kind.in_(("repo_file", "repo_computed", "evidence_file")),
        )
    ):
        out.append((s, Path(s.path).read_text(encoding="utf-8", errors="replace")))
    return out


DETECTOR_KINDS = ("blocked_metric", "historical_metric", "number_mismatch", "test_count")


def detect(session: Session, cfg: Config, variant_id: str) -> list[str]:
    """Run all detectors. Returns keys of newly opened conflicts. An OPEN detector conflict
    whose condition no longer holds (e.g. the repo changed, or a detector bug was fixed) is
    marked `withdrawn` with a reason; it is not deleted, and owner-resolved ones are kept."""
    new: list[str] = []
    seen: set[str] = set()

    def fire(key: str, project_id: str, kind: str, summary: str, details: dict) -> None:
        row, created = _upsert(session, key, project_id, kind, summary, details)
        seen.add(row.key)
        if created:
            new.append(row.key)

    for p in projects_mod.load(cfg):
        row = session.get(Project, p.id)
        srcs = _sources(session, p.id)
        if row is not None and row.last_sha:
            srcs = [(s, t) for s, t in srcs if s.sha in (None, row.last_sha)]
        if not srcs:
            continue
        for label, metrics in (
            ("blocked_metric", p.blocked_metrics),
            ("historical_metric", p.historical_metrics),
        ):
            for m in metrics:
                hits = [s.ref for s, t in srcs if validator.metric_pattern(m).search(t)]
                if hits:
                    what = (
                        "blocked (never usable)"
                        if label == "blocked_metric"
                        else "historical (stored as historical only)"
                    )
                    fire(
                        f"{p.id}:{label}:{m}",
                        p.id,
                        label,
                        f"{m} appears in the repo; listed as {what} in projects.yaml",
                        {"metric": m, "sources": hits},
                    )
        all_text = "\n".join(t for _, t in srcs)
        repo_numbers = validator.numbers(all_text)
        bullets = session.scalars(
            select(VariantBullet).where(
                VariantBullet.variant_id == variant_id, VariantBullet.project_id == p.id
            )
        )
        for b in bullets:
            for num in sorted(validator.numbers(b.text) - repo_numbers):
                fire(
                    f"{p.id}:resume_number:{num}",
                    p.id,
                    "number_mismatch",
                    f"resume line L{b.line} has {num}, which no synced repo source contains",
                    {"line": b.line, "text": b.text, "number": num},
                )
            m = re.search(r"(\d+)-test\b", b.text)
            computed = [t for s, t in srcs if s.kind == "repo_computed"]
            if m and computed:
                found = re.search(r"^static_count_expanded = (\d+)$", computed[0], re.M)
                if found and found.group(1) != m.group(1):
                    fire(
                        f"{p.id}:test_count",
                        p.id,
                        "test_count",
                        f"resume says {m.group(1)} tests; static count at the pinned SHA is "
                        f"{found.group(1)}. Proposed wording: ~{m.group(1)}",
                        {"line": b.line, "resume": m.group(1), "computed": found.group(1)},
                    )
    for c in session.scalars(
        select(Conflict).where(Conflict.status == "open", Conflict.kind.in_(DETECTOR_KINDS))
    ):
        if c.key not in seen:
            c.status = "withdrawn"
            c.resolution_note = "no longer detected on re-run (condition no longer holds)"
            c.resolved_by, c.resolved_at = "system", utcnow()
            audit.record(
                session,
                actor="system",
                action="conflict_withdraw",
                entity_type="conflict",
                entity_id=c.key,
                before="open",
                after="withdrawn",
            )
    return new


def add_manual(
    session: Session,
    *,
    key: str,
    project_id: str | None,
    kind: str,
    summary: str,
    details: dict | None = None,
) -> Conflict:
    row, _ = _upsert(session, key, project_id, kind, summary, details or {})
    audit.record(
        session, actor="owner", action="conflict_add", entity_type="conflict", entity_id=key
    )
    return row


def resolve(session: Session, key: str, note: str) -> Conflict:
    row = session.scalar(select(Conflict).where(Conflict.key == key))
    if row is None:
        raise ValueError(f"unknown conflict {key!r}")
    before = row.status
    row.status, row.resolution_note = "resolved", note
    row.resolved_by, row.resolved_at = "owner", utcnow()
    audit.record(
        session,
        actor="owner",
        action="conflict_resolve",
        entity_type="conflict",
        entity_id=key,
        before=before,
        after="resolved",
        details={"note": note},
    )
    return row


def list_all(session: Session) -> list[Conflict]:
    return list(session.scalars(select(Conflict).order_by(Conflict.status, Conflict.key)))
