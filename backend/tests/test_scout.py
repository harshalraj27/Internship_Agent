"""Scout pipeline: prefilter, dedupe, no repeat AI calls, closing, eligibility, scoring.

Config lives in a temp dir (profile_env.make_profile_cfg); claims and companies here are
SYNTHETIC. JD text comes from the real, owner-approved public fixtures (MongoDB, Cloudflare).
"""

from __future__ import annotations

import html
import json

import httpx
import pytest
import respx
from sqlalchemy import func, select

from ia.core.ai.base import Backend
from ia.core.ai.schemas import JdExtractOutput, SkillGroup
from ia.core.db import session_scope
from ia.core.models import (
    AiCall,
    Claim,
    ClaimSkill,
    EligibilityResult,
    EvidenceSource,
    JdExtraction,
    MatchAssessment,
    Opportunity,
    OpportunitySource,
)
from ia.opportunities import boards, companies, eligibility, scoring, scout

from .conftest import JD_001, JD_002
from .profile_env import make_profile_cfg
from .test_apply import acfg, tcfg  # noqa: F401  (fixtures)
from .test_free_api import GOOD, GROQ, chat
from .test_tailor import JOB

COMPANIES = """companies:
  - id: acme
    name: Acme
    ats: {kind: greenhouse, token: acme}
  - id: spec
    name: Spec Co
    careers_url: https://spec.example.test/careers
    mode: speculative_only
"""
URL_001 = "https://example.test/jobs/1?gh_jid=1&utm_source=x"


def board(*jobs: dict) -> dict:
    return {"jobs": list(jobs)}


def job(jid: int, title: str, location: str, content: str = "", url: str | None = None) -> dict:
    return {
        "id": jid,
        "title": title,
        "location": {"name": location},
        "absolute_url": url or f"https://example.test/jobs/{jid}",
        "content": html.escape(content, quote=False),
    }


INTERN = job(1, "Software Engineering Intern", "New York City", JD_001, URL_001)
FT = job(2, "Senior Backend Engineer", "Bengaluru, India")
SALES = job(3, "Solutions Engineer Intern", "Bengaluru")
OLD = job(4, "Software Engineering Intern (Summer 2026)", "Pune")


@pytest.fixture
def ocfg(cfg, tmp_path):
    c = make_profile_cfg(cfg, tmp_path)
    (c.config_dir / "companies.yaml").write_text(COMPANIES, encoding="utf-8")
    return c


def gh_route(jobs: dict):
    return respx.get(boards.URLS["greenhouse"].format(token="acme")).mock(
        return_value=httpx.Response(200, json=jobs)
    )


# ------------------------------------------------------------------------------ helpers


def test_prefilter_keeps_target_2027_interns_only():
    def p(title: str) -> boards.Posting:
        return boards.Posting("greenhouse", "1", title, "Pune", None)

    assert scout.prefilter(p("Software Engineering Intern")) is None
    assert scout.prefilter(p("Machine Learning Intern 2027 (Dublin)")) is None
    assert scout.prefilter(p("Senior Backend Engineer")) == "not an internship"
    assert scout.prefilter(p("Solutions Engineer Intern")) == "role family customer_facing"
    assert scout.prefilter(p("Software Engineering Intern (Summer 2026)")) == "year 2026"


def test_canonical_url_keeps_job_id_drops_tracking():
    a = scout.canonical_url("HTTP://Example.TEST/jobs/1/?utm_source=x&gh_jid=1#apply")
    assert a == scout.canonical_url(URL_001) == "https://example.test/jobs/1?gh_jid=1"
    assert scout.canonical_url("https://example.test/jobs?gh_jid=2") != a


# ------------------------------------------------------------------- dedupe / no repeats


