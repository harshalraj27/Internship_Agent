"""Decision 032: listing discovery, new board adapters, dates, robots and source health.
Companies and jobs are SYNTHETIC; payload shapes were taken from the live endpoints 2026-12-23."""

from __future__ import annotations

import json
import shutil
from datetime import date, timedelta

import httpx
import pytest
import respx
from sqlalchemy import select

from ia.core.ai.base import Backend
from ia.core.config import REPO_ROOT
from ia.core.models import BoardFetch, Company, DiscoveredCompany, Opportunity, utcnow
from ia.discovery import enrich, listings
from ia.discovery import settings as dsettings
from ia.opportunities import boards, companies, dates, scout, sources, web

from .profile_env import make_profile_cfg

LIST_URL = "https://list.example.test/listings.json"
JD = "We build widgets with Python. " * 20


@pytest.fixture
def lcfg(cfg, tmp_path):
    c = make_profile_cfg(cfg, tmp_path)
    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", c.config_dir / "discovery.yaml")
    (c.config_dir / "companies.yaml").write_text("companies: []\n", encoding="utf-8")
    return c


@pytest.fixture
def st(lcfg):
    s = dsettings.load(lcfg)
    s["seed_boards"] = []
    s["listings"]["url"] = LIST_URL
    return s


def row(i, company, url, **kw):
    return {"id": f"L{i}", "company_name": company, "title": "Software Engineer Intern",
            "url": url, "active": True, "is_visible": True, "category": "Software",
            "terms": ["Summer 2027"], "degrees": ["Bachelor's"], "locations": ["Remote"],
            "date_posted": 1798000000 + i, **kw}  # fmt: skip


@pytest.mark.parametrize(("value", "want"), [
    ("2026-12-14T10:00:00-05:00", date(2026, 12, 14)), ("December 14, 2026", date(2026, 12, 14)),
    ("14th Dec 2026", date(2026, 12, 14)), (1786469891368, date(2026, 8, 11)),
    (None, None), ("soon", None), ("2026-13-40", None),
])  # fmt: skip
def test_parse_dates(value, want):
    assert dates.parse(value) == want


@pytest.mark.parametrize(("line", "want"), [
    ("Application deadline: January 15, 2027", date(2027, 1, 15)),
    ("Please apply by 5 January 2027 to be considered.", date(2027, 1, 5)),
    ("Applications close on 2027-02-01.", date(2027, 2, 1)),
    ("The internship starts June 1, 2027.", None),
    ("Applications are reviewed on a rolling basis. The program starts May 3, 2027", None),
    ("Apply by January 15", None),  # no year: not guessed
])  # fmt: skip
def test_deadline_only_when_stated(line, want):
    got = dates.deadline_in(f"About us\n{line}\nMore")
    assert (got[0] if got else None) == want
    if want:
        assert got[1] == line


@pytest.mark.parametrize(("url", "want"), [
    ("https://job-boards.greenhouse.io/acme/jobs/1", ("greenhouse", "acme")),
    ("https://boards.greenhouse.io/embed/job_app?token=1&for=acme", ("greenhouse", "acme")),
    ("https://boards.greenhouse.io/embed/job_app?token=1", None),
    ("https://jobs.lever.co/acme/x/apply", ("lever", "acme")),
    ("https://jobs.ashbyhq.com/acme/x/application", ("ashby", "acme")),
    ("https://x.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/2",
     ("oracle", "x.fa.us2.oraclecloud.com/CX_1")),
    ("https://acme.wd5.myworkdayjobs.com/Careers/job/1", None),
])  # fmt: skip
def test_board_of(url, want):
    assert listings.board_of(url) == want


