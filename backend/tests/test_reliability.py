"""Regression tests for the reliability fixes of decision 030 (SYNTHETIC data, fake Gmail,
temporary databases; nothing real is sent or read)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from ia.core import states
from ia.core.ai import claude_batch
from ia.core.db import session_scope
from ia.core.models import ApprovalRequest, AuditLog, Batch, EmailEvent, Outreach
from ia.outreach import approvals, compose, queue, send, sync
from ia.outreach.gmail import GmailError

from .test_outreach import add_pat, drafted, env  # noqa: F401  (fixture)
from .test_targets import tcfg  # noqa: F401  (fixture)

NOON_IST = datetime(2026, 12, 9, 6, 30, tzinfo=UTC)  # 12:00 IST, inside 09:00-21:00


def status(cfg, oid):
    with session_scope(cfg) as s:
        return s.get(Outreach, oid).status


def approve(cfg, gm, oid, now=NOON_IST):
    return send.approve(cfg, gm, oid, send.review(cfg, gm, oid).live_hash, via="test", now=now)


def delete_gmail_draft(cfg, gm, oid):
    with session_scope(cfg) as s:
        del gm.drafts[compose.last_draft(s, oid).gmail_draft_id]


# ------------------------------------------------------- 1: a draft deleted in Gmail


def test_deleted_draft_returns_to_owner_and_later_emails_still_go(env):  # noqa: F811
    gm, o1, o2 = drafted(env)
    approve(env, gm, o1)  # the oldest approval is handled first
    approve(env, gm, o2, NOON_IST + timedelta(seconds=1))
    delete_gmail_draft(env, gm, o1)
    r = send.send_due(env, gm, now=NOON_IST + timedelta(minutes=5))
    assert r.sent == [str(o2)] and status(env, o2) == "SENT"
    assert status(env, o1) == "DRAFTED" and "deleted in Gmail" in r.errors[0]
    with session_scope(env) as s:
        assert send.current_approval(s, o1) is None  # a new approval is needed
        assert "deleted in Gmail" in s.get(Outreach, o1).last_errors_json
    assert send.send_due(env, gm, now=NOON_IST + timedelta(minutes=6)).errors == []


def test_deleted_draft_does_not_stop_the_approvals_poll(env):  # noqa: F811
    gm, o1, o2 = drafted(env)
    delete_gmail_draft(env, gm, o1)
    c = approvals.poll(env, gm, now=NOON_IST)
    assert len(c.requested) == 1 and c.requested[0].startswith(f"{o2} ->")
    assert status(env, o1) == "DRAFTED"


# ------------------------------------------------------- 2: stale status changes


def test_a_skip_during_approval_wins_and_is_never_sent(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    h = send.review(env, gm, o1).live_hash
    read = gm.get_draft_raw

    def skipped_meanwhile(draft_id):  # the owner skips while approve() waits for Gmail
        with session_scope(env) as s:
            queue.cancel(s, o1, "skip")
        return read(draft_id)

    gm.get_draft_raw = skipped_meanwhile
    with pytest.raises(send.SendError, match="changed to CANCELLED"):
        send.approve(env, gm, o1, h, via="test", now=NOON_IST)
    gm.get_draft_raw = read
    assert status(env, o1) == "CANCELLED"
    with session_scope(env) as s:  # the refused approval left nothing behind
        assert send.current_approval(s, o1) is None
        assert s.scalar(select(func.count()).select_from(AuditLog).where(
            AuditLog.action == "approve")) == 0  # fmt: skip
    assert send.send_due(env, gm, now=NOON_IST + timedelta(minutes=5)).sent == []
    assert gm.sent == []


def test_a_cancel_cannot_overwrite_a_send_that_started(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    approve(env, gm, o1)
    with pytest.raises(states.StaleTransition), session_scope(env) as s:
        o = s.get(Outreach, o1)  # read as APPROVED ...
        with session_scope(env) as other:  # ... then the sender claims it
            other.execute(update(Outreach).where(Outreach.id == o1).values(status="SENDING"))
        states.transition(s, "outreach", o, str(o1), "CANCELLED", actor="owner")
    assert status(env, o1) == "SENDING"


def test_push_drafts_skips_an_email_cancelled_meanwhile(env):  # noqa: F811
    gm, o1, o2 = drafted(env)
    with session_scope(env) as s:
        for oid in (o1, o2):
            states.transition(s, "outreach", s.get(Outreach, oid), str(oid), "READY", actor="owner")
    update_draft = gm.update_draft

    def cancelled_meanwhile(*a):
        gm.update_draft = update_draft
        with session_scope(env) as s:
            queue.cancel(s, o1, "skip")
        return update_draft(*a)

    gm.update_draft = cancelled_meanwhile
    out = send.push_drafts(env, gm)
    assert [x.split(" ")[0] for x in out["drafted"]] == [str(o2)]
    assert out["skipped"][0].startswith(f"{o1}: ") and status(env, o1) == "CANCELLED"


# ------------------------------------------------------- 3: stuck in SENDING


class Crash(Exception):
    """The process died: not an error the sender handles."""


def stuck(env, gm, oid, *, went_out):  # noqa: F811
    """Take an approved email to SENDING and crash just after (or just before) Gmail sent it."""
    approve(env, gm, oid)
    real = gm.send_draft

    def crash(draft_id):
        if went_out:
            real(draft_id)
        raise Crash

    gm.send_draft = crash
    with pytest.raises(Crash):
        send.send_due(env, gm, now=NOON_IST + timedelta(minutes=2))
    gm.send_draft = real
    assert status(env, oid) == "SENDING"


def test_stuck_email_that_went_out_is_marked_sent_not_resent(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    stuck(env, gm, o1, went_out=True)
    r = send.send_due(env, gm, now=NOON_IST + timedelta(minutes=4))
    assert r.sent == [] and status(env, o1) == "SENDING"  # too early: may still be sending
    r = send.send_due(env, gm, now=NOON_IST + timedelta(minutes=8))
    assert r.sent == [str(o1)] and status(env, o1) == "SENT"
    assert len(gm.sent) == 1  # found in Gmail, never sent again
    with session_scope(env) as s:
        o = s.get(Outreach, o1)
        assert o.gmail_message_id == gm.sent[0]["id"] and o.gmail_thread_id
        assert send.current_approval(s, o1) is None
    assert send.send_due(env, gm, now=NOON_IST + timedelta(minutes=9)).sent == []


def test_stuck_email_that_did_not_go_out_waits_for_the_owner(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    stuck(env, gm, o1, went_out=False)
    for m in (8, 20):
        send.send_due(env, gm, now=NOON_IST + timedelta(minutes=m))
    assert status(env, o1) == "NEEDS_MANUAL_CHECK" and gm.sent == []


def test_stuck_email_is_left_alone_while_gmail_is_unreachable(env):  # noqa: F811
    gm, o1, o2 = drafted(env)
    stuck(env, gm, o1, went_out=True)
    approve(env, gm, o2)
    with session_scope(env) as s:
        broken = compose.last_draft(s, o1).gmail_draft_id
    read = gm.get_draft_raw

    def flaky(draft_id):
        if draft_id == broken:
            raise GmailError("HTTP 503", status=503)
        return read(draft_id)

    gm.get_draft_raw = flaky
    r = send.send_due(env, gm, now=NOON_IST + timedelta(minutes=8))
    assert status(env, o1) == "SENDING" and "503" in r.errors[0]  # unknown, so no verdict
    assert r.sent == [str(o2)]  # and it does not block the others
    gm.get_draft_raw = read
    assert send.send_due(env, gm, now=NOON_IST + timedelta(minutes=9)).sent == [str(o1)]
    assert len(gm.sent) == 2


def test_email_approval_is_not_reported_unsent_while_stuck(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    approvals.poll(env, gm, now=NOON_IST)
    with session_scope(env) as s:
        r = s.scalar(select(ApprovalRequest).where(ApprovalRequest.outreach_id == o1))
        r.status, r.decided_at = "approved_held", NOON_IST
        thread = r.gmail_thread_id
    stuck(env, gm, o1, went_out=True)
    approvals.poll(env, gm, now=NOON_IST + timedelta(minutes=4))
    assert not any("Not sent" in t for t in gm.thread_texts(thread))
    approvals.poll(env, gm, now=NOON_IST + timedelta(minutes=8))
    assert status(env, o1) == "SENT"
    assert any(t.startswith("Sent ✓") for t in gm.thread_texts(thread))


def test_a_late_send_result_after_recovery_changes_nothing(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    stuck(env, gm, o1, went_out=True)
    send.send_due(env, gm, now=NOON_IST + timedelta(minutes=8))
    assert send._mark_sent(env, o1, "other", "other", via="send") == "SENT"
    assert send._not_sent(env, o1, "late error") == "SENT"
    with session_scope(env) as s:
        assert s.get(Outreach, o1).gmail_message_id == gm.sent[0]["id"]


def test_background_sender_wakes_up_for_a_stuck_email(env, monkeypatch):  # noqa: F811
    from ia.outreach import gmail

    gm, o1, _ = drafted(env)
    stuck(env, gm, o1, went_out=True)  # nothing else is APPROVED
    token = gmail.token_path(env)
    token.parent.mkdir(parents=True, exist_ok=True)
    token.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(gmail, "Gmail", lambda cfg, http: gm)

    class OneRound:
        rounds = 0

        def wait(self, _):
            self.rounds += 1
            return self.rounds > 1

    approvals.send_loop(env, OneRound())  # real clock: the attempt is long past
    assert status(env, o1) == "SENT"


# ------------------------------------------------------- 4: "delayed" is not "bounced"

DAEMON = "Mail Delivery Subsystem <mailer-daemon@googlemail.com>"
DELAY = {"subject": "Delivery Status Notification (Delay)",
         "x-failed-recipients": "pat@acme.test"}  # fmt: skip
FAILURE = {**DELAY, "subject": "Delivery Status Notification (Failure)"}


def sent_email(env, gm, oid):  # noqa: F811
    send.approve_and_send(env, gm, oid, send.review(env, gm, oid).live_hash)
    with session_scope(env) as s:
        return s.get(Outreach, oid).gmail_thread_id


def kinds(env, oid):  # noqa: F811
    with session_scope(env) as s:
        return [k for k in s.scalars(select(EmailEvent.kind).where(
            EmailEvent.outreach_id == oid)) if k in ("delayed", "bounce", "reply")]  # fmt: skip


def test_delay_notice_in_the_thread_is_not_a_bounce_and_the_reply_counts(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    thread = sent_email(env, gm, o1)
    gm.receive(thread, DAEMON, **DELAY)
    for _ in range(2):  # a second sync does not record it again
        rep = sync.sync(env, gm)
        assert rep.bounced == [] and rep.replied == [] and status(env, o1) == "SENT"
    assert kinds(env, o1) == ["delayed"]
    gm.receive(thread, "Pat Doe <pat@acme.test>", subject="Re: hi")
    assert sync.sync(env, gm).replied == [str(o1)] and status(env, o1) == "REPLIED"


@pytest.mark.parametrize("in_thread", [True, False])
def test_failure_after_a_delay_is_still_a_bounce(env, in_thread):  # noqa: F811
    gm, o1, _ = drafted(env)
    thread = sent_email(env, gm, o1)
    if not in_thread:
        thread = None  # the notice arrives on its own
    gm.receive(thread, DAEMON, **DELAY)
    assert sync.sync(env, gm).bounced == [] and status(env, o1) == "SENT"
    gm.receive(thread, DAEMON, **FAILURE)
    assert sync.sync(env, gm).bounced == [str(o1)] and status(env, o1) == "BOUNCED"


@pytest.mark.parametrize(("subject", "delay"), [
    ("Delivery Status Notification (Delay)", True),
    ("Delayed Mail (still being retried)", True),
    ("Warning: message 1aBcD-0001 delayed 24 hours", True),
    ("Delivery delayed: Internship", True),
    ("Delivery Status Notification (Failure)", False),
    ("Undeliverable: Delivery delayed at your warehouse", False),  # quotes our own subject
    ("Mail delivery failed: returning message to sender", False),
    ("", False),
])  # fmt: skip
def test_only_known_delay_subjects_are_delays(subject, delay):
    meta = {"headers": {"from": DAEMON, "subject": subject}}
    assert sync._is_delay(meta) is delay and sync._is_bounce(meta) is not delay


# ------------------------------------------------------- 5: a batch folder left behind


def test_export_works_after_a_rolled_back_export(env):  # noqa: F811
    with session_scope(env) as s:
        dee = add_pat(s, "dee@delta.test", "Dee Lee", "delta")
        queue.queue(s, env, contact_id=dee.id, kind="speculative")
    with pytest.raises(Crash), session_scope(env) as s:
        left = compose.export(s, env)[0].id
        raise Crash  # e.g. "database is locked" at commit
    orphan = env.batches_dir / left
    before = {p.name: p.read_bytes() for p in orphan.iterdir()}
    with session_scope(env) as s:
        new = compose.export(s, env)[0].id
    assert new == left[:-3] + "002"
    assert {p.name: p.read_bytes() for p in orphan.iterdir()} == before  # left as it was
    with session_scope(env) as s:
        assert [b.id for b in s.scalars(select(Batch))] == [new]


def test_batch_number_is_free_in_the_database_and_on_disk(session, cfg):
    now = datetime(2026, 12, 9, 12, tzinfo=UTC)
    assert claude_batch._new_batch_id(session, cfg, now) == "B20261209-001"
    (cfg.batches_dir / "B20261209-001").mkdir(parents=True)
    session.add(Batch(id="B20261209-002", task_type="jd_extract", status="EXPORTED",
                      dir="deleted by hand", item_count=1, created_at=now))  # fmt: skip
    session.flush()
    assert claude_batch._new_batch_id(session, cfg, now) == "B20261209-003"
