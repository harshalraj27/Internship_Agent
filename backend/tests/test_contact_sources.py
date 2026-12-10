"""Deeper contact search, fit-first order and the "Needs a contact" list (SYNTHETIC)."""

from __future__ import annotations

import html
import json
import shutil

import httpx
import pytest
import respx

from ia.core.config import REPO_ROOT
from ia.core.models import Company, CompanyTarget, Contact, DiscoveredCompany
from ia.discovery import contact_sources as cs
from ia.discovery import daily, fit, needs_contact, rank, registry
from ia.discovery import settings as dsettings
from ia.outreach import batch_mail

from .profile_env import make_profile_cfg

YC = "https://www.ycombinator.com/companies/acme"


@pytest.fixture
def dcfg(cfg, tmp_path, monkeypatch):
    c = make_profile_cfg(cfg, tmp_path)
    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", c.config_dir / "discovery.yaml")
    c.outreach.daily_cap = 10
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setenv("IA_OWNER_ADDRESS", "owner@test.example")
    return c


def company(session, cfg, name, skills=("python", "llm"), target=True, score=90, hiring=False):
    cid = name.lower()
    registry.add(session, cfg, [registry.Found(
        name=name, source="yc_oss", website=f"https://{cid}.example", one_liner=f"{name} builds",
        yc_page=f"https://www.ycombinator.com/companies/{cid}", is_hiring=hiring)])  # fmt: skip
    sig = {"_raw_score": {"value": score}, "skill_overlap": {"value": 1, "note": "x",
                                                             "matched": list(skills)},
           "_domain": {"value": "dev_tools" if target else "other", "target": target}}  # fmt: skip
    session.add(CompanyTarget(company_id=cid, flag="speculative", eligibility="UNCERTAIN",
                              score=score, weights_version="t", signals_json=json.dumps(sig)))
    session.flush()
    return cid


def contact(session, cid, email, priority):
    session.add(Contact(name=email, email=email, company_id=cid, company_name=cid, greet_as="T",
                        source="t", status="active", origin="owner", priority=priority))
    session.flush()


def yc_page():
    data = {"props": {"company": {
        "github_url": "https://github.com/acmeorg", "twitter_url": "https://x.com/acme",
        "linkedin_url": "javascript:alert(1)",
        "founders": [
            {"full_name": "Priya Sharma", "title": "CEO", "is_active": True,
             "linkedin_url": "https://linkedin.com/in/priya", "twitter_url": "",
             "founder_bio": "See https://priyasharma.dev for more"},
            {"full_name": "Old Founder", "title": "x", "is_active": False}]}}}  # fmt: skip
    return f'<html><div data-page="{html.escape(json.dumps(data))}"></div>Acme</html>'


def test_yc_links_keeps_active_founders_and_only_web_links():
    r = cs.yc_links(yc_page())
    assert [f["name"] for f in r["founders"]] == ["Priya Sharma"]
    assert r["founders"][0]["links"] == {"linkedin": "https://linkedin.com/in/priya"}
    assert r["company"] == {"github": "https://github.com/acmeorg", "x": "https://x.com/acme"}
    assert cs.yc_links("<html>no data</html>")["founders"] == []


def test_personal_sites_need_the_founders_name_in_the_host():
    urls = ["https://priyasharma.dev", "https://random.dev/priya-sharma", "https://x.com/priya",
            "https://acme.example/priyasharma", "https://linkedin.com/in/priyasharma"]  # fmt: skip
    assert cs.personal_sites(urls, ["Priya Sharma"], "acme.example") == ["https://priyasharma.dev"]
    assert cs.never_fetch("https://www.linkedin.com/in/x")


@respx.mock
def test_deepen_verbatim_own_domain_only_and_never_fetches_linkedin_or_x(dcfg, session):
    cid = company(session, dcfg, "Acme")
    ht = {"content-type": "text/html"}
    respx.get(YC).mock(return_value=httpx.Response(200, text=yc_page(), headers=ht))
    respx.get("https://acme.example").mock(return_value=httpx.Response(200, headers=ht, text=(
        "<html>Acme <a href='/about'>About</a><a href='https://x.com/acme'>X</a></html>")))
    respx.get("https://acme.example/about").mock(
        return_value=httpx.Response(200, headers=ht, text="<html>Acme team</html>"))
    respx.get("https://priyasharma.dev").mock(return_value=httpx.Response(
        200, headers=ht, text="<html>me@priyasharma.dev or priya@acme.example</html>"))
    gh = "https://api.github.com"
    respx.get(f"{gh}/users/acmeorg").mock(return_value=httpx.Response(
        200, json={"type": "Organization", "login": "acmeorg", "email": None}))
    respx.get(f"{gh}/orgs/acmeorg/public_members").mock(return_value=httpx.Response(200, json=[]))
    respx.get(url__startswith=f"{gh}/orgs/acmeorg/repos").mock(return_value=httpx.Response(
        200, json=[{"name": "core", "stargazers_count": 5, "fork": False}]))
    respx.get(f"{gh}/repos/acmeorg/core/contents/SECURITY.md").mock(return_value=httpx.Response(
        200, text="Report to security@acme.example"))
    respx.get(f"{gh}/repos/acmeorg/core/contents/CONTRIBUTING.md").mock(
        return_value=httpx.Response(200, text="Join us: write to founders@acme.example"))
    respx.get(url__startswith=f"{gh}/repos/").mock(return_value=httpx.Response(404))
    st = dsettings.load(dcfg)
    with httpx.Client() as http:
        r = cs.deepen(session, dcfg, cid, st, http)
    assert sorted(r["added"]) == ["founders@acme.example", "priya@acme.example"]
    assert "security@acme.example: excluded (security@)" in r["skipped"]
    info = json.loads(session.get(DiscoveredCompany, cid).links_json)
    assert info["elsewhere"] == [{"email": "me@priyasharma.dev", "url": "https://priyasharma.dev"}]
    assert info["founders"][0]["links"]["website"] == "https://priyasharma.dev"
    hosts = {c.request.url.host for c in respx.calls}
    assert not any("linkedin" in h or h == "x.com" for h in hosts)