@respx.mock
def test_same_job_two_sources_one_opportunity_and_rerun_makes_no_ai_calls(
    session, ocfg, monkeypatch
):
    monkeypatch.setenv("GROQ_API_KEY", "gk")
    gh_route(board(INTERN, FT, SALES, OLD))
    groq = respx.post(GROQ).mock(return_value=chat(json.dumps(GOOD)))

    rep = scout.scout(session, ocfg)
    assert rep.upserts == {"new": 1}
    assert rep.skipped == {"not an internship": 1, "role family customer_facing": 1, "year": 1}
    assert rep.extraction == {"ok": 1} and groq.call_count == 1

    # the owner pastes the same posting by URL: same opportunity, second source row
    u, _ = scout.add_manual(session, ocfg, company="Acme", title="SWE Intern",
                            location="NYC", url=URL_001, text=JD_001)  # fmt: skip
    assert u.how == "same_url"
    assert session.scalar(select(func.count()).select_from(Opportunity)) == 1
    srcs = session.scalars(select(OpportunitySource.source)).all()
    assert sorted(srcs) == ["greenhouse", "manual"]

    calls_before = session.scalar(select(func.count()).select_from(AiCall))
    rep2 = scout.scout(session, ocfg)
    assert rep2.upserts == {"same_source": 1} and rep2.extraction == {"reused": 1}
    assert groq.call_count == 1  # no new AI call
    assert session.scalar(select(func.count()).select_from(AiCall)) == calls_before
    assert session.scalar(select(func.count()).select_from(Opportunity)) == 1


@respx.mock
def test_same_company_title_location_dedupes(session, ocfg):
    gh_route(board(INTERN, {**INTERN, "id": 9, "absolute_url": "https://other.test/9"}))
    rep = scout.scout(session, ocfg, backends=(Backend.RULES,))
    assert rep.upserts == {"new": 1, "same_key": 1}
    assert session.scalar(select(func.count()).select_from(OpportunitySource)) == 2


@respx.mock
def test_missing_posting_closes_and_reopens(session, ocfg):
    route = gh_route(board(INTERN))
    scout.scout(session, ocfg, backends=(Backend.RULES,))
    route.mock(return_value=httpx.Response(200, json=board(FT)))
    rep = scout.scout(session, ocfg, backends=(Backend.RULES,))
    assert len(rep.closed) == 1
    assert session.scalar(select(Opportunity.status)) == "CLOSED"
    route.mock(return_value=httpx.Response(503))
    assert scout.scout(session, ocfg, backends=(Backend.RULES,)).closed == []  # failed fetch
    route.mock(return_value=httpx.Response(200, json=board(INTERN)))
    scout.scout(session, ocfg, backends=(Backend.RULES,))
    assert session.scalar(select(Opportunity.status)) == "NEW"


def test_manual_add_refuses_blocked_sites(session, ocfg):
    with pytest.raises(scout.AddError, match="never fetched"):
        scout.add_manual(session, ocfg, company="X", title="Intern", location="Pune",
                         url="https://www.linkedin.com/jobs/view/1")  # fmt: skip


def test_speculative_only_company_is_not_fetched(session, ocfg):
    with respx.mock(assert_all_called=False) as mock:
        gh = mock.get(boards.URLS["greenhouse"].format(token="acme")).mock(
            return_value=httpx.Response(200, json=board())
        )
        rep = scout.scout(session, ocfg, backends=(Backend.RULES,))
    assert gh.call_count == 1 and [b["company"] for b in rep.boards] == ["acme"]
    assert sorted(rep.companies["added"]) == ["acme", "spec"]
    assert companies.load(ocfg)[1].mode == "speculative_only"


# -------------------------------------------------------------------------- eligibility


def _rules(text: str, title: str) -> JdExtractOutput:
    from ia.core.ai import rules
    from ia.core.ai.schemas import JdExtractInput
    from ia.core.config import load_config

    return rules.jd_extract(
        JdExtractInput(jd_text=text, title=title), load_config().config_dir / "skills.yaml"
    )


