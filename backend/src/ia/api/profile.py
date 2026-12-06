"""/profile endpoints: claims (review + owner actions), evidence by skill, conflicts, variants.

Mutating endpoints are owner actions. Until the per-install token arrives (Phase 3), they
require `Content-Type: application/json` (which forces a CORS preflight, so another web page
cannot fire a "simple" form POST at 127.0.0.1) and, when an Origin header is sent, an
allowed origin.
"""

import json
from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.db import session_scope
from ia.core.models import BulletClaim, Claim, ClaimSkill, EvidenceSource, Project, VariantBullet
from ia.core.states import InvalidTransition
from ia.profile import claims as claims_mod
from ia.profile import conflicts as conflicts_mod
from ia.profile import variants as variants_mod

ClaimStatus = Literal["PROPOSED", "CONFIRMED", "REJECTED", "STALE"]


class ClaimOut(BaseModel):
    id: str
    project_id: str | None
    kind: str
    qualifier: str | None
    text: str
    status: ClaimStatus
    source_ref: str
    source_kind: str
    source_quote: str
    skills: list[str]
    resume_lines: list[int]  # lines in the primary variant this claim backs
    batch_id: str | None
    notes: str | None
    stale_reason: str | None
    confirmed_at: datetime | None
    caveat_for: list[str]  # if this claim is a caveat: the result claims it qualifies
    caveats: list[str]  # caveat claims attached to this claim


class EvidenceOut(BaseModel):
    claim_id: str
    text: str
    kind: str
    qualifier: str | None
    project_id: str | None
    skill: str
    source_ref: str
    source_kind: str
    source_quote: str
    is_caveat: bool
    caveats: list[str]


class ConflictOut(BaseModel):
    key: str
    project_id: str | None
    kind: str
    summary: str
    details: dict
    status: Literal["open", "resolved", "withdrawn"]
    resolution_note: str | None
    resolved_at: datetime | None


class CoverageLine(BaseModel):
    line: int
    kind: str
    section: str
    project_id: str | None
    text: str
    status: Literal["OK", "UNMAPPED", "NUMBERS_UNBACKED"]
    claims: list[str]
    uncovered_numbers: list[str]


class VariantOut(BaseModel):
    id: str
    file: str
    role_families: list[str]
    derived_from: str | None
    flagged: bool
    flag_reason: str | None
    page_count: int | None
    owner_page_count: int | None
    owner_text_similarity: float | None
    reorder_only: bool | None
    coverage: list[CoverageLine]


class ProjectOut(BaseModel):
    id: str
    name: str
    status: str
    kind: str
    repo: str | None
    last_sha: str | None
    removed: bool


class ConfirmIn(BaseModel):
    note: str | None = None


class RejectIn(BaseModel):
    reason: str


class EditIn(BaseModel):
    text: str


class GroupIn(BaseModel):
    group: Literal["self-attested"]


class CaveatIn(BaseModel):
    targets: list[str]


