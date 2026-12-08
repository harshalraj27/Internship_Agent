"""Company flags (posting open / speculative), mode override, signal breakdown, pages.

Companies, JDs and pages here are SYNTHETIC."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from sqlalchemy import select

from ia.core.ai.base import Backend
from ia.core.models import Company, CompanyPage, CompanyTarget
from ia.opportunities import boards, pages, profiles, scout, targets, web

from .profile_env import make_profile_cfg
from .test_scout import _claims

COMPANIES = """companies:
  - id: acme
    name: Acme
    ats: {kind: greenhouse, token: acme}
  - id: beta
    name: Beta
    ats: {kind: lever, token: beta}
  - id: gamma
    name: Gamma
    ats: {kind: ashby, token: gamma}
    mode: speculative_only
    size: "2,500"
    stage: public
  - id: delta
    name: Delta
    careers_url: https://delta.example.test/careers
    mode: speculative_only
    size: "about 120"
    stage: Series B
    public_pages:
      - {url: "https://delta.example.test/eng", kind: engineering}
  - id: skipme
    name: Skipme
    ats: {kind: greenhouse, token: skipme}
    mode: ignore
"""
JD_OK = (  # SYNTHETIC
    "Software engineering intern in Bengaluru, India. You will write Python and SQL. "
    "Open to students graduating in 2028."
)
JD_FT = "SYNTHETIC backend role. We use Python, Golang and Kubernetes. Docker is a plus."
PAGE = (
    "<html><head><title>Delta Engineering</title></head><body><p>Delta builds search in "
    "Bengaluru with Python and PyTorch.</p></body></html>"
)


@pytest.fixture
def tcfg(cfg, tmp_path):
    c = make_profile_cfg(cfg, tmp_path)
    (c.config_dir / "companies.yaml").write_text(COMPANIES, encoding="utf-8")
    return c


def gh(jid, title, loc, content=""):
    return {"id": jid, "title": title, "location": {"name": loc},
            "absolute_url": f"https://acme.test/{jid}", "content": content}  # fmt: skip


def mock_all(mock):
    mock.get(boards.URLS["greenhouse"].format(token="acme")).mock(
        return_value=httpx.Response(
            200,
            json={
                "jobs": [
                    gh(1, "Software Engineering Intern", "Bengaluru, India", JD_OK),
                    gh(2, "Senior Backend Engineer", "Bengaluru, India", JD_FT),
                    gh(3, "Account Executive", "Mumbai, India"),
                ]
            },
        )  # fmt: skip
    )
    mock.get(boards.URLS["lever"].format(token="beta")).mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "b1",
                    "text": "Software Engineer Intern",
                    "hostedUrl": "https://beta.test/b1",
                    "categories": {"location": "Seattle", "commitment": "Intern"},
                    "descriptionPlain": "SYNTHETIC. Must be authorized to work in the "
                    "United States.",
                }
            ],
        )  # fmt: skip
    )
    mock.get("https://delta.example.test/eng").mock(
        return_value=httpx.Response(200, text=PAGE, headers={"content-type": "text/html"})
    )


def run(session, tcfg):
    with respx.mock(assert_all_called=False) as mock:
        mock_all(mock)
        return scout.scout(session, tcfg, backends=(Backend.RULES,))


def target(session, cid) -> CompanyTarget:
    return session.get(CompanyTarget, cid)


def test_flags_are_computed_and_mode_overrides(session, tcfg):
    rep = run(session, tcfg)
    assert rep.targets == {"posting_open": 1, "speculative": 3, "ignored": 1}
    assert target(session, "acme").flag == "posting_open"  # eligible India intern
    assert target(session, "beta").flag == "speculative"  # only intern is INELIGIBLE (US auth)
    assert target(session, "gamma").flag == "speculative"  # mode speculative_only
    assert target(session, "skipme").flag == "ignored" and target(session, "skipme").score is None
    assert all(target(session, c).eligibility == "UNCERTAIN" for c in ("beta", "gamma", "delta"))
    assert rep.pages == {"stored": ["delta https://delta.example.test/eng"], "failed": []}


def test_signal_breakdown_and_renormalization(session, tcfg):
    _claims(session)  # owner skills: python, fastapi, sql
    run(session, tcfg)
    acme = json.loads(target(session, "acme").signals_json)
    assert acme["ft_roles_india"]["value"] == 0.1  # 1 role / saturation 10
    assert acme["india_presence"]["value"] == 1.0
    assert acme["intern_history"]["value"] == 1.0
    assert acme["skill_overlap"]["found"] == ["docker", "go", "kubernetes", "python"]
    assert acme["skill_overlap"]["matched"] == ["python"]
    assert "_size_stage" not in acme  # no size/stage data: no adjustment
    assert abs(sum(v["share"] for k, v in acme.items() if not k.startswith("_")) - 1) < 0.01

    gamma = json.loads(target(session, "gamma").signals_json)  # speculative_only: no board
    assert set(k for k in gamma if not k.startswith("_")) == set()
    assert gamma["_size_stage"]["value"] == 0.0  # public, 2,500: neither startup nor large
    assert target(session, "gamma").score is None  # an adjustment alone is not a score

    delta = json.loads(target(session, "delta").signals_json)  # from the approved page only
    assert delta["india_presence"]["value"] == 1.0
    assert delta["skill_overlap"]["matched"] == ["python"]
    assert delta["_size_stage"] == {
        "value": 8.0,
        "note": "startup (120 employees, stage series_b; owner)",
    }
    base = targets.score({k: v for k, v in delta.items() if not k.startswith("_")},
                         {"ft_roles_india": 35, "india_presence": 25, "skill_overlap": 15,
                          "intern_history": 15})  # fmt: skip
    assert target(session, "delta").score == min(100.0, base + 8)


ADJ = {
    "startup_employees": [20, 500],
    "startup_stages": ["seed", "series_a", "series_b", "series_c"],
    "startup_points": 8,
    "large_employees_over": 5000,
    "large_points": -4,
}


@pytest.mark.parametrize(
    ("employees", "stage", "points"),
    [
        (120, "series_b", 8),
        (120, None, 8),  # unknown stage passes
        (None, "seed", 8),
        (None, "public", 0),
        (900, "series_c", 0),  # stage fits, size doesn't
        (12, "seed", 0),
        (20, None, 8),  # inclusive bounds
        (500, None, 8),
        (5000, "public", 0),
        (5001, "public", -4),
        (80000, None, -4),
    ],
)
def test_size_stage_adjustment(employees, stage, points):
    ss = profiles.SizeStage(employees, stage, "owner")
    assert profiles.adjustment(ss, ADJ)[0] == points
    assert profiles.adjustment(None, ADJ) is None


@pytest.mark.parametrize(
    ("text", "stage"),
    [("Series B", "series_b"), ("series-e", "series_d_plus"), ("Seed", "seed"),
     ("Public (NASDAQ)", "public"), ("pre-seed", "pre_seed"), ("unknown", None)],
)  # fmt: skip
def test_normalize_stage(text, stage):
    assert profiles.normalize_stage(text) == stage


WIKI = (  # SYNTHETIC page
    "<html><head><title>Acme - Wikipedia</title></head><body><table>"
    "<tr><th>Number of employees</th><td>6,200 (2025)</td></tr>"
    "<tr><th>Traded as</th><td>NYSE: ACME</td></tr></table>"
    "<p>In 2021 Acme raised a Series B round.</p></body></html>"
)


@respx.mock
def test_profile_proposal_is_quote_checked_then_auto_accepted(session, tcfg):
    run(session, tcfg)
    respx.get("https://wiki.test/Acme").mock(
        return_value=httpx.Response(200, text=WIKI, headers={"content-type": "text/html"})
    )
    url = "https://wiki.test/Acme"
    with web.client() as http:
        with pytest.raises(profiles.ProfileError, match="not found verbatim"):
            profiles.propose(session, http, "acme", employees=6200, employees_url=url,
                             employees_quote="Number of employees 9,999")  # fmt: skip
        with pytest.raises(profiles.ProfileError, match="does not appear"):
            profiles.propose(session, http, "acme", employees=6000, employees_url=url,
                             employees_quote="6,200 (2025)")  # fmt: skip
        with pytest.raises(profiles.ProfileError, match="does not say public"):
            profiles.propose(session, http, "acme", stage="public", stage_url=url,
                             stage_quote="raised a Series B round")  # fmt: skip
        row = profiles.propose(session, http, "acme", employees=6200, employees_url=url,
                               employees_quote="Number of employees 6,200 (2025)", stage="public",
                               stage_url=url, stage_quote="Traded as NYSE: ACME")  # fmt: skip
    assert row.status == "approved"  # quote-verified values are accepted (decision 014)
    acme = session.get(Company, "acme")
    ss = profiles.effective(session, acme)
    assert (ss.employees, ss.stage, ss.source) == (6200, "public", "quoted page")
    targets.compute(session, tcfg)
    sig = json.loads(target(session, "acme").signals_json)
    assert sig["_size_stage"]["value"] == -4.0  # large company
    # owner rejects -> no data; owner edits -> owner values win, quotes dropped
    assert profiles.decide(session, "acme", "rejected") == ["acme"]
    assert profiles.effective(session, acme) is None
    row = profiles.owner_edit(session, "acme", employees=150, stage="series_a")
    assert row.status == "owner_edit" and row.employees_quote is None
    ss = profiles.effective(session, acme)
    assert (ss.employees, ss.stage, ss.source) == (150, "series_a", "owner")
    with pytest.raises(profiles.ProfileError, match="stage must be"):
        profiles.owner_edit(session, "acme", employees=None, stage="unicorn")


def test_score_renormalizes_over_available_signals():
    sig = {"ft_roles_india": {"value": 1.0}, "india_presence": {"value": 0.0}}
    assert targets.score(sig, {"ft_roles_india": 35, "india_presence": 25,
                               "skill_overlap": 15}) == round(100 * 35 / 60, 1)  # fmt: skip
    assert targets.score({}, {"ft_roles_india": 35}) is None


@respx.mock
def test_pages_propose_needs_a_passing_check_then_auto_accepts(session, tcfg):
    run(session, tcfg)
    long = " ".join(["Acme ships search to small teams."] * 30)
    respx.get("https://acme.test/blog").mock(
        return_value=httpx.Response(
            200,
            text=f"<title>Acme blog</title><p>{long}</p>",
            headers={"content-type": "text/html"},
        )  # fmt: skip
    )
    respx.get("https://acme.test/careers").mock(
        return_value=httpx.Response(
            200, text=f"<p>{long}</p>", headers={"content-type": "text/html"}
        )  # fmt: skip
    )
    respx.get("https://acme.test/news").mock(
        return_value=httpx.Response(
            200, text="<p>Acme news soon.</p>", headers={"content-type": "text/html"}
        )  # fmt: skip
    )
    respx.get("https://acme.test/other").mock(
        return_value=httpx.Response(
            200, text="<p>Unrelated</p>", headers={"content-type": "text/html"}
        )  # fmt: skip
    )
    respx.get("https://acme.test/gone").mock(return_value=httpx.Response(404))
    with web.client() as http:
        row = pages.propose(session, "acme", "https://acme.test/blog", "blog", http)
        assert row.status == "approved" and row.title == "Acme blog"
        assert "Acme ships search" in row.text and len(row.content_hash) == 64
        car = pages.propose(session, "acme", "https://acme.test/careers", "careers", http)
        thin = pages.propose(session, "acme", "https://acme.test/news", "blog", http)
        assert (car.status, thin.status) == ("generic", "generic")
        with pytest.raises(pages.PageError, match="not on the page"):
            pages.propose(session, "acme", "https://acme.test/other", "blog", http)
        with pytest.raises(pages.PageError, match="HTTP 404"):
            pages.propose(session, "acme", "https://acme.test/gone", "blog", http)
    # owner hides the blog: a later re-fetch keeps it hidden; owner can approve a generic page
    assert pages.decide(session, "acme", "https://acme.test/blog", "rejected")
    with web.client() as http:
        assert pages.propose(session, "acme", "https://acme.test/blog", "blog", http).status == (
            "rejected"
        )
    assert pages.decide(session, "acme", None, "approved") == [
        "https://acme.test/careers", "https://acme.test/news"
    ]  # fmt: skip
    st = session.scalars(select(CompanyPage.status).where(CompanyPage.company_id == "acme"))
    assert sorted(st) == ["approved", "approved", "rejected"]


@pytest.mark.parametrize(
    ("url", "generic"),
    [
        ("https://acme.test/", True),
        ("https://acme.test/en-us", True),
        ("https://acme.test/careers/india", True),
        ("https://acme.test/company/careers", True),
        ("https://acme.test/pricing", True),
        ("https://blog.acme.test/", False),
        ("https://acme.test/blog/engineering", False),
        ("https://acme.test/about", False),
    ],
)
def test_generic_page_rule(url, generic):
    text = "word " * 200
    assert (pages.generic_reason(url, text) is not None) is generic
    assert pages.generic_reason("https://acme.test/blog", "too short") is not None
