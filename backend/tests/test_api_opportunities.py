"""/opportunities and /companies API on SYNTHETIC data (see test_targets for the setup)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from ia.api.app import create_app
from ia.core.db import session_scope

from .test_targets import run, tcfg  # noqa: F401  (fixture)

JSON = {"Content-Type": "application/json"}


def test_lists_detail_and_owner_actions(tcfg):  # noqa: F811
    with session_scope(tcfg) as s:
        run(s, tcfg)
    c = TestClient(create_app(tcfg), base_url="http://127.0.0.1:8000")

    opps = c.get("/opportunities").json()
    scores = [o["score"] for o in opps]
    assert scores == sorted(scores, reverse=True)  # ranked by score
    by = {o["company_id"]: o for o in opps}
    assert by["beta"]["verdict"] == "INELIGIBLE"  # US work authorization
    acme = by["acme"]
    assert acme["verdict"] == "ELIGIBLE" and acme["sources"] == ["greenhouse"]

    d = c.get(f"/opportunities/{acme['id']}").json()
    assert "Bengaluru" in d["jd_text"] and d["extraction"]["provisional"] is True
    assert {r["rule"] for r in d["reasons"]} >= {"location", "graduation_year"}
    assert set(d["dims"]) == {"skill_overlap", "project_relevance", "role_alignment",
                              "experience", "preference"}  # fmt: skip

    # owner action guard: no JSON content type -> refused; then a real transition
    url = f"/opportunities/{acme['id']}/status"
    assert c.post(url, content="status=SHORTLISTED").status_code == 415
    r = c.post(url, json={"status": "SHORTLISTED"}, headers=JSON)
    assert r.status_code == 200 and r.json()["status"] == "SHORTLISTED"
    assert c.post(url, json={"status": "SHORTLISTED"}, headers=JSON).status_code == 409

    comps = {x["id"]: x for x in c.get("/companies").json()}
    assert comps["acme"]["flag"] == "posting_open" and comps["acme"]["open_relevant_interns"] == 1
    assert comps["gamma"]["flag"] == "speculative" and comps["gamma"]["score"] == 100.0
    assert comps["skipme"]["flag"] == "ignored"

    delta = c.get("/companies/delta").json()
    assert [p["status"] for p in delta["pages"]] == ["approved"]
    assert delta["pages"][0]["text"].startswith("Delta builds search")
    acme_d = c.get("/companies/acme").json()
    assert acme_d["board_fetches"][0]["relevant_ft_india"] == 1
    assert len(acme_d["opportunities"]) == 1

    r = c.post("/companies/delta/pages/decide", json={"status": "rejected"}, headers=JSON)
    assert r.status_code == 404  # nothing is `proposed`; approved pages stay approved
    r = c.post("/companies/delta/pages/decide",
               json={"url": "https://delta.example.test/eng", "status": "rejected"},
               headers=JSON)  # fmt: skip
    assert r.json() == ["https://delta.example.test/eng"]


def test_manual_add_via_api_refuses_blocked_site(tcfg):  # noqa: F811
    c = TestClient(create_app(tcfg), base_url="http://127.0.0.1:8000")
    r = c.post("/opportunities", headers=JSON,
               json={"company": "X", "title": "Intern", "location": "Pune",
                     "url": "https://in.linkedin.com/jobs/view/1"})  # fmt: skip
    assert r.status_code == 422 and "never fetched" in r.json()["detail"]
