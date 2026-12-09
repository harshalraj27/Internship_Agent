"""Phase 4 API (SYNTHETIC data): Discover list + hide, Proposed contacts with evidence,
Add from X (never fetched), DM owner actions, Today extras."""

from __future__ import annotations

import shutil

import pytest
from fastapi.testclient import TestClient

from ia.api.app import create_app
from ia.core.config import REPO_ROOT
from ia.core.db import session_scope
from ia.discovery import contacts_auto, registry

from .profile_env import make_profile_cfg
from .test_discovery import YC_TEXT

J = {"Content-Type": "application/json"}


@pytest.fixture
def env(cfg, tmp_path):
    c = make_profile_cfg(cfg, tmp_path)
    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", c.config_dir / "discovery.yaml")
    return c


@pytest.fixture
def client(env):
    return TestClient(create_app(env), base_url="http://127.0.0.1:8000")


def test_discover_hide_and_proposed_contacts(env, client):
    from ia.core.models import CompanyPage, utcnow

    with session_scope(env) as s:
        registry.add(s, env, [registry.Found(name="Omco", source="yc_oss",
                                             website="https://omco.example",
                                             yc_page="https://www.ycombinator.com/companies/omco",
                                             location_bucket="INDIA")])  # fmt: skip
        s.add(CompanyPage(company_id="omco", url="https://www.ycombinator.com/companies/omco",
                          kind="product", status="approved",
                          text=YC_TEXT + "\nEmail: priya@omco.example", content_hash="x",
                          fetched_at=utcnow()))  # fmt: skip
        s.flush()
        contacts_auto.propose(s, env, "omco", {"contacts": {}})
    rows = client.get("/discover").json()
    assert isinstance(rows, list), rows
    assert rows[0]["id"] == "omco" and rows[0]["bucket"] == "INDIA" and rows[0]["contacts"] == 1
    hide = "/companies/omco/hide"
    assert client.post(hide, json={"hidden": True, "reason": " "}).status_code == 422
    assert client.post(hide, json={"hidden": True, "reason": "not a fit"}).is_success
    assert client.get("/discover").json() == []
    assert client.get("/discover?hidden=true").json()[0]["hidden"] is True
    prop = client.get("/contacts/proposed").json()
    priya = next(p for p in prop if p["email"] == "priya@omco.example")
    assert priya["sendable"] and priya["evidence"][0]["quote"].endswith("priya@omco.example")
    arjun = next(p for p in prop if p["name"] == "Arjun Rao")
    assert arjun["sendable"] is False and arjun["status"] == "proposed"


def test_add_from_x_and_today_extra(client):
    bad = client.post("/x", json={"url": "https://example.com/1", "text": "x" * 30,
                                  "as_": "company", "company": "Acme"})  # fmt: skip
    assert bad.status_code == 422
    r = client.post("/x", json={"url": "https://x.com/pat/status/9", "as_": "company",
                                "company": "Acme", "name": "Pat Doe",
                                "text": "Acme is hiring backend interns this summer."})  # fmt: skip
    assert r.is_success, r.text
    assert r.json()["company_id"] == "acme"
    assert client.post("/x", data="{}").status_code == 415  # owner actions are JSON only
    t = client.get("/today/extra").json()
    assert t["daily"] is None and t["dms_to_send"] == [] and t["discovered"]["ABROAD_ONSITE"] == 1
    assert client.post("/outreach/999/dm-sent", json={}).status_code == 409