def test_eligibility_mongodb_us_work_authorization_is_ineligible():
    ex = _rules(JD_001, "2027 - Software Engineering Intern, AMER")
    el = eligibility.evaluate(title="2027 - Software Engineering Intern, AMER",
                              location="Austin; New York City; San Francisco", jd_text=JD_001,
                              ex=ex, grad_year=2028)  # fmt: skip
    by = {r.rule: r for r in el.reasons}
    assert el.verdict == "INELIGIBLE"
    assert by["work_authorization"].quote == "Must be authorized to work in the United States."
    assert by["graduation_year"].verdict == "ELIGIBLE"  # JD accepts 2027-2029
    assert by["branch"].verdict == "UNCERTAIN" and "Computer Science" in by["branch"].quote


def test_eligibility_cloudflare_export_clause_is_uncertain_with_quote():
    ex = _rules(JD_002, "Software Engineer Intern (2027)")
    el = eligibility.evaluate(title="Software Engineer Intern (2027)", location="Lisbon",
                              jd_text=JD_002, ex=ex, grad_year=2028)  # fmt: skip
    by = {r.rule: r for r in el.reasons}
    assert el.verdict == "UNCERTAIN"
    assert "export" in by["export_control"].quote.lower()
    assert by["branch"].verdict == "UNCERTAIN"
    assert by["location"].verdict == "UNCERTAIN"  # outside India, no work-auth line


def test_export_backstop_fires_even_if_extractor_missed_it():
    ex = _rules(JD_002, "t").model_copy(update={"export_control": []})
    el = eligibility.evaluate(title="t", location="Bengaluru", jd_text=JD_002, ex=ex,
                              grad_year=2028)  # fmt: skip
    assert any(r.rule == "export_control" and r.quote for r in el.reasons)


@pytest.mark.parametrize(
    ("title", "location", "years", "verdict", "rule"),
    [
        ("Software Engineer Intern", "Bengaluru, India", [2028], "ELIGIBLE", None),
        ("Software Engineer Intern", "Pune", [2026, 2027], "INELIGIBLE", "graduation_year"),
        ("Software Engineer Intern", "Pune", [], "UNCERTAIN", "graduation_year"),
        ("PhD Machine Learning Engineer, Intern", "Pune", [2028], "INELIGIBLE", "degree_program"),
        ("Software Engineer (UI) - Winter Intern", "Pune", [2028], "UNCERTAIN", "season"),
        ("Software Engineer Intern", "Remote", [2028], "UNCERTAIN", "location"),
    ],
)
def test_eligibility_rules_synthetic(title, location, years, verdict, rule):
    # SYNTHETIC extraction: only the fields these rules read
    ex = JdExtractOutput(
        is_internship=True, role_title=title, skills_required=[], skill_groups_one_of=[],
        skills_preferred=[], skills_mentioned=[], export_control=[], graduation_years=years,
        degree_requirements=[], work_authorization=[], locations=[], work_mode="unknown",
        duration_text=None, is_research_role=False,
    )  # fmt: skip
    text = "Graduating in 2026 or 2027." if 2027 in years else "Class of 2028." if years else ""
    el = eligibility.evaluate(title=title, location=location, jd_text=text, ex=ex, grad_year=2028)
    assert el.verdict == verdict
    if rule:
        assert any(r.rule == rule and r.verdict == verdict for r in el.reasons)