@respx.mock
def test_listing_registers_boards_reads_pages_and_respects_blocks(session, lcfg, st):
    rows = [
        row(1, "Boardly", "https://jobs.ashbyhq.com/boardly/1"),
        row(2, "Paged", "https://jobs.paged.test/1"),
        row(3, "Forbidden", "https://jobs.forbidden.test/private/1"),
        row(4, "Dayco", "https://dayco.wd5.myworkdayjobs.com/c/job/1"),
        row(5, "Usonly", "https://usonly.wd5.myworkdayjobs.com/c/job/1", locations=["Austin, TX"]),
        row(6, "Seniors", "https://jobs.paged.test/2", degrees=["PhD"]),
        row(7, "Oldies", "https://jobs.paged.test/3", terms=["Summer 2026"]),
    ]
    respx.get(LIST_URL).mock(return_value=httpx.Response(200, json=rows))
    respx.get("https://jobs.paged.test/robots.txt").mock(return_value=httpx.Response(404))
    ld = {"@type": "JobPosting", "title": "x", "description": f"<p>{JD}</p>",
          "datePosted": "2026-12-01", "validThrough": "2027-01-31"}  # fmt: skip
    page = respx.get("https://jobs.paged.test/1").mock(return_value=httpx.Response(
        200, html=f'<script type="application/ld+json">{json.dumps(ld)}</script>'))
    respx.get("https://jobs.forbidden.test/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /private\n"))
    # No route for the Workday hosts or the forbidden page: a request there would fail the test.
    with httpx.Client() as http:
        r = listings.discover(session, lcfg, http, st, day="2026-12-23")
        again = listings.discover(session, lcfg, http, st, day="2026-12-23")
        later = listings.discover(session, lcfg, http, st, day="2026-12-24")
    assert r["boards"] == 1 and r["rows"] == 5
    assert again["status"] == "already read today"
    assert later["jobs"] == {} and page.call_count == 1  # known jobs are not read again
    assert session.get(Company, "boardly").ats_kind == "ashby"
    opps = {o.company_name: o for o in session.scalars(select(Opportunity))}
    assert set(opps) == {"Paged", "Forbidden", "Dayco"}  # US without a description: not stored
    assert "Python" in scout.stored_text(opps["Paged"])
    assert opps["Paged"].posted_on == date(2026, 12, 1)
    assert opps["Paged"].deadline == date(2027, 1, 31)
    assert scout.stored_text(opps["Dayco"]) == ""
    states = {s.company_name: s.state for s in sources.overview(session)}
    assert states == {"Boardly": "monitored", "Forbidden": "manual", "Dayco": "manual"}


@respx.mock
def test_job_gone_from_the_list_is_closed(session, lcfg, st):
    rows = [row(1, "Dayco", "https://dayco.wd5.myworkdayjobs.com/c/job/1")]
    route = respx.get(LIST_URL).mock(return_value=httpx.Response(200, json=rows))
    with httpx.Client() as http:
        listings.discover(session, lcfg, http, st, day="2026-12-23")
        route.mock(return_value=httpx.Response(200, json=[{**rows[0], "active": False}]))
        r = listings.discover(session, lcfg, http, st, day="2026-12-24")
    assert r["jobs"] == {"closed": 1}
    assert session.scalar(select(Opportunity)).status == "CLOSED"


@respx.mock
def test_unexpected_list_changes_nothing(session, lcfg, st):
    respx.get(LIST_URL).mock(return_value=httpx.Response(200, json={"moved": True}))
    with httpx.Client() as http:
        r = listings.discover(session, lcfg, http, st, day="2026-12-23")
    assert r["status"].startswith("unexpected format")
    assert session.scalar(select(Opportunity)) is None


@respx.mock
def test_a_board_from_the_list_is_not_replaced_by_a_probe(session, lcfg, st):
    respx.get(LIST_URL).mock(return_value=httpx.Response(200, json=[
        row(1, "Boardly", "https://jobs.ashbyhq.com/boardly/1")]))
    with httpx.Client() as http:
        listings.discover(session, lcfg, http, st, day="2026-12-23")
        r = enrich.enrich(session, lcfg, http, st)  # any request would fail the test
    assert r["probed"] == 0 and session.get(DiscoveredCompany, "boardly").probe_json is None


def test_job_page_blocked_by_a_bot_check():
    with respx.mock:
        respx.get("https://a.test/1").mock(return_value=httpx.Response(
            200, html="<script>window._cf_chl_opt = {}</script>" + JD))
        respx.get("https://a.test/2").mock(return_value=httpx.Response(429))
        respx.get("https://a.test/robots.txt").mock(return_value=httpx.Response(429))
        with httpx.Client() as c:
            assert web.fetch_job("https://a.test/1", c).status == "blocked"
            assert web.fetch_job("https://a.test/2", c).status == "blocked"
            assert web.Robots(c).allowed("https://a.test/1") is False


# ------------------------------------------------------------------------------- Oracle, Amazon

HOST = "acme.fa.us2.oraclecloud.com"


def oracle_list(jobs, total=None):
    return {"items": [{"TotalJobsCount": total or len(jobs), "requisitionList": jobs}]}


def oracle_job(i, title="Software Engineer Intern"):
    return {"Id": str(i), "Title": title, "PostedDate": "2026-12-20", "PostingEndDate": None,
            "PrimaryLocation": "Bengaluru, India", "secondaryLocations": []}  # fmt: skip


