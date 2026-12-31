"""Founders from an IIT, India-first reading, and the order they give (decision 039).
SYNTHETIC pages; nothing is fetched."""

from __future__ import annotations

import json

import httpx
import respx

from ia.core.models import CompanyPage, CompanyTarget
from ia.discovery import daily, fit, iit

YC = "https://www.ycombinator.com/companies/acme"
SITE = "https://acme.example/about"


def test_only_founder_text_counts():
    got = iit.find(YC, "Active Founders\nAsha Rao\nFounder\nB.Tech, IIT Roorkee (2013).")
    assert got["value"] == "IIT Roorkee" and "Asha Rao Founder B.Tech, IIT Roorkee" in got["quote"]
    assert got["url"] == YC
    assert iit.find(YC, "Our average candidate is an IIT grad.\nActive Founders\nJo Doe") is None
    assert iit.find(YC, "Our average candidate is an IIT grad.") is None
    assert iit.find(SITE, "Asha Rao\nCo-founder & CEO\nB.Tech & M.Tech, IIT Roorkee")["value"] == (
        "IIT Roorkee")
    assert iit.find(SITE, "Founded by IIT Delhi alumni")["value"] == "IIT"
    for text in ("Ravi, Founder's Office. An IIT Kharagpur alum.",
                 "Direct founder mentorship. Team from Amazon and IIT Roorkee.",
                 "Engineers from IIIT Hyderabad and IIT Bombay",
                 "Co-founder Asha. Visit us: 8th Floor, IIT Bombay Research Park"):
        assert iit.find(SITE, text) is None, text


def test_roorkee_wins_over_another_iit():
    text = "Active Founders\nA B\nFounder\nIIT Delhi\nC D\nFounder\nIIT, Roorkee"
    assert iit.find(YC, text)["value"] == "IIT Roorkee"


def _target(session, cid, skills, *, domain=True, founder=None):
    from ia.core.models import Company

    session.add(Company(id=cid, name=cid.title(), mode="speculative_only", origin="discovered",
                        entry_json="{}", entry_hash=cid))  # fmt: skip
    session.flush()
    sig = {"skill_overlap": {"matched": skills, "note": "x"},
           "_domain": {"value": "agents_llm", "target": domain}}
    if founder:
        sig["_iit"] = {"value": founder, "quote": "Founder, " + founder, "url": YC}
    t = CompanyTarget(company_id=cid, flag="speculative", eligibility="UNCERTAIN", score=70,
                      signals_json=json.dumps(sig), weights_version="t")  # fmt: skip
    session.add(t)
    session.flush()
    return t


def test_roorkee_first_and_another_iit_breaks_ties(session):
    _target(session, "a-best", ["python", "llm", "rag"])
    _target(session, "b-iit", ["python"], founder="IIT")
    _target(session, "c-plain", ["python"])
    roorkee = _target(session, "d-roorkee", [], domain=False, founder=iit.ROORKEE)
    _target(session, "e-tie", ["python", "llm", "rag"], founder="IIT")
    assert fit.order(session) == ["d-roorkee", "e-tie", "a-best", "b-iit", "c-plain"]
    assert daily.reasons(roorkee).startswith('IIT Roorkee founder: "Founder, IIT Roorkee" (https')


def test_the_scout_stores_the_founder_without_changing_the_score(cfg, session):
    from ia.discovery import registry
    from ia.opportunities import targets

    from .test_discovery import _settings

    _settings(cfg)
    registry.add(session, cfg, [registry.Found(name=n, source="yc_oss", location_bucket="INDIA",
                                               yc_page=f"https://www.ycombinator.com/companies/{n}")
                                for n in ("Nuco", "Xico")])  # fmt: skip
    for cid, school in (("nuco", "IIT Roorkee"), ("xico", "Some College")):
        session.add(CompanyPage(company_id=cid, kind="product", status="approved",
                                content_hash=cid, url=f"https://www.ycombinator.com/companies/{cid}",
                                text=f"Python APIs.\nActive Founders\nA B\nFounder\n{school}"))
    session.flush()
    targets.compute(session, cfg)
    a, b = session.get(CompanyTarget, "nuco"), session.get(CompanyTarget, "xico")
    assert fit.signals(a)["_iit"]["value"] == iit.ROORKEE and "_iit" not in fit.signals(b)
    assert a.score == b.score


@respx.mock
def test_indian_companies_are_read_first(cfg, session):
    from ia.discovery import enrich, registry

    from .test_discovery import _settings

    st = _settings(cfg)
    st["probe"]["enabled"] = False
    registry.add(session, cfg, [
        registry.Found(name=n, source="yc_oss", website=f"https://{n.lower()}.example",
                       location_bucket=b)
        for n, b in (("Aabroad", "ABROAD_ONSITE"), ("Bremote", "REMOTE_FRIENDLY"),
                     ("Zindia", "INDIA"))])  # fmt: skip
    seen = []
    respx.get(url__regex=r"https://.*\.example.*").mock(
        side_effect=lambda r: seen.append(r.url.host) or httpx.Response(404))
    with httpx.Client() as http:
        enrich.enrich(session, cfg, http, st, limit=2)
    assert list(dict.fromkeys(seen)) == ["zindia.example", "bremote.example"]


def test_contacts_are_looked_for_in_india_first_and_only_where_pages_exist(cfg, session):
    from ia.discovery import contacts_auto, registry

    from .test_discovery import _settings

    st = _settings(cfg)
    registry.add(session, cfg, [
        registry.Found(name=n, source="yc_oss", website=f"https://{n.lower()}.example",
                       location_bucket=b)
        for n, b in (("Aremote", "REMOTE_FRIENDLY"), ("Munread", "INDIA"),
                     ("Zindia", "INDIA"))])  # fmt: skip
    for cid in ("aremote", "zindia"):
        session.add(CompanyPage(company_id=cid, kind="product", status="approved",
                                content_hash=cid, url=f"https://{cid}.example/",
                                text=f"Write to founders@{cid}.example"))
    session.flush()
    r = contacts_auto.propose_due(session, cfg, st, None, limit=1)
    assert r["added"] == ["zindia: founders@zindia.example"]
