"""Truth rules for proposed claims (the claim_extract semantic check).

Every rule is checked against the TRUSTED task input (the DB copy), never the batch file:
  1. source_id exists; source_quote is verbatim in that source (whitespace-insensitive);
     resume quotes must sit inside one resume line.
  2. Every number in the claim text appears in the quote.
  3. Result numbers (%, x/y, 0.xx) only in metric claims (or self-attested education and
     achievement claims from the resume). Metric claims need a repo/computed/evidence source.
  4. blocked_metrics never appear; historical_metrics only with qualifier "historical".
  5. Qualifier/wording follow the project's status (see wording.py).
  6. Skills are canonical names that the quote mentions; resume_lines are cover lines.
"""

from __future__ import annotations

import re

from ia.core.ai.schemas import ClaimExtractInput, ClaimExtractOutput, ProposedClaim, SourceDoc
from ia.profile import wording

# a number not glued to a word or another number ("Qwen2.5" and "harshal279" are names)
_NUMBER = re.compile(r"(?<![A-Za-z0-9.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)")
_RESULT = re.compile(r"\d+(?:\.\d+)?\s*%|\b\d+\s*/\s*\d+\b|(?<![\d.])0\.\d+")
REPO_KINDS = {"repo_file", "repo_computed", "evidence_file"}


def ws(s: str) -> str:
    return " ".join(s.split())


def _norm_number(m: str) -> str:
    m = m.replace(",", "")
    if "." in m:
        m = m.rstrip("0").rstrip(".")  # 75.0 == 75, 10.0 == 10; 0.62 stays 0.62
    return m


def numbers(text: str) -> set[str]:
    return {_norm_number(m) for m in _NUMBER.findall(text)}


def metric_pattern(metric: str) -> re.Pattern[str]:
    """Match a listed metric as a whole token: '0.66' must not match '0.661' or '10.66'."""
    core = re.escape(metric.strip().rstrip("%"))
    return re.compile(rf"(?<![\d.]){core}(?![\d])")


def skill_mentioned(skill: str, aliases: list[str], text: str) -> bool:
    for alias in [*aliases, skill]:
        if len(alias) <= 2:  # "C", "Go": exact case, standalone token
            if re.search(
                rf"(?<![\w+#.]){re.escape(alias.upper() if len(alias) == 1 else alias)}"
                r"(?![\w+#])",
                text,
            ):
                return True
            continue
        if re.search(rf"(?<![\w+#.]){re.escape(alias)}(?![\w+#])", text, re.IGNORECASE):
            return True
    return False


def _quote_location(src: SourceDoc, quote: str) -> tuple[bool, int | None]:
    q = ws(quote)
    if src.kind == "resume":
        for ln in src.lines:
            if q and q in ws(ln.text):
                return True, ln.line
        return False, None
    return (bool(q) and q in ws(src.text)), None


def check_claim(inp: ClaimExtractInput, c: ProposedClaim) -> list[str]:
    errs: list[str] = []
    sources = {s.source_id: s for s in inp.sources}
    src = sources.get(c.source_id)
    if src is None:
        return [f"unknown source_id {c.source_id!r}"]
    found, _line = _quote_location(src, c.source_quote)
    if not found:
        where = "a single resume line" if src.kind == "resume" else src.ref
        errs.append(f"source_quote not found verbatim in {where}: {c.source_quote[:80]!r}")
    if "\n" in c.text:
        errs.append("text must be one line")

    missing = numbers(c.text) - numbers(c.source_quote)
    if missing:
        errs.append(f"numbers not in the quote: {sorted(missing)}")

    has_result = bool(_RESULT.search(c.text))
    project = inp.project
    if c.kind == "metric":
        if src.kind not in REPO_KINDS:
            errs.append("metric claims need a repo, computed or evidence source (not the resume)")
        if not numbers(c.text):
            errs.append("metric claims must contain the number they report")
    elif has_result:
        self_attested = (
            c.kind in ("education", "achievement") and src.kind == "resume" and project is None
        )
        if not self_attested:
            errs.append("result numbers (%, x/y, 0.xx) belong in a metric claim with a repo source")

    if inp.scope == "profile" and c.kind not in ("education", "achievement", "skill"):
        errs.append("profile scope allows education, achievement and skill claims only")

    if project is not None:
        for m in project.blocked_metrics:
            if metric_pattern(m).search(c.text):
                errs.append(f"{m!r} is a blocked metric for {project.id} and may never be used")
        uses_historical = any(metric_pattern(m).search(c.text) for m in project.historical_metrics)
        if uses_historical and c.qualifier != "historical":
            errs.append("uses a historical metric: qualifier must be 'historical'")
        if c.qualifier == "historical" and not uses_historical:
            errs.append("qualifier 'historical' is only for numbers in historical_metrics")
        if project.status == "in_progress" and c.kind in ("project", "experience", "metric"):
            if c.qualifier not in ("in_progress", "historical"):
                errs.append("project is in progress: qualifier must be 'in_progress'")
        if c.qualifier == "in_progress" and project.status != "in_progress":
            errs.append(f"qualifier 'in_progress' but project status is {project.status}")
        errs += wording.check(c.text, project.status, c.kind)
    elif c.qualifier is not None:
        errs.append("profile claims take no qualifier")

    for skill in c.skills:
        if skill not in inp.skills_taxonomy:
            errs.append(f"skill {skill!r} is not a canonical name in skills_taxonomy")
        elif not skill_mentioned(skill, inp.skills_taxonomy[skill], c.source_quote):
            errs.append(f"skill {skill!r} is not mentioned in the quote")
    bad_lines = sorted(set(c.resume_lines) - set(inp.cover_lines))
    if bad_lines:
        errs.append(f"resume_lines not in cover_lines: {bad_lines}")
    return errs


def check_output(inp: ClaimExtractInput, out: ClaimExtractOutput) -> list[str]:
    errors: list[str] = []
    for i, c in enumerate(out.claims):
        errors += [f"claims[{i}]: {e}" for e in check_claim(inp, c)]
    return errors


def quote_line(inp: ClaimExtractInput, c: ProposedClaim) -> int | None:
    src = next((s for s in inp.sources if s.source_id == c.source_id), None)
    return _quote_location(src, c.source_quote)[1] if src else None
