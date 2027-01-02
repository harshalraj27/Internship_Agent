"""`ia daily` (SYNTHETIC companies and contacts): fit threshold, daily cap room, one company
contacted once, best contact by priority, one run per local date, never sends."""

from __future__ import annotations

import json
import shutil

import pytest
from sqlalchemy import select

from ia import schedule
from ia.core.config import REPO_ROOT
from ia.core.db import session_scope
from ia.core.models import CompanyTarget, Contact, ContactEvidence, DailyRun, Outreach, utcnow
from ia.discovery import contacts_auto as daily_contacts
from ia.discovery import daily, registry
from ia.discovery import settings as dsettings
from ia.outreach import queue

from .profile_env import make_profile_cfg
from .test_apply import acfg, app_of, http, tcfg  # noqa: F401  (fixtures)


@pytest.fixture
def dcfg(cfg, tmp_path):
    c = make_profile_cfg(cfg, tmp_path)
    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", c.config_dir / "discovery.yaml")
    return c


def _company(session, cfg, name, score, raw=None, skills=("python",)):
    registry.add(session, cfg, [registry.Found(name=name, source="yc_oss",
                                               yc_page=f"https://yc.example/{name.lower()}")])
    cid = name.lower()
    sig = {"_raw_score": {"value": raw or score}}
    if skills is not None:
        sig["skill_overlap"] = {"value": 0.5 if skills else 0.0, "matched": list(skills),
                                "note": f"{len(skills)}/2 skills: {', '.join(skills) or '-'}"}
    session.add(CompanyTarget(company_id=cid, flag="speculative", eligibility="UNCERTAIN",
                              score=score, weights_version="t", signals_json=json.dumps(sig)))
    session.flush()
    return cid


def _contact(session, cid, email, priority, quote=None):
    c = Contact(name=email, email=email, company_id=cid, company_name=cid.title(),
                greet_as="Team", source="test", status="active", origin="auto", priority=priority)
    session.add(c)
    session.flush()
    if quote:
        session.add(ContactEvidence(contact_id=c.id, source_kind="page", url="https://x.example",
                                    quote=quote, fetched_at=utcnow()))  # fmt: skip
        session.flush()
    return c


def test_points_alone_never_queue_and_off_topic_contacts_are_skipped(dcfg, session):
    st = dsettings.load(dcfg)
    a = _company(session, dcfg, "India", 100, raw=114, skills=())  # India/size/YC points only
    b = _company(session, dcfg, "Nodata", 100, skills=None)  # no skill data at all
    c = _company(session, dcfg, "Intro", 90)
    d = _company(session, dcfg, "Careers", 80)
    for cid in (a, b):
        _contact(session, cid, f"jobs@{cid}.example", 30)
    _contact(session, c, "manish@intro.example", 10,
             quote="please make the introduction. Email: manish@intro.example")
    _contact(session, c, "connect@intro.example", 40,
             quote="Customer Connect - Send us an email connect@intro.example")
    _contact(session, d, "careers@careers.example", 30,
             quote="We're hiring! Join the team: careers@careers.example")
    dcfg.outreach.daily_cap = 10
    r = daily.queue_targets(session, dcfg, 55, settings=st)
    assert [x.split(":")[1].strip().split(" ")[0] for x in r["queued"]] == ["careers"]
    assert r["no_skill_match"] == 2 and c in r["no_contact"]
    assert r["off_topic_contact"] == ["intro: manish@intro.example: mentions 'introduction'",
                                      "intro: connect@intro.example: mentions 'customer'"]
    # the owner can still queue it by hand
    who = session.scalar(select(Contact).where(Contact.email == "manish@intro.example"))
    assert queue.queue(session, dcfg, contact_id=who.id, kind="speculative", company_id=c)


def test_recheck_context_marks_low_priority_once(dcfg, session):
    st = dsettings.load(dcfg)
    cid = _company(session, dcfg, "Sales", 90)
    x = _contact(session, cid, "hi@sales.example", 40, quote="Book a demo: hi@sales.example")
    _contact(session, cid, "jobs@sales.example", 30, quote="Jobs: jobs@sales.example")
    marked = daily_contacts.recheck_context(session, st)
    assert marked == [f"{x.id} hi@sales.example: mentions 'demo'"]
    assert x.priority == 95 and "mentions 'demo'" in x.relevance_note
    assert daily_contacts.recheck_context(session, st) == []
    assert daily_contacts.off_topic("Founders: a@b.co", st) is None
    assert daily_contacts.off_topic("insurance claims: a@b.co", st) == "insurance claims"
    line = "Write to priya@o.example or careers@o.example. Support: support@o.example"
    assert daily_contacts.off_topic(line, st, "priya@o.example") is None  # not her label
    assert daily_contacts.off_topic(line, st, "careers@o.example") is None
    assert daily_contacts.off_topic(line, st, "support@o.example") == "support"
    foot = "Contact Sales\n\nContact Support\n\nEmail links: careers@o.example support@o.example"
    assert daily_contacts.off_topic(foot, st, "careers@o.example") is None  # appended mailto list


