"""Dashboard step 8 (decision 028): the reachability ladder, skill chips tied only to CONFIRMED
claims, the opportunity map, and the alumni tick. SYNTHETIC data; nothing is fetched or sent."""

from __future__ import annotations

import json
import shutil

from fastapi.testclient import TestClient

from ia.api.app import create_app
from ia.core.config import REPO_ROOT
from ia.core.db import session_scope
from ia.core.models import (
    Claim,
    ClaimSkill,
    Company,
    CompanyTarget,
    Contact,
    DiscoveredCompany,
    EvidenceSource,
)
from ia.discovery import reach

from .test_outreach import env  # noqa: F401  (fixture)
from .test_targets import tcfg  # noqa: F401  (fixture)

JSON = {"Content-Type": "application/json"}


def add(s, email, origin="auto", priority=50, company="delta"):
    s.add(Contact(name=email, email=email, company_id=company, company_name=company.title(),
                  greet_as="there", source="SYNTHETIC", origin=origin,
                  priority=priority))  # fmt: skip
    s.flush()


def level(s, cfg, cid="delta"):
    return reach.compute(s, cfg, s.get(Company, cid), {}).level


def test_ladder_levels(env):  # noqa: F811
    with session_scope(env) as s:
        c = s.get(Company, "delta")
        c.careers_url = "https://delta.test/careers"  # set for almost every company: not a way in
        assert level(s, env) == 0
        s.add(DiscoveredCompany(company_id="delta", source="yc_oss", location_bucket="INDIA",
                                links_json=json.dumps({"founders": [{"name": "Ann", "links": {
                                    "x": "https://x.com/ann"}}]})))  # fmt: skip
        s.flush()
        r = reach.compute(s, env, c, {})
        assert r.level == 1
        assert next(x for x in r.rungs if x.key == "founder").url == "https://x.com/ann"
        add(s, "hello@delta.test", priority=60)
        assert level(s, env) == 2
        add(s, "ann@delta.test", priority=20)
        assert level(s, env) == 3
        add(s, "pat@delta.test", origin="owner")
        assert level(s, env) == 4
        assert reach.zone(3, 2) == "email_now" and reach.zone(4, 1) == "find_person"
        assert reach.zone(2, 4) == "skip" and reach.zone(0, 0) == "ignore"


def test_skill_chips_only_from_confirmed_claims(env):  # noqa: F811
    with session_scope(env) as s:
        src = s.query(EvidenceSource).first()
        s.add(Claim(id="C-W-009", project_id="other", kind="project", text="SYNTHETIC",
                    status="PROPOSED", source_id=src.id, source_ref="t",
                    source_quote="t"))  # fmt: skip
        s.flush()
        s.add(ClaimSkill(claim_id="C-W-009", skill="docker"))
        s.add(ClaimSkill(claim_id="C-W-009", skill="fastapi"))
        s.flush()
        got = reach.skill_projects(s, ["FastAPI", "docker"])
    assert got == {"FastAPI": ["widget-tracker"], "docker": []}


def test_map_fit_and_alumni_api(env):  # noqa: F811
    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", env.config_dir / "discovery.yaml")
    with session_scope(env) as s:
        spec = [t.company_id for t in s.query(CompanyTarget).filter_by(flag="speculative")]
    c = TestClient(create_app(env), base_url="http://127.0.0.1:8000")
    m = c.get("/map").json()
    assert m["total"] == sum(x["count"] for x in m["cells"]) == len(spec)
    assert sum(m["zones"].values()) == m["total"] and m["fit_zone"] == 3
    one = m["cells"][0]
    rows = c.get(f"/map/companies?fit_min={one['fit']}&fit_max={one['fit']}"
                 f"&reach_min={one['reach']}&reach_max={one['reach']}").json()  # fmt: skip
    assert len(rows) == one["count"]
    assert c.get("/map?domain=nope").json()["total"] == 0

    f = c.get("/companies/delta/fit").json()
    assert f["alumni"] is False and len(f["rungs"]) == 7 and f["iit"] is None
    founder = {"value": "IIT Roorkee", "quote": "Founder, IIT Roorkee", "url": "https://d.example"}
    with session_scope(env) as s:
        t = s.get(CompanyTarget, "delta")
        t.signals_json = json.dumps({**json.loads(t.signals_json), "_iit": founder})
    f = c.get("/companies/delta/fit").json()
    assert f["iit"] == founder and f["alumni"] is False  # never the owner's own tick
    assert c.post("/companies/delta/alumni", content='{"alumni": true}').status_code == 415
    f2 = c.post("/companies/delta/alumni", json={"alumni": True, "note": "  Sam, 2024  "},
                headers=JSON).json()  # fmt: skip
    assert f2["alumni"] is True and f2["alumni_note"] == "Sam, 2024"
    assert f2["reach"] == f["reach"]  # the tick never moves the ladder
    off = c.post("/companies/delta/alumni", json={"alumni": False}, headers=JSON).json()
    assert off["alumni"] is False and off["alumni_note"] is None
    assert c.get("/companies/nope/fit").status_code == 404
