"""Board fetch + normalize (mocked HTTP) and companies.yaml validation / DB sync.

Board payloads here are SYNTHETIC: minimal JSON in each ATS's public shape."""

from __future__ import annotations

import gzip
import json

import httpx
import pytest
import respx
from sqlalchemy import select

from ia.core.models import AuditLog, BoardFetch, Company
from ia.opportunities import boards, companies, web

GH = {
    "jobs": [
        {
            "id": 101,
            "title": "Software Engineering Intern",
            "location": {"name": "Bengaluru, India"},
            "absolute_url": "https://example.test/gh/101",
            "content": "&lt;p&gt;Build things in &lt;strong&gt;Python&lt;/strong&gt;.&lt;/p&gt;"
            "&lt;ul&gt;&lt;li&gt;Go&lt;/li&gt;&lt;/ul&gt;",
            "offices": [{"name": "Bengaluru"}],
        },
        {
            "id": 102,
            "title": "Senior Backend Engineer",
            "location": {"name": "Pune, India"},
            "absolute_url": "https://example.test/gh/102",
            "content": "",
        },
        {
            "id": 103,
            "title": "Sales Engineer",
            "location": {"name": "Mumbai"},
            "absolute_url": "https://example.test/gh/103",
            "content": "",
        },
    ]
}
LEVER = [
    {
        "id": "abc",
        "text": "Machine Learning Intern",
        "categories": {"location": "Remote", "commitment": "Internship"},
        "hostedUrl": "https://example.test/lever/abc",
        "descriptionPlain": "About the role.",
        "lists": [{"text": "Requirements", "content": "<li>PyTorch</li><li>SQL</li>"}],
        "additionalPlain": "Equal opportunity.",
    }
]
ASHBY = {
    "jobs": [
        {
            "id": "j1",
            "title": "Backend Engineer",
            "location": "Bengaluru",
            "secondaryLocations": [{"location": "Remote"}],
            "employmentType": "FullTime",
            "jobUrl": "https://example.test/ashby/j1",
            "descriptionPlain": "Distributed systems.",
        },
        {"id": "j2", "title": "Hidden", "location": "X", "isListed": False},
    ]
}


@respx.mock
def test_greenhouse_normalize_unescapes_html_and_summarizes():
    respx.get(boards.URLS["greenhouse"].format(token="acme")).mock(
        return_value=httpx.Response(200, json=GH)
    )
    with web.client() as c:
        res = boards.fetch("greenhouse", "acme", c)
    assert res.status == "ok" and len(res.postings) == 3
    p = res.postings[0]
    assert p.text == "Build things in Python.\n\n- Go"
    assert p.intern and p.india and p.family == "sde"
    s = boards.summarize(res.postings)
    assert s["total"] == 3 and s["india"] == 3
    assert s["relevant_ft_india"] == 1  # backend yes, sales engineer no, intern not FT
    assert s["interns"][0]["title"] == "Software Engineering Intern"


KEKA = "acme/367fa333-7734-4f0e-a727-5019b1d2acb3"


@respx.mock
def test_keka_is_read_from_its_careers_path_only(tmp_path):
    route = respx.get("https://acme.keka.com/careers/api/embedjobs/default/active/"
                      "367fa333-7734-4f0e-a727-5019b1d2acb3").mock(
        return_value=httpx.Response(200, json=[{
            "id": 7, "title": "Backend Intern", "description": "<p>Python</p>",
            "jobLocations": [{"name": "Bengaluru", "countryName": "India"}, {"name": "Remote"}],
            "publishedOn": "2026-12-24T09:15:00.183Z"}]))  # fmt: skip
    with httpx.Client() as c:
        res = boards.fetch("keka", KEKA, c)
    [p] = res.postings
    assert res.status == "ok" and route.called
    assert (p.external_id, p.title, p.location, p.extra_locations, p.text) == (
        "acme/7", "Backend Intern", "Bengaluru, India", ["Remote"], "Python")
    assert p.india and p.intern and p.url == "https://acme.keka.com/careers/jobdetails/7"
    assert str(p.posted_on) == "2026-12-24"
    path, _ = boards.snapshot(res.raw, tmp_path, "keka", KEKA, boards.utcnow())
    assert boards.load_snapshot(path, "keka") == res.postings  # a stored copy still has the links


def test_keka_token_needs_company_and_portal():
    companies.Ats(kind="keka", token=KEKA)
    for bad in ("acme", "acme/x", "evil.com/367fa333-7734-4f0e-a727-5019b1d2acb3"):
        with pytest.raises(ValueError, match="keka token"):
            companies.Ats(kind="keka", token=bad)


