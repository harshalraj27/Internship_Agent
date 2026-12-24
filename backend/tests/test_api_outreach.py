"""Outreach API on SYNTHETIC data with a fake Gmail: the dashboard's path to one sent email."""

from __future__ import annotations

from fastapi.testclient import TestClient

from ia.api.app import create_app
from ia.core.db import session_scope
from ia.core.models import Outreach

from .fake_gmail import FakeGmail
from .test_outreach import JOB_OUT, OWNER, add_pat, env, ids, process  # noqa: F401  (fixture)
from .test_targets import tcfg  # noqa: F401  (fixture)

JSON = {"Content-Type": "application/json"}


def test_dashboard_path_to_one_sent_email(env):  # noqa: F811
    gm = FakeGmail(OWNER)
    c = TestClient(create_app(env, gmail_factory=lambda http: gm), base_url="http://127.0.0.1:8000")
    with session_scope(env) as s:
        opp = ids(s)

    assert c.post("/contacts", json={"name": "Pat Doe", "company": "Acme"},
                  headers=JSON).status_code == 422  # source required  # fmt: skip
    pat = c.post("/contacts", headers=JSON, json={
        "name": "Pat Doe", "company": "Acme", "email": "pat@acme.test", "source": "SYNTHETIC",
        "relevance_note": "works on search"}).json()  # fmt: skip
    assert pat["sendable"] and pat["company_id"] == "acme"
    r = c.post("/contacts/import", headers=JSON, json={"csv_text": (
        "company,contact_name,email,source\nNewCo,Cy Three,,YC page\n")})  # fmt: skip
    assert len(r.json()["added"]) == 1

    assert c.post("/outreach", content="x").status_code == 415  # owner guard
    o = c.post("/outreach", headers=JSON, json={"contact_id": pat["id"], "kind": "cold",
                                                "opportunity_id": opp}).json()  # fmt: skip
    assert o["status"] == "QUEUED" and o["role_title"]
    r = c.post("/outreach", headers=JSON, json={"contact_id": pat["id"], "kind": "cold",
                                                "opportunity_id": opp})  # fmt: skip
    assert r.status_code == 422 and "already outreach" in r.json()["detail"]

    ex = c.post("/outreach/export", headers=JSON).json()
    assert ex["ok"] and ex["message"].startswith("process batch ")
    today = c.get("/today").json()
    assert today["pending_batches"][0]["command"] == ex["message"]
    process(env, ex["details"]["batch"], [("T001", JOB_OUT)])
    assert c.post("/outreach/drafts", headers=JSON).json()["ok"]

    d = c.get(f"/outreach/{o['id']}").json()
    assert d["status"] == "DRAFTED" and d["review"]["matches_validated"]
    assert d["review"]["what_happens"].startswith(f"This exact email is sent from {OWNER} to "
                                                  "pat@acme.test")  # fmt: skip
    cited = [x for x in d["draft"]["sentences"] if x["kind"] == "candidate_fact"][0]
    assert cited["claims"][0]["id"] == "C-W-001" and "Widget Tracker" in cited["claims"][0]["text"]
    assert d["contact"]["relevance_note"] == "works on search"
    today = c.get("/today").json()
    assert [x["id"] for x in today["awaiting_approval"]] == [o["id"]]

    r = c.post(f"/outreach/{o['id']}/send", headers=JSON, json={"content_hash": "0" * 64})
    assert r.status_code == 409 and "changed since it was shown" in r.json()["detail"]
    r = c.post(f"/outreach/{o['id']}/send", headers=JSON,
               json={"content_hash": d["review"]["live_hash"]})  # fmt: skip
    assert r.json()["ok"] and r.json()["message"].startswith("Approved · sends")  # decision 025
    assert len(gm.sent) == 0 and c.get("/today").json()["approved"][0]["id"] == o["id"]
    from datetime import timedelta

    from ia.core.models import utcnow
    from ia.outreach import send, window

    at = window.next_open(env, utcnow() + timedelta(minutes=2))  # after the undo period
    assert send.send_due(env, gm, now=at).sent == [str(o["id"])]
    assert len(gm.sent) == 1
    p = c.get("/pipeline").json()
    assert p["counts"] == {"SENT": 1} and p["by_kind"] == {"cold": {"SENT": 1}}
    assert c.get("/today").json()["approved"] == []


def test_bulk_approve_needs_opened_and_undo(env):  # noqa: F811
    from .test_outreach import drafted

    gm, o1, o2 = drafted(env)
    c = TestClient(create_app(env, gmail_factory=lambda http: gm), base_url="http://127.0.0.1:8000")
    rows = {r["id"]: r for r in c.get("/today").json()["awaiting_approval"]}
    assert set(rows) == {o1, o2} and not rows[o1]["opened"] and rows[o1]["subject"]
    h1, h2 = rows[o1]["content_hash"], rows[o2]["content_hash"]
    assert c.post(f"/outreach/{o1}/opened", headers=JSON, json={"content_hash": h1}).json()["ok"]
    assert c.get("/today").json()["awaiting_approval"][0]["opened"] in (True, False)
    res = c.post("/outreach/approve-bulk", headers=JSON, json={"items": [
        {"id": o1, "content_hash": h1}, {"id": o2, "content_hash": h2}]}).json()  # fmt: skip
    assert [(r["id"], r["ok"]) for r in res] == [(o1, True), (o2, False)]
    assert "open the email first" in res[1]["message"]
    t = c.get("/today").json()
    assert [r["id"] for r in t["approved"]] == [o1] and t["approved"][0]["send_label"]
    assert c.post(f"/outreach/{o1}/undo", headers=JSON).json()["ok"]
    assert c.post(f"/outreach/{o1}/undo", headers=JSON).status_code == 409
    assert {r["id"] for r in c.get("/today").json()["awaiting_approval"]} == {o1, o2}
    assert len(gm.sent) == 0


def test_outreach_without_a_posting_has_an_open_role(env):  # noqa: F811
    with session_scope(env) as s:
        s.add(Outreach(kind="speculative", company_name="Acme", contact_id=add_pat(s).id,
                       company_id="acme", status="QUEUED"))  # fmt: skip
    c = TestClient(create_app(env), base_url="http://127.0.0.1:8000")
    assert [r["role_title"] for r in c.get("/pipeline").json()["rows"]] == ["Open / any"]
