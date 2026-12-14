"""Your edits to a composed email (dashboard step 10): a word diff between the last version
Claude wrote and your latest edit, and "save as style example", which copies your edited email
into config/style_examples/ (gitignored, decision 024) only when you click it.
Style examples teach voice only; facts in future emails still come from confirmed claims.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core.config import Config
from ia.core.models import EmailDraft

OWNER = ("owner_edit", "owner_dictated")
_TOKEN = re.compile(r"\s+|[^\s]+")


class EditsError(ValueError):
    pass


@dataclass
class Op:
    op: str  # equal | insert | delete
    text: str


@dataclass
class Diff:
    before: EmailDraft | None  # last Claude-written version before your edit (None: dictated)
    after: EmailDraft
    subject: list[Op]
    body: list[Op]
    changed: int  # words inserted or deleted


def words(a: str, b: str) -> list[Op]:
    """Word-level diff that keeps whitespace, so the text reads back exactly."""
    x, y = _TOKEN.findall(a), _TOKEN.findall(b)
    out: list[Op] = []

    def add(op: str, toks: list[str]) -> None:
        t = "".join(toks)
        if not t:
            return
        if out and out[-1].op == op:
            out[-1].text += t
        else:
            out.append(Op(op, t))

    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, x, y, autojunk=False).get_opcodes():
        if tag == "equal":
            add("equal", x[i1:i2])
        else:
            add("delete", x[i1:i2])
            add("insert", y[j1:j2])
    return out


def drafts(session: Session, outreach_id: int) -> list[EmailDraft]:
    return list(session.scalars(select(EmailDraft).where(EmailDraft.outreach_id == outreach_id)
                                .order_by(EmailDraft.version)))  # fmt: skip


def diff(session: Session, outreach_id: int) -> Diff | None:
    """None unless the latest version is yours (an edit or dictated email)."""
    ds = drafts(session, outreach_id)
    if not ds or ds[-1].origin not in OWNER:
        return None
    after = ds[-1]
    before = next((d for d in reversed(ds[:-1]) if d.origin == "claude_batch"), None)
    if before is None or after.origin == "owner_dictated":
        return Diff(None, after, [Op("equal", after.subject)], [Op("equal", after.body)], 0)
    subj, body = words(before.subject, after.subject), words(before.body, after.body)
    changed = sum(len(o.text.split()) for o in subj + body if o.op != "equal")
    return Diff(before, after, subj, body, changed)


def example_path(cfg: Config, outreach_id: int) -> Path:
    return cfg.config_dir / "style_examples" / f"email_{outreach_id}.md"


def save_example(session: Session, cfg: Config, outreach_id: int) -> Path:
    """Write your latest version of this email as a style example. Owner action only."""
    ds = drafts(session, outreach_id)
    if not ds or ds[-1].origin not in OWNER:
        raise EditsError("only an email you edited or wrote can be a style example")
    d = ds[-1]
    p = example_path(cfg, outreach_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"Subject: {d.subject.strip()}\n\n{d.body.strip()}\n", encoding="utf-8")
    return p
