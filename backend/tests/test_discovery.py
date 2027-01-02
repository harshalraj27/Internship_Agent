"""Phase 4 discovery (SYNTHETIC companies, mocked HTTP): buckets, yc-oss filters, registry,
CSV import, HN parsing, board-probe verification, mailto capture."""

from __future__ import annotations

import json
import shutil

import httpx
import pytest
import respx
import yaml
from sqlalchemy import select

from ia.core.config import REPO_ROOT
from ia.core.models import Company, DiscoveredCompany, HnPost
from ia.discovery import buckets, hn, importer, probe, registry, sitepages, yc
from ia.discovery import settings as dsettings
from ia.opportunities import companies, web

from .profile_env import make_profile_cfg


@pytest.fixture
def cfg(cfg, tmp_path):  # config/ under tmp_path: never the repo's
    c = make_profile_cfg(cfg, tmp_path)
    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", c.config_dir / "discovery.yaml")
    return c


def _settings(cfg):
    return dsettings.load(cfg)


def _yc(name, **kw):
    c = {"name": name, "slug": name.lower(), "website": f"https://{name.lower()}.example",
         "url": f"https://www.ycombinator.com/companies/{name.lower()}", "status": "Active",
         "team_size": 12, "tags": ["Developer Tools"], "industries": ["B2B"], "regions": [],
         "all_locations": "San Francisco, CA, USA", "batch": "Winter 2026", "isHiring": True,
         "one_liner": "Synthetic tools"}  # fmt: skip
    c.update(kw)
    return c


# ---------------------------------------------------------------- buckets
def test_buckets(cfg):
    st = _settings(cfg)
    assert buckets.bucket("Bengaluru, KA, India", [], st)[0] == buckets.INDIA
    assert buckets.bucket("SF", ["Remote", "Fully Remote"], st)[0] == buckets.REMOTE
    assert buckets.bucket("SF", ["Partly Remote"], st)[0] == buckets.ABROAD  # hybrid
    assert buckets.bucket("NYC", [], st)[0] == buckets.ABROAD
    b, why = buckets.bucket("Remote", [], st, extra_text="Remote (US only)")
    assert b == buckets.ABROAD and "us only" in why


# ---------------------------------------------------------------- yc-oss
def test_yc_filters(cfg):
    st = _settings(cfg)
    assert yc.keep(_yc("Okco"), st) is None
    assert yc.keep(_yc("Big", team_size=900), st).startswith("team size")
    assert yc.keep(_yc("Gone", status="Inactive"), st).startswith("status")
    assert yc.keep(_yc("Food", tags=["Food"], industries=["Consumer"]), st) == "tags"
    # "ai" must match as a word, not inside "retail"
    assert yc.keep(_yc("Shop", tags=["Retail"], industries=["Consumer"]), st) == "tags"


@respx.mock
def test_yc_discover_adds_once_and_unchanged_is_noop(cfg, session):
    st = _settings(cfg)
    data = [_yc("Alphaco", regions=["India"], all_locations="Bengaluru, KA, India", isHiring=False),
            _yc("Betaco", regions=["Remote"]), _yc("Food", tags=["Food"], industries=[])]
    respx.get(st["yc"]["all_url"]).mock(return_value=httpx.Response(200, json=data))
    with httpx.Client() as http:
        r = yc.discover(session, cfg, http, st, day="2026-12-09")
        assert sorted(r["added"]) == ["alphaco", "betaco"]
        assert yc.discover(session, cfg, http, st, day="2026-12-10")["sources"] == {
            "yc_all": "not due"}  # weekly
        r2 = yc.discover(session, cfg, http, st, day="2026-12-10", refresh_all=True)
    assert r2["sources"]["yc_all"] == "unchanged" and r2["added"] == []
    m = session.get(DiscoveredCompany, "alphaco")
    assert m.location_bucket == "INDIA" and m.yc_batch == "Winter 2026"
    assert session.get(Company, "betaco").origin == "discovered"
    # The owner's companies.yaml is never written; the discovered file is.
    assert not (cfg.config_dir / "companies.yaml").exists()
    file = yaml.safe_load(companies.discovered_path(cfg).read_text(encoding="utf-8"))
    assert {e["id"] for e in file["companies"]} == {"alphaco", "betaco"}


def test_owner_entry_wins_and_is_not_duplicated(cfg, session):
    _settings(cfg)
    (cfg.config_dir / "companies.yaml").write_text(yaml.safe_dump({"companies": [
        {"id": "alpha-owner", "name": "Alphaco", "mode": "speculative_only",
         "careers_url": "https://alphaco.example/careers"}]}), encoding="utf-8")  # fmt: skip
    companies.sync_db(session, companies.load(cfg))
    res = registry.add(session, cfg, [registry.Found(name="alphaco", source="yc_oss",
                                                     yc_page="https://yc.example/a")])  # fmt: skip
    assert res["known"] == ["alpha-owner"] and res["added"] == []
    assert session.get(DiscoveredCompany, "alpha-owner") is not None  # metadata only


