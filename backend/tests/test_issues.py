"""Open issues in target startups' public code (decision 039). SYNTHETIC GitHub answers."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
import respx

from ia.core.models import DiscoveredCompany
from ia.discovery import issues
from ia.opportunities import scoring
from ia.profile import github

from .test_domains import company, dcfg  # noqa: F401  (fixture)

NOW = datetime(2026, 12, 29, tzinfo=UTC)
API = "https://api.github.com"


def repo(name, language="Python", pushed="2026-12-20T00:00:00Z", **kw):
    return {"full_name": name, "language": language, "pushed_at": pushed, "fork": False,
            "archived": False, "stargazers_count": 7, **kw}  # fmt: skip


def issue(name, n, labels=(), by="NONE", body=None):
    return {"repository_url": f"{API}/repos/{name}", "title": f"Issue {n}", "body": body,
            "number": n, "html_url": f"https://github.com/{name}/issues/{n}",
            "labels": [{"name": x} for x in labels], "comments": 0,
            "created_at": "2026-12-01T00:00:00Z", "author_association": by}  # fmt: skip


@pytest.fixture
def acme(session, dcfg, monkeypatch):  # noqa: F811
    monkeypatch.setattr(scoring, "load_profile",
                        lambda s, c: SimpleNamespace(skills={"python", "c++", "llm"}))
    cid = company(session, dcfg, "Acme", ("python", "llm"), "agents_llm")
    session.get(DiscoveredCompany, cid).links_json = json.dumps(
        {"company": {"github": "https://github.com/acme-labs"}})
    session.flush()
    return dcfg


def run(session, cfg, **kw):
    with httpx.Client() as http:
        return list(issues.find(session, cfg, http, now=NOW, pause=0, **kw))


@respx.mock
def test_newcomer_labels_first_then_maintainers_in_known_languages(session, acme):
    respx.get(url__startswith=f"{API}/orgs/acme-labs/repos").mock(return_value=httpx.Response(
        200, json=[repo("acme-labs/core"), repo("acme-labs/web", "TypeScript"),
                   repo("acme-labs/old", pushed="2025-01-01T00:00:00Z"),
                   repo("acme-labs/copy", fork=True)]))  # fmt: skip
    asked = []

    def search(req):
        asked.append(req.url.params["q"])
        if "label:" in asked[-1]:
            return httpx.Response(200, json={"items": [
                issue("acme-labs/web", 1, ["good first issue"]),
                issue("acme-labs/old", 2, ["good first issue"]),
                issue("acme-labs/copy", 3, ["good first issue"]),
                issue("acme-labs/core", 4, ["bug", "Good First Issue"])]})
        return httpx.Response(200, json={"items": [
            issue("acme-labs/core", 4, by="MEMBER"), issue("acme-labs/core", 5, by="NONE"),
            issue("acme-labs/core", 6, by="MEMBER"), issue("acme-labs/core", 7, by="OWNER"),
            issue("acme-labs/core", 8, by="OWNER")]})

    respx.get(url__startswith=f"{API}/search/issues").mock(side_effect=search)
    got = run(session, acme)
    assert [(i.url[-1], i.why) for i in got] == [
        ("4", "Good First Issue"), ("6", "opened by a maintainer"), ("7", "opened by a maintainer")]
    assert got[0].contact == "not emailed yet" and got[0].language == "Python"
    assert all("no:assignee -linked:pr" in q and "org:acme-labs" in q for q in asked)
    assert "created:>=2026-09-30" in asked[1]


@respx.mock
def test_another_organisation_is_never_shown_as_the_companys(session, acme):
    m = session.get(DiscoveredCompany, "acme")
    m.links_json = json.dumps({"company": {"github": "https://github.com/some-library"}})
    session.flush()
    org = respx.get(f"{API}/orgs/some-library").mock(
        return_value=httpx.Response(200, json={"blog": "https://library.example"}))
    assert run(session, acme) == [] and org.called  # and no search was made
    org.mock(return_value=httpx.Response(404))
    assert run(session, acme) == []
    org.mock(return_value=httpx.Response(200, json={"blog": "https://www.acme.example/"}))
    respx.get(url__startswith=f"{API}/orgs/some-library/repos").mock(
        return_value=httpx.Response(200, json=[]))
    assert run(session, acme) == []


@respx.mock
@pytest.mark.parametrize("header", [{"x-ratelimit-remaining": "0"}, {"retry-after": "60"}])
def test_a_rate_limit_stops_it_with_a_message(session, acme, header):
    respx.get(url__startswith=API).mock(return_value=httpx.Response(403, headers=header))
    with pytest.raises(github.RateLimited, match="rate limit"):
        run(session, acme)


@pytest.mark.parametrize("body, taken", [
    ("I have a working draft of this and will open it as a draft PR for discussion.", True),
    ("I'd like to work on this if the approach sounds right.", True),
    ("Happy to help. I can open a pull request for either.", True),
    ("I'd like to pick this one up. Tests to follow.", True),
    ("I'd like to take this. I'll compare both accounts first.", True),
    ("I'd love to take on step 4 or any part of it!", True),
    ("I am keen to give this a shot if that is OK.", True),
    ("I'm also happy to take a stab at this.", True),
    ("I'll take a look at the logs.", False),
    ("I'm not working on this, so it's open for anyone to pick up.", False),
    ("I can test a fix on two machines.", False),
    ("The draft PR template is out of date.", False),
    (None, False),
])  # fmt: skip
def test_an_issue_its_author_is_fixing_is_not_offered(body, taken):
    assert bool(issues._CLAIMED.search(body or "")) is taken


@respx.mock
def test_an_issue_somebody_claimed_in_a_recent_comment_is_not_offered(session, acme):
    respx.get(url__startswith=f"{API}/orgs/acme-labs/repos").mock(
        return_value=httpx.Response(200, json=[repo("acme-labs/core")]))
    rows = [{**issue("acme-labs/core", n, ["help wanted"]), "comments": c}
            for n, c in ((1, 2), (2, 1), (3, 0))]
    respx.get(url__startswith=f"{API}/search/issues").mock(
        return_value=httpx.Response(200, json={"items": rows}))

    def comments(req):
        assert req.url.params["since"] == "2026-09-30T00:00:00Z"  # an old claim has lapsed
        text = ["Thanks!", "I'd like to take this."] if "/1/" in req.url.path else [None]
        return httpx.Response(200, json=[{"body": t} for t in text])

    read = respx.get(url__regex=rf"{API}/repos/acme-labs/core/issues/\d/comments").mock(
        side_effect=comments)
    assert [i.url[-1] for i in run(session, acme)] == ["2", "3"]
    assert {c.request.url.path.split("/")[-2] for c in read.calls} == {"1", "2"}  # none for 3
