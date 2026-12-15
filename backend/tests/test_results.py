"""Dashboard step 3 (decision 027): results by channel and contacts per company.
SYNTHETIC data and a fake Gmail; nothing is sent."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ia.core.db import session_scope
from ia.core.models import ManualOutreach, Outreach
from ia.outreach import manual, results, send

from .test_manual import client
from .test_outreach import drafted, env  # noqa: F401  (fixture)
from .test_targets import tcfg  # noqa: F401  (fixture)


def test_results_by_channel(env):  # noqa: F811
    gm, o1, o2 = drafted(env)
    for oid in (o1, o2):
        send.approve_and_send(env, gm, oid, send.review(env, gm, oid).live_hash)
    now = datetime.now(UTC)
    with session_scope(env) as s:
        a, b = s.get(Outreach, o1), s.get(Outreach, o2)
        a.sent_at, a.replied_at = now - timedelta(days=5), now - timedelta(days=3)
        a.status = "REPLIED"
        a.reply_outcome = "interested"
        b.sent_at, b.status = now - timedelta(days=4), "BOUNCED"
        li = manual.log(s, company="Acme", person="Pat", channel="linkedin",
                        happened_on=(now - timedelta(days=6)).date())  # fmt: skip
        manual.set_manual_outcome(s, li.id, "call")
        x = manual.log(s, company="Delta", person="Dee", channel="x",
                       happened_on=(now - timedelta(days=2)).date())  # fmt: skip
        manual.set_manual_outcome(s, x.id, "no_reply")
        manual.log(s, company="Acme", person="Lee", channel="linkedin",
                   happened_on=(now + timedelta(days=1)).date())  # future: not counted  # fmt: skip
        r = {c.channel: c for c in results.compute(s, now=now).channels}

    e, li, xx = r["email"], r["linkedin"], r["x"]
    assert (e.contacted, e.bounced, e.replied, e.rate) == (2, 1, 1, 1.0)  # bounced: not in rate
    assert e.median_days == 2.0 and e.approx == 0 and e.outcomes == {"interested": 1}
    assert (li.contacted, li.replied, li.manual, li.approx, li.median_days) == (1, 1, 1, 1, 6.0)
    assert (xx.contacted, xx.replied, xx.rate) == (1, 0, 0.0)  # "no reply" is not a reply

    body = client(env, gm).get("/results").json()
    assert [c["channel"] for c in body["channels"]] == ["email", "linkedin", "x"]
    assert len(body["weeks"]) == 12
    assert sum(w["email"] for w in body["weeks"]) == 2
    assert sum(w["replies"] for w in body["weeks"]) == 2  # email reply + LinkedIn call


def test_reply_to_a_followup_counts_for_the_first_email(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    send.approve_and_send(env, gm, o1, send.review(env, gm, o1).live_hash)
    now = datetime.now(UTC)
    with session_scope(env) as s:
        a = s.get(Outreach, o1)
        a.sent_at = now - timedelta(days=10)
        f = Outreach(contact_id=a.contact_id, company_id=a.company_id, kind="followup",
                     company_name=a.company_name,
                     parent_id=a.id, status="REPLIED", sent_at=now - timedelta(days=3),
                     replied_at=now - timedelta(days=1))  # fmt: skip
        s.add(f)
        s.flush()
        e = results.compute(s, now=now).channels[0]
    assert (e.contacted, e.replied, e.median_days) == (1, 1, 9.0)  # one conversation


def test_contacts_filtered_by_company(env):  # noqa: F811
    gm, _, _ = drafted(env)
    rows = client(env, gm).get("/contacts", params={"company_id": "delta"}).json()
    assert [r["company_id"] for r in rows] == ["delta"]
    with session_scope(env) as s:
        assert s.query(ManualOutreach).count() == 0


def test_search_finds_companies_contacts_and_ids(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    c = client(env, gm)
    assert c.get("/search", params={"q": ""}).json() == []
    kinds = {h["kind"] for h in c.get("/search", params={"q": "acme"}).json()}
    assert "company" in kinds
    hit = c.get("/search", params={"q": f"#{o1}"}).json()[0]
    assert hit["kind"] == "outreach" and hit["href"] == f"/outreach/{o1}"
    assert any(h["kind"] == "contact" for h in c.get("/search", params={"q": "dee"}).json())
    hits = c.get("/search", params={"q": "pat@acme"}).json()
    pat = next(h for h in hits if h["kind"] == "contact")
    assert pat["contact_id"] and pat["email"] == "pat@acme.test" and pat["sendable"] is True
    assert pat["company_name"] == "Acme"  # for the confirm-before-queue dialog
