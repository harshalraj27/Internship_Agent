"""Owner labels on jobs, and `ia eval jds` (eligibility accuracy, precision@10).

A label has two independent parts, set from the Job detail page while browsing:
  relevance            relevant | maybe | no      (would the owner apply?)
  eligibility_correct  yes | no                   (is the shown verdict right? UNCERTAIN is
                                                   right when the JD really leaves it open)
The verdict, rules version and score shown at labelling time are stored with the label, so a
later rules change doesn't silently re-grade old labels; the report says how many are stale.

Precision@10 ranks the jobs the Open roles tab shows by default (not CLOSED/SKIPPED, not
INELIGIBLE, not research) by current score, and counts "relevant" labels in the top 10
(strict) and "relevant" + "maybe" (lenient). Unlabelled jobs in the top 10 are reported,
never counted as hits or misses. Small sample (30): a sanity check, not a benchmark.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.models import EligibilityResult, JdLabel, MatchAssessment, Opportunity, utcnow

RELEVANCE = ("relevant", "maybe", "no")
MIN_LABELS = 30
_UNSET = object()


class LabelError(Exception):
    pass


def set_label(
    session: Session,
    opp_id: int,
    *,
    relevance: str | None | object = _UNSET,
    eligibility_correct: bool | None | object = _UNSET,
) -> JdLabel | None:
    """Set either part (None clears it). A label with both parts empty is deleted."""
    opp = session.get(Opportunity, opp_id)
    if opp is None:
        raise LabelError(f"no opportunity {opp_id}")
    row = session.get(JdLabel, opp_id) or JdLabel(opportunity_id=opp_id)
    before = {"relevance": row.relevance, "eligibility_correct": row.eligibility_correct}
    if relevance is not _UNSET:
        if relevance is not None and relevance not in RELEVANCE:
            raise LabelError(f"relevance must be one of {RELEVANCE}")
        row.relevance = relevance  # type: ignore[assignment]
        m = session.get(MatchAssessment, opp_id)
        row.score_at_label = m.score if m and relevance is not None else None
    if eligibility_correct is not _UNSET:
        row.eligibility_correct = eligibility_correct  # type: ignore[assignment]
        e = session.get(EligibilityResult, opp_id)
        known = e is not None and eligibility_correct is not None
        row.verdict_at_label = e.verdict if known else None
        row.rules_version_at_label = e.rules_version if known else None
    row.updated_at = utcnow()
    after = {"relevance": row.relevance, "eligibility_correct": row.eligibility_correct}
    audit.record(session, actor="owner", action="label", entity_type="opportunity",
                 entity_id=str(opp_id), details={"before": before, "after": after})  # fmt: skip
    if row.relevance is None and row.eligibility_correct is None:
        if row in session:
            session.delete(row)
        return None
    session.add(row)
    return row


# ---------------------------------------------------------------------------------- eval


@dataclass
class EvalReport:
    labelled: int = 0  # jobs with a relevance label
    eligibility_judged: int = 0
    eligibility_correct: int = 0
    by_verdict: dict[str, list[int]] = field(default_factory=dict)  # verdict -> [correct, n]
    stale: int = 0  # judged an older verdict or rules version than today's
    top10: list[dict] = field(default_factory=list)
    p10_strict: float | None = None
    p10_lenient: float | None = None
    top10_unlabelled: int = 0

    @property
    def accuracy(self) -> float | None:
        if not self.eligibility_judged:
            return None
        return self.eligibility_correct / self.eligibility_judged


def shortlist_ranking(session: Session) -> list[tuple[Opportunity, float]]:
    """The Open roles tab's default list, by score (ties: id), as the owner sees it."""
    rows = session.execute(
        select(Opportunity, MatchAssessment.score)
        .join(MatchAssessment, MatchAssessment.opportunity_id == Opportunity.id)
        .join(EligibilityResult, EligibilityResult.opportunity_id == Opportunity.id)
        .where(
            Opportunity.status.not_in(("CLOSED", "SKIPPED")),
            EligibilityResult.verdict != "INELIGIBLE",
            EligibilityResult.is_research.is_(False),
        )
    ).all()
    return sorted(((o, s) for o, s in rows), key=lambda t: (-t[1], t[0].id))


def evaluate(session: Session) -> EvalReport:
    rep = EvalReport()
    labels = {lab.opportunity_id: lab for lab in session.scalars(select(JdLabel))}
    rep.labelled = sum(1 for lab in labels.values() if lab.relevance)
    by: dict[str, Counter] = {}
    for lab in labels.values():
        if lab.eligibility_correct is None:
            continue
        rep.eligibility_judged += 1
        rep.eligibility_correct += bool(lab.eligibility_correct)
        c = by.setdefault(lab.verdict_at_label or "?", Counter())
        c["n"] += 1
        c["ok"] += bool(lab.eligibility_correct)
        e = session.get(EligibilityResult, lab.opportunity_id)
        if e is None or (e.verdict, e.rules_version) != (
            lab.verdict_at_label,
            lab.rules_version_at_label,
        ):
            rep.stale += 1
    rep.by_verdict = {v: [c["ok"], c["n"]] for v, c in sorted(by.items())}

    top = shortlist_ranking(session)[:10]
    hits = lenient = judged = 0
    for o, s in top:
        rel = labels[o.id].relevance if o.id in labels else None
        rep.top10.append({"id": o.id, "company": o.company_name, "title": o.title,
                          "score": s, "relevance": rel})  # fmt: skip
        if rel is None:
            rep.top10_unlabelled += 1
            continue
        judged += 1
        hits += rel == "relevant"
        lenient += rel in ("relevant", "maybe")
    if judged:
        rep.p10_strict, rep.p10_lenient = hits / judged, lenient / judged
    return rep
