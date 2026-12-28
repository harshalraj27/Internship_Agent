"""Domain fit and the 2026-12-10 gate changes (SYNTHETIC companies; phase4/ fixtures are
owner-approved real layouts with placeholder names)."""

from __future__ import annotations

import json
import shutil

import httpx
import pytest
import yaml
from pydantic import ValidationError

from ia.core.ai.schemas import CompanyDomainBatchInput, CompanyDomainInput
from ia.core.config import REPO_ROOT
from ia.core.db import session_scope
from ia.core.models import (
    Company,
    CompanyPage,
    CompanyTarget,
    Contact,
    ContactEvidence,
    utcnow,
)
from ia.discovery import contacts_auto as ca
from ia.discovery import daily, domains, fit, registry
from ia.discovery import settings as dsettings

from .profile_env import make_profile_cfg

FIXTURES = REPO_ROOT / "backend" / "tests" / "fixtures" / "phase4"
SPEC = yaml.safe_load((REPO_ROOT / "config" / "scoring.yaml").read_text(encoding="utf-8"))[
    "speculative"]["domain_fit"]  # fmt: skip


@pytest.fixture
def dcfg(cfg, tmp_path):
    c = make_profile_cfg(cfg, tmp_path)
    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", c.config_dir / "discovery.yaml")
    c.outreach.daily_cap = 10
    return c


def company(session, cfg, name, skills=("python",), domain=None, site=None):
    cid = name.lower()
    registry.add(session, cfg, [registry.Found(
        name=name, source="yc_oss", website=site or f"https://{cid}.example",
        yc_page=f"https://www.ycombinator.com/companies/{cid}",
        one_liner=f"{name} makes agents that answer support tickets with an LLM.")])  # fmt: skip
    sig = {"_raw_score": {"value": 90}, "skill_overlap": {"value": 1, "matched": list(skills),
                                                          "note": "x"}}  # fmt: skip
    if domain:
        sig["_domain"] = {"value": domain, "target": domain in SPEC["target_domains"]}
    session.add(CompanyTarget(company_id=cid, flag="speculative", eligibility="UNCERTAIN",
                              score=90, weights_version="t", signals_json=json.dumps(sig)))
    session.flush()
    return cid


def page(session, cid, url, text):
    session.add(CompanyPage(company_id=cid, url=url, kind="product", status="generic", text=text,
                            content_hash=url, fetched_at=utcnow()))  # fmt: skip
    session.flush()


def contact(session, cid, email, url="https://x.example", quote=None):
    local = email.split("@")[0]
    c = Contact(name=f"{cid} ({local}@)", email=email, company_id=cid, company_name=cid,
                greet_as="Team", source="test", status="active", origin="auto", priority=40)
    session.add(c)
    session.flush()
    session.add(ContactEvidence(contact_id=c.id, source_kind="page", url=url,
                                quote=quote or email, fetched_at=utcnow()))  # fmt: skip
    session.flush()
    return c


# ---------------------------------------------------------------- owner-approved fixtures


def test_founders_block_gives_two_names_and_nothing_sendable(dcfg, session):
    cid = company(session, dcfg, "SureBright")
    page(session, cid, f"https://www.ycombinator.com/companies/{cid}",
         (FIXTURES / "yc_founders_block.txt").read_text(encoding="utf-8"))  # fmt: skip
    r = ca.propose(session, dcfg, cid, dsettings.load(dcfg))
    assert r["named"] == ["Person One", "Person Two"] and r["added"] == []
    rows = session.query(Contact).filter_by(company_id=cid).all()
    assert [(c.status, c.email) for c in rows] == [("proposed", None)] * 2