def make_router(cfg: Config) -> APIRouter:
    router = APIRouter(prefix="/profile", tags=["profile"])

    def db() -> Iterator[Session]:
        with session_scope(cfg) as s:
            yield s

    DB = Annotated[Session, Depends(db)]

    def owner_request(request: Request) -> None:
        ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise HTTPException(415, "owner actions require Content-Type: application/json")
        origin = request.headers.get("origin")
        if origin is not None and origin not in cfg.api.allowed_origins:
            raise HTTPException(403, f"origin {origin} not allowed")

    def _primary_lines(s: Session) -> dict[str, list[int]]:
        primary = next((v.id for v in variants_mod.load_variants(cfg) if not v.derived_from), None)
        out: dict[str, list[int]] = {}
        if primary is None:
            return out
        rows = s.execute(
            select(BulletClaim.claim_id, VariantBullet.line)
            .join(VariantBullet, VariantBullet.text_hash == BulletClaim.text_hash)
            .where(VariantBullet.variant_id == primary)
        )
        for cid, line in rows:
            out.setdefault(cid, []).append(line)
        return out

    def _claim_out(s: Session, c: Claim, lines: dict[str, list[int]]) -> ClaimOut:
        caveat_for, caveats = claims_mod.caveat_links(s)
        src = s.get(EvidenceSource, c.source_id)
        skills = list(s.scalars(select(ClaimSkill.skill).where(ClaimSkill.claim_id == c.id)))
        return ClaimOut(
            id=c.id,
            project_id=c.project_id,
            kind=c.kind,
            qualifier=c.qualifier,
            text=c.text,
            status=c.status,
            source_ref=c.source_ref,
            source_kind=src.kind if src else "?",
            source_quote=c.source_quote,
            skills=sorted(skills),
            resume_lines=sorted(lines.get(c.id, [])),
            batch_id=c.batch_id,
            notes=c.notes,
            stale_reason=c.stale_reason,
            confirmed_at=c.confirmed_at,
            caveat_for=caveat_for.get(c.id, []),
            caveats=caveats.get(c.id, []),
        )

    @router.get("/claims", response_model=list[ClaimOut], operation_id="listClaims")
    def list_claims(
        s: DB, project: str | None = None, status: ClaimStatus | None = None
    ) -> list[ClaimOut]:
        q = select(Claim).order_by(Claim.id)
        if project == "profile":
            q = q.where(Claim.project_id.is_(None))
        elif project:
            q = q.where(Claim.project_id == project)
        if status:
            q = q.where(Claim.status == status)
        lines = _primary_lines(s)
        return [_claim_out(s, c, lines) for c in s.scalars(q)]

    def _act(s: Session, fn) -> ClaimOut:  # noqa: ANN001
        try:
            c = fn()
        except (claims_mod.LedgerError, InvalidTransition) as e:
            raise HTTPException(409, str(e)) from None
        s.flush()
        return _claim_out(s, c, _primary_lines(s))

    @router.post(
        "/claims/{claim_id}/confirm",
        response_model=ClaimOut,
        operation_id="confirmClaim",
        dependencies=[Depends(owner_request)],
    )
    def confirm(s: DB, claim_id: str, body: ConfirmIn) -> ClaimOut:
        return _act(s, lambda: claims_mod.confirm(s, claim_id, note=body.note))

    @router.post(
        "/claims/{claim_id}/reject",
        response_model=ClaimOut,
        operation_id="rejectClaim",
        dependencies=[Depends(owner_request)],
    )
    def reject(s: DB, claim_id: str, body: RejectIn) -> ClaimOut:
        return _act(s, lambda: claims_mod.reject(s, claim_id, reason=body.reason))

    @router.patch(
        "/claims/{claim_id}",
        response_model=ClaimOut,
        operation_id="editClaim",
        dependencies=[Depends(owner_request)],
    )
    def edit(s: DB, claim_id: str, body: EditIn) -> ClaimOut:
        return _act(s, lambda: claims_mod.edit(s, cfg, claim_id, body.text))

    @router.post(
        "/claims/confirm-group",
        response_model=list[str],
        operation_id="confirmClaimGroup",
        dependencies=[Depends(owner_request)],
    )
    def confirm_group(s: DB, body: GroupIn) -> list[str]:
        return claims_mod.confirm_group(s, body.group)

    @router.post(
        "/claims/{claim_id}/caveat",
        response_model=ClaimOut,
        operation_id="addClaimCaveat",
        dependencies=[Depends(owner_request)],
    )
    def add_caveat(s: DB, claim_id: str, body: CaveatIn) -> ClaimOut:
        def run() -> Claim:
            claims_mod.add_caveat(s, claim_id, body.targets)
            return s.get(Claim, claim_id)

        return _act(s, run)

    @router.post(
        "/claims/{claim_id}/caveat/remove",
        response_model=ClaimOut,
        operation_id="removeClaimCaveat",
        dependencies=[Depends(owner_request)],
    )
    def remove_caveat(s: DB, claim_id: str, body: CaveatIn) -> ClaimOut:
        def run() -> Claim:
            claims_mod.remove_caveat(s, claim_id, body.targets)
            return s.get(Claim, claim_id)

        return _act(s, run)

    @router.get("/evidence", response_model=list[EvidenceOut], operation_id="getEvidence")
    def evidence(s: DB, skill: str) -> list[EvidenceOut]:
        return [EvidenceOut(**e) for e in claims_mod.evidence(s, cfg, skill)]

    @router.get("/conflicts", response_model=list[ConflictOut], operation_id="listConflicts")
    def conflicts(s: DB) -> list[ConflictOut]:
        return [
            ConflictOut(
                key=c.key,
                project_id=c.project_id,
                kind=c.kind,
                summary=c.summary,
                details=json.loads(c.details_json or "{}"),
                status=c.status,
                resolution_note=c.resolution_note,
                resolved_at=c.resolved_at,
            )
            for c in conflicts_mod.list_all(s)
        ]

    @router.get("/variants", response_model=list[VariantOut], operation_id="listVariants")
    def variants(s: DB) -> list[VariantOut]:
        from ia.core.models import ResumeVariant

        latest = variants_mod.latest_versions(s)
        out = []
        for v in variants_mod.load_variants(cfg):
            row = s.get(ResumeVariant, v.id)
            ver = latest.get(v.id)
            cmp = json.loads(ver.comparison_json) if ver and ver.comparison_json else {}
            rep = variants_mod.check_derived(cfg, v)
            out.append(
                VariantOut(
                    id=v.id,
                    file=v.file,
                    role_families=v.role_families,
                    derived_from=v.derived_from,
                    flagged=bool(row and row.flagged),
                    flag_reason=row.flag_reason if row else None,
                    page_count=ver.page_count if ver else None,
                    owner_page_count=ver.owner_page_count if ver else None,
                    owner_text_similarity=cmp.get("word_similarity"),
                    reorder_only=rep.ok if rep else None,
                    coverage=[
                        CoverageLine(
                            line=r.line,
                            kind=r.kind,
                            section=r.section,
                            project_id=r.project_id,
                            text=r.text,
                            status=r.status,
                            claims=[i for i, _ in r.claims],
                            uncovered_numbers=r.uncovered_numbers,
                        )
                        for r in claims_mod.coverage(s, v.id)
                    ],
                )
            )
        return out

    @router.get("/projects", response_model=list[ProjectOut], operation_id="listProjects")
    def projects(s: DB) -> list[ProjectOut]:
        return [
            ProjectOut(
                id=p.id,
                name=p.name,
                status=p.status,
                kind=p.kind,
                repo=p.repo,
                last_sha=p.last_sha,
                removed=p.removed_at is not None,
            )
            for p in s.scalars(select(Project).order_by(Project.id))
        ]

    return router
