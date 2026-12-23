"""The daily run must not hold SQLite's single write lock while it waits for the network
(decision 030, finding 6). SYNTHETIC companies, mocked HTTP, temporary database.

`Net` answers every request and, while the code waits, tries to take the write lock from a
second connection, as an approval on the dashboard would."""

from __future__ import annotations

import json
import sqlite3

import httpx
import pytest
import yaml
from sqlalchemy import func, select

from ia.core.ai import free_api
from ia.core.db import session_scope
from ia.core.models import (
    AiCall,
    BoardFetch,
    Company,
    CompanyPage,
    DiscoveredCompany,
    DiscoveryFetch,
    EligibilityResult,
    HnPost,
    Opportunity,
)
from ia.discovery import contact_sources, daily, enrich, registry
from ia.discovery import settings as dsettings
from ia.opportunities import boards, scout

from .conftest import JD_001
from .test_daily import dcfg  # noqa: F401  (fixture)
from .test_free_api import GOOD, chat

YC = "https://www.ycombinator.com/companies"
COMPANIES = """companies:
  - {id: acme, name: Acme, ats: {kind: greenhouse, token: acme},
     public_pages: [{url: "https://acme.example/eng", kind: engineering},
                    {url: "https://acme.example/blog", kind: engineering}]}
  - {id: beta, name: Beta, ats: {kind: greenhouse, token: beta}}
"""


def job(jid):
    return {"id": jid, "title": f"Software Engineering Intern, Team {jid}",
            "location": {"name": "Bengaluru"},
            "absolute_url": f"https://jobs.example/{jid}",
            "content": JD_001}  # fmt: skip


def html(body, status=200):
    return httpx.Response(status, text=f"<html><body>{body}</body></html>",
                          headers={"content-type": "text/html"})  # fmt: skip


class Crash(Exception):
    """The process died."""


class Net:
    def __init__(self, cfg):
        self.db, self.seen, self.locked, self.crash_on = cfg.db_path, [], [], None

    def __call__(self, req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        self.seen.append(url)
        con = sqlite3.connect(self.db, timeout=0, isolation_level=None)
        try:
            con.execute("BEGIN IMMEDIATE")
            con.execute("ROLLBACK")
        except sqlite3.OperationalError:
            self.locked.append(url)
        finally:
            con.close()
        if self.crash_on and self.crash_on in url:
            raise Crash(url)
        return self.answer(req.url.host, req.url.path, url)

    def answer(self, host, path, url):
        if host == "groq.test":
            return chat(json.dumps(GOOD))
        for i, token in enumerate(("acme", "beta")):
            if url == boards.URLS["greenhouse"].format(token=token):
                return httpx.Response(200, json={"jobs": [job(10 * i + 1), job(10 * i + 2)]})
        if url == boards.URLS["lever"].format(token="nuco-jobs"):
            return httpx.Response(200, json=[])
        if host == "acme.example":
            return html("Acme builds search.")
        if host == "yc.test":
            return httpx.Response(200, json=[yc("Nuco"), yc("Xico")])
        if path == "/api/v1/search_by_date":
            return httpx.Response(200, json={"hits": [
                {"title": "Ask HN: Who is hiring? (December 2026)", "objectID": "99"}]})
        if path == "/api/v1/items/99":
            return httpx.Response(200, json={"children": [{
                "id": 7, "created_at_i": 1796000000,
                "text": "Hncorp | Engineer | Remote<p>https://hncorp.example"}]})
        if host.startswith("fund"):
            name = host.split(".")[0].title()
            if path == "/companies":
                return html("<a href='/companies/one'>x</a><a href='/companies/two'>y</a>")
            co = f"{name}{path.rsplit('/', 1)[-1]}"
            return httpx.Response(200, headers={"content-type": "text/html"}, text=(
                f"<title>{co} | Fund</title><a href='https://{co.lower()}.example'>w</a>"))
        if host == "www.ycombinator.com":
            return html(f"{path.rsplit('/', 1)[-1].title()} makes tools.")
        if host == "api.github.com":
            if path.endswith("/public_members"):
                return httpx.Response(200, json=[{"login": "dev1"}])
            if path.startswith("/users/"):
                return httpx.Response(200, json={"login": "dev1", "name": "Dev One",
                                                 "email": "dev@nuco.example"})  # fmt: skip
            return httpx.Response(404, json={})
        if host in ("nuco.example", "xico.example"):
            name = host.split(".")[0].title()
            board = "<a href='https://jobs.lever.co/nuco-jobs'>j</a>" if name == "Nuco" else ""
            return html(f"{name} <a href='/careers'>c</a><a href='/contact'>k</a>{board}"
                        f" github.com/{name.lower()} jobs@{host}")  # fmt: skip
        return httpx.Response(404)

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self), follow_redirects=True)


def yc(name):
    return {"name": name, "slug": name.lower(), "website": f"https://{name.lower()}.example",
            "url": f"{YC}/{name.lower()}", "status": "Active", "team_size": 12,
            "tags": ["Developer Tools"], "industries": ["B2B"], "regions": [],
            "all_locations": "Bengaluru, India", "batch": "Winter 2026", "isHiring": True,
            "one_liner": "Synthetic tools"}  # fmt: skip