def test_footer_inbox_is_one_shared_contact_never_auto_queued(dcfg, session):
    cid = company(session, dcfg, "Imt", site="https://imt.care")
    page(session, cid, "https://imt.care/",
         (FIXTURES / "site_footer_inbox.txt").read_text(encoding="utf-8"))  # fmt: skip
    st = dsettings.load(dcfg)
    r = ca.propose(session, dcfg, cid, st)
    assert r["added"] == ["team@imt.care"] and r["named"] == []
    c = session.query(Contact).filter_by(company_id=cid).one()
    quote = session.query(ContactEvidence).filter_by(contact_id=c.id).one().quote
    assert "Send us an email" in quote and c.greet_as == "Imt team"
    assert c.priority == 95 and "mentions 'customer'" in c.relevance_note  # "Customer Connect"
    assert daily.best_contact(session, dcfg, cid, st) is None


# ---------------------------------------------------------------- context and inbox rules


def test_fraud_terms_also_match_the_page_address(dcfg, session):
    st = dsettings.load(dcfg)
    cid = company(session, dcfg, "Mash")
    bad = contact(session, cid, "jobs@mash.example",
                  url="https://mash.example/company/fraudulent-recruitment",
                  quote="unsure if a message is legitimate, reach us at jobs@mash.example .")
    assert ca.low_reason(session, bad, st) == "page address mentions 'fraud*'"
    assert ca.off_topic("someone impersonating us? write a@b.co", st) == "impersonat*"
    assert ca.off_topic("Careers: a@b.co", st) is None


def test_mixed_shared_inboxes_are_excluded_but_people_are_not(dcfg, session):
    st = dsettings.load(dcfg)
    cid = company(session, dcfg, "Mix")
    for local in ("help-events", "billing-support", "customer.care", "partner_support"):
        c = contact(session, cid, f"{local}@mix.example")
        assert ca.low_reason(session, c, st) == f"excluded inbox ({local}@)"
    person = contact(session, cid, "dev.patel@mix.example")  # dev@ alone is excluded
    assert [c.id for c in daily.good_contacts(session, dcfg, cid, st)] == [person.id]
    page(session, cid, "https://mix.example/about", "Write to order-support@mix.example")
    assert "order-support@mix.example: excluded (order-support@)" in ca.propose(
        session, dcfg, cid, st)["skipped"]


def test_generic_inboxes_are_low_unless_on_a_careers_page(dcfg, session):
    st = dsettings.load(dcfg)
    cid = company(session, dcfg, "Gen")
    plus = contact(session, cid, "support+yc@gen.example")
    assert ca.low_reason(session, plus, st) == "excluded inbox (support@)"
    for local in ("contactus", "contact", "info", "hello"):
        c = contact(session, cid, f"{local}@gen.example")
        assert ca.low_reason(session, c, st) == f"generic inbox ({local}@)"
    page(session, cid, "https://gen.example/careers", "Write to hello@gen.example to apply")
    good = daily.good_contacts(session, dcfg, cid, st)
    assert [c.email for c in good] == ["hello@gen.example"]
    assert ca.is_careers_url("https://jobs.x.example/") and ca.is_careers_url("https://x.io/join")
    assert not ca.is_careers_url("https://x.io/company/fraudulent-recruitment")


# ---------------------------------------------------------------- the skill gate


def test_skill_gate_two_skills_or_one_with_domain_or_careers_page(dcfg, session):
    st = dsettings.load(dcfg)
    for name, skills, dom in (
        ("Two", ("python", "llm"), "other"), ("Dom", ("llm",), "agents_llm"),
        ("Career", ("llm",), "other"), ("One", ("llm",), "other"),
        ("Unknown", ("llm",), None), ("Zero", (), "agents_llm"),
    ):  # fmt: skip
        cid = company(session, dcfg, name, skills, dom)
        contact(session, cid, f"jobs@{cid}.example")
    page(session, "career", "https://career.example/careers", "Apply: jobs@career.example")
    r = daily.queue_targets(session, dcfg, 55, min_skills=2, settings=st, dry_run=True)
    assert {c["company"]: c["gate"] for c in r["candidates"]} == {
        "two": "2 skills", "dom": "1+ skill and target domain agents_llm",
        "career": "1+ skill and a careers-page address"}  # fmt: skip
    assert r["no_skill_match"] == 1
    assert sorted(x.split(":")[0] for x in r["one_skill_only"]) == ["one", "unknown"]


