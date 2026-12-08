"""Company flags (posting open / speculative), mode override, signal breakdown, pages.

Companies, JDs and pages here are SYNTHETIC."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from sqlalchemy import select

from ia.core.ai.base import Backend
from ia.core.models import CompanyPage, CompanyTarget
from ia.opportunities import boards, pages, scout, targets, web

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
    assert "size_stage" not in acme  # owner gave none
    assert abs(sum(v["share"] for k, v in acme.items() if not k.startswith("_")) - 1) < 0.01

    gamma = json.loads(target(session, "gamma").signals_json)  # speculative_only: no board
    assert set(k for k in gamma if not k.startswith("_")) == {"size_stage"}
    assert target(session, "gamma").score == 100.0  # public, 2,500 people

    delta = json.loads(target(session, "delta").signals_json)  # from the approved page only
    assert delta["india_presence"]["value"] == 1.0
    assert delta["skill_overlap"]["matched"] == ["python"]


def test_score_renormalizes_over_available_signals():
    sig = {"ft_roles_india": {"value": 1.0}, "india_presence": {"value": 0.0}}
    assert targets.score(sig, {"ft_roles_india": 35, "india_presence": 25,
                               "skill_overlap": 15}) == round(100 * 35 / 60, 1)  # fmt: skip
    assert targets.score({}, {"ft_roles_india": 35}) is None


@respx.mock
def test_pages_propose_needs_a_passing_check_then_owner_decides(session, tcfg):
    run(session, tcfg)
    respx.get("https://acme.test/blog").mock(
        return_value=httpx.Response(
            200,
            text="<title>Acme blog</title><p>Acme ships.</p>",
            headers={"content-type": "text/html"},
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
        assert row.status == "proposed" and row.title == "Acme blog"
        assert "Acme ships." in row.text and len(row.content_hash) == 64
        with pytest.raises(pages.PageError, match="not on the page"):
            pages.propose(session, "acme", "https://acme.test/other", "blog", http)
        with pytest.raises(pages.PageError, match="HTTP 404"):
            pages.propose(session, "acme", "https://acme.test/gone", "blog", http)
    assert pages.decide(session, "acme", None, "approved") == ["https://acme.test/blog"]
    st = session.scalars(select(CompanyPage.status).where(CompanyPage.company_id == "acme"))
    assert list(st) == ["approved"]