@pytest.mark.parametrize(
    ("text", "rule", "verdict"),
    [
        # real sentences from open postings, 2026-12; the candidate graduates in June 2028
        ("Must graduate before Summer 2028.", "graduation_window", "UNCERTAIN"),
        ("Expected graduation date between December 2027 and May 2028.", "graduation_window",
         "UNCERTAIN"),
        ("You will graduate between fall 2027 and summer 2028.", "graduation_year", "ELIGIBLE"),
        ("Graduating December 2027 or later.", "graduation_year", "ELIGIBLE"),
        ("On track to graduate by June 2028.", "graduation_year", "ELIGIBLE"),
        ("On track to graduate in May 2027 with a degree in CS.", "graduation_year", "INELIGIBLE"),
        ("2027 graduates of Circuital branches only.", "graduation_year", "INELIGIBLE"),
        # a level or a job date is not a graduation date
        ("Open to graduate students for Summer 2027.", "graduation_year", "UNCERTAIN"),
        ("Return to school or graduate after the Summer 2027 internship.", "graduation_year",
         "UNCERTAIN"),
        ("If you are graduating in 2027 please apply to the full time role.", "graduation_year",
         "UNCERTAIN"),
        ("Currently pursuing a Ph.D. in Computer Science.", "degree_level", "INELIGIBLE"),
        ("Pursuing a Bachelor's, Master's or PhD degree in CS.", "degree_level", None),
        ("Pursuing a degree in CS; a PhD is a plus.", "degree_level", None),
        ("Have enrolled student status at an accredited college in the United States.",
         "enrolment", "INELIGIBLE"),
        ("Pursuing a degree from a university in Canada (required).", "enrolment", "INELIGIBLE"),
        ("You’re currently enrolled at a Serbian university or you’re self-taught.", "enrolment",
         "UNCERTAIN"),
        ("Currently enrolled at a university.", "enrolment", None),
        ("Enrolled at a university in India or Singapore.", "enrolment", None),
        ("We offer visa sponsorship for this role.", "visa_offered", "UNCERTAIN"),
        ("We do not offer visa sponsorship.", "visa_offered", None),
    ],
)
def test_conditions_are_read_from_the_postings_own_words(text, rule, verdict):
    el = eligibility.evaluate(title="Software Engineer Intern", location="New York", jd_text=text,
                              ex=_ex(), grad_year=2028, grad_month=6)  # fmt: skip
    got = {r.rule: r.verdict for r in el.reasons}
    assert got.get(rule) == verdict, el.reasons


def test_two_readings_that_disagree_are_left_to_the_owner():
    el = eligibility.evaluate(title="Intern", location="Pune", jd_text="Graduating in 2027.",
                              ex=_ex(graduation_years=[2027, 2028]), grad_year=2028)  # fmt: skip
    assert el.verdict == "UNCERTAIN"


# ------------------------------------------------------------------------------ scoring


def _claims(session) -> None:
    """SYNTHETIC confirmed claims: project 'widget' knows python + fastapi + sql."""
    src = EvidenceSource(kind="test", ref="test:1", path="x", content_hash="h")
    session.add(src)
    session.flush()
    for cid, skills in {"C-W-001": ["python", "fastapi"], "C-W-002": ["sql"]}.items():
        session.add(Claim(id=cid, project_id="widget", kind="project", text="SYNTHETIC",
                          status="CONFIRMED", source_id=src.id, source_ref="test:1",
                          source_quote="SYNTHETIC"))  # fmt: skip
        session.flush()
        for s in skills:
            session.add(ClaimSkill(claim_id=cid, skill=s))
    session.flush()


def _ex(**kw) -> JdExtractOutput:
    base = dict(
        is_internship=True, role_title="t", skills_required=[], skill_groups_one_of=[],
        skills_preferred=[], skills_mentioned=[], export_control=[], graduation_years=[],
        degree_requirements=[], work_authorization=[], locations=[], work_mode="unknown",
        duration_text=None, is_research_role=False,
    )  # fmt: skip
    return JdExtractOutput(**{**base, **kw})


