"""X manual assist (SYNTHETIC posts and people): post_fact, the 280-character DM limit, add-x,
and the owner-only copy -> sent -> replied flow (the tool never sends a DM)."""

from __future__ import annotations

import json
import shutil

import pytest

from ia.core.ai.schemas import ComposeXPost
from ia.core.config import REPO_ROOT
from ia.core.models import EmailDraft, Outreach
from ia.discovery import xassist
from ia.outreach import queue, send

from .profile_env import make_profile_cfg
from .test_email_validator import S_FACT, errs, inp, out

POST = ComposeXPost(post_id=1, url="https://x.com/pat_acme/status/1", handle="pat_acme",
                    text="Acme is hiring backend interns for summer 2027. DMs open.")  # fmt: skip
S_POST = {"text": "I saw your post that Acme is hiring backend interns.", "kind": "post_fact",
          "post_quote": "Acme is hiring backend interns"}  # fmt: skip


def dm_inp(**kw):
    return inp(kind="x_dm", jd_text=None, role_title=None, x_post=POST, word_limit=50,
               recipient_greeting="Pat", **kw)  # fmt: skip


def test_post_fact_quotes_pasted_text_exactly():
    assert errs(out(S_POST, S_FACT, subject="X DM"), dm_inp()) == []
    bad = {**S_POST, "post_quote": "Acme hires backend interns"}
    assert any("not found verbatim" in e for e in errs(out(bad, S_FACT, subject="X DM"), dm_inp()))
    assert any("only for X DMs" in e for e in errs(out(S_POST, S_FACT)))  # an email: no post


def test_dm_limit_is_280_characters_with_greeting():
    long = {"text": "I would welcome a short conversation about how the team works and what an "
                    "intern would do there over the summer, and I can share more about my work "
                    "whenever it suits you, at any time over the next few weeks.",
            "kind": "connective"}  # fmt: skip
    o = out(S_POST, S_FACT, long, subject="X DM")
    from ia.outreach import validate

    assert validate.dm_chars("Pat", o) > 280
    assert any("280" in x for x in errs(o, dm_inp()))


@pytest.fixture
def xcfg(cfg, tmp_path):
    c = make_profile_cfg(cfg, tmp_path)
    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", c.config_dir / "discovery.yaml")
    return c


def test_add_x_never_fetches_and_dm_flow_is_owner_only(xcfg, session):
    with pytest.raises(xassist.XError):
        xassist.add_x(session, xcfg, url="https://example.com/post/1", text="x" * 30,
                      as_="company", company="Acme")  # fmt: skip
    p = xassist.add_x(session, xcfg, url="https://twitter.com/pat_acme/status/123?s=20",
                      text=POST.text, as_="company", company="Acme", name="Pat Doe",
                      location="Remote")  # fmt: skip
    assert p.url == "https://x.com/pat_acme/status/123" and p.company_id == "acme"
    with pytest.raises(queue.QueueError):  # no email -> an email kind is refused
        queue.queue(session, xcfg, contact_id=p.contact_id, kind="speculative")
    o = queue.queue(session, xcfg, contact_id=p.contact_id, kind="x_dm")
    # A valid draft, as the batch import would store it.
    sents = [S_POST, {"text": "Could I send you my resume?", "kind": "connective"}]
    session.add(EmailDraft(outreach_id=o.id, version=1, origin="claude_batch", subject="X DM",
                           sentences_json=json.dumps(sents), errors_json="[]",
                           body="Hey Pat, " + " ".join(s["text"] for s in sents)))  # fmt: skip
    o.status = "READY"
    session.flush()
    with pytest.raises(xassist.XError):
        xassist.mark_sent(session, xcfg, o.id)  # must be copied first
    text = xassist.copy_text(session, o.id)
    assert text.startswith("Hey Pat, ") and len(text) <= 280 and o.status == "DRAFTED"
    with pytest.raises(send.SendError):
        send.review(xcfg, None, o.id)  # the Gmail path refuses DMs
    xcfg.outreach.daily_cap = 0
    with pytest.raises(xassist.XError, match="daily cap"):
        xassist.mark_sent(session, xcfg, o.id)
    xcfg.outreach.daily_cap = 10
    xassist.mark_sent(session, xcfg, o.id)
    assert session.get(Outreach, o.id).status == "SENT" and queue.sent_today(session, xcfg) == 1
    xassist.mark_replied(session, o.id, "sure, send your resume")
    assert session.get(Outreach, o.id).status == "REPLIED"
