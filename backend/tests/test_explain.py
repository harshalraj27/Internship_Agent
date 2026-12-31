"""Why a job was rejected, held back, not prepared or scored lower, on SYNTHETIC postings."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ia.api.app import create_app
from ia.apply import explain, pipeline
from ia.core.ai.schemas import JdExtractOutput
from ia.core.db import session_scope
from ia.core.models import EligibilityResult, MatchAssessment, Opportunity
from ia.opportunities import eligibility, scoring

from .test_apply import acfg, http, tcfg  # noqa: F401  (fixtures)
from .test_tailor import JOB


def extracted(**kw) -> JdExtractOutput:
    base = dict(is_internship=True, role_title="Intern", skills_required=[], skill_groups_one_of=[],
                skills_preferred=[], skills_mentioned=[], export_control=[], graduation_years=[],
                degree_requirements=[], work_authorization=[], locations=[], duration_text=None,
                work_mode="unknown", is_research_role=False)  # fmt: skip
    return JdExtractOutput(**{**base, **kw})


def explained(cfg, jd, *, loc="Bengaluru, India", title="Software Engineer Intern", ex=None,
              score=80.0, dims=None, missing=(), matched=("python",), **opp):  # fmt: skip
    """Runs the real rules on this posting, stores them, and explains the result."""
    with session_scope(cfg) as s:
        o, m, e = (s.get(t, JOB) for t in (Opportunity, MatchAssessment, EligibilityResult))
        o.location, o.title, o.status, o.deadline, o.role_family = loc, title, "NEW", None, "sde"
        for k, v in opp.items():
            setattr(o, k, v)
        p = Path(o.jd_path)
        p.write_text(jd, encoding="utf-8")
        el = eligibility.evaluate(title=title, location=loc, jd_text=jd, ex=ex or extracted(),
                                  grad_year=2028, grad_month=6)  # fmt: skip
        e.verdict, e.is_research = el.verdict, el.is_research
        e.reasons_json = json.dumps(el.reasons_dicts())
        m.score, m.dims_json = score, json.dumps(dims or {})
        m.missing_json, m.matched_json = json.dumps(list(missing)), json.dumps(list(matched))
        s.flush()
        d = explain.decision(s, cfg, o)
        # what the explanation says must be what the pipeline does
        assert (d.outcome in ("uncertain", "clear")) == (o in pipeline.candidates(s, cfg))
        for f in d.findings:  # evidence is the posting's own words, never a paraphrase
            assert all(q in jd or q in (title, loc) for q in f.evidence), f
            assert f.evidence or f.evidence_note, f
            assert (f.state == "failed") == (f.effect == "rejected" or f.rule == "deadline"
                                             and f.effect == "not_prepared"), f  # fmt: skip
            if d.outcome != "rejected":  # every open question says what would settle it
                assert f.action or f.state != "unknown", f
        return d


def of(d, rule):
    return next(f for f in d.findings if f.rule == rule)


def test_graduation_date_outside_the_window_is_rejected_with_the_sentence(acfg):  # noqa: F811
    line = "You must graduate between December 2026 and June 2027."
    d = explained(acfg, f"Build things.\n{line}")
    f = of(d, "graduation_year")
    assert d.outcome == "rejected" and "graduation date" in d.summary
    assert (f.state, f.effect, f.evidence, f.action) == ("failed", "rejected", [line], None)
    assert "Jun 2028" in f.reason and d.findings[0] is f


def test_enrolment_abroad_is_rejected_or_held_back_when_another_route_exists(acfg):  # noqa: F811
    hard = "Currently enrolled at a Serbian university."
    f = of(d := explained(acfg, hard, loc="Belgrade"), "enrolment")
    assert d.outcome == "rejected" and f.state == "failed" and "Serbia" in f.reason
    soft = "Currently enrolled at a Serbian university or self-taught."
    for status in ("NEW", "SHORTLISTED"):  # a shortlist does not hide a named condition
        f = of(d := explained(acfg, soft, status=status), "enrolment")
        assert d.outcome == "held_back" and (f.state, f.effect) == ("unknown", "held_back")
        assert f.evidence == [soft] and "other route" in f.action


def test_one_month_outside_the_window_is_held_back_not_failed(acfg):  # noqa: F811
    d = explained(acfg, "Must graduate before June 2028.")
    f = of(d, "graduation_window")
    assert d.outcome == "held_back" and f.state == "unknown" and "graduation month" in f.action


def test_unstated_visa_is_unknown_and_says_nothing_was_found(acfg):  # noqa: F811
    f = of(d := explained(acfg, "Build things.", loc="New York, NY"), "location")
    assert d.outcome == "not_prepared" and (f.state, f.effect) == ("unknown", "not_prepared")
    assert f.evidence == [] and "No sentence about visas" in f.evidence_note
    assert "sponsor a visa" in f.action and "Prepare application" in f.action
    d = explained(acfg, "Build things.", loc="New York, NY", status="SHORTLISTED")
    assert d.outcome == "not_prepared"  # also when shortlisted (decision 039)
    acfg.apply.abroad = True
    d = explained(acfg, "Build things.", loc="New York, NY", status="SHORTLISTED")
    assert d.outcome == "uncertain" and of(d, "location").effect == "uncertain"


def test_a_sentence_no_rule_could_read_is_shown_instead_of_not_stated(acfg):  # noqa: F811
    line = "Visa sponsorship is handled case by case."
    f = of(explained(acfg, line, loc="New York, NY"), "location")
    assert f.state == "unknown" and f.evidence == [line] and "not stated" not in f.reason


def test_remote_without_a_country_asks_which_countries(acfg):  # noqa: F811
    for jd in ("Build things.", "Visa sponsorship is handled case by case."):
        f = of(explained(acfg, jd, loc="Remote"), "location")
        assert (f.requirement, f.state) == ("Countries that can apply", "unknown")
        assert f.action == "Check which countries can apply."


def test_unchecked_and_unscored_jobs_say_so(acfg):  # noqa: F811
    with session_scope(acfg) as s:
        o = s.get(Opportunity, JOB)
        s.delete(s.get(MatchAssessment, JOB))
        s.flush()
        d = explain.decision(s, acfg, o)
        assert d.outcome == "not_prepared" and of(d, "score") and not pipeline.candidates(s, acfg)
        s.delete(s.get(EligibilityResult, JOB))
        s.flush()
        assert explain.decision(s, acfg, o).outcome == "not_checked"


def test_unreadable_description_is_never_reported_as_not_stated(acfg):  # noqa: F811
    d = explained(acfg, "", loc="New York, NY")
    assert d.outcome == "not_prepared" and of(d, "description").state == "unknown"
    for rule in ("location", "graduation_year", "deadline"):
        assert "could not be read" in of(d, rule).evidence_note


def test_deadline_unverified_mentioned_stated_and_passed(acfg):  # noqa: F811
    f = of(d := explained(acfg, "Build things."), "deadline")
    assert (f.state, f.effect) == ("unknown", "none") and "could not be verified" in f.reason
    assert d.outcome == "uncertain"  # from the graduation date; the deadline decides nothing
    line = "Applications close when the role is filled."
    assert of(explained(acfg, line), "deadline").evidence == [line]
    line = "Contact us about your application if you need help due to a disability."
    assert of(explained(acfg, line), "deadline").evidence == []
    soon = date.today() + timedelta(days=5)
    f = of(explained(acfg, "Build things.", deadline=soon), "deadline")
    assert f.state == "confirmed" and "job board" in f.evidence_note
    d = explained(acfg, "Build things.", deadline=date.today() - timedelta(days=1))
    assert d.outcome == "not_prepared" and of(d, "deadline").state == "failed"


def test_missing_experience_and_skills_lower_the_score_but_fail_nothing(acfg):  # noqa: F811
    jd = "3+ years of professional experience required.\nYou know Kubernetes well."
    dims = {"skill_overlap": {"score": 0.5, "weight": 30, "note": "1/2 units"},
            "experience": {"score": 0.3, "weight": 15, "note": "asks for 3+ years"},
            "role_alignment": {"score": 1.0, "weight": 20, "note": "sde"},
            "preference": {"score": 0.2, "weight": 10, "note": "outside India"}}  # fmt: skip
    d = explained(acfg, jd, dims=dims, missing=["kubernetes"])
    skills, years = of(d, "skill_overlap"), of(d, "experience")
    assert skills.evidence == ["You know Kubernetes well."] and "kubernetes" in skills.reason
    assert years.evidence == ["3+ years of professional experience required."]
    assert skills.state == years.state == "unknown"  # nothing on file is not a failure
    assert (skills.points, years.points) == (20.0, 14.0)  # of the stored weights, sum 75
    assert of(d, "preference").state == "not_a_requirement"
    assert "role_alignment" not in {f.rule for f in d.findings}  # lost nothing
    assert d.outcome == "uncertain"  # a lower score is not a reason to reject


@pytest.mark.parametrize(("kw", "rule", "state"), [
    ({"score": 40}, "min_score", "not_a_requirement"),
    ({"title": "Research Intern"}, "research", "not_a_requirement"),
    ({"matched": (), "missing": ["kubernetes"]}, "no_skills", "unknown"),
    ({"dims": {"skill_overlap": {"score": 0.5, "weight": 30, "note": scoring.NOT_READ}}},
     "not_read", "unknown"),
    ({"role_family": "marketing"}, "role_family", "not_a_requirement"),
    ({"status": "SKIPPED"}, "status", "not_a_requirement"),
    ({"status": "CLOSED"}, "status", "not_a_requirement"),
])  # fmt: skip
def test_your_own_settings_are_not_shown_as_requirements(acfg, kw, rule, state):  # noqa: F811
    d = explained(acfg, "Build things.", **kw)
    f = of(d, rule)
    assert d.outcome == "not_prepared" and (f.state, f.effect) == (state, "not_prepared")


def test_a_rejected_job_is_never_offered_for_preparation(acfg):  # noqa: F811
    d = explained(acfg, "You must graduate in 2026.", loc="New York, NY", score=10, matched=())
    assert d.outcome == "rejected"
    assert {f.rule for f in d.findings if f.effect == "not_prepared"} >= {"min_score", "no_skills"}
    assert not any("Prepare" in (f.action or "") for f in d.findings)


def test_clear_job_and_api(acfg):  # noqa: F811
    d = explained(acfg, "You graduate in 2028.")
    assert d.outcome == "clear" and of(d, "graduation_year").state == "confirmed"
    acfg.apply.enabled = False
    assert "switched off" in explained(acfg, "You graduate in 2028.").summary
    acfg.apply.enabled = True
    pipeline.advance(acfg, http())
    c = TestClient(create_app(acfg), base_url="http://127.0.0.1:8000")
    d = c.get(f"/opportunities/{JOB}").json()["decision"]
    assert d["outcome"] == "started" and "preparing" in d["summary"]


def test_work_authorization_counts_only_when_it_is_about_permission():
    def verdict(quote):
        el = eligibility.evaluate(title="Software Engineer Intern", location="Pittsburgh",
                                  jd_text=quote, ex=extracted(work_authorization=[quote]),
                                  grad_year=2028)  # fmt: skip
        return next(r for r in el.reasons if r.rule in (
            "work_authorization", "location", "visa_offered", "applicant_location", "legal_status",
            "no_sponsorship"))  # fmt: skip

    # filed under work authorization by the extractor, seen live
    assert verdict("Ability to work onsite in Pittsburgh, Monday through Friday."
                   ).verdict == "UNCERTAIN"  # fmt: skip
    assert verdict("We provide visa sponsorship for interns.").rule == "visa_offered"
    for q in ("US based applicants only", "Must be a US Person due to the nature of the work",
              "candidates must be authorized to work in the United States.",
              "Ability to meet the employment eligibility requirements for the location.",
              "We are unable to provide visa sponsorship."):  # fmt: skip
        assert verdict(q).verdict == "INELIGIBLE", q