def test_csv_import_skips_existing(cfg, session, tmp_path):
    st = _settings(cfg)
    p = tmp_path / "yc.csv"
    p.write_text(
        "company,batch,team_size,location,one_liner,website,yc_page,source\n"
        "Gammaco,Summer 2024,9,\"Pune, MH, India\",Synthetic,https://gamma.example,"
        "https://www.ycombinator.com/companies/gammaco,test\n"
        "Nopage,Summer 2024,9,Remote,Synthetic,,,test\n", encoding="utf-8")  # fmt: skip
    r1 = importer.import_csv(session, cfg, p, st)
    r2 = importer.import_csv(session, cfg, p, st)
    assert r1["added"] == ["gammaco"] and r2["added"] == [] and r2["known"] == ["gammaco"]
    assert any("Nopage" in s for s in r1["skipped"])
    assert session.get(DiscoveredCompany, "gammaco").yc_slug == "gammaco"


# ---------------------------------------------------------------- HN
def _comment(i, text):
    return {"id": i, "text": text, "created_at_i": 1796083200}


def test_hn_parse_and_relevance(cfg):
    st = _settings(cfg)
    text = "Deltaco | Backend Intern | Remote | https://delta.example<p>We hire interns."
    p = hn.parse_comment(_comment(1, text), st)
    assert p["company"] == "Deltaco" and p["intern"] and p["bucket"] == buckets.REMOTE
    assert p["url"] == "https://delta.example" and hn.relevant(p)
    q = hn.parse_comment(_comment(2, "Epsco | Senior SRE | Onsite NYC<p>10+ years"), st)
    assert hn.relevant(q)  # any company in the thread counts (2026-12-10)
    assert not hn.relevant(hn.parse_comment(_comment(4, "Is anyone hiring juniors?"), st))
    assert hn.parse_comment(_comment(3, ""), st) is None


def test_hn_discover_stores_posts_and_adds_relevant(cfg, session):
    st = _settings(cfg)
    items = {"children": [
        _comment(11, "Deltaco | Intern | Remote | https://delta.example<p>Interns welcome"),
        _comment(12, "Epsco | Staff Eng | Onsite NYC | https://epsco.example<p>Senior only"),
        _comment(13, "Who pays well?")]}  # fmt: skip
    with httpx.Client() as http:
        r = hn.discover(session, cfg, http, st, thread=(99, "2026-12"), items=items)
    assert r["added"] == ["deltaco", "epsco"]
    posts = session.scalars(select(HnPost)).all()
    assert len(posts) == 3
    assert session.get(HnPost, 11).company_id == "deltaco"


# ---------------------------------------------------------------- probe
def test_linked_boards_and_slugs():
    links = ["https://jobs.ashbyhq.com/zetaco", "https://boards.greenhouse.io/zeta",
             "/about", "https://jobs.lever.co/zeta-labs/abc"]  # fmt: skip
    assert probe.linked_boards(links) == [("ashby", "zetaco"), ("greenhouse", "zeta"),
                                          ("lever", "zeta-labs")]  # fmt: skip
    assert probe.slugs("Zeta Labs (YC W26)", "https://www.zetalabs.ai") == [
        "zetalabs", "zeta-labs", "zetalabsai"]  # fmt: skip


@respx.mock
def test_probe_follows_a_linked_keka_page_and_never_guesses_one(cfg):
    st = _settings(cfg)
    st["probe"]["kinds"] = ["keka"]
    portal = "367fa333-7734-4f0e-a727-5019b1d2acb3"
    page = respx.get("https://acme.keka.com/careers/").mock(return_value=httpx.Response(
        200, text=f"<script>fetch('/ats/documents/{portal}/careerportal/x.html')</script>"))
    respx.get(f"https://acme.keka.com/careers/api/embedjobs/default/active/{portal}").mock(
        return_value=httpx.Response(200, json=[]))
    links = ["https://acme.keka.com/careers/jobdetails/12"]
    with httpx.Client() as http:
        assert probe.probe("Acme", "https://acme.example", [], http, st)["tried"] == []
        got = probe.probe("Acme", "https://acme.example", links, http, st)["board"]
        assert (got["kind"], got["token"]) == ("keka", f"acme/{portal}")
        page.mock(return_value=httpx.Response(200, text="<html>newer page, no id</html>"))
        assert probe.probe("Acme", "https://acme.example", links, http, st)["board"] is None


