"""Step 9: approval by email reply (SYNTHETIC data, fake Gmail; nothing real is sent).
The safety rules from decision 018 each have a test: tool's own messages never parsed, text
above the quote only, exact first line, hash8 bound to the full hash and re-checked each cycle,
atomic consume + lock, IST send window and cap, 48 h measured on the reply's arrival."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from ia.core.db import session_scope
from ia.core.models import ApprovalRequest, Outreach
from ia.outreach import approvals, compose

from .test_outreach import OWNER, drafted, env  # noqa: F401  (fixture)
from .test_targets import tcfg  # noqa: F401  (fixture)

NOON_IST = datetime(2026, 12, 9, 6, 30, tzinfo=UTC)  # 12:00 IST, inside 09:00-21:00
NIGHT_IST = datetime(2026, 12, 9, 17, 0, tzinfo=UTC)  # 22:30 IST


def ms(d: datetime) -> int:
    return int(d.timestamp() * 1000)


def requests(cfg):
    with session_scope(cfg) as s:
        return {r.outreach_id: (r.id, r.hash8, r.gmail_thread_id, r.status, r.result)
                for r in s.scalars(select(ApprovalRequest))}  # fmt: skip


def status(cfg, oid):
    with session_scope(cfg) as s:
        return s.get(Outreach, oid).status


def test_parse_reply_text_and_command():
    from email.message import EmailMessage

    m = EmailMessage()
    m.set_content("APPROVE 0123abcd\n\nOn Tue, 9 Dec 2026 at 10:00, Me <me@x.test> wrote:\n"
                  "> Reply APPROVE 0123abcd, SKIP, or REVISE: <notes>\n")  # fmt: skip
    assert approvals.parse_command(approvals.reply_text(m.as_bytes())).arg == "0123abcd"
    quoted_only = EmailMessage()
    quoted_only.set_content("On Tue, 9 Dec 2026, Me wrote:\n> APPROVE 0123abcd\n")
    assert approvals.parse_command(approvals.reply_text(quoted_only.as_bytes())) is None
    h = EmailMessage()  # HTML-only reply, converted; the gmail_quote block is cut
    h.set_content('<div dir="ltr">SKIP</div><div class="gmail_quote">APPROVE 0123abcd</div>',
                  subtype="html")  # fmt: skip
    assert approvals.parse_command(approvals.reply_text(h.as_bytes())).kind == "skip"
    for bad in ("approve 0123abcd", "APPROVE 0123abcd please", "Yes APPROVE 0123abcd",
                "APPROVE 0123ABCD", "SKIP it", "REVISE:"):  # fmt: skip
        assert approvals.parse_command(bad) is None, bad
    r = approvals.parse_command("\n  REVISE: shorter opening\nand drop the last line\n")
    assert r.kind == "revise" and r.arg == "shorter opening and drop the last line"


def test_request_approve_send_and_never_twice(env):  # noqa: F811
    gm, o1, o2 = drafted(env)
    c = approvals.poll(env, gm, now=NOON_IST)
    assert len(c.requested) == 2
    req = requests(env)
    _, h8, thread, st, _ = req[o1]
    assert st == "open"
    texts = gm.thread_texts(thread)
    assert "Reply APPROVE " + h8 + ", SKIP, or REVISE: <notes>" in texts[0]
    assert "I built Widget Tracker with FastAPI and Docker." in texts[0]  # the full email
    meta = gm.get_message_meta(gm.sent[-2]["id"])
    assert meta["headers"]["subject"].startswith("[Approve?] pat@acme.test — ")
    assert meta["headers"]["x-ia-approval"] == "request" and meta["headers"]["to"] == OWNER
    assert approvals.poll(env, gm, now=NOON_IST).as_dict() == {}  # one request per draft

    # a reply from someone else in the thread (not SENT by the owner) is ignored
    gm.receive(thread, "stranger@evil.test", subject="Re: x")
    gm.owner_replies(thread, f"APPROVE {h8}\n\nOn ... wrote:\n> quoted", ms(NOON_IST) + 60_000)
    c = approvals.poll(env, gm, now=NOON_IST + timedelta(minutes=3))
    assert c.sent == [str(o1)] and status(env, o1) == "SENT" and status(env, o2) == "DRAFTED"
    assert any(t.startswith("Sent ✓ 2026-12-09 12:03 IST") for t in gm.thread_texts(thread))
    assert len([m for m in gm.sent if m.get("raw", b"").find(b"pat@acme.test") >= 0
                and b"[Approve?]" not in m["raw"] and b"Sent" not in m["raw"]]) == 1  # fmt: skip
    # the same reply seen again, or a second APPROVE, never sends again
    gm.owner_replies(thread, f"APPROVE {h8}", ms(NOON_IST) + 120_000)
    assert approvals.poll(env, gm, now=NOON_IST + timedelta(minutes=6)).sent == []
    assert requests(env)[o1][3] == "sent"


def test_sent_elsewhere_closes_the_request_without_a_note(env):  # noqa: F811
    from ia.outreach import send

    gm, o1, _ = drafted(env)
    approvals.poll(env, gm, now=NOON_IST)
    thread = requests(env)[o1][2]
    before = len(gm.thread_texts(thread))
    send.approve_and_send(env, gm, o1, send.review(env, gm, o1).live_hash, now=NOON_IST)
    approvals.poll(env, gm, now=NOON_IST + timedelta(minutes=3))
    assert status(env, o1) == "SENT" and requests(env)[o1][3] == "superseded"
    assert len(gm.thread_texts(thread)) == before


def test_wrong_hash_late_reply_and_not_understood(env):  # noqa: F811
    gm, o1, o2 = drafted(env)
    approvals.poll(env, gm, now=NOON_IST)
    req = requests(env)
    _, h8, t1, _, _ = req[o1]
    gm.owner_replies(t1, "APPROVE deadbeef", ms(NOON_IST) + 1000)
    gm.owner_replies(t1, "Looks good, send it", ms(NOON_IST) + 2000)
    approvals.poll(env, gm, now=NOON_IST + timedelta(minutes=3))
    assert status(env, o1) == "DRAFTED" and requests(env)[o1][3] == "open"
    notes = gm.thread_texts(t1)
    assert any("does not match this email" in t for t in notes)
    assert any(t.startswith("Not understood") for t in notes)
    _, h8b, t2, _, _ = req[o2]
    gm.owner_replies(t2, f"APPROVE {h8b}", ms(NOON_IST + timedelta(hours=49)))
    approvals.poll(env, gm, now=NOON_IST + timedelta(hours=49, minutes=1))
    assert status(env, o2) == "DRAFTED" and requests(env)[o2][3] == "expired"


def test_window_and_cap_hold_then_send(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    approvals.poll(env, gm, now=NIGHT_IST)  # requests may go out at night
    _, h8, t1, _, _ = requests(env)[o1]
    gm.owner_replies(t1, f"APPROVE {h8}", ms(NIGHT_IST) + 1000)
    c = approvals.poll(env, gm, now=NIGHT_IST + timedelta(minutes=3))
    assert c.held and status(env, o1) == "APPROVED" and requests(env)[o1][3] == "approved_held"
    assert any("outside 09:00-21:00 IST" in t for t in gm.thread_texts(t1))
    morning = datetime(2026, 12, 10, 3, 35, tzinfo=UTC)  # 09:05 IST next day
    env.outreach.daily_cap = 0
    assert approvals.poll(env, gm, now=morning).held and status(env, o1) == "APPROVED"
    env.outreach.daily_cap = 10
    assert approvals.poll(env, gm, now=morning).sent == [str(o1)]


def test_skip_and_revise(env):  # noqa: F811
    gm, o1, o2 = drafted(env)
    approvals.poll(env, gm, now=NOON_IST)
    req = requests(env)
    gm.owner_replies(req[o1][2], "SKIP", ms(NOON_IST) + 1000)
    gm.owner_replies(req[o2][2], "REVISE: mention the Bengaluru team first",
                     ms(NOON_IST) + 1000)  # fmt: skip
    approvals.poll(env, gm, now=NOON_IST + timedelta(minutes=3))
    assert status(env, o1) == "CANCELLED" and status(env, o2) == "QUEUED"
    with session_scope(env) as s:
        o = s.get(Outreach, o2)
        assert o.owner_notes == "mention the Bengaluru team first" and o.compose_attempts == 0
        assert "mention the Bengaluru team first" in compose.build_input(s, env, o).owner_note


def test_changed_draft_supersedes_and_gmail_edit_voids(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    approvals.poll(env, gm, now=NOON_IST)
    _, h8, t1, _, _ = requests(env)[o1]
    with session_scope(env) as s:
        draft_id = compose.last_draft(s, o1).gmail_draft_id
    gm.owner_edits_in_gmail(draft_id, "Widget Tracker", "Widget Tracker 2")
    gm.owner_replies(t1, f"APPROVE {h8}", ms(NOON_IST) + 1000)
    c = approvals.poll(env, gm, now=NOON_IST + timedelta(minutes=3))
    assert c.superseded and status(env, o1) == "DRAFTED" and c.sent == []
    assert requests(env)[o1][3] == "superseded"
    assert not c.requested  # no new request while the Gmail draft differs from the stored one


def test_lock_and_atomic_consume(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    with approvals._lock(env), pytest.raises(approvals.Busy):
        approvals.poll(env, gm, now=NOON_IST)
    approvals.poll(env, gm, now=NOON_IST)
    rid = requests(env)[o1][0]
    m = {"id": "o99", "internal_ms": ms(NOON_IST)}
    with session_scope(env) as s:
        r = s.get(ApprovalRequest, rid)
        cmd = approvals.Command("approve", r.hash8)
        assert approvals._decide(env, s, gm, r, m, cmd, approvals.Cycle()) is True
        r2 = s.get(ApprovalRequest, rid)
        assert approvals._decide(env, s, gm, r2, m, cmd, approvals.Cycle()) is False


# ---- decision 025: one approval rule for the dashboard, bulk, email and CLI


def test_dashboard_approve_waits_for_undo_then_window_then_sends(env):  # noqa: F811
    from ia.outreach import send

    gm, o1, o2 = drafted(env)
    h1 = send.review(env, gm, o1).live_hash
    label = send.approve(env, gm, o1, h1, via="dashboard", now=NIGHT_IST)
    assert status(env, o1) == "APPROVED" and label == "sends tomorrow 09:00"
    assert send.send_due(env, gm, now=NIGHT_IST + timedelta(minutes=5)).held[o1].startswith(
        "held: outside")  # fmt: skip
    morning = datetime(2026, 12, 10, 3, 35, tzinfo=UTC)
    assert send.send_due(env, gm, now=morning).sent == [str(o1)]
    assert status(env, o1) == "SENT"
    assert send.send_due(env, gm, now=morning).sent == []  # never twice

    # inside the window: the undo period first, then it goes
    h2 = send.review(env, gm, o2).live_hash
    assert send.approve(env, gm, o2, h2, via="dashboard", now=NOON_IST) == "sends in a moment"
    assert send.send_due(env, gm, now=NOON_IST + timedelta(seconds=10)).held[o2] == "undo period"
    assert send.send_due(env, gm, now=NOON_IST + timedelta(seconds=61)).sent == [str(o2)]


def test_undo_until_the_send_starts(env):  # noqa: F811
    from ia.outreach import send

    gm, o1, _ = drafted(env)
    approvals.poll(env, gm, now=NIGHT_IST)
    _, h8, t1, _, _ = requests(env)[o1]
    gm.owner_replies(t1, f"APPROVE {h8}", ms(NIGHT_IST) + 1000)
    approvals.poll(env, gm, now=NIGHT_IST + timedelta(minutes=3))
    assert status(env, o1) == "APPROVED"
    send.undo(env, o1)
    assert status(env, o1) == "DRAFTED" and requests(env)[o1][3] == "superseded"
    morning = datetime(2026, 12, 10, 3, 35, tzinfo=UTC)
    c = approvals.poll(env, gm, now=morning)  # the old email approval is not used again
    assert c.sent == [] and status(env, o1) == "DRAFTED"
    with pytest.raises(send.SendError):
        send.undo(env, o1)  # nothing to undo


def test_a_draft_edited_after_approval_goes_back_to_the_owner(env):  # noqa: F811
    from ia.outreach import send

    gm, o1, _ = drafted(env)
    h1 = send.review(env, gm, o1).live_hash
    send.approve(env, gm, o1, h1, via="dashboard", now=NOON_IST)
    with session_scope(env) as s:
        draft_id = compose.last_draft(s, o1).gmail_draft_id
    gm.owner_edits_in_gmail(draft_id, "Widget Tracker", "Widget Tracker 2")
    r = send.send_due(env, gm, now=NOON_IST + timedelta(minutes=2))
    assert r.sent == [] and r.errors and status(env, o1) == "DRAFTED"


def test_opened_is_tracked_per_exact_version(env):  # noqa: F811
    from ia.outreach import send

    gm, o1, _ = drafted(env)
    h1 = send.review(env, gm, o1).live_hash
    with session_scope(env) as s:
        assert not send.was_opened(s, o1, h1)
    send.opened(env, o1, h1)
    send.opened(env, o1, h1)  # idempotent
    with session_scope(env) as s:
        assert send.was_opened(s, o1, h1) and not send.was_opened(s, o1, "other")
    with pytest.raises(send.SendError):
        send.opened(env, o1, "stale-hash")


def test_request_emails_can_be_switched_off(env, monkeypatch):  # noqa: F811
    gm, *_ = drafted(env)
    on = approvals.settings(env)
    monkeypatch.setattr(approvals, "settings", lambda cfg: on | {"request_emails": False})
    assert approvals.poll(env, gm, now=NOON_IST).requested == []
    assert gm.sent == [] and requests(env) == {}