def test_on_site_abroad_is_never_queued_or_searched_by_itself(dcfg, session):
    """Decision 039. It stays in the lists, and the owner can still queue it by hand."""
    st = dsettings.load(dcfg)
    for name, bucket in (("Here", "INDIA"), ("Far", "ABROAD_ONSITE")):
        for suffix in ("", "2"):  # "2": no address known yet
            t = session.get(CompanyTarget, company(session, dcfg, name + suffix, ("python", "llm")))
            t.signals_json = json.dumps({**json.loads(t.signals_json), "_discovery": {"items": [
                {"name": "location", "value": 0, "note": bucket}]}})  # fmt: skip
        contact(session, name.lower(), f"jobs@{name.lower()}.example")
    r = daily.queue_targets(session, dcfg, 55, min_skills=2, settings=st, dry_run=True)
    assert [c["company"] for c in r["candidates"]] == ["here"] and r["abroad_onsite"] == 2
    todo = fit.without_contact(session, dcfg, st, threshold=55, min_skills=2)
    assert [c.id for _, c in todo] == ["here2"]


# ---------------------------------------------------------------- domain classification


def _reply(answer):
    """A fake provider: answer(company) -> (domain, quote) for each company in the request."""
    sent = []

    def handler(req):
        body = json.loads(req.content)
        sent.append(req.content.decode())
        user = body["messages"][1]["content"].split("\n")[1]
        res = [dict(zip(("id", "domain", "quote"), (c["id"], *answer(c)), strict=True))
               for c in json.loads(user)["companies"]]  # fmt: skip
        content = json.dumps({"results": res})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    return httpx.Client(transport=httpx.MockTransport(handler)), sent

def _provider(cfg, monkeypatch):
    from ia.core.config import ProviderConfig

    monkeypatch.setenv("GROQ_API_KEY", "k")
    cfg.free_api.providers = [ProviderConfig(name="t", base_url="https://ai.test", model="m",
                                             key_env="GROQ_API_KEY", requests_per_minute=60000)]


def test_classified_once_per_text_without_contacts(dcfg, session, monkeypatch):
    _provider(dcfg, monkeypatch)
    cid = company(session, dcfg, "Acme")
    page(session, cid, "https://www.ycombinator.com/companies/acme",
         (FIXTURES / "yc_founders_block.txt").read_text(encoding="utf-8"))  # fmt: skip
    page(session, cid, "https://acme.example/", "Reach Person One at p1@acme.example or "
         "+91 98765 43210.\n\nEmail links: p1@acme.example")  # fmt: skip
    session.commit()
    client, sent = _reply(lambda c: ("agents_llm", "agents that answer support tickets"))
    assert domains.classify_due(dcfg, SPEC, client=client)["classified"] == 1
    assert domains.classify_due(dcfg, SPEC, client=client)["classified"] == 0 and len(sent) == 1
    for private in ("p1@acme", "98765", "Person One", "Person Two"):
        assert private not in sent[0]
    with session_scope(dcfg) as s:
        sig = domains.signal(s, s.get(Company, cid), SPEC)
        assert sig["value"] == "agents_llm" and sig["target"]
        s.query(CompanyPage).filter_by(url="https://acme.example/").one().text = "New home page."
    with session_scope(dcfg) as s:
        assert domains.due(s, SPEC) == [cid]  # changed text -> classified again


def test_bad_answers_are_refused_and_the_run_is_capped(dcfg, session, monkeypatch):
    _provider(dcfg, monkeypatch)
    for n in ("Aa", "Bb", "Cc"):
        company(session, dcfg, n)
    session.commit()
    client, sent = _reply(lambda c: ("made_up_domain", "not in the text at all"))
    r = domains.classify_due(dcfg, SPEC, limit=2, client=client)
    assert (r["classified"], r["failed"], len(sent)) == (0, 2, 2)  # one request, one retry
    assert "max 2 companies" in r["stopped"]
    dcfg.free_api.providers[0].requests_per_day = 2  # already used today
    r = domains.classify_due(dcfg, SPEC, client=client)
    assert r["failed"] == 0 and "no free-API budget" in r["stopped"] and len(sent) == 2