@respx.mock
def test_probe_rejects_same_slug_other_company(cfg):
    st = _settings(cfg)
    st["probe"]["kinds"] = ["lever"]
    other = [{"id": "1", "text": "Intern", "descriptionPlain": "Join Unrelated Corp",
              "hostedUrl": "https://jobs.lever.co/thetaco/1", "categories": {}}]  # fmt: skip
    respx.get(url__regex=r"https://api\.lever\.co/.*").mock(
        return_value=httpx.Response(200, json=other))
    with httpx.Client() as http:
        r = probe.probe("Thetaco", "https://thetaco.example", [], http, st)
    assert r["board"] is None and r["unverified"]


@respx.mock
def test_probe_name_alone_is_not_enough_domain_is(cfg):
    st = _settings(cfg)
    st["probe"]["kinds"] = ["lever"]
    jobs = [{"id": "1", "text": "Intern", "descriptionPlain": "Kappaco is hiring an intern.",
             "hostedUrl": "https://jobs.lever.co/kappaco/1", "categories": {}}]  # fmt: skip
    route = respx.get(url__regex=r"https://api\.lever\.co/.*")
    route.mock(return_value=httpx.Response(200, json=jobs))
    with httpx.Client() as http:
        assert probe.probe("Kappaco", "https://kappaco.example", [], http, st)["board"] is None
        jobs[0]["descriptionPlain"] += " See www.kappaco.example/about."
        route.mock(return_value=httpx.Response(200, json=jobs))
        b = probe.probe("Kappaco", "https://kappaco.example", [], http, st)["board"]
    assert b and b["token"] == "kappaco"


# ---------------------------------------------------------------- pages
def test_mailtos_become_visible_text_and_same_site_links():
    page = web.Page("https://iota.example", "https://iota.example", 200, "Iota home", "Iota",
                    links=["mailto:founders@iota.example?subject=hi", "/careers",
                           "https://other.example/careers", "https://iota.example/blog"])
    page = sitepages.with_mailtos(page)
    assert page.text.endswith("Email links: founders@iota.example")
    assert sitepages.same_site_links("https://iota.example", page.links) == [
        "https://iota.example/careers"]


def test_fetch_page_collects_links():
    text, title, links = web._parse('<title>T</title><a href="mailto:a@b.example">x</a>')
    assert links == ["mailto:a@b.example"] and title == "T"
    assert json.dumps(links)


@respx.mock
def test_enrich_limit_and_no_daily_retry_of_failed_pages(cfg, session):
    from ia.discovery import enrich

    st = _settings(cfg)
    st["probe"]["enabled"] = False
    registry.add(session, cfg, [registry.Found(name=n, source="yc_oss",
                                               website=f"https://{n.lower()}.example",
                                               yc_page=f"https://yc.example/{n.lower()}")
                                for n in ("Lamco", "Muco")])  # fmt: skip
    route = respx.get(url__regex=r"https://.*\.example.*").mock(return_value=httpx.Response(404))
    with httpx.Client() as http:
        r1 = enrich.enrich(session, cfg, http, st, limit=1)
        assert r1["left"] == 1 and r1["pages"]["failed"]
        enrich.enrich(session, cfg, http, st, limit=5)
        n = route.call_count
        r3 = enrich.enrich(session, cfg, http, st, limit=5)
    assert route.call_count == n and "left" not in r3  # failed pages wait 30 days

@respx.mock
def test_enrich_reads_only_the_company_it_was_asked_for(cfg, session):
    from ia.discovery import enrich

    st = _settings(cfg)
    st["probe"]["enabled"] = False
    registry.add(session, cfg, [registry.Found(name=n, source="yc_oss",
                                               website=f"https://{n.lower()}.example")
                                for n in ("Lamco", "Muco")])  # fmt: skip
    respx.get(url__regex=r"https://.*\.example.*").mock(return_value=httpx.Response(404))
    with httpx.Client() as http:
        enrich.enrich(session, cfg, http, st, only=["muco"], limit=1)
    assert respx.calls and {x.request.url.host for x in respx.calls} == {"muco.example"}


def test_a_board_link_we_cannot_scan_is_skipped(cfg, session):
    registry.add(session, cfg, [registry.Found(name="Muco", source="yc_oss",
                                               website="https://muco.example")])  # fmt: skip
    assert not registry.set_board(cfg, "muco", "ashby", "Muco%20AI")
    assert registry.set_board(cfg, "muco", "ashby", "muco")


