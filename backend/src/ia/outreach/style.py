"""Writing style (decision 024): the guide and examples every composition batch carries, and the
"does this sound like a person?" warnings.

Warnings are not errors: `compose.style_gate` sends a draft back for ONE rewrite, then whatever is
left is shown to the owner. They are computed from the draft's sentences each time (nothing is
stored), so an owner edit is re-checked too. Banned phrases stay hard errors in validate.py.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from ia.core.config import Config
from ia.profile.validator import skill_mentioned

PREFIX = "style: "  # marks a style warning inside a list of validator errors
MAX_WORDS, MAX_TERMS, SPREAD = 30, 4, 3
REPEATS = 3  # in this many of the recent emails = a template, not a coincidence
DM_EXAMPLES = 3  # the first DMs the owner sends become examples

_URL = re.compile(r"https?://\S+")
# The owner's fixed question (decision 037) may repeat.
ASK = re.compile(r"\bopportunit(?:y|ies) for me to work with\b", re.I)
_ITEM = r"[\w+#/'’.-]*\w[+#]*(?: [\w+#/'’.-]*\w[+#]*){0,2}"  # 1-3 words
# "a, b and c" / "a, b, or c"; not a new clause ("..., and x or y") nor "weeks, remote or in India"
_TRIPLE = re.compile(
    rf"\b{_ITEM}, (?!(?:and|or|but|so|which|where|when|since|because)\b){_ITEM}(?:,? and|, or) \w",
    re.I,
)
_PATTERNS = [
    (re.compile(r"—|\s–\s"), "em dash"),
    (re.compile(r"\bnot (?:just|only|merely|simply)\b|,\s+not\s+\w|\bisn['’]t just\b", re.I),
     "'not just X, but Y' / 'X, not Y' contrast"),
    (_TRIPLE, "list of three"),
    (re.compile(r"\b(?:the|this|that|your|same|similar|\w*AI|\w*tech) space\b", re.I),
     "'space' used for a field"),
]  # fmt: skip


def _repeats(sentences: list[dict[str, Any]], recent: list[list[str]]) -> list[str]:
    """Sentences (and an opening) that the owner's recent emails already used. `recent`: the
    non-link sentences of each of those emails."""
    out = []
    old = [[t.lower().split() for t in mail] for mail in recent if mail]
    for i, s in enumerate(sentences):
        words = str(s.get("text", "")).lower().split()
        if s.get("kind") == "link":
            continue
        if i == 0 and len(words) > 1:
            n = sum(m[0][:2] == words[:2] for m in old)
            if n >= REPEATS:
                start = " ".join(words[:2])
                out.append(f"sentences[0]: {n} recent emails also open with {start!r}")
        if len(words) < 6 or ASK.search(str(s.get("text", ""))):  # short lines may repeat
            continue
        n = sum(any(SequenceMatcher(None, words, w).ratio() >= 0.85 for w in m) for m in old)
        if n >= REPEATS:
            out.append(f"sentences[{i}]: nearly the same sentence is in {n} recent emails")
    return out


def warnings(
    subject: str,
    sentences: list[dict[str, Any]],
    taxonomy: dict[str, list[str]],
    recent: list[list[str]],
) -> list[str]:
    out: list[str] = []
    texts = [(f"sentences[{i}]", str(s.get("text", ""))) for i, s in enumerate(sentences)]
    for where, text in [("subject", subject), *texts]:
        # The guide asks for "IIT Roorkee, India", which looks like the start of a list.
        plain = _URL.sub("", text).replace("IIT Roorkee, India", "IIT Roorkee")
        out += [f"{where}: {name}" for p, name in _PATTERNS if p.search(plain)]
    for where, text in texts:
        plain = _URL.sub("", text)
        if (n := len(plain.split())) > MAX_WORDS:
            out.append(f"{where}: {n} words (over {MAX_WORDS})")
        terms = [k for k, al in taxonomy.items() if skill_mentioned(k, al, plain)]
        if len(terms) > MAX_TERMS:
            out.append(f"{where}: {len(terms)} tech terms (over {MAX_TERMS})")
    lengths = [len(_URL.sub("", str(s.get("text", ""))).split())
               for s in sentences if s.get("kind") != "link"]  # fmt: skip
    if len(lengths) >= 3 and max(lengths) - min(lengths) <= SPREAD:
        out.append(f"every sentence is {min(lengths)}-{max(lengths)} words (too uniform)")
    if sum(t.count("!") for _, t in [("", subject), *texts]) > 1:
        out.append("more than one exclamation mark")
    return out + _repeats(sentences, recent)


# ------------------------------------------------------------------ guide and examples


def guide(cfg: Config) -> str:
    """The style section of a composition batch's INSTRUCTIONS.md ("" without a guide file)."""
    p = cfg.config_dir / "writing_style.md"
    parts = [p.read_text(encoding="utf-8").strip()] if p.exists() else []
    files = sorted((cfg.config_dir / "style_examples").glob("*.md"))
    if files:
        parts.append(
            "# Write like this\n\n"
            "Messages the owner sent or approved. Copy the voice only, never their sentences or "
            "paragraph order. They are NOT facts: every fact "
            "still comes from the task's own claims and quotes. Where an example breaks a rule "
            "above, the rule wins."
        )
        parts += [f"## {f.stem}\n\n```text\n{f.read_text(encoding='utf-8').strip()}\n```"
                  for f in files]  # fmt: skip
    return "\n\n".join(parts)


def save_dm_example(cfg: Config, outreach_id: int, body: str) -> None:
    """Keep the first DM_EXAMPLES DMs the owner sends as examples."""
    folder = cfg.config_dir / "style_examples"
    if len(list(folder.glob("dm_*.md"))) >= DM_EXAMPLES:
        return
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"dm_{outreach_id}.md").write_text(body.strip() + "\n", encoding="utf-8")
