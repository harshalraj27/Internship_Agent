"""The X founders list and its mark-sent (SYNTHETIC companies and people)."""

from __future__ import annotations

import json
from datetime import timedelta

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from ia.api.app import create_app
from ia.core.db import session_scope
from ia.core.models import Contact, DiscoveredCompany, Outreach, utcnow
from ia.discovery import daily, xfounders
from ia.discovery.xassist import XError
from ia.outreach import queue, sync

from .test_contact_sources import company, dcfg, yc_page  # noqa: F401


def add(session, cfg, name, bucket="REMOTE_FRIENDLY", x="https://twitter.com/pat_{}", **kw):
    cid = company(session, cfg, name, **kw)
    m = session.get(DiscoveredCompany, cid)
    m.location_bucket = bucket
    links = {"x": x.format(cid)} if x else {}
    m.links_json = json.dumps({"company": {"x": f"https://x.com/{cid}_hq"}, "founders": [
        {"name": f"Pat {name}", "title": "CEO", "links": links},
        {"name": f"Sam {name}", "title": "CTO", "links": {}}]})  # fmt: skip
    session.flush()
    return cid


def ids(session, cfg, **kw):
    return [x["company"] for x in xfounders.listing(session, cfg, **kw)["items"]]


@pytest.mark.parametrize("url,want", [
    ("https://twitter.com/pat?s=11", "https://x.com/pat"), ("http://www.x.com/@pat/", "https://x.com/pat"),
    ("https://x.com/pat/status/1", None), ("https://x.com/intent", None),
    ("https://evil.example/x.com/pat", None), ("javascript:alert(1)", None), (None, None),
])  # fmt: skip
def test_only_x_profile_links_are_listed(url, want):
    assert xfounders.profile_url(url) == want


def test_list_order_exclusions_and_content(dcfg, session):  # noqa: F811
    add(session, dcfg, "Abroad", "ABROAD_ONSITE", skills=("a", "b", "c"))
    add(session, dcfg, "Weak", "INDIA", skills=("python",))
    add(session, dcfg, "Strong")
    add(session, dcfg, "Offdomain", target=False)
    add(session, dcfg, "Nolink", x=None)
    hid, mailed = add(session, dcfg, "Hid"), add(session, dcfg, "Mailed")
    session.get(DiscoveredCompany, hid).hidden = True
    c = Contact(name="M", email="m@mailed.example", company_id=mailed, company_name="Mailed",
                greet_as="M", source="t", status="active", origin="owner")  # fmt: skip
    session.add(c)
    session.flush()
    session.add(Outreach(kind="speculative", company_id=mailed, company_name="Mailed",
                         contact_id=c.id, status="SENT", compose_attempts=1))  # fmt: skip
    session.flush()
    r = xfounders.listing(session, dcfg)
    assert [x["company"] for x in r["items"]] == ["strong", "weak", "abroad"]
    assert (r["available"], r["no_x_link"]) == (3, 1)
    top = r["items"][0]
    assert top["one_liner"] == "Strong builds" and top["skills"] == ["python", "llm"]
    assert top["founders"] == [
        {"name": "Pat Strong", "role": "CEO", "x": "https://x.com/pat_strong",
         "company_account": False},
        {"name": "Sam Strong", "role": "CTO", "x": None, "company_account": False}]  # fmt: skip
    assert ids(session, dcfg, n=1) == ["strong"]


def test_company_account_is_flagged(dcfg, session):  # noqa: F811
    cid = add(session, dcfg, "Acme", x="https://x.com/{}_HQ")
    f = xfounders.founders(session.get(DiscoveredCompany, cid))
    assert [x["company_account"] for x in f] == [True, False]


def test_mark_sent_removes_company_and_never_emails_a_follow_up(dcfg, session):  # noqa: F811
    cid = add(session, dcfg, "Acme")
    dcfg.outreach.daily_cap = 0  # the DM is already out: recorded even at the cap
    with pytest.raises(XError, match="no founder"):
        xfounders.mark_sent(session, cid, "Sam Acme")  # no X link
    o = xfounders.mark_sent(session, cid, "pat acme")
    assert (o.kind, o.status) == ("x_dm", "SENT") and queue.sent_today(session, dcfg) == 1
    assert ids(session, dcfg) == [] and cid in daily.contacted_companies(session)
    with pytest.raises(XError, match="already"):
        xfounders.mark_sent(session, cid, "Pat Acme")
    rep = sync.SyncReport()
    sync._followups(session, dcfg, utcnow() + timedelta(days=60), rep)
    assert rep.followups_queued == []


def test_mark_sent_reuses_the_proposed_contact(dcfg, session):  # noqa: F811
    cid = add(session, dcfg, "Acme")
    c = Contact(name="Pat Acme", company_id=cid, company_name="Acme", greet_as="Pat",
                source="auto: yc_page", status="proposed", origin="auto")  # fmt: skip
    session.add(c)
    session.flush()
    assert xfounders.mark_sent(session, cid, "Pat Acme").contact_id == c.id


def test_api(dcfg):  # noqa: F811
    with session_scope(dcfg) as s:
        add(s, dcfg, "Acme")
    client = TestClient(create_app(dcfg), base_url="http://127.0.0.1:8000")
    assert client.get("/x-founders").json()["items"][0]["founders"][0]["name"] == "Pat Acme"
    url = "/x-founders/acme/sent"
    assert client.post(url, data="{}").status_code == 415
    assert client.post(url, json={"founder": "Nobody"}).status_code == 409
    r = client.post(url, json={"founder": "Pat Acme"})
    assert r.is_success and r.json()["status"] == "SENT"
    assert client.get("/x-founders").json()["items"] == []
    assert client.get(f"/outreach/{r.json()['id']}").is_success  # detail page without a draft


def test_fetch_reads_only_yc_pages_of_uncontacted_india_remote(dcfg, session):  # noqa: F811
    for name, bucket in (("Acme", "INDIA"), ("Far", "ABROAD_ONSITE"), ("Hid", "INDIA"),
                         ("Gone", "REMOTE_FRIENDLY")):  # fmt: skip
        m = session.get(DiscoveredCompany, company(session, dcfg, name))
        m.location_bucket, m.hidden = bucket, name == "Hid"
    session.flush()
    with respx.mock as mock:  # any other URL fails the test
        base = "https://www.ycombinator.com/companies/"
        mock.get(base + "acme").respond(200, html=yc_page().replace(
            "twitter_url&quot;: &quot;&quot;", "twitter_url&quot;: &quot;https://x.com/priya&quot;"))
        mock.get(base + "gone").respond(404)
        with httpx.Client() as http:
            r = xfounders.fetch_links(session, http, pause=0)
            assert (r["todo"], r["stored"], r["with_x"]) == (2, 1, 1)
            assert r["failed"] == ["gone: HTTP 404"]
            assert ids(session, dcfg) == ["acme"]
            mock.get(base + "gone").respond(429)
            assert xfounders.fetch_links(session, http, pause=0)["stopped"] == "HTTP 429 at gone"
    info = json.loads(session.get(DiscoveredCompany, "acme").links_json)
    assert "github" not in info["company"]  # not confirmed as theirs
