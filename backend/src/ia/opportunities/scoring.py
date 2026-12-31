"""Deterministic match scoring for open roles, and the recommended resume variant.

Five dimensions, each 0..1, weighted by config/scoring.yaml (default 30/25/20/15/10):
  skill_overlap      JD skills vs skills of the owner's confirmed claims. A one-of group is ONE
                     unit, met if any option is owned. Preferred skills count half.
                     "Mentioned" technologies never count as missing.
  project_relevance  share of the JD's required units covered by the single best project
  role_alignment     roles.ALIGNMENT[title family]
  experience         internship with no multi-year requirement = 1.0
  preference         India 1.0, remote (country unstated) 0.5, outside India 0.2
Explanations are templates over these numbers; no AI.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.ai.schemas import JdExtractOutput
from ia.core.config import Config
from ia.core.hashing import hash_json
from ia.core.models import (
    BulletClaim,
    Claim,
    ClaimCaveat,
    ClaimSkill,
    EligibilityResult,
    MatchAssessment,
    Opportunity,
    VariantBullet,
)
from ia.opportunities import roles

NOT_READ = "JD not extracted yet"  # skill_overlap note while no reader has seen the text
DIMENSIONS = ("skill_overlap", "project_relevance", "role_alignment", "experience", "preference")
_YEARS = re.compile(r"\b(\d{1,2})\+?\s*(?:years?|yrs)\b[^.\n]{0,40}\bexperience\b", re.I)


# ------------------------------------------------------------------------------ settings


def load_settings(cfg: Config) -> dict[str, Any]:
    path: Path = cfg.config_dir / "scoring.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def weights_version(section: dict[str, Any], prefix: str) -> str:
    return f"{prefix}-{hash_json(section)[:10]}"


# ------------------------------------------------------------------------------- profile


@dataclass
class Profile:
    """Snapshot of the owner's confirmed claims, read once per scout run."""

    claim_skills: dict[str, set[str]]  # claim id -> skills
    claim_project: dict[str, str | None]
    claim_text: dict[str, str]
    variants: list[tuple[str, set[str], set[str]]]  # (id, role tags, bullet skills)
    taxonomy: dict[str, list[str]] = field(default_factory=dict)

    @property
    def skills(self) -> set[str]:
        return set().union(*self.claim_skills.values()) if self.claim_skills else set()

    def project_skills(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for cid, sk in self.claim_skills.items():
            out.setdefault(self.claim_project[cid] or "(profile)", set()).update(sk)
        return out

    def canon(self, name: str) -> str:
        low = name.strip().lower()
        for canonical, aliases in self.taxonomy.items():
            if low == canonical.lower() or low in (a.lower() for a in aliases):
                return canonical
        return low


def load_profile(session: Session, cfg: Config, *, implied: bool = False) -> Profile:
    """`implied`: also count the broader skills of config/implied_skills.yaml. For jobs only: the
    gates that pick companies to email go by the confirmed skills themselves."""
    from ia.profile import variants as variants_mod  # profile package imports are heavier

    caveats = set(session.scalars(select(ClaimCaveat.caveat_id)))
    claims = [
        c
        for c in session.scalars(select(Claim).where(Claim.status == "CONFIRMED"))
        if c.id not in caveats  # a caveat is a limitation, never a selling point
    ]
    ids = {c.id for c in claims}
    skills: dict[str, set[str]] = {c.id: set() for c in claims}
    for cs in session.scalars(select(ClaimSkill)):
        if cs.claim_id in ids:
            skills[cs.claim_id].add(cs.skill)
    broader_path = cfg.config_dir / "implied_skills.yaml"
    if implied and broader_path.exists():
        broader = yaml.safe_load(broader_path.read_text(encoding="utf-8")) or {}
        for sk in skills.values():
            sk |= {b for name in sk for b in broader.get(name, [])}
    try:
        entries = variants_mod.load_variants(cfg)
    except Exception:  # no variants.yaml yet: no variant pick
        entries = []
    vlist = []
    for v in entries:
        hashes = select(VariantBullet.text_hash).where(VariantBullet.variant_id == v.id)
        cids = session.scalars(
            select(BulletClaim.claim_id).where(BulletClaim.text_hash.in_(hashes))
        )
        bskills = set().union(*(skills.get(c, set()) for c in cids)) if ids else set()
        vlist.append((v.id, set(v.role_families), bskills))
    tax_path = cfg.config_dir / "skills.yaml"
    taxonomy = yaml.safe_load(tax_path.read_text(encoding="utf-8")) if tax_path.exists() else {}
    return Profile(
        claim_skills=skills,
        claim_project={c.id: c.project_id for c in claims},
        claim_text={c.id: c.text for c in claims},
        variants=vlist,
        taxonomy={str(k): [str(a) for a in v] for k, v in (taxonomy or {}).items()},
    )


def gaps(session: Session) -> list[tuple[str, int, int]]:
    """(required skill, open jobs you may take that miss it, of those in India or remote)."""
    every: Counter[str] = Counter()
    home: Counter[str] = Counter()
    for o, missing in session.execute(select(Opportunity, MatchAssessment.missing_json).join(
            MatchAssessment, MatchAssessment.opportunity_id == Opportunity.id).join(
            EligibilityResult, EligibilityResult.opportunity_id == Opportunity.id).where(
            Opportunity.status.in_(("NEW", "SHORTLISTED")),
            EligibilityResult.verdict != "INELIGIBLE")):  # fmt: skip
        if not roles.is_target(o.role_family):
            continue
        names = {x for x in json.loads(missing) if "(preferred)" not in x and "one of:" not in x}
        every.update(names)
        if roles.is_india(o.location) or roles.is_remote_unspecified(o.location):
            home.update(names)
    return sorted(((k, n, home[k]) for k, n in every.items()), key=lambda x: (-x[1], -x[2], x[0]))


# ------------------------------------------------------------------------------- scoring


@dataclass
class Assessment:
    score: float
    dims: dict[str, dict[str, Any]]
    matched: list[str]
    missing: list[str]
    top_claims: list[dict[str, Any]]
    variant_id: str | None
    explanation: str
    weights_version: str


def _jd_units(ex: JdExtractOutput, prof: Profile) -> tuple[list, list[str], set[str]]:
    """(units, preferred, all JD skills). A unit is a skill name or a tuple of options."""
    req = [prof.canon(s) for s in ex.skills_required]
    groups = [
        tuple(dict.fromkeys(prof.canon(o) for o in g.options)) for g in ex.skill_groups_one_of
    ]
    pref = [prof.canon(s) for s in ex.skills_preferred]
    mentioned = [prof.canon(s) for s in ex.skills_mentioned]
    units = list(dict.fromkeys(req)) + groups
    every = set(req) | {o for g in groups for o in g} | set(pref) | set(mentioned)
    return units, list(dict.fromkeys(p for p in pref if p not in req)), every


def _covered(unit: str | tuple[str, ...], have: set[str]) -> bool:
    return any(o in have for o in unit) if isinstance(unit, tuple) else unit in have


def _label(unit: str | tuple[str, ...]) -> str:
    return "one of: " + "/".join(unit) if isinstance(unit, tuple) else unit


def assess(
    *,
    ex: JdExtractOutput | None,
    title: str,
    location: str,
    jd_text: str,
    family: str,
    prof: Profile,
    settings: dict[str, Any],
) -> Assessment:
    s = settings["open_roles"]
    w = s["weights"]
    have = prof.skills
    dims: dict[str, dict[str, Any]] = {}
    matched: list[str] = []
    missing: list[str] = []
    every: set[str] = set()

    # Thin evidence cannot prove a strong match: one matched skill is not five (decision 034).
    # A result above neutral is pulled towards 0.5 by `evidence_prior` imaginary units; a result
    # at or below neutral stays, so a missing skill never gains points.
    k = float(s.get("evidence_prior", 0))

    def weigh(raw: float, n: float) -> float:
        return min(raw, (raw * n + 0.5 * k) / (n + k)) if n + k else raw

    # skill overlap
    if ex is not None:
        units, pref, every = _jd_units(ex, prof)
        pw = float(s.get("preferred_skill_weight", 0.5))
        total = len(units) + pw * len(pref)
        got = sum(1 for u in units if _covered(u, have)) + pw * sum(1 for p in pref if p in have)
        for u in units:
            (matched if _covered(u, have) else missing).append(_label(u))
        for p in pref:
            (matched if p in have else missing).append(f"{p} (preferred)")
        ment = dict.fromkeys(prof.canon(m) for m in ex.skills_mentioned)
        matched += [f"{m} (mentioned)" for m in ment if m in have]
        if total:
            dims["skill_overlap"] = {"score": weigh(got / total, total),
                                     "note": f"{got:g}/{total:g} units"}  # fmt: skip
        else:
            dims["skill_overlap"] = {"score": 0.5, "note": "no skills extracted"}
    else:
        units = []
        dims["skill_overlap"] = {"score": 0.5, "note": NOT_READ}

    # project relevance + top claims
    proj = prof.project_skills()
    basis = units or sorted(every)
    best_pid, best = None, 0.0
    for pid, sk in proj.items():
        if pid == "(profile)":  # skills-section claims are not a project
            continue
        frac = sum(1 for u in basis if _covered(u, sk)) / len(basis) if basis else 0.0
        if frac > best:
            best_pid, best = pid, frac
    dims["project_relevance"] = {
        "score": weigh(best, len(basis)) if basis else 0.5,
        "note": f"best: {best_pid} ({best:.0%})" if best_pid else "no project overlap",
    }
    top: list[dict[str, Any]] = []
    for cid, sk in prof.claim_skills.items():
        hit = sorted(sk & every)
        if hit:
            top.append({"claim_id": cid, "project": prof.claim_project[cid], "skills": hit})
    top.sort(key=lambda t: (-len(t["skills"]), t["claim_id"]))
    per_project: dict[str | None, int] = {}
    top_claims = []
    for t in top:
        if per_project.get(t["project"], 0) < 2:
            per_project[t["project"]] = per_project.get(t["project"], 0) + 1
            top_claims.append(t)
    top_claims = top_claims[:8]

    # role alignment
    dims["role_alignment"] = {"score": roles.ALIGNMENT.get(family, 0.0), "note": family}

    # experience
    m = _YEARS.search(jd_text)
    if m and int(m.group(1)) >= 2:
        dims["experience"] = {"score": 0.3, "note": f"asks for {m.group(1)}+ years"}
    elif roles.is_intern(title) or (ex and ex.is_internship):
        dims["experience"] = {"score": 1.0, "note": "internship"}
    else:
        dims["experience"] = {"score": 0.6, "note": "level not stated"}

    # preference fit
    pf = s["preference_fit"]
    locs = " | ".join([location, *(ex.locations if ex else [])])
    if roles.is_india(locs):
        dims["preference"] = {"score": pf["india"], "note": "India"}
    elif roles.is_remote_unspecified(locs):
        dims["preference"] = {"score": pf["remote_unspecified"], "note": "remote, country unstated"}
    else:
        dims["preference"] = {"score": pf["outside_india"], "note": "outside India"}

    wsum = sum(w[d] for d in DIMENSIONS)
    for d in DIMENSIONS:
        dims[d]["weight"] = w[d]
        dims[d]["score"] = round(float(dims[d]["score"]), 3)
    score = round(100 * sum(w[d] * dims[d]["score"] for d in DIMENSIONS) / wsum, 1)
    variant = pick_variant(family, every, prof)
    return Assessment(
        score=score,
        dims=dims,
        matched=matched,
        missing=missing,
        top_claims=top_claims,
        variant_id=variant,
        explanation=explain(score, dims, matched, missing, variant),
        weights_version=weights_version(s, "w"),
    )


def pick_variant(family: str, jd_skills: set[str], prof: Profile) -> str | None:
    """Variant whose role tags fit the title family, then whose bullet skills best cover the
    JD. Ties keep variants.yaml order."""
    want = roles.VARIANT_TAGS.get(family, set())
    best, best_score = None, -1.0
    for vid, tags, bskills in prof.variants:
        s = (1.0 if tags & want else 0.0) + (
            len(bskills & jd_skills) / len(jd_skills) if jd_skills else 0.0
        )
        if s > best_score:
            best, best_score = vid, s
    return best


def explain(score: float, dims: dict, matched: list[str], missing: list[str], variant) -> str:
    parts = [f"Score {score:g}/100."]
    strong = [d for d in DIMENSIONS if dims[d]["score"] >= 0.8]
    weak = [d for d in DIMENSIONS if dims[d]["score"] < 0.4]
    if strong:
        parts.append("Strong: " + ", ".join(d.replace("_", " ") for d in strong) + ".")
    if weak:
        parts.append("Weak: " + ", ".join(d.replace("_", " ") for d in weak) + ".")
    if matched:
        parts.append("Matched: " + ", ".join(matched[:6]) + ".")
    if missing:
        parts.append("Missing: " + ", ".join(missing[:6]) + ".")
    if variant:
        parts.append(f"Use the '{variant}' resume.")
    return " ".join(parts)