def test_one_request_classifies_many_and_one_bad_answer_costs_one(dcfg, session, monkeypatch):
    _provider(dcfg, monkeypatch)
    for n in ("Aa", "Bb", "Cc", "Dd", "Ee"):
        company(session, dcfg, n)
    session.commit()
    quote = " makes agents that answer support tickets"
    # Cc's quote is another company's text: refused for Cc only.
    client, sent = _reply(lambda c: ("agents_llm", ("Aa" if c["company"] == "Cc"
                                                    else c["company"]) + quote))  # fmt: skip
    r = domains.classify_due(dcfg, {**SPEC, "batch_size": 5}, client=client)
    assert (r["classified"], r["failed"], r["left"], len(sent)) == (4, 1, 1, 2)
    with session_scope(dcfg) as s:
        assert domains.due(s, SPEC) == ["cc"]


def test_providers_take_turns(dcfg, session, monkeypatch):
    _provider(dcfg, monkeypatch)
    p = dcfg.free_api.providers[0]
    dcfg.free_api.providers = [p, p.model_copy(update={"name": "u", "model": "m2"})]
    for n in ("Aa", "Bb", "Cc", "Dd"):
        company(session, dcfg, n)
    session.commit()
    client, sent = _reply(lambda c: ("other", c["text"][:20]))
    domains.classify_due(dcfg, {**SPEC, "batch_size": 1}, client=client)
    assert [json.loads(x)["model"] for x in sent] == ["m", "m2", "m", "m2"]


def test_batch_input_refuses_addresses():
    with pytest.raises(ValidationError):
        CompanyDomainBatchInput.model_validate({
            "companies": [{"id": "1", "company": "A", "text": "write to a@b.co please, thanks"}],
            "domains": {"a": "b", "c": "d"}})  # fmt: skip


def test_equal_fit_prefers_india_and_remote_over_abroad(session, dcfg):
    for name, bucket in (("Aab", "ABROAD_ONSITE"), ("Rem", "REMOTE_FRIENDLY"), ("Ind", "INDIA"),
                         ("Fit", "ABROAD_ONSITE")):  # fmt: skip
        skills = ("python", "llm") if name == "Fit" else ("python",)
        t = session.get(CompanyTarget, company(session, dcfg, name, skills, "agents_llm"))
        sig = json.loads(t.signals_json)
        sig["_discovery"] = {"items": [{"name": "location", "value": 0, "note": bucket}]}
        t.signals_json = json.dumps(sig)
    session.flush()
    assert fit.order(session) == ["fit", "ind", "rem", "aab"]  # better fit still comes first


def test_named_personal_address_greets_that_person(dcfg, session):
    st = dsettings.load(dcfg)
    cid = company(session, dcfg, "Evi")
    for email, who in (("charles@evi.example", "Charles Winter"), ("evi@evi.example", "Evi"),
                       ("hello@evi.example", "Hello"), ("ops@evi.example", "Sam Lee")):  # fmt: skip
        contact(session, cid, email, quote=f"{who} (public GitHub profile email: {email})")
    ca.recheck_context(session, st)
    got = {c.email.split("@")[0]: c.greet_as for c in session.query(Contact)}
    assert got == {"charles": "Charles", "evi": "Team", "hello": "Team", "ops": "Team"}

def test_input_model_refuses_addresses_and_extra_fields():
    ok = {"company": "A", "text": "x" * 30, "domains": {"a": "b", "c": "d"}}
    CompanyDomainInput.model_validate(ok)
    for bad in ({**ok, "text": "write to a@b.co please, thank you"}, {**ok, "owner": "me"}):
        with pytest.raises(ValidationError):
            CompanyDomainInput.model_validate(bad)
