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

    assert acme["place"] == "near" and by["beta"]["place"] == "abroad"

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
    assert comps["gamma"]["flag"] == "speculative" and comps["gamma"]["score"] is None
    assert comps["delta"]["size_stage"]["value"] == 8.0
    assert "_size_stage" not in comps["delta"]["signals"]
    assert comps["skipme"]["flag"] == "ignored"

    delta = c.get("/companies/delta").json()
    assert [p["status"] for p in delta["pages"]] == ["approved"]
    assert delta["pages"][0]["text"].startswith("Delta builds search")
    acme_d = c.get("/companies/acme").json()
    assert acme_d["board_fetches"][0]["relevant_ft_india"] == 1
    assert len(acme_d["opportunities"]) == 1

    r = c.post("/companies/nope/pages/decide", json={"status": "rejected"}, headers=JSON)
    assert r.status_code == 404
    r = c.post("/companies/delta/pages/decide",
               json={"url": "https://delta.example.test/eng", "status": "rejected"},
               headers=JSON)  # fmt: skip
    assert r.json() == ["https://delta.example.test/eng"]

    # owner edits size/stage directly; the speculative score is recomputed
    r = c.post("/companies/gamma/profile", json={"employees": 90, "stage": "seed"}, headers=JSON)
    assert r.status_code == 200 and r.json()["status"] == "owner_edit"
    r = c.post("/companies/gamma/profile", json={"stage": "unicorn"}, headers=JSON)
    assert r.status_code == 422


def test_labels_set_in_parts_snapshot_the_verdict_and_feed_eval(tcfg):  # noqa: F811
    from ia.opportunities import labels

    with session_scope(tcfg) as s:
        run(s, tcfg)
    c = TestClient(create_app(tcfg), base_url="http://127.0.0.1:8000")
    by = {o["company_id"]: o for o in c.get("/opportunities").json()}
    acme, beta = by["acme"]["id"], by["beta"]["id"]
    url = f"/opportunities/{acme}/label"

    assert c.post(url, content="relevance=relevant").status_code == 415  # owner guard
    assert c.post(url, json={}, headers=JSON).status_code == 422
    assert c.post("/opportunities/9999/label", json={"relevance": "no"},
                  headers=JSON).status_code == 404  # fmt: skip
    d = c.post(url, json={"relevance": "relevant"}, headers=JSON).json()
    assert d["label"]["relevance"] == "relevant" and d["label"]["eligibility_correct"] is None
    d = c.post(url, json={"eligibility_correct": True}, headers=JSON).json()
    assert d["label"] == {**d["label"], "relevance": "relevant", "eligibility_correct": True,
                          "verdict_at_label": "ELIGIBLE"}  # fmt: skip
    c.post(f"/opportunities/{beta}/label", json={"relevance": "no", "eligibility_correct": False},
           headers=JSON)  # fmt: skip

    with session_scope(tcfg) as s:
        r = labels.evaluate(s)
    assert (r.labelled, r.eligibility_judged, r.eligibility_correct) == (2, 2, 1)
    assert r.by_verdict == {"ELIGIBLE": [1, 1], "INELIGIBLE": [0, 1]} and r.stale == 0
    # beta is INELIGIBLE, so not in the Open roles default view; acme is the only ranked job
    assert [t["id"] for t in r.top10] == [acme] and r.p10_strict == 1.0

    # clearing both parts deletes the label
    c.post(url, json={"relevance": None, "eligibility_correct": None}, headers=JSON)
    assert c.get(f"/opportunities/{acme}").json()["label"] is None


def test_eval_refuses_below_30_labels(tcfg, monkeypatch):  # noqa: F811
    from typer.testing import CliRunner

    from ia.cli import app
    from ia.core import config

    monkeypatch.setattr(config, "get_config", lambda: tcfg)
    monkeypatch.setattr("ia.cli_opps.get_config", lambda: tcfg)
    res = CliRunner().invoke(app, ["eval", "jds"])
    assert res.exit_code == 1 and "need 30 relevance labels" in res.output


def test_manual_add_via_api_refuses_blocked_site(tcfg):  # noqa: F811
    c = TestClient(create_app(tcfg), base_url="http://127.0.0.1:8000")
    r = c.post("/opportunities", headers=JSON,
               json={"company": "X", "title": "Intern", "location": "Pune",
                     "url": "https://in.linkedin.com/jobs/view/1"})  # fmt: skip
    assert r.status_code == 422 and "never fetched" in r.json()["detail"]


def test_company_with_domain_meta_still_loads(tcfg):  # noqa: F811
    """`_domain` (ia domains) holds a string value; the page must not 500 on it."""
    import json

    from ia.core.models import CompanyTarget

    with session_scope(tcfg) as s:
        run(s, tcfg)
        t = s.get(CompanyTarget, "acme")
        sig = json.loads(t.signals_json)
        sig["_domain"] = {"value": "data_platforms", "target": True}
        t.signals_json = json.dumps(sig)
    c = TestClient(create_app(tcfg), base_url="http://127.0.0.1:8000")
    r = c.get("/companies/acme")
    assert r.status_code == 200 and "_domain" not in r.json()["signals"]
    assert c.get("/companies").status_code == 200
