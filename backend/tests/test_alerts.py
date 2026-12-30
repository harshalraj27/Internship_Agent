"""Job-alert emails (decision 040). Every email here is SYNTHETIC: written from the public link
shapes of the four sites, not copied from a real alert."""

from __future__ import annotations

from datetime import timedelta
from email.message import EmailMessage

import pytest
from sqlalchemy import select

from ia.apply import pipeline
from ia.core import states
from ia.core.db import session_scope
from ia.core.models import Application, Opportunity, OpportunitySource, utcnow
from ia.opportunities import alerts, scout, sources

from .fake_gmail import FakeGmail
from .test_apply import acfg, app_of, tcfg  # noqa: F401  (fixtures)
from .test_tailor import JOB

LINKEDIN = """<html><head><title>x</title><style>a{}</style></head><body>
<a href="https://www.linkedin.com/comm/jobs/search?x=1">Your job alert for machine learning</a>
<a href="https://www.linkedin.com/comm/jobs/view/4011111111/?trackingId=a"><img></a>
<a href="https://www.linkedin.com/comm/jobs/view/4011111111/?t=b">Machine Learning Intern</a>
<p>Orbit Labs · Bengaluru, Karnataka, India (Hybrid)</p><p>Actively recruiting</p>
<a href="https://www.linkedin.com/comm/jobs/view/4022222222/?t=c">Senior Accountant</a>
<p>Ledger Co · Mumbai</p></body></html>"""
WELLFOUND = """<p>New jobs for you</p>
<a href="https://links.wellfound.com/ls/click?u=https%3A%2F%2Fwellfound.com%2Fjobs%2F3033333-ai-intern">
AI Engineer Intern</a><div>Tinybot</div><div>Remote</div><div>₹20k – ₹40k</div>
<a href="https://links.wellfound.com/ls/click?u=opaque">Backend Intern</a><div>Hidden Inc</div>"""
INTERNSHALA = """<a href="https://internshala.com/internship/detail/work-from-home-python-development-\
internship-at-pixel-forge1766666666?utm=x">View details</a>
<a href="https://internshala.com/internship/detail/machine-learning-internship-in-pune-\
at-deep-co1766666667">Machine Learning</a>
<div>Deep Co</div><div>Pune</div><div>₹ 15,000 /month</div>"""
UNSTOP = """New for you

Software Development Internship
Gridline
https://unstop.com/internships/software-development-internship-gridline-1444444
"""


def raw(body: str, html: bool = True) -> bytes:
    m = EmailMessage()
    m["From"], m["Subject"] = "a@b.test", "x"
    m.set_content(body, subtype="html" if html else "plain")
    return m.as_bytes()


def seen(body: str, site: str, html: bool = True):
    jobs, unread = alerts.read(raw(body, html), site)
    return [(j.title, j.company, j.location, j.url) for j in jobs], unread


def test_each_layout():
    assert seen(LINKEDIN, "linkedin") == ([
        ("Machine Learning Intern", "Orbit Labs", "Bengaluru, Karnataka, India (Hybrid)",
         "https://www.linkedin.com/jobs/view/4011111111"),
        ("Senior Accountant", "Ledger Co", "Mumbai",
         "https://www.linkedin.com/jobs/view/4022222222")], 0)  # fmt: skip
    # a link that hides its address is never followed
    assert seen(WELLFOUND, "wellfound")[0] == [
        ("AI Engineer Intern", "Tinybot", "Remote", "https://wellfound.com/jobs/3033333")]
    got = seen(INTERNSHALA, "internshala")[0]
    assert [x[:3] for x in got] == [
        ("Python Development Internship", "Pixel Forge", "Remote"),
        ("Machine Learning Internship", "Deep Co", "Pune")]  # fmt: skip
    # a heading above the job is not its title, nor is a blank line the end of a job
    for body in (UNSTOP, UNSTOP.replace("\nGridline", "\n\nGridline\n").replace("New for you", "")):
        assert seen(body, "unstop", html=False)[0][0][:2] == (
            "Software Development Internship", "Gridline")  # fmt: skip


@pytest.mark.parametrize("company", ["", "<p>Pune, India</p>", "<p>Remote</p>",
                                     "<p>Backend Intern</p>"])  # fmt: skip
def test_a_job_without_a_readable_company_is_counted_not_guessed(company):
    body = f'<a href="https://wellfound.com/jobs/123456-x">ML Intern</a>{company}'
    assert seen(body, "wellfound") == ([], 1)


@pytest.mark.parametrize(("title", "after", "company"), [
    ("Image Processing Intern", "<p>Orbit</p><p>Pune</p>", "Orbit"),
    ("ML Intern", "<p>ML Intern</p><p>Orbit</p>", "Orbit"),  # the title twice
    ("<b>ML</b> Intern", "<p>Orbit</p>", "Orbit"),
    ("ML Intern", "<p>24/7 AI</p><p>4.1</p><p>Pune</p>", "24/7 AI"),
    ("ML Intern", "<p>Hiring Labs</p><p>Pune</p>", "Hiring Labs"),
    ("ML Intern", "<p>Actively hiring</p><p>at Orbit</p><p>3 days ago</p>", "Orbit"),
])  # fmt: skip
def test_odd_cards(title, after, company):
    body = f'<a href="https://wellfound.com/jobs/123456-x">{title}</a>{after}'
    (got,), unread = seen(body, "wellfound")
    assert (got[1], unread) == (company, 0) and "4.1" not in got[2]
    assert got[0] == title.replace("<b>", "").replace("</b>", "")


def test_only_the_four_senders_count():
    assert alerts.site_of("LinkedIn <jobalerts-noreply@linkedin.com>") == "linkedin"
    assert alerts.site_of("x@mail.internshala.com") == "internshala"
    for other in ("messages-noreply@linkedin.com", "x@notunstop.com", "wellfound.com@evil.test"):
        assert alerts.site_of(other) is None


@pytest.fixture
def box():
    b = FakeGmail("owner@example.com")
    b.receive_mail("LinkedIn <jobalerts-noreply@linkedin.com>", "ML jobs", LINKEDIN, 1, html=True)
    b.receive_mail("Wellfound <team@hi.wellfound.com>", "Your weekly digest", "<p>Hello</p>", 2,
                   html=True)  # fmt: skip
    b.receive_mail("friend@example.com", "https://www.linkedin.com/jobs/view/4011111111", "hi", 3)
    return b


def test_scan_stores_internships_once_and_opens_no_other_mail(acfg, box):  # noqa: F811
    rep = alerts.scan(acfg, box)
    assert (rep.emails, dict(rep.jobs), rep.errors) == (2, {"new": 1}, [])
    assert rep.unreadable == ["wellfound: Your weekly digest"] and len(box.opened) == 2
    assert alerts.scan(acfg, box).jobs["new"] == 0
    with session_scope(acfg) as s:
        o = s.scalar(select(Opportunity).where(Opportunity.company_name == "Orbit Labs"))
        assert (o.status, o.title) == ("NEW", "Machine Learning Intern")
        # listed for the owner, never prepared or opened by the tool
        assert o.id not in [x.id for x in pipeline.candidates(s, acfg)]
        assert sources.portal_kind(o.url) in sources.MANUAL and scout.blocked(o.url)
        why = next(w for x, _, w in pipeline.next_up(s, acfg) if x.id == o.id)
        assert "description not read" in why


def test_an_alert_for_a_job_we_have_keeps_its_own_link_and_status(acfg, box):  # noqa: F811
    with session_scope(acfg) as s:
        o = s.get(Opportunity, JOB)
        o.company_name, o.title, o.location = "Orbit Labs", "Machine Learning Intern", "Bangalore"
        url = o.url
    alerts.scan(acfg, box)
    with session_scope(acfg) as s:
        rows = s.scalars(select(Opportunity).where(Opportunity.company_name == "Orbit Labs")).all()
        assert [(o.id, o.url) for o in rows] == [(JOB, url)]
        states.transition(s, "opportunity", rows[0], str(JOB), "CLOSED", actor="system")
    rep = alerts.scan(acfg, box)  # the company's own board has the last word
    assert rep.jobs == {} and rep.skipped["already found on the company's own board"] == 1
    with session_scope(acfg) as s:
        assert s.get(Opportunity, JOB).status == "CLOSED"


def test_a_job_being_applied_to_does_not_go_stale(acfg, box):  # noqa: F811
    alerts.scan(acfg, box)
    with session_scope(acfg) as s:
        o = s.scalar(select(Opportunity).where(Opportunity.company_name == "Orbit Labs"))
        o.last_seen_at = utcnow() - timedelta(days=31)
        pipeline.start(s, o.id, actor="owner")
        s.flush()
        assert alerts.close_stale(s) == 0


@pytest.mark.parametrize("site", ["wellfound.com", "internshala.com", "unstop.com", "linkedin.com"])
def test_the_form_filler_never_types_into_those_sites(site):
    """Also when another employer's page shows them in a frame, or the address has a port."""
    from types import SimpleNamespace

    from ia.apply import fill

    plan = SimpleNamespace(url="https://careers.acme.test/jobs/1", portal_kind="other")
    assert not fill.allowed(f"https://www.{site}/apply", plan)
    assert scout.blocked(f"https://{site}:443/jobs/1") == site
    assert scout.blocked(f"https://{site}./jobs/1") == site


def test_a_job_no_alert_names_any_more_closes_unless_you_chose_it(acfg, box):  # noqa: F811
    alerts.scan(acfg, box)
    with session_scope(acfg) as s:
        old = utcnow() - timedelta(days=31)
        for o in s.scalars(select(Opportunity)):
            o.last_seen_at = old
        assert alerts.close_stale(s) == 1  # not the one from a company's board
        o = s.scalar(select(Opportunity).where(Opportunity.company_name == "Orbit Labs"))
        assert o.status == "CLOSED" and s.get(Opportunity, JOB).status != "CLOSED"
        states.transition(s, "opportunity", o, str(o.id), "NEW", actor="system")
        states.transition(s, "opportunity", o, str(o.id), "SHORTLISTED", actor="owner")
        assert alerts.close_stale(s) == 0


def test_the_form_filler_refuses_the_sites_it_must_not_automate(acfg, monkeypatch):  # noqa: F811
    from ia.apply import fill

    monkeypatch.setattr(pipeline, "approved_resume", lambda app: b"%PDF")
    with session_scope(acfg) as s:
        app = pipeline.start(s, JOB, actor="owner")
        app.portal_url = "https://wellfound.com/jobs/3033333"
        s.flush()
        app_id = app.id
        assert s.get(Application, app_id) is app_of(s)
        assert s.scalar(select(OpportunitySource.id)) is not None
    with pytest.raises(pipeline.ApplyError, match="never automated"):
        fill.load_plan(acfg, app_id)