def test_order_is_fit_then_contact_then_hiring_signals(dcfg, session):
    other = company(session, dcfg, "Other", target=False, score=100)
    low_fit = company(session, dcfg, "Onlyone", skills=("llm",), score=99)  # 1 skill + domain
    inbox = company(session, dcfg, "Inbox", score=95)
    founder = company(session, dcfg, "Founder", score=60)
    for cid, pri in ((other, 10), (low_fit, 10), (inbox, 60), (founder, 10)):
        contact(session, cid, f"a@{cid}.example", pri)
    r = daily.queue_targets(session, dcfg, 55, min_skills=2, settings=dsettings.load(dcfg),
                            dry_run=True)  # fmt: skip
    assert [c["company"] for c in r["candidates"]] == ["founder", "inbox", "onlyone", "other"]
    assert fit.order(session)[0] == "inbox"  # no contact known to the order: raw score decides


def test_cutoff_spares_target_domains_only(dcfg, session):
    st = dsettings.load(dcfg)
    for name, target, skills in (("Low", True, ("llm",)), ("Noskill", True, ()),
                                 ("Lowother", False, ("llm", "python"))):  # fmt: skip
        cid = company(session, dcfg, name, skills=skills, target=target, score=20)
        contact(session, cid, f"a@{cid}.example", 10)
    company(session, dcfg, "Lonely", score=20)
    r = daily.queue_targets(session, dcfg, 55, min_skills=2, settings=st, dry_run=True)
    assert [c["company"] for c in r["candidates"]] == ["low"]
    assert r["below_threshold"] == 1 and r["no_skill_match"] == 1
    assert [x["company"] for x in needs_contact.top(session, dcfg, st)] == ["lonely"]


def test_hiring_is_a_small_bonus_never_a_gate(dcfg, session):
    cfg = {"hiring_points": 2}
    yes = session.get(DiscoveredCompany, company(session, dcfg, "Yes", hiring=True))
    no = session.get(DiscoveredCompany, company(session, dcfg, "No"))
    assert [p["value"] for p in rank.points(session, yes, cfg, 2026)] == [2.0]
    assert rank.points(session, no, cfg, 2026) == []
    registry.add(session, dcfg, [registry.Found(name="Yes", source="yc_oss", is_hiring=False,
                                                yc_page="https://yc.example/yes")])  # fmt: skip
    assert yes.is_hiring is False  # YC's flag is current, not sticky


def test_needs_contact_list_and_email(dcfg, session):
    st = dsettings.load(dcfg)
    cid = company(session, dcfg, "Acme")
    company(session, dcfg, "Noskill", skills=())
    has = company(session, dcfg, "Has")
    contact(session, has, "a@has.example", 10)
    session.get(DiscoveredCompany, cid).links_json = json.dumps({
        "founders": [{"name": "Priya Sharma", "title": "CEO",
                      "links": {"x": "https://x.com/p", "linkedin": "javascript:x"}}],
        "company": {"github": "https://github.com/acmeorg"}, "elsewhere": []})  # fmt: skip
    items = needs_contact.top(session, dcfg, st)
    assert [x["company"] for x in items] == ["acme"]
    assert [ln["label"] for ln in items[0]["links"]] == ["YC", "Website", "GitHub"]
    assert items[0]["founders"][0]["links"] == [{"label": "X", "url": "https://x.com/p"}]
    sent = []

    class Box:
        def send_message(self, raw, thread_id=None):
            sent.append(raw.decode())
            return {"id": "m"}

    assert batch_mail.notify(session, dcfg, Box(), None, []) is None
    assert batch_mail.notify(session, dcfg, Box(), None, items) == "m"
    assert "[Needs a contact] 1 company" in sent[0] and "Priya Sharma (CEO)" in sent[0]
    assert "X-IA-Approval: status" in sent[0]
    session.get(Company, cid)