def test_rank_abroad_lower_never_dropped_with_reason(cfg, session):
    from ia.core.models import CompanyPage, CompanyTarget, utcnow
    from ia.opportunities import targets

    _settings(cfg)
    registry.add(session, cfg, [
        registry.Found(name="Nuco", source="yc_oss", yc_page="https://yc.example/nuco",
                       yc_batch="Winter 2026", team_size=30, location_bucket="INDIA"),
        registry.Found(name="Xico", source="yc_oss", yc_page="https://yc.example/xico",
                       yc_batch="Winter 2016", team_size=30, location_bucket="ABROAD_ONSITE"),
    ])  # fmt: skip
    for cid in ("nuco", "xico"):  # same page text: only the discovery points differ
        session.add(CompanyPage(company_id=cid, url=f"https://yc.example/{cid}", kind="product",
                                status="approved", text="Python APIs. We hire interns.",
                                content_hash=cid, fetched_at=utcnow()))  # fmt: skip
    session.flush()
    targets.compute(session, cfg)
    n, x = session.get(CompanyTarget, "nuco"), session.get(CompanyTarget, "xico")
    assert n.score is not None and x.score is not None and n.score > x.score
    assert x.eligibility == "UNCERTAIN" and "work authorization" in x.eligibility_reason
    items = {i["name"] for i in json.loads(n.signals_json)["_discovery"]["items"]}
    assert items == {"location", "yc_batch", "intern"}
    assert "YC directory" in json.loads(n.signals_json)["_size_stage"]["note"]

# ---------------------------------------------------------------- contact proposals
YC_TEXT = """Omco
Active Founders
Priya Sharma
Founder/CEO
Background in ML.
Arjun Rao
Co-Founder & CTO
Jobs"""


def _omco(session, cfg, pages):
    from ia.core.models import CompanyPage, utcnow

    registry.add(session, cfg, [registry.Found(name="Omco", source="yc_oss",
                                               website="https://omco.example",
                                               yc_page="https://www.ycombinator.com/companies/omco")])
    for url, text in pages.items():
        session.add(CompanyPage(company_id="omco", url=url, kind="product", status="generic",
                                text=text, content_hash=url, fetched_at=utcnow()))  # fmt: skip
    session.flush()


def test_founders_parsed_from_yc_page():
    from ia.discovery import contacts_auto as ca

    assert ca.founders(YC_TEXT) == [("Priya Sharma", "Founder/CEO"),
                                    ("Arjun Rao", "Co-Founder & CTO")]  # fmt: skip


def test_contacts_verbatim_own_domain_excluded_and_named(cfg, session):
    from ia.core.models import Contact, ContactEvidence
    from ia.discovery import contacts_auto as ca

    st = _settings(cfg)
    _omco(session, cfg, {
        "https://www.ycombinator.com/companies/omco": YC_TEXT,
        "https://omco.example/contact": "Write to priya@omco.example or careers@omco.example. "
            "Support: support@omco.example. Me: someone@gmail.example. "
            "Also jobs [at] omco [dot] example.\n\nEmail links: press@omco.example",
    })  # fmt: skip
    r = ca.propose(session, cfg, "omco", st)
    assert sorted(r["added"]) == ["careers@omco.example", "priya@omco.example"]
    assert r["named"] == ["Arjun Rao"]  # Priya already has an address
    priya = session.scalar(select(Contact).where(Contact.email == "priya@omco.example"))
    assert priya.name == "Priya Sharma" and priya.greet_as == "Priya" and priya.priority == 10
    careers = session.scalar(select(Contact).where(Contact.email == "careers@omco.example"))
    assert careers.greet_as == "Omco team" and careers.origin == "auto"
    ev = session.scalar(select(ContactEvidence).where(ContactEvidence.contact_id == careers.id))
    assert "careers@omco.example" in ev.quote and ev.url.endswith("/contact")
    arjun = session.scalar(select(Contact).where(Contact.name == "Arjun Rao"))
    assert arjun.email is None and arjun.status == "proposed"  # not sendable
    assert any("support@" in s for s in r["skipped"]) and any("gmail" in s for s in r["skipped"])
    assert ca.propose(session, cfg, "omco", st)["added"] == []  # idempotent


def test_sample_people_are_not_contacts(cfg, session):
    from ia.core.models import Contact
    from ia.discovery import contacts_auto as ca

    st = _settings(cfg)
    _omco(session, cfg, {
        "https://omco.example/": "Assign jane.doe@omco.example\n\nRemind joe.bloggs@omco.example",
        "https://omco.example/form": "Send a message\n\nJane Smith\n\njane@omco.example",
    })  # fmt: skip
    r = ca.propose(session, cfg, "omco", st)
    assert r["added"] == ["jane@omco.example"]  # kept, but never auto-queued:
    jane = session.scalar(select(Contact).where(Contact.email == "jane@omco.example"))
    assert ca.low_reason(session, jane, st) == "mentions 'jane smith'"


def test_press_only_as_last_resort(cfg, session):
    from ia.discovery import contacts_auto as ca

    st = _settings(cfg)
    _omco(session, cfg, {"https://omco.example/": "Get in touch: press@omco.example"})
    r = ca.propose(session, cfg, "omco", st)
    assert r["added"] == ["press@omco.example"]
    from ia.core.models import Contact

    row = session.scalar(select(Contact).where(Contact.email == "press@omco.example"))
    assert row.priority == 90