def test_dry_run_plan_lists_candidates_and_stores_nothing(dcfg, session, monkeypatch):
    from ia.core.db import session_scope
    from ia.opportunities import targets

    for n, sc in (("Uno", 90), ("Dos", 80)):
        cid = _company(session, dcfg, n, sc, skills=("python", "sql"))
        _contact(session, cid, f"jobs@{cid}.example", 30, quote=f"Join us: jobs@{cid}.example")
    session.commit()
    monkeypatch.setattr(targets, "compute", lambda s, c: {})  # keep the synthetic scores
    dcfg.outreach.daily_cap = 1
    p = daily.plan(dcfg, top=10)
    names = [(c["company"], c["within_cap"]) for c in p["candidates"]]
    assert names == [("uno", True), ("dos", False)]
    assert p["candidates"][0]["reasons"].startswith("skills 2/2 skills: python")
    with session_scope(dcfg) as s:
        assert s.scalars(select(Outreach)).all() == []


def test_queue_targets_threshold_cap_priority_and_one_per_company(dcfg, session):
    a = _company(session, dcfg, "Alfa", 90, raw=110)
    b = _company(session, dcfg, "Bravo", 80)
    c = _company(session, dcfg, "Charlie", 40)  # below threshold
    d = _company(session, dcfg, "Delta", 95)  # no contact
    _contact(session, a, "hello@alfa.example", 40)
    _contact(session, a, "priya@alfa.example", 10)  # preferred
    _contact(session, b, "jobs@bravo.example", 30)
    _contact(session, c, "hi@charlie.example", 30)
    dcfg.outreach.daily_cap = 10
    r = daily.queue_targets(session, dcfg, 55)
    emails = [x.split("-> ")[1].split(" ")[0] for x in r["queued"]]
    assert emails == ["priya@alfa.example", "jobs@bravo.example"]  # best first, one each
    assert d in r["no_contact"] and r["below_threshold"] == 1
    assert all(o.status == "QUEUED" for o in session.scalars(select(Outreach)))
    # Second pass: companies already contacted are skipped, nothing new.
    assert daily.queue_targets(session, dcfg, 55)["queued"] == []


def test_queue_respects_room_under_the_cap(dcfg, session):
    for n in ("Echo", "Fox", "Golf"):
        cid = _company(session, dcfg, n, 90)
        _contact(session, cid, f"jobs@{cid}.example", 30)
    dcfg.outreach.daily_cap = 2
    r = daily.queue_targets(session, dcfg, 55)
    assert r["room"] == 2 and len(r["queued"]) == 2
    assert daily.room(session, dcfg) == 0  # live outreach counts toward the day


def test_one_run_per_local_date_and_never_sends(dcfg, monkeypatch):
    calls = []
    from ia.discovery import run as discover_mod
    from ia.opportunities import scout

    monkeypatch.setattr(scout, "scout", lambda *a, **k: calls.append("scout") or
                        type("R", (), {"boards": []})())  # fmt: skip
    monkeypatch.setattr(discover_mod, "discover", lambda *a, **k: calls.append("discover") or
                        {"yc": {"sources": {}, "added": []}, "hn": {"status": "x"}})  # fmt: skip
    from ia.outreach import send

    monkeypatch.setattr(send, "approve_and_send", lambda *a, **k: pytest.fail("sent!"))
    r1 = daily.run(dcfg, gmail_ok=False, limit=0)
    assert r1["steps"]["sync"] == {"skipped": "Gmail not connected"}
    r2 = daily.run(dcfg, gmail_ok=False, limit=0)
    assert r2["already"] in ("ok", "partial") and calls == ["discover", "scout"]
    daily.run(dcfg, gmail_ok=False, limit=0, force=True)
    assert calls.count("scout") == 2
    from ia.core.db import session_scope

    with session_scope(dcfg) as s:
        assert len(s.scalars(select(DailyRun)).all()) == 1


def test_task_definitions(dcfg, tmp_path):
    ts = schedule.tasks(dcfg)
    assert [t.args for t in ts] == ["daily", "approvals poll", "up"]
    xl = schedule.task_xml(ts[2], tmp_path, tmp_path / "pythonw.exe", "PC\\Owner")
    assert "<LogonTrigger>" in xl and "CalendarTrigger" not in xl and "-m ia up" in xl
    assert "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>" in xl
    x = schedule.task_xml(ts[1], tmp_path, tmp_path / "pythonw.exe", "PC\\Owner")
    assert "<StartWhenAvailable>true</StartWhenAvailable>" in x and "PT10M" in x
    assert "<Duration>PT12H0M</Duration>" in x and "T09:00:00" in x
    assert "InteractiveToken" in x and "-m ia approvals poll" in x
    assert "<WakeToRun>false</WakeToRun>" in x  # only the daily task wakes the PC
    xd = schedule.task_xml(ts[0], tmp_path, tmp_path / "pythonw.exe", "PC\\Owner")
    assert "<WakeToRun>true</WakeToRun>" in xd and "-m ia daily" in xd
    assert queue.KINDS  # module import sanity


def test_hidden_and_cancelled_companies_are_not_queued(dcfg, session):
    from ia.core.models import DiscoveredCompany

    h = _company(session, dcfg, "Hotel", 99)
    _contact(session, h, "jobs@hotel.example", 30)
    session.get(DiscoveredCompany, h).hidden = True
    k = _company(session, dcfg, "Kilo", 99)
    who = _contact(session, k, "jobs@kilo.example", 30)
    o = queue.queue(session, dcfg, contact_id=who.id, kind="speculative", company_id=k)
    queue.cancel(session, o.id, "owner skip")
    dcfg.outreach.daily_cap = 10
    assert daily.queue_targets(session, dcfg, 55)["queued"] == []

# ---------------------------------------------------------------- "[Batch ready]" email
class _Mailbox:
    def __init__(self):
        self.raw = []

    def send_message(self, raw, thread_id=None):
        self.raw.append(raw)
        return {"id": "m1", "threadId": "t1"}


def test_a_run_that_died_is_continued_but_a_live_one_is_not(dcfg, monkeypatch):
    from datetime import timedelta

    from ia.core.db import session_scope
    from ia.core.models import utcnow
    from ia.discovery import run as discover_mod
    from ia.opportunities import scout

    monkeypatch.setattr(scout, "scout", lambda *a, **k: type("R", (), {"boards": []})())
    monkeypatch.setattr(discover_mod, "discover", lambda *a, **k: {"yc": {"sources": {}}})

    def started(hours):
        with session_scope(dcfg) as s:
            row = s.scalar(select(DailyRun)) or DailyRun(run_date=daily.local_date(dcfg))
            row.status, row.started_at = "running", utcnow() - timedelta(hours=hours)
            s.add(row)

    started(1)
    assert daily.run(dcfg, gmail_ok=False, limit=0)["already"] == "running"
    started(5)
    assert "already" not in daily.run(dcfg, gmail_ok=False, limit=0)


def test_batch_ready_email_to_owner_only(dcfg, session, monkeypatch):
    from email import policy
    from email.parser import BytesParser

    from ia.outreach import batch_mail

    monkeypatch.setenv("IA_OWNER_ADDRESS", "owner@test.example")
    gm = _Mailbox()
    assert batch_mail.notify(session, dcfg, gm, "B1") is None and gm.raw == []  # nothing to do
    cid = _company(session, dcfg, "Uno", 90)
    c = _contact(session, cid, "jobs@uno.example", 30)
    o = queue.queue(session, dcfg, contact_id=c.id, kind="speculative", company_id=cid)
    o.batch_id, o.status = "B1", "AWAITING_AI"
    session.flush()
    assert batch_mail.notify(session, dcfg, gm, "B1") == "m1"
    m = BytesParser(policy=policy.default).parsebytes(gm.raw[0])
    assert m["To"] == "owner@test.example" and "owner@test.example" in m["From"]
    assert m["Subject"] == "[Batch ready] process batch B1 (1 draft)"
    assert m["X-IA-Approval"] == "status"
    body = m.get_content()
    assert "    process batch B1" in body and "jobs@uno.example" in body and "uno" in body.lower()

def _settings(tmp_path, own: str | None):
    """The real committed defaults, with the owner's settings.toml on top."""
    from ia.core.config import load_config

    folder = tmp_path / "root" / "config"
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO_ROOT / "config" / "settings.example.toml", folder)
    if own is not None:
        (folder / "settings.toml").write_text(own, encoding="utf-8")
    return load_config(tmp_path / "root")


