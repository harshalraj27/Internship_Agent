"""Outreach API on SYNTHETIC data with a fake Gmail: the dashboard's path to one sent email."""

from __future__ import annotations

from fastapi.testclient import TestClient

from ia.api.app import create_app
from ia.core.db import session_scope

from .fake_gmail import FakeGmail
from .test_outreach import JOB_OUT, OWNER, env, ids, process  # noqa: F401  (fixture)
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
    assert r.json() == {"ok": True, "message": "SENT", "details": {}}
    assert len(gm.sent) == 1
    p = c.get("/pipeline").json()
    assert p["counts"] == {"SENT": 1} and p["by_kind"] == {"cold": {"SENT": 1}}
    assert c.get("/today").json()["sent_today"] == 1
