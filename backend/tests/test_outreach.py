"""Phase 3 outreach end to end on SYNTHETIC data with a fake Gmail: contacts -> queue -> batch
-> validator -> Gmail draft -> approval bound to the hash -> send / timeout / reconcile ->
replies, bounces, follow-ups. No real email is sent (see test_gmail_live for the owner-only one).
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from ia.core.ai import claude_batch
from ia.core.db import session_scope
from ia.core.models import (
    Approval,
    Claim,
    ClaimCaveat,
    ClaimSkill,
    Company,
    EmailEvent,
    EvidenceSource,
    Opportunity,
    Outreach,
    ResumeVariant,
    utcnow,
)
from ia.outreach import compose, contacts, queue, send, sync
from ia.outreach.queue import as_utc

from .fake_gmail import FakeGmail
from .test_targets import run, tcfg  # noqa: F401  (fixture)

OWNER = "owner@example.test"
PDF = b"%PDF-1.4 SYNTHETIC resume\n%%EOF\n"


@pytest.fixture
def env(tcfg, monkeypatch):  # noqa: F811
    monkeypatch.setenv("IA_OWNER_ADDRESS", OWNER)
    (tcfg.candidate_dir / "outreach.toml").write_text(
        'signature = """\nTest Person\nExample University\n"""\n'
        'attachment_name = "Test_Person_Resume.pdf"\n', encoding="utf-8")  # fmt: skip
    (tcfg.resumes_dir / "main.pdf").write_bytes(PDF)
    with session_scope(tcfg) as s:
        run(s, tcfg)
        src = EvidenceSource(kind="test", ref="test:1", path="x", content_hash="h")
        s.add(src)
        s.flush()
        for cid, text, kind in (
            ("C-W-001", "Built Widget Tracker with FastAPI and Docker.", "project"),
            ("C-W-002", "Fixed 30/40 (75%) of the sampled benchmark tasks.", "metric"),
            ("C-W-003", "The results are not comparable with published scores.", "project"),
            ("C-W-004", "An old 88.89% result.", "metric"),
        ):
            s.add(Claim(id=cid, project_id="widget-tracker", kind=kind, text=text,
                        status="CONFIRMED", source_id=src.id, source_ref="test:1",
                        source_quote="SYNTHETIC",
                        qualifier="historical" if cid == "C-W-004" else None))  # fmt: skip
        s.flush()
        s.add(ClaimSkill(claim_id="C-W-001", skill="fastapi"))
        s.add(ClaimCaveat(caveat_id="C-W-003", target_id="C-W-002"))
        v = s.get(ResumeVariant, "main") or ResumeVariant(id="main", file="main.tex",
                                                           role_families_json="[]")  # fmt: skip
        v.owner_pdf = "main.pdf"
        s.merge(v)
    return tcfg


def ids(s):
    acme = s.scalar(select(Opportunity).where(Opportunity.company_id == "acme"))
    return acme.id


def add_pat(s, email="pat@acme.test", name="Pat Doe", company="Acme"):
    return contacts.add(s, name=name, company=company, email=email, role="Engineer",
                        source="SYNTHETIC test", found_on="2026-12-08",
                        relevance_note="works on search")  # fmt: skip


JOB_OUT = {
    "subject": "Software engineering internship at Acme",
    "sentences": [
        {"text": "I saw that Acme is hiring a Software Engineering Intern in Bengaluru.",
         "kind": "opportunity_fact",
         "jd_quote": "Software engineering intern in Bengaluru, India"},
        {"text": "I built Widget Tracker with FastAPI and Docker.", "kind": "candidate_fact",
         "claim_ids": ["C-W-001"], "new_paragraph": True},
        {"text": "I would welcome a short conversation about the role.", "kind": "connective"},
    ],
}  # fmt: skip
SPEC_OUT = {
    "subject": "Internship interest at Delta",
    "sentences": [
        {"text": "Delta builds search in Bengaluru.", "kind": "company_fact", "page_id": 0,
         "page_quote": "Delta builds search in Bengaluru"},
        {"text": "I built Widget Tracker with FastAPI and Docker.", "kind": "candidate_fact",
         "claim_ids": ["C-W-001"]},
        {"text": "I would be glad to intern with the Delta team.", "kind": "connective"},
    ],
}  # fmt: skip


def process(cfg, batch_id, rows):
    """Play Claude Code: write outputs.jsonl, then import."""
    with session_scope(cfg) as s:
        folder = s.get(claude_batch.Batch, batch_id).dir
    with open(f"{folder}/outputs.jsonl", "w", encoding="utf-8") as fh:
        for tid, out in rows:
            fh.write(json.dumps({"task_id": tid, "output": out}) + "\n")
    with session_scope(cfg) as s:
        return claude_batch.import_batch(s, cfg, batch_id)


def drafted(env):
    """Two outreach rows taken to DRAFTED: 1 cold (acme), 2 speculative (delta)."""
    with session_scope(env) as s:
        pat = add_pat(s)
        dee = add_pat(s, "dee@delta.test", "Dee Lee", "delta")
        o1 = queue.queue(s, env, contact_id=pat.id, kind="cold", opportunity_id=ids(s))
        o2 = queue.queue(s, env, contact_id=dee.id, kind="speculative")
        b, problems = compose.export(s, env)
        page_id = json.loads(
            s.scalar(select(claude_batch.BatchItem.input_json).where(
                claude_batch.BatchItem.batch_id == b.id, claude_batch.BatchItem.task_id == "T002"))
        )["pages"][0]["page_id"]  # fmt: skip
        oid1, oid2, bid = o1.id, o2.id, b.id
    assert problems == []
    spec = json.loads(json.dumps(SPEC_OUT))
    spec["sentences"][0]["page_id"] = page_id
    bad = json.loads(json.dumps(spec))
    bad["sentences"][0]["page_quote"] = "Delta builds search in Pune"
    rep = process(env, bid, [("T001", JOB_OUT), ("T002", bad)])
    assert [r.ok for r in rep.rows] == [True, False]
    with session_scope(env) as s:
        assert s.get(Outreach, oid2).status == "AWAITING_AI"  # one fix allowed
    rep = process(env, bid, [("T002", spec)])  # Claude Code fixes the row once
    assert rep.rows[-1].ok and rep.batch_status == "IMPORTED"
    gm = FakeGmail(OWNER)
    out = send.push_drafts(env, gm)
    assert len(out["drafted"]) == 2
    return gm, oid1, oid2


def test_contacts_need_a_source_and_never_guess(env, tmp_path):
    with session_scope(env) as s:
        with pytest.raises(contacts.ContactError, match="source is required"):
            contacts.add(s, name="A B", company="Acme", source="  ", email="a@acme.test")
        with pytest.raises(contacts.ContactError, match="not an email"):
            contacts.add(s, name="A B", company="Acme", source="x", email="a@acme")
        c = add_pat(s, email="  Pat@Acme.TEST ")
        assert (c.email, c.company_id, c.greet_as) == ("pat@acme.test", "acme", "Pat")
    csv_path = tmp_path / "contacts.csv"
    csv_path.write_text(
        "company,contact_name,email,role,source,found_on,relevance_note\n"
        'NewCo,"Ann One (CEO), Bo Two (CTO)",founders@newco.test,Founders,YC page,2026-12-08,x\n'
        "NewCo,Cy Three,,CTO,YC page,2026-12-08,no email published\n"
        "Acme,Pat Doe,pat@acme.test,Engineer,dup,2026-12-08,\n"
        "Acme,Bad,not-an-email,Eng,x,2026-12-08,\n", encoding="utf-8")  # fmt: skip
    with session_scope(env) as s:
        rep = contacts.import_csv(s, csv_path)
        assert len(rep.added) == 2 and len(rep.skipped) == 1 and len(rep.failed) == 1
        rep2 = contacts.import_csv(s, csv_path)  # idempotent
        assert rep2.added == [] and len(rep2.skipped) == 3
        team = s.scalar(
            select(contacts.Contact).where(contacts.Contact.email == "founders@newco.test")
        )
        assert team.greet_as == "NewCo team" and team.company_id is None
        cy = s.scalar(select(contacts.Contact).where(contacts.Contact.name == "Cy Three"))
        with pytest.raises(queue.QueueError, match="no email"):
            queue.queue(s, env, contact_id=cy.id, kind="speculative")


def test_queue_rules(env):
    with session_scope(env) as s:
        pat = add_pat(s)
        opp = ids(s)
        with pytest.raises(queue.QueueError, match="needs a job"):
            queue.queue(s, env, contact_id=pat.id, kind="cold")
        o = queue.queue(s, env, contact_id=pat.id, kind="cold", opportunity_id=opp)
        assert o.status == "QUEUED" and o.variant_id == "main"
        with pytest.raises(queue.QueueError, match="already outreach"):
            queue.queue(s, env, contact_id=pat.id, kind="cold", opportunity_id=opp)
        with pytest.raises(queue.QueueError, match="still QUEUED"):
            queue.queue(s, env, contact_id=pat.id, kind="referral", opportunity_id=opp)
        r = queue.queue(s, env, contact_id=pat.id, kind="referral", opportunity_id=opp,
                        override_reason="different ask")  # fmt: skip
        assert r.cooldown_override == "different ask"
        contacts.set_status(s, pat.id, "blacklisted")
        with pytest.raises(queue.QueueError, match="blacklisted"):
            queue.queue(s, env, contact_id=pat.id, kind="application", opportunity_id=opp)


def test_compose_input_has_only_confirmed_non_historical_claims(env):
    with session_scope(env) as s:
        pat = add_pat(s)
        o = queue.queue(s, env, contact_id=pat.id, kind="cold", opportunity_id=ids(s))
        inp = compose.build_input(s, env, o)
    got = {c.id: c for c in inp.claims}
    assert "C-W-004" not in got  # historical
    assert got["C-W-002"].caveats == ["C-W-003"] and got["C-W-003"].caveat_of == ["C-W-002"]
    assert inp.word_limit == 150 and "Bengaluru" in inp.jd_text and inp.pages == []
    assert "outperforms" in inp.comparison_terms and inp.banned_phrases


def test_draft_approve_send_and_edits_void_approval(env):
    gm, oid1, _ = drafted(env)
    r = send.review(env, gm, oid1)
    assert r.matches and r.normalized["to"] == ["pat@acme.test"]
    assert r.normalized["body"].startswith("Hi Pat,\n\nI saw that Acme")
    assert r.normalized["body"].endswith("Test Person\nExample University")
    assert r.normalized["attachments"][0]["name"] == "Test_Person_Resume.pdf"

    # edited in Gmail after it was shown -> approval refused, nothing sent
    with session_scope(env) as s:
        did = compose.last_draft(s, oid1).gmail_draft_id
    raw = gm.drafts[did][0]
    gm.owner_edits_in_gmail(did, "short conversation", "long conversation")
    with pytest.raises(send.SendError, match="edited after it was shown"):
        send.approve_and_send(env, gm, oid1, r.live_hash)
    gm.drafts[did] = (raw, None)

    # owner edit in the dashboard: re-validated; failing edit needs an override reason
    sents = json.loads(json.dumps(JOB_OUT["sentences"]))
    sents[1]["text"] = "I built Widget Tracker with FastAPI, Docker and 3 users."
    with session_scope(env) as s:
        d = compose.owner_edit(s, env, oid1, subject=JOB_OUT["subject"], sentences=sents)
        assert json.loads(d.errors_json) and s.get(Outreach, oid1).status == "NEEDS_HUMAN_EDIT"
        sents[1]["text"] = "I built Widget Tracker with FastAPI and Docker for small teams."
        d = compose.owner_edit(s, env, oid1, subject=JOB_OUT["subject"], sentences=sents)
        assert json.loads(d.errors_json) == [] and s.get(Outreach, oid1).status == "READY"
    send.push_drafts(env, gm)
    with pytest.raises(send.SendError, match="changed since it was shown"):
        send.approve_and_send(env, gm, oid1, r.live_hash)  # the old hash is void
    r2 = send.review(env, gm, oid1)
    assert r2.live_hash != r.live_hash and "small teams" in r2.normalized["body"]
    assert send.approve_and_send(env, gm, oid1, r2.live_hash) == "SENT"
    assert len(gm.sent) == 1 and gm.drafts.get(did) is None
    with session_scope(env) as s:
        o = s.get(Outreach, oid1)
        assert o.gmail_message_id == gm.sent[0]["id"] and o.sent_at is not None
        a = s.scalars(select(Approval).where(Approval.outreach_id == oid1)).all()
        assert [(x.result, x.content_hash) for x in a] == [("sent", r2.live_hash)]
    with pytest.raises(send.SendError, match="not waiting"):
        send.approve_and_send(env, gm, oid1, r2.live_hash)  # never twice


def test_timeout_after_send_reconciles_without_duplicate(env):
    gm, oid1, oid2 = drafted(env)
    gm.fail_send = "timeout_after_send"
    assert send.approve_and_send(env, gm, oid1, send.review(env, gm, oid1).live_hash) == "SENT"
    assert len(gm.sent) == 1  # sent once, found by reconcile, not resent
    with session_scope(env) as s:
        assert s.get(Outreach, oid1).gmail_message_id == gm.sent[0]["id"]

    gm.fail_send = "timeout_before"  # unknown outcome, draft still there -> manual check
    assert send.approve_and_send(env, gm, oid2, send.review(env, gm, oid2).live_hash) == (
        "NEEDS_MANUAL_CHECK"
    )
    assert len(gm.sent) == 1
    with pytest.raises(send.SendError, match="not waiting"):
        send.approve_and_send(env, gm, oid2, "x")
    assert send.resolve_manual(env, oid2, sent=False, note="not in Sent") == "CANCELLED"


def test_definite_error_returns_to_drafted_and_daily_cap(env):
    gm, oid1, oid2 = drafted(env)
    gm.fail_send = "400"
    assert send.approve_and_send(env, gm, oid1, send.review(env, gm, oid1).live_hash) == "DRAFTED"
    gm.fail_send = None
    env.outreach.daily_cap = 1
    assert send.approve_and_send(env, gm, oid1, send.review(env, gm, oid1).live_hash) == "SENT"
    with pytest.raises(send.SendError, match="daily cap reached"):
        send.approve_and_send(env, gm, oid2, send.review(env, gm, oid2).live_hash)


def test_reply_bounce_and_followups(env):
    gm, oid1, oid2 = drafted(env)
    for oid in (oid1, oid2):
        send.approve_and_send(env, gm, oid, send.review(env, gm, oid).live_hash)
    later = utcnow() + timedelta(days=8)
    rep = sync.sync(env, gm, now=later)
    assert len(rep.followups_queued) == 2 and rep.replied == []
    assert sync.sync(env, gm, now=later).followups_queued == []  # one follow-up per email

    with session_scope(env) as s:
        t1 = s.get(Outreach, oid1).gmail_thread_id
        t2 = s.get(Outreach, oid2).gmail_thread_id
    gm.receive(t1, "Pat Doe <pat@acme.test>", subject="Re: hi")
    gm.receive(t2, "Mail Delivery Subsystem <mailer-daemon@googlemail.com>",
               **{"x-failed-recipients": "dee@delta.test"})  # fmt: skip
    rep = sync.sync(env, gm, now=later)
    assert rep.replied == [str(oid1)] and rep.bounced == [str(oid2)]
    assert len(rep.followups_cancelled) == 2  # suppressed on reply and on bounce
    with session_scope(env) as s:
        st = {o.id: o.status for o in s.scalars(select(Outreach))}
    assert st[oid1] == "REPLIED" and st[oid2] == "BOUNCED"
    assert sorted(v for k, v in st.items() if k not in (oid1, oid2)) == ["CANCELLED"] * 2
    assert sync.sync(env, gm, now=later).replied == []  # idempotent


def test_dictated_email_is_verbatim_and_waits_for_confirmed_claims(env):
    body = "Hi Dee,\n\nI built a widget tracker.\nhttps://x.test/r\n\nThanks,\nMe\nx.test/me"
    sents = [{"text": "I built a widget tracker.", "kind": "candidate_fact",
              "claim_ids": ["C-W-001"]}]  # fmt: skip
    gm = FakeGmail(OWNER)
    with session_scope(env) as s:
        o = queue.queue(s, env, contact_id=add_pat(s, "dee@delta.test", "Dee Lee", "delta").id,
                        kind="speculative")  # fmt: skip
        oid = o.id
        with pytest.raises(compose.ComposeError, match="not in the body"):
            compose.dictate(s, env, oid, subject="Hello there", body="other", sentences=sents,
                            reason="owner-dictated email")  # fmt: skip
        d = compose.dictate(s, env, oid, subject="Hello there", body=body, sentences=sents,
                            reason="owner-dictated email")  # fmt: skip
        assert json.loads(d.errors_json) and d.override_reason
        s.get(Claim, "C-W-001").status = "PROPOSED"
    assert len(send.push_drafts(env, gm)["drafted"]) == 1
    r = send.review(env, gm, oid)
    assert r.matches and r.normalized["body"] == body  # nothing added or rewritten
    with pytest.raises(send.SendError, match="no longer CONFIRMED"):
        send.approve_and_send(env, gm, oid, r.live_hash)
    with session_scope(env) as s:
        s.get(Claim, "C-W-001").status = "CONFIRMED"
    assert send.approve_and_send(env, gm, oid, r.live_hash) == "SENT"


def test_auto_replies_are_events_not_replies(env):
    gm, oid1, oid2 = drafted(env)
    for oid in (oid1, oid2):
        send.approve_and_send(env, gm, oid, send.review(env, gm, oid).live_hash)
    with session_scope(env) as s:
        t1, t2 = (s.get(Outreach, o).gmail_thread_id for o in (oid1, oid2))
        sent_ms = int(as_utc(s.get(Outreach, oid2).sent_at).timestamp() * 1000)
    gm.receive(t1, "Help <askdoubt+noreply@acme.test>")
    gm.receive(t2, "Bot <hello@delta.test>", at_ms=sent_ms + 5000)  # 5 s later, another address
    gm.receive(t2, "Dee <dee@delta.test>", **{"auto-submitted": "auto-replied"})
    gm.receive(t2, "Dee <dee@delta.test>", precedence="bulk")
    later = utcnow() + timedelta(days=8)
    rep = sync.sync(env, gm, now=later)
    assert rep.replied == [] and len(rep.auto_replies) == 4
    assert len(rep.followups_queued) == 2  # follow-ups still happen
    with session_scope(env) as s:
        assert {s.get(Outreach, o).status for o in (oid1, oid2)} == {"SENT"}
        kinds = [e.kind for e in s.scalars(select(EmailEvent).where(
            EmailEvent.kind.in_(("reply", "auto_reply"))))]  # fmt: skip
    assert kinds == ["auto_reply"] * 4
    gm.receive(t2, "Dee <dee@delta.test>", subject="Re: hi")  # a person, later
    assert sync.sync(env, gm, now=later).replied == [str(oid2)]


def test_recheck_turns_a_recorded_auto_reply_back_to_sent(env, monkeypatch):
    gm, oid1, _ = drafted(env)
    send.approve_and_send(env, gm, oid1, send.review(env, gm, oid1).live_hash)
    with session_scope(env) as s:
        t1 = s.get(Outreach, oid1).gmail_thread_id
    gm.receive(t1, "Help <askdoubt+noreply@acme.test>")
    rule = sync.auto_reply_reason
    monkeypatch.setattr(sync, "auto_reply_reason", lambda *a: None)  # the old rule
    assert sync.sync(env, gm).replied == [str(oid1)]
    monkeypatch.setattr(sync, "auto_reply_reason", rule)
    assert sync.recheck_replies(env, gm) == [
        f"{oid1}: no-reply sender (askdoubt+noreply@acme.test)"]
    with session_scope(env) as s:
        o = s.get(Outreach, oid1)
        assert o.status == "SENT" and o.replied_at is None
    assert sync.recheck_replies(env, gm) == []  # idempotent
    assert len(sync.sync(env, gm, now=utcnow() + timedelta(days=8)).followups_queued) == 1


def test_followup_is_composed_in_thread_without_attachment(env):
    gm, oid1, _ = drafted(env)
    send.approve_and_send(env, gm, oid1, send.review(env, gm, oid1).live_hash)
    sync.sync(env, gm, now=utcnow() + timedelta(days=8))
    with session_scope(env) as s:
        f = s.scalar(select(Outreach).where(Outreach.parent_id == oid1))
        b, _ = compose.export(s, env)
        inp = compose.build_input(s, env, f)
        fid, bid = f.id, b.id
    assert inp.kind == "followup" and inp.word_limit == 90 and inp.previous_email is not None
    out = {"subject": "Following up", "sentences": [
        {"text": "I wanted to follow up on my note about the Acme internship.",
         "kind": "connective"}]}  # fmt: skip
    rows = [(f"T{n:03d}", out) for n in range(1, 3)]
    process(env, bid, rows)
    send.push_drafts(env, gm)
    r = send.review(env, gm, fid)
    assert r.normalized["attachments"] == [] and r.normalized["subject"].startswith("Re: ")
    with session_scope(env) as s:
        thread = s.get(Outreach, oid1).gmail_thread_id
    assert send.approve_and_send(env, gm, fid, r.live_hash) == "SENT"
    assert gm.sent[-1]["threadId"] == thread


def test_batch_cancel_requeues_with_revision(env):
    with session_scope(env) as s:
        pat = add_pat(s)
        o = queue.queue(s, env, contact_id=pat.id, kind="cold", opportunity_id=ids(s))
        b, _ = compose.export(s, env)
        oid, bid = o.id, b.id
    bad = {**JOB_OUT, "sentences": [{"text": "I am a perfect fit for Acme.", "kind": "connective"}]}
    process(env, bid, [("T001", bad)])
    with session_scope(env) as s:
        claude_batch.cancel_batch(s, bid, reason="test")
        o = s.get(Outreach, oid)
        assert o.status == "QUEUED" and o.compose_attempts == 1
        b2, _ = compose.export(s, env)
        inp = compose.build_input(s, env, o)
        assert inp.revision is not None and any("banned" in e for e in inp.revision.errors)
        bid2 = b2.id
    process(env, bid2, [("T001", bad)])
    with session_scope(env) as s:
        assert s.get(Outreach, oid).status == "NEEDS_HUMAN_EDIT"  # second failure


def test_company_lookup_for_contacts(env):
    with session_scope(env) as s:
        assert contacts.match_company(s, "ACME").id == "acme"
        assert s.get(Company, "delta") is not None


def test_contact_added_before_company_is_linked_at_queue(env):
    with session_scope(env) as s:
        c = add_pat(s)
        c.company_id = None  # as if imported before Acme was tracked
        s.flush()
        o = queue.queue(s, env, contact_id=c.id, kind="speculative")
        assert c.company_id == "acme" and o.company_id == "acme"


def test_malformed_outreach_toml_is_reported_not_raised(env):
    from ia.core import doctor
    from ia.outreach import personal

    (env.candidate_dir / "outreach.toml").write_text("Test Person\nExample\n", encoding="utf-8")
    me = personal.load(env)
    assert not me.ready and me.error and "not valid TOML" in me.error
    sig = [c for c in doctor.check_gmail(env) if c.name == "Email signature"][0]
    assert sig.status == "WARN" and "not valid TOML" in sig.detail


def test_owner_greeting_is_used_in_new_drafts(env):
    with session_scope(env) as s:
        c = add_pat(s, name="Pat Doe, Sam Roe", email="team@acme.test")
        assert c.greet_as == "Acme team"
        contacts.set_greeting(s, c.id, "  Pat and Sam, ")
        assert c.greet_as == "Pat and Sam"
        with pytest.raises(contacts.ContactError):
            contacts.set_greeting(s, c.id, " ")


def test_owner_attested_availability_claim(env):
    from ia.profile import claims as ledger

    text = "Available for a Summer 2030 internship of 8-14 weeks, in Testville or remote."
    with session_scope(env) as s:
        c = ledger.attest(s, env, "availability", text)
        assert c.status == "PROPOSED" and c.kind == "availability" and c.source_quote == text
        assert c.id.startswith("C-PROFILE-") and c.source_ref.startswith("owner:availability@")
        assert ledger.attest(s, env, "availability", f"  {text} ").id == c.id  # idempotent
        with pytest.raises(ledger.LedgerError):
            ledger.attest(s, env, "salary", "anything")
        ledger.confirm(s, c.id)
        inp = compose.build_input(s, env, queue.queue(s, env, contact_id=add_pat(s).id,
                                                      kind="speculative"))  # fmt: skip
        cl = [x for x in inp.claims if x.id == c.id][0]
        assert cl.kind == "availability" and cl.repo_url is None


def test_queue_with_owner_chosen_variant(env):
    with session_scope(env) as s:
        c = add_pat(s)
        with pytest.raises(queue.QueueError, match="no resume variant"):
            queue.queue(s, env, contact_id=c.id, kind="speculative", variant_id="nope")
        o = queue.queue(s, env, contact_id=c.id, kind="speculative", variant_id="main")
        assert o.variant_id == "main"
        assert compose.resolve_attachment(s, env, o)[2] == "main"


def test_variant_can_change_only_before_the_email_is_written(env):
    with session_scope(env) as s:
        s.add(ResumeVariant(id="other", file="other.tex", role_families_json="[]"))
        c = add_pat(s)
        o = queue.queue(s, env, contact_id=c.id, kind="speculative", variant_id="main")
        with pytest.raises(queue.QueueError, match="no resume variant"):
            queue.set_variant(s, o.id, "nope")
        queue.set_variant(s, o.id, "other")
        assert compose.resolve_attachment(s, env, o)[2] == "other"
        o.status = "AWAITING_AI"
        queue.set_variant(s, o.id, "main")
        assert o.variant_id == "main"
        o.status = "DRAFTED"
        with pytest.raises(queue.QueueError, match="is DRAFTED"):
            queue.set_variant(s, o.id, "other")
        assert o.variant_id == "main"


def test_superseded_claim_goes_stale_and_blocks_drafts_citing_it(env):
    from ia.profile import claims as ledger

    gm, oid1, _ = drafted(env)  # its draft cites C-W-001
    old_text = "Available for a Summer 2030 internship of 8-14 weeks, in Testville."
    with session_scope(env) as s:
        old = ledger.attest(s, env, "availability", old_text)
        ledger.confirm(s, old.id)
        new = ledger.attest(s, env, "availability", "Available for a Summer 2030 internship "
                            "of 8-14 weeks, anywhere in Testland.", supersedes=old.id)  # fmt: skip
        assert old.status == "STALE" and old.stale_reason == f"superseded by {new.id}"
        assert new.status == "PROPOSED" and new.supersedes == old.id
        with pytest.raises(ledger.LedgerError, match="can't supersede"):
            ledger.attest(s, env, "availability", "Another statement.", supersedes=old.id)
        # edits validate against the ledger as it is now: a STALE claim can't be cited ...
        sents = json.loads(json.dumps(JOB_OUT["sentences"]))
        sents.append({"text": "I am available for a Summer 2030 internship of 8-14 weeks.",
                      "kind": "candidate_fact", "claim_ids": [old.id]})  # fmt: skip
        d = compose.owner_edit(s, env, oid1, subject=JOB_OUT["subject"], sentences=sents)
        assert any("not in this task" in e for e in json.loads(d.errors_json))
        # ... and a claim confirmed after export can
        ledger.confirm(s, new.id)
        sents[-1]["claim_ids"] = [new.id]
        d = compose.owner_edit(s, env, oid1, subject=JOB_OUT["subject"], sentences=sents)
        assert json.loads(d.errors_json) == []
        # a valid draft citing a claim that later goes STALE is never pushed or sent
        ledger.mark_project_stale(s, "widget-tracker", "test")
        assert compose.uncitable(s, d) == ["C-W-001"]
    out = send.push_drafts(env, gm)
    assert any("no longer CONFIRMED" in x for x in out["skipped"]) and out["drafted"] == []