def test_preparing_applications_is_opt_in(tmp_path):
    from ia.core.config import ApplyConfig

    assert ApplyConfig().enabled is False  # no [apply] anywhere
    default = _settings(tmp_path, None)
    assert default.apply.enabled is False
    # an [apply] table that does not name it leaves it off, and changes only what it names
    some = _settings(tmp_path, "[apply]\nmin_score = 75\n")
    assert some.apply.enabled is False and some.apply.min_score == 75
    on = _settings(tmp_path, "[apply]\nenabled = true\n[outreach]\ndaily_cap = 3\n")
    assert on.apply.enabled is True and on.outreach.daily_cap == 3
    off = _settings(tmp_path, "[apply]\nenabled = false\n")
    assert off.apply == default.apply
    # nothing else moved
    same = {"outreach": {"daily_cap"}, "apply": {"enabled"}}
    assert on.model_dump(exclude=same) == default.model_dump(exclude=same)
    assert (default.apply.run_claude, default.apply.min_score, default.apply.per_day,
            default.outreach.daily_cap) == (False, 60, 3, 5)  # fmt: skip


def test_the_setting_does_not_switch_off_gmail_or_discovery(acfg, monkeypatch):  # noqa: F811
    """It decides only who starts an application (decision 032)."""
    from ia.discovery import run as discover_mod
    from ia.opportunities import scout
    from ia.outreach import gmail

    from .fake_gmail import FakeGmail

    ran = []
    monkeypatch.setattr(scout, "scout",
                        lambda *a, **k: ran.append("scout") or type("R", (), {"boards": []})())
    monkeypatch.setattr(discover_mod, "discover",
                        lambda *a, **k: ran.append("discover") or {"yc": {"sources": {}}})
    monkeypatch.setenv("IA_OWNER_ADDRESS", "owner@example.com")
    box = FakeGmail("owner@example.com")
    monkeypatch.setattr(gmail, "Gmail", lambda *a, **k: box)
    box.receive_mail("Acme <no-reply@us.greenhouse-mail.io>", "Thank you for applying to Acme",
                     "We received your application.", 1_798_100_000_000)  # fmt: skip
    acfg.apply.enabled = False
    with http() as h:
        steps = daily.run(acfg, gmail_ok=True, limit=0, force=True, http=h)["steps"]
    assert ran == ["discover", "scout"] and len(box.opened) == 1
    # the email alone put the application on record; nothing was prepared for it
    assert steps["mail"]["kinds"] == {"acknowledgement": 1}
    assert steps["applications"] == {"skipped": "off ([apply] enabled)"}
    with session_scope(acfg) as s:
        assert app_of(s).status == "SUBMITTED"


def test_the_daily_run_starts_applications_only_when_enabled(acfg, monkeypatch):  # noqa: F811
    from ia.apply import pipeline
    from ia.discovery import run as discover_mod
    from ia.opportunities import scout

    monkeypatch.setattr(scout, "scout", lambda *a, **k: type("R", (), {"boards": []})())
    monkeypatch.setattr(discover_mod, "discover", lambda *a, **k: {"yc": {"sources": {}}})

    def step():
        with http() as h:
            r = daily.run(acfg, gmail_ok=False, limit=0, force=True, http=h)
        with session_scope(acfg) as s:
            return r["steps"]["applications"], app_of(s) and app_of(s).status

    acfg.apply.enabled = False
    assert step() == ({"skipped": "off ([apply] enabled)"}, None)
    acfg.apply.enabled = True
    ran, status = step()
    assert len(ran["started"]) == 1 and status == "PREPARING"

    # off again: the one that was begun still moves on, and no other is started
    acfg.apply.enabled = False
    seen = []
    monkeypatch.setattr(pipeline, "advance",
                        lambda cfg, h, **k: seen.append(k) or pipeline.Report())  # fmt: skip
    step()
    assert seen == [{"start_new": False}]


def test_automatic_claude_mails_the_owner_only_when_it_stops(acfg, monkeypatch):  # noqa: F811
    from ia.core.ai import claude_run
    from ia.discovery import run as discover_mod
    from ia.opportunities import scout
    from ia.outreach import gmail

    from .fake_gmail import FakeGmail

    def signed_out(cfg):
        raise claude_run.ClaudeError("Claude Code is not signed in")

    monkeypatch.setattr(scout, "scout", lambda *a, **k: type("R", (), {"boards": []})())
    monkeypatch.setattr(discover_mod, "discover", lambda *a, **k: {"yc": {"sources": {}}})
    monkeypatch.setattr(claude_run, "ask", signed_out)
    monkeypatch.setenv("IA_OWNER_ADDRESS", "owner@example.com")
    box = FakeGmail("owner@example.com")
    monkeypatch.setattr(gmail, "Gmail", lambda *a, **k: box)
    acfg.apply.enabled = acfg.apply.run_claude = True  # the job leaves batches waiting
    with http() as h:
        daily.run(acfg, gmail_ok=True, limit=0, force=True, http=h)
    [raw] = [m["raw"] for m in box.sent]
    assert b"Claude stopped before finishing: Claude Code is not signed in" in raw
    assert b"process batch" not in raw
