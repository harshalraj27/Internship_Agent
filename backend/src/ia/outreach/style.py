"""Writing style (decision 024): the guide and examples every composition batch carries, and the
"does this sound like a person?" warnings.

Warnings are not errors: `compose.style_gate` sends a draft back for ONE rewrite, then whatever is
left is shown to the owner. They are computed from the draft's sentences each time (nothing is
stored), so an owner edit is re-checked too. Banned phrases stay hard errors in validate.py.
"""

from __future__ import annotations

import re
from typing import Any

from ia.core.config import Config
from ia.profile.validator import skill_mentioned

PREFIX = "style: "  # marks a style warning inside a list of validator errors
MAX_WORDS, MAX_TERMS, SPREAD = 30, 4, 3
DM_EXAMPLES = 3  # the first DMs the owner sends become examples

_URL = re.compile(r"https?://\S+")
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


def warnings(
    subject: str, sentences: list[dict[str, Any]], taxonomy: dict[str, list[str]]
) -> list[str]:
    out: list[str] = []
    texts = [(f"sentences[{i}]", str(s.get("text", ""))) for i, s in enumerate(sentences)]
    for where, text in [("subject", subject), *texts]:
        plain = _URL.sub("", text)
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
    return out


# ------------------------------------------------------------------ guide and examples


def guide(cfg: Config) -> str:
    """The style section of a composition batch's INSTRUCTIONS.md ("" without a guide file)."""
    p = cfg.config_dir / "writing_style.md"
    parts = [p.read_text(encoding="utf-8").strip()] if p.exists() else []
    files = sorted((cfg.config_dir / "style_examples").glob("*.md"))
    if files:
        parts.append(
            "# Write like this\n\n"
            "Messages the owner really sent. Copy the voice only. They are NOT facts: every fact "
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