@respx.mock
def test_lever_and_ashby_normalize():
    respx.get(boards.URLS["lever"].format(token="acme")).mock(
        return_value=httpx.Response(200, json=LEVER)
    )
    respx.get(boards.URLS["ashby"].format(token="acme")).mock(
        return_value=httpx.Response(200, json=ASHBY)
    )
    with web.client() as c:
        lv = boards.fetch("lever", "acme", c)
        ab = boards.fetch("ashby", "acme", c)
    (p,) = lv.postings
    assert p.intern and p.family == "ml" and not p.india
    assert "- PyTorch" in p.text and "Equal opportunity." in p.text
    assert [x.external_id for x in ab.postings] == ["j1"]  # unlisted job dropped
    assert ab.postings[0].all_locations == "Bengaluru | Remote"


@respx.mock
def test_http_error_and_record_snapshot(session, cfg):
    respx.get(boards.URLS["greenhouse"].format(token="gone")).mock(return_value=httpx.Response(404))
    respx.get(boards.URLS["greenhouse"].format(token="acme")).mock(
        return_value=httpx.Response(200, json=GH)
    )
    session.add(Company(id="acme", name="Acme", mode="auto", entry_json="{}", entry_hash="x"))
    session.flush()
    with web.client() as c:
        bad = boards.fetch("greenhouse", "gone", c)
        good = boards.fetch("greenhouse", "acme", c)
    assert bad.status == "http_error" and bad.http_status == 404
    boards_dir = cfg.raw_dir / "boards"
    row = boards.record(session, "acme", good, boards_dir)
    boards.record(session, "acme", bad, boards_dir)
    session.flush()
    assert row.snapshot_path and json.loads(gzip.decompress(open(row.snapshot_path, "rb").read()))
    assert [p.external_id for p in boards.load_snapshot(row.snapshot_path, "greenhouse")] == [
        "101", "102", "103",
    ]  # fmt: skip
    rows = session.scalars(select(BoardFetch).order_by(BoardFetch.id)).all()
    assert [r.status for r in rows] == ["ok", "http_error"]
    assert rows[1].snapshot_path is None and rows[1].summary_json is None


# ------------------------------------------------------------------------ companies.yaml

YAML = """
companies:
  - id: acme
    name: Acme
    ats: {kind: greenhouse, token: acme}
  - id: beta
    name: Beta
    careers_url: https://beta.example.test/careers
    mode: speculative_only
"""


def test_companies_load_validate_and_sync(session, cfg, tmp_path):
    path = tmp_path / "companies.yaml"  # never the owner's config/
    path.write_text(YAML, encoding="utf-8")
    entries = companies.load(cfg, path)
    assert [c.id for c in entries] == ["acme", "beta"]
    assert companies.sync_db(session, entries)["added"] == ["acme", "beta"]
    session.flush()
    assert companies.sync_db(session, entries)["unchanged"] == ["acme", "beta"]
    changed = [entries[0].model_copy(update={"mode": "ignore"})]
    rep = companies.sync_db(session, changed)
    assert rep["changed"] == ["acme"] and rep["removed"] == ["beta"]
    session.flush()
    assert session.get(Company, "beta").removed_at is not None
    actions = session.scalars(select(AuditLog.action).where(AuditLog.entity_type == "company"))
    assert sorted(actions) == sorted(
        ["company_add", "company_add", "company_change", "company_remove"]
    )


@pytest.mark.parametrize(
    ("entry", "msg"),
    [
        ({"id": "x", "name": "X", "careers_url": "https://x.test"}, "mode auto needs an ats"),
        ({"id": "x", "name": "X", "mode": "speculative_only"}, "ats board or a careers_url"),
        ({"id": "X_1", "name": "X", "ats": {"kind": "lever", "token": "x"}}, "kebab-case"),
        (
            {"id": "x", "name": "X", "careers_url": "http://x.test", "mode": "speculative_only"},
            "https://",
        ),
        ({"id": "x", "name": "X", "ats": {"kind": "workday", "token": "x"}}, "kind"),
    ],
)
def test_company_entry_validation(entry, msg):
    with pytest.raises(ValueError, match=msg):
        companies.CompanyEntry.model_validate(entry)


def test_duplicate_board_rejected():
    with pytest.raises(ValueError, match="listed twice"):
        companies.CompaniesFile.model_validate(
            {
                "companies": [
                    {"id": "a", "name": "A", "ats": {"kind": "lever", "token": "Same"}},
                    {"id": "b", "name": "B", "ats": {"kind": "lever", "token": "same"}},
                ]
            }
        )