def test_scoring_group_is_one_unit_mentioned_never_missing_and_deterministic(session, ocfg):
    _claims(session)
    prof = scoring.load_profile(session, ocfg)
    settings = scoring.load_settings(ocfg)
    ex = _ex(
        skills_required=["SQL", "docker"],
        skill_groups_one_of=[SkillGroup(quote="q", options=["Java", "Python", "Go"])],
        skills_mentioned=["Rust", "FastAPI"],
    )
    kw = dict(ex=ex, title="Software Engineering Intern", location="Bengaluru, India",
              jd_text="SYNTHETIC", family="sde", prof=prof, settings=settings)  # fmt: skip
    a = scoring.assess(**kw)
    assert a.dims["skill_overlap"]["note"] == "2/3 units"  # sql, one-of(python), not docker
    assert a.missing == ["docker"]  # rust is only mentioned: never missing
    assert "fastapi (mentioned)" in a.matched and "one of: java/python/go" in a.matched
    assert a.variant_id == "main"  # synthetic variants.yaml: main -> [sde]
    assert a.score == scoring.assess(**kw).score  # deterministic
    assert {"claim_id": "C-W-002", "project": "widget", "skills": ["sql"]} in a.top_claims


def test_thin_evidence_scores_below_broad_evidence_and_never_rewards_a_miss(session, ocfg):
    _claims(session)
    prof = scoring.load_profile(session, ocfg)
    settings = scoring.load_settings(ocfg)

    def dim(*skills: str) -> float:
        a = scoring.assess(ex=_ex(skills_required=list(skills)), title="SWE Intern", jd_text="",
                           location="Pune", family="sde", prof=prof, settings=settings)  # fmt: skip
        return a.dims["skill_overlap"]["score"]

    assert dim("python") == 0.75 < dim("python", "sql") == 0.833 < 1
    assert dim("cobol") == 0 and dim("python", "cobol") == 0.5  # a miss is not pulled up
    assert dim("python", "sql") > dim("python", "sql", "cobol")


def test_scoring_location_preference_order(session, ocfg):
    prof = scoring.load_profile(session, ocfg)
    settings = scoring.load_settings(ocfg)

    def score(loc: str) -> float:
        return scoring.assess(ex=_ex(), title="ML Intern", location=loc, jd_text="",
                              family="ml", prof=prof, settings=settings).score  # fmt: skip

    assert score("Bengaluru") > score("Remote") > score("Dublin")


@respx.mock
def test_scout_stores_eligibility_and_assessment(session, ocfg):
    gh_route(board(INTERN))
    scout.scout(session, ocfg, backends=(Backend.RULES,))
    er = session.scalar(select(EligibilityResult))
    ma = session.scalar(select(MatchAssessment))
    assert er.verdict == "INELIGIBLE" and er.rules_version == eligibility.RULES_VERSION
    assert ma.variant_id == "main" and ma.weights_version.startswith("w-")
    assert set(json.loads(ma.dims_json)) == set(scoring.DIMENSIONS)


@respx.mock
def test_scout_defers_when_every_keyed_provider_is_out_of_budget(session, ocfg, monkeypatch):
    """Free API set up but out of budget: no request, no rules fallback; next run extracts."""
    from ia.core.ai import free_api

    monkeypatch.setenv("GROQ_API_KEY", "gk")  # gemini has no key: not in use
    gh_route(board(INTERN))
    groq = respx.post(GROQ).mock(return_value=chat(json.dumps(GOOD)))
    free_api.start_cooldown(ocfg.free_api.providers[0])
    rep = scout.scout(session, ocfg)
    assert dict(rep.extraction) == {"deferred": 1} and groq.call_count == 0
    assert session.scalar(select(func.count()).select_from(JdExtraction)) == 0

    free_api._cooldown_until.clear()  # cool-down over (a later run)
    rep = scout.scout(session, ocfg)
    assert dict(rep.extraction) == {"ok": 1} and groq.call_count == 1


# ------------------------------------------------------- regressions from the live scout


def test_export_clause_filed_as_work_authorization_stays_uncertain():
    """Live run: the free API put Cloudflare's export-licence sentence into
    work_authorization, which made the role INELIGIBLE. It must be UNCERTAIN (SPEC)."""
    ex = _rules(JD_002, "Software Engineer Intern (2027)")
    ex = ex.model_copy(update={"work_authorization": [ex.export_control[-1]]})
    el = eligibility.evaluate(title="Software Engineer Intern (2027)",
                              location="In-Office | Lisbon, Portugal", jd_text=JD_002, ex=ex,
                              grad_year=2028)  # fmt: skip
    assert el.verdict == "UNCERTAIN"
    assert not any(r.rule == "work_authorization" for r in el.reasons)
    assert any(r.rule == "export_control" for r in el.reasons)