@pytest.fixture
def lcfg(dcfg, monkeypatch):  # noqa: F811
    (dcfg.config_dir / "companies.yaml").write_text(COMPANIES, encoding="utf-8")
    p = dcfg.config_dir / "discovery.yaml"
    st = yaml.safe_load(p.read_text(encoding="utf-8"))
    st["yc"]["all_url"] = "https://yc.test/all.json"
    st["extra_sources"] = [
        {"name": n, "label": n, "list_url": f"https://{n}.test/companies", "pause_s": 0,
         "link": "/companies/[a-z]+", "title_drop": ["fund"]} for n in ("funda", "fundb")]
    p.write_text(yaml.safe_dump(st), encoding="utf-8")
    monkeypatch.setenv("GITHUB_TOKEN", "synthetic")
    monkeypatch.setenv("IA_NO_AUTOSTART", "1")
    return dcfg


def count(s, model):
    return s.scalar(select(func.count()).select_from(model))


def add_nuco(cfg):
    with session_scope(cfg) as s:
        registry.add(s, cfg, [registry.Found(name="Nuco", source="yc_oss", yc_slug="nuco",
                                             website="https://nuco.example",
                                             yc_page=f"{YC}/nuco")])  # fmt: skip


def test_the_whole_daily_run_never_waits_for_the_network_with_the_lock(lcfg):
    net = Net(lcfg)
    with net.client() as http:
        r = daily.run(lcfg, gmail_ok=False, http=http)
    assert r["errors"] == []
    assert net.locked == []
    for part in ("greenhouse", "acme.example/blog", "yc.test", "items/99", "fundb.test/companies/",
                 "nuco.example/careers", "xico.example", "lever.co", "api.github.com"):
        assert any(part in u for u in net.seen), part  # every kind of request was covered
    with session_scope(lcfg) as s:
        assert count(s, Opportunity) == count(s, EligibilityResult) == 4
        # the two configured boards, and the two seeded ones discovery added in the same run
        boards = sorted(s.scalars(select(BoardFetch.company_id)))
        assert len(boards) == len(set(boards)) == 4 and {"amazon", "oracle"} <= set(boards)
        assert count(s, HnPost) == 1
        assert s.get(DiscoveredCompany, "nuco").probe_json


def test_scout_ai_calls_do_not_hold_the_lock(lcfg, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gk")
    monkeypatch.setattr(free_api.time, "sleep", lambda _: None)
    net = Net(lcfg)
    with net.client() as http, session_scope(lcfg) as s:
        scout.scout(s, lcfg, http=http, client=http)
    ai = [u for u in net.seen if "groq.test" in u]
    assert len(ai) == 4 and net.locked == []
    with session_scope(lcfg) as s:
        assert s.scalar(select(func.count()).select_from(AiCall).where(
            AiCall.status == "ok", AiCall.provider == "groq")) == 4  # fmt: skip


def test_scout_crash_keeps_finished_boards_and_the_next_run_completes(lcfg):
    net = Net(lcfg)
    net.crash_on = "boards/beta/"
    with net.client() as http, pytest.raises(Crash), session_scope(lcfg) as s:
        scout.scout(s, lcfg, http=http)
    with session_scope(lcfg) as s:  # acme's board is stored whole: the fetch and its jobs
        assert s.scalars(select(BoardFetch.company_id)).all() == ["acme"]
        assert count(s, Opportunity) == 2 and count(s, EligibilityResult) == 0
    net.crash_on = None
    with net.client() as http, session_scope(lcfg) as s:
        rep = scout.scout(s, lcfg, http=http)
    assert rep.upserts == {"same_source": 2, "new": 2} and rep.closed == []
    with session_scope(lcfg) as s:
        assert count(s, Opportunity) == count(s, EligibilityResult) == 4


@pytest.mark.parametrize("where", ["nuco.example/contact", "lever.co"])
def test_enrich_crash_leaves_the_company_to_be_tried_again(lcfg, where):
    add_nuco(lcfg)
    st = dsettings.load(lcfg)
    net = Net(lcfg)
    net.crash_on = where
    with net.client() as http, pytest.raises(Crash), session_scope(lcfg) as s:
        enrich.enrich(s, lcfg, http, st)
    with session_scope(lcfg) as s:  # only the complete YC page is kept; no "tried" marker
        assert s.scalars(select(CompanyPage.url)).all() == [f"{YC}/nuco"]
        assert count(s, DiscoveryFetch) == 0
        assert s.get(DiscoveredCompany, "nuco").probe_json is None
    net.crash_on = None
    with net.client() as http, session_scope(lcfg) as s:
        r = enrich.enrich(s, lcfg, http, st)
    # The board is still found through the link on the company's own site.
    assert r["boards"] == ["nuco: lever:nuco-jobs (linked from the company site)"]
    with session_scope(lcfg) as s:
        assert count(s, CompanyPage) == 4 and count(s, DiscoveryFetch) == 1
        assert json.loads(s.get(Company, "nuco").entry_json)["ats"]["token"] == "nuco-jobs"


def test_deepen_crash_leaves_the_company_to_be_tried_again(lcfg):
    add_nuco(lcfg)
    st = dsettings.load(lcfg)
    net = Net(lcfg)
    net.crash_on = "api.github.com"
    with net.client() as http, pytest.raises(Crash), session_scope(lcfg) as s:
        contact_sources.deepen_top(s, lcfg, st, http, ["nuco"])
    assert net.locked == []
    with session_scope(lcfg) as s:
        assert count(s, DiscoveryFetch) == 0
    net.crash_on = None
    with net.client() as http, session_scope(lcfg) as s:
        assert contact_sources.deepen_top(s, lcfg, st, http, ["nuco"])["companies"] == ["nuco"]
    assert net.locked == []