@respx.mock
def test_oracle_board_reads_each_description_once(session, lcfg):
    (lcfg.config_dir / "companies.yaml").write_text(
        f"companies:\n  - {{id: acme, name: Acme, ats: {{kind: oracle, token: {HOST}/CX_1}}}}\n",
        encoding="utf-8")
    lists = respx.get(url__regex=r".*recruitingCEJobRequisitions\?.*").mock(
        return_value=httpx.Response(200, json=oracle_list(
            [oracle_job(1), oracle_job(2, "International Banker")])))
    det = respx.get(url__regex=r".*recruitingCEJobRequisitionDetails.*").mock(
        return_value=httpx.Response(200, json={"items": [
            {"ExternalDescriptionStr": f"<p>{JD}</p><p>Apply by January 9, 2027</p>"}]}))
    for _ in range(2):
        rep = scout.scout(session, lcfg, backends=(Backend.RULES,))
    assert rep.boards[0]["status"] == "ok" and det.call_count == 1
    o = session.scalar(select(Opportunity))
    assert o.title == "Software Engineer Intern" and "Python" in scout.stored_text(o)
    assert o.deadline == date(2027, 1, 9) and "January 9" in o.deadline_quote
    assert o.changed_at is None  # the second run had no text and must not blank the first

    # A list that is cut off closes only what the board itself says is gone.
    lists.mock(return_value=httpx.Response(200, json=oracle_list(
        [oracle_job(9, "Machine Learning Intern")], total=99999)))
    rep = scout.scout(session, lcfg, backends=(Backend.RULES,))
    assert rep.boards[0]["status"] == "partial" and o.status == "NEW"
    det.mock(return_value=httpx.Response(200, json={"items": []}))
    scout.scout(session, lcfg, backends=(Backend.RULES,))
    assert o.status == "CLOSED"


def test_amazon_payload():
    p = boards.normalize("amazon", {"jobs": [{
        "id_icims": "10", "title": "SDE Intern", "normalized_location": "Bengaluru, Karnataka, IND",
        "job_path": "/en/jobs/10/sde", "posted_date": "December 14, 2026",
        "description": "Build<br/>things", "basic_qualifications": "- C++"}]})[0]  # fmt: skip
    assert p.india and p.intern and p.posted_on == date(2026, 12, 14)
    assert p.url == "https://www.amazon.jobs/en/jobs/10/sde" and "Basic qualifications" in p.text


@pytest.mark.parametrize("token", ["evil.test/CX_1", f"{HOST}/CX_1?x=1", "CX_1"])
def test_oracle_token_must_be_an_oracle_host(token):
    with pytest.raises(ValueError):
        companies.Ats(kind="oracle", token=token)


# ------------------------------------------------------------------------------------- health


def test_failing_board_rests_and_recovers(session, lcfg):
    session.add(Company(id="a", name="A", mode="auto", ats_kind="lever", ats_token="a",
                        entry_json="{}", entry_hash="x"))  # fmt: skip
    now = utcnow()

    def fetched(status, days_ago, http_status=None):
        session.add(BoardFetch(company_id="a", ats_kind="lever", status=status, job_count=3,
                               http_status=http_status, fetched_at=now - timedelta(days=days_ago),
                               error=None if status == "ok" else "HTTP 500"))  # fmt: skip
        session.flush()

    assert sources.due(session, "a")
    fetched("ok", 5)
    fetched("http_error", 4, 500)
    assert sources.due(session, "a")  # one failure: try again on the next run
    fetched("http_error", 0.5, 500)
    assert not sources.due(session, "a")
    assert sources.due(session, "a", now + timedelta(days=1))
    s = sources.overview(session)[0]
    assert s.state == "unavailable" and "2 in a row" in s.detail and s.jobs == 3
    fetched("http_error", 0.1, 403)
    assert sources.overview(session)[0].state == "auth_required"
    fetched("ok", 0)
    assert sources.due(session, "a") and sources.overview(session)[0].state == "monitored"


def test_changed_and_reposted(session, lcfg):
    kw = dict(source="lever", external_id="1", company_id=None, company_name="A",
              title="SWE Intern", location="Pune", url="https://a.test/1")  # fmt: skip
    o = scout.upsert(session, lcfg, text=JD, **kw).opp
    assert (o.changed_at, o.reposted_at) == (None, None)
    scout.upsert(session, lcfg, text=JD + "New: Docker.", **kw)
    assert o.changed_at is not None and o.reposted_at is None
    from ia.core import states

    states.transition(session, "opportunity", o, "1", "CLOSED", actor="system")
    scout.upsert(session, lcfg, text="", **kw)
    assert o.status == "NEW" and o.reposted_at is not None and "Docker" in scout.stored_text(o)
