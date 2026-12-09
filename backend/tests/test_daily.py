"""`ia daily` (SYNTHETIC companies and contacts): fit threshold, daily cap room, one company
contacted once, best contact by priority, one run per local date, never sends."""

from __future__ import annotations

import json
import shutil

import pytest
from sqlalchemy import select

from ia import schedule
from ia.core.config import REPO_ROOT
from ia.core.models import CompanyTarget, Contact, DailyRun, Outreach
from ia.discovery import daily, registry
from ia.outreach import queue

from .profile_env import make_profile_cfg


@pytest.fixture
def dcfg(cfg, tmp_path):
    c = make_profile_cfg(cfg, tmp_path)
    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", c.config_dir / "discovery.yaml")
    return c


def _company(session, cfg, name, score, raw=None):
    registry.add(session, cfg, [registry.Found(name=name, source="yc_oss",
                                               yc_page=f"https://yc.example/{name.lower()}")])
    cid = name.lower()
    session.add(CompanyTarget(company_id=cid, flag="speculative", eligibility="UNCERTAIN",
                              score=score, weights_version="t",
                              signals_json=json.dumps({"_raw_score": {"value": raw or score}})))
    session.flush()
    return cid


def _contact(session, cid, email, priority):
    c = Contact(name=email, email=email, company_id=cid, company_name=cid.title(),
                greet_as="Team", source="test", status="active", origin="auto", priority=priority)
    session.add(c)
    session.flush()
    return c


def test_queue_targets_threshold_cap_priority_and_one_per_company(dcfg, session):
    a = _company(session, dcfg, "Alfa", 90, raw=110)
    b = _company(session, dcfg, "Bravo", 80)
    c = _company(session, dcfg, "Charlie", 40)  # below threshold
    d = _company(session, dcfg, "Delta", 95)  # no contact
    _contact(session, a, "hello@alfa.example", 40)
    _contact(session, a, "priya@alfa.example", 10)  # preferred
    _contact(session, b, "jobs@bravo.example", 30)
    _contact(session, c, "hi@charlie.example", 30)
    dcfg.outreach.daily_cap = 10
    r = daily.queue_targets(session, dcfg, 55)
    emails = [x.split("-> ")[1].split(" ")[0] for x in r["queued"]]
    assert emails == ["priya@alfa.example", "jobs@bravo.example"]  # best first, one each
    assert d in r["no_contact"] and r["below_threshold"] == 1
    assert all(o.status == "QUEUED" for o in session.scalars(select(Outreach)))
    # Second pass: companies already contacted are skipped, nothing new.
    assert daily.queue_targets(session, dcfg, 55)["queued"] == []


def test_queue_respects_room_under_the_cap(dcfg, session):
    for n in ("Echo", "Fox", "Golf"):
        cid = _company(session, dcfg, n, 90)
        _contact(session, cid, f"jobs@{cid}.example", 30)
    dcfg.outreach.daily_cap = 2
    r = daily.queue_targets(session, dcfg, 55)
    assert r["room"] == 2 and len(r["queued"]) == 2
    assert daily.room(session, dcfg) == 0  # live outreach counts toward the day


def test_one_run_per_local_date_and_never_sends(dcfg, monkeypatch):
    calls = []
    from ia.discovery import run as discover_mod
    from ia.opportunities import scout

    monkeypatch.setattr(scout, "scout", lambda *a, **k: calls.append("scout") or
                        type("R", (), {"boards": []})())  # fmt: skip
    monkeypatch.setattr(discover_mod, "discover", lambda *a, **k: calls.append("discover") or
                        {"yc": {"sources": {}, "added": []}, "hn": {"status": "x"}})  # fmt: skip
    from ia.outreach import send

    monkeypatch.setattr(send, "approve_and_send", lambda *a, **k: pytest.fail("sent!"))
    r1 = daily.run(dcfg, gmail_ok=False, limit=0)
    assert r1["steps"]["sync"] == {"skipped": "Gmail not connected"}
    r2 = daily.run(dcfg, gmail_ok=False, limit=0)
    assert r2["already"] in ("ok", "partial") and calls == ["scout", "discover"]
    daily.run(dcfg, gmail_ok=False, limit=0, force=True)
    assert calls.count("scout") == 2
    from ia.core.db import session_scope

    with session_scope(dcfg) as s:
        assert len(s.scalars(select(DailyRun)).all()) == 1


def test_task_definitions(dcfg, tmp_path):
    ts = schedule.tasks(dcfg)
    assert [t.args for t in ts] == ["daily", "approvals poll"]
    x = schedule.task_xml(ts[1], tmp_path, tmp_path / "pythonw.exe", "PC\\Owner")
    assert "<StartWhenAvailable>true</StartWhenAvailable>" in x and "PT10M" in x
    assert "<Duration>PT12H0M</Duration>" in x and "T09:00:00" in x
    assert "InteractiveToken" in x and "-m ia approvals poll" in x
    assert queue.KINDS  # module import sanity


def test_hidden_and_cancelled_companies_are_not_queued(dcfg, session):
    from ia.core.models import DiscoveredCompany

    h = _company(session, dcfg, "Hotel", 99)
    _contact(session, h, "jobs@hotel.example", 30)
    session.get(DiscoveredCompany, h).hidden = True
    k = _company(session, dcfg, "Kilo", 99)
    who = _contact(session, k, "jobs@kilo.example", 30)
    o = queue.queue(session, dcfg, contact_id=who.id, kind="speculative", company_id=k)
    queue.cancel(session, o.id, "owner skip")
    dcfg.outreach.daily_cap = 10
    assert daily.queue_targets(session, dcfg, 55)["queued"] == []