@pytest.mark.parametrize(
    ("loc", "unspecified"),
    [
        ("Remote", True),
        ("Remote | Anywhere", True),
        ("Hybrid - San Francisco, CA | US - Remote Zone 1", False),  # Coinbase, live run
        ("Remote, Canada", False),
        ("Remote - India", False),
    ],
)
def test_remote_with_a_country_is_not_unspecified(loc, unspecified):
    from ia.opportunities import roles

    assert roles.is_remote_unspecified(loc) is unspecified


def test_research_flag_comes_from_the_title_only():
    ex = _ex(is_research_role=True)
    kw = dict(location="Pune", jd_text="", ex=ex, grad_year=2028)
    assert not eligibility.evaluate(title="Machine Learning Engineer Intern", **kw).is_research
    assert eligibility.evaluate(title="Research Internship (Winter 2027)", **kw).is_research


def test_profile_skills_are_not_a_project(session, ocfg):
    src = EvidenceSource(kind="test", ref="test:2", path="x", content_hash="h")
    session.add(src)
    session.flush()
    session.add(Claim(id="C-PROFILE-001", project_id=None, kind="skill", text="SYNTHETIC",
                      status="CONFIRMED", source_id=src.id, source_ref="test:2",
                      source_quote="SYNTHETIC"))  # fmt: skip
    session.flush()
    session.add(ClaimSkill(claim_id="C-PROFILE-001", skill="python"))
    session.flush()
    prof = scoring.load_profile(session, ocfg)
    a = scoring.assess(ex=_ex(skills_required=["Python"]), title="SWE Intern", location="Pune",
                       jd_text="", family="sde", prof=prof,
                       settings=scoring.load_settings(ocfg))  # fmt: skip
    assert a.dims["skill_overlap"]["note"] == "1/1 units"
    assert a.dims["skill_overlap"]["score"] == 0.75  # one matched skill is thin evidence
    assert a.dims["project_relevance"]["score"] == 0.0


def test_broader_skills_count_for_jobs_only(acfg):  # noqa: F811
    """decision 040: confirmed NLI work meets "asks for NLP"; the email gates never see it."""
    (acfg.config_dir / "implied_skills.yaml").write_text("python: [nlp]\n", encoding="utf-8")
    with session_scope(acfg) as s:
        assert "nlp" not in scoring.load_profile(s, acfg).skills
        assert "nlp" in scoring.load_profile(s, acfg, implied=True).skills
        assert not s.scalar(select(ClaimSkill).where(ClaimSkill.skill == "nlp"))  # no new fact


def test_gaps_lists_what_suitable_open_jobs_miss(acfg):  # noqa: F811
    with session_scope(acfg) as s:
        s.get(MatchAssessment, JOB).missing_json = json.dumps(
            ["algorithms", "go (preferred)", "one of: a, b"])
        s.get(Opportunity, JOB).location = "Pune, India"
        assert scoring.gaps(s) == [("algorithms", 1, 1)]
        s.get(EligibilityResult, JOB).verdict = "INELIGIBLE"
        assert scoring.gaps(s) == []


def test_an_achievement_you_state_is_tagged_but_waits_for_your_confirmation(acfg):  # noqa: F811
    from ia.profile import claims

    with session_scope(acfg) as s:
        c = claims.attest(s, acfg, "achievement", "Solved SYNTHETIC problems in Python.")
        s.flush()
        assert c.status == "PROPOSED"
        assert s.scalars(select(ClaimSkill.skill).where(
            ClaimSkill.claim_id == c.id)).all() == ["python"]  # fmt: skip
        assert c.id not in scoring.load_profile(s, acfg).claim_text
