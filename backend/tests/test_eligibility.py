"""What a posting says about who may apply, on sentences from real postings (public boards) and
short SYNTHETIC ones. The candidate studies in India and graduates in June 2028."""

from __future__ import annotations

import pytest

from ia.opportunities import eligibility

from .test_explain import acfg, explained, extracted, of, tcfg  # noqa: F401  (fixtures)

GRAD = "You graduate in 2028."
MONGODB = ("Must be authorized to work in Ireland and provide the Company with copies of all "
           "relevant documents, if requested. Company sponsorship may be available for eligible "
           "candidates applying for certain roles.")  # fmt: skip
QATAR = ("For those applying based in Qatar: Residency and employment in Qatar requires certain "
         "permissions (visa and permits) issued by the Qatari authorities.\nScale will work with "
         "successful candidates to support the visa application process.")  # fmt: skip


def check(jd: str, loc: str = "New York, NY", **ex) -> tuple[str, dict[str, eligibility.Reason]]:
    el = eligibility.evaluate(title="Software Engineer Intern", location=loc, jd_text=jd,
                              ex=extracted(**ex), grad_year=2028, grad_month=6)  # fmt: skip
    for r in el.reasons:
        assert r.quote is None or r.quote in (*jd.split("\n"), jd) or r.quote in jd
    return eligibility.status(el.verdict, el.reasons_dicts()), {r.rule: r for r in el.reasons}


@pytest.mark.parametrize(("jd", "loc", "expected", "rule"), [
    ("Open to students in India.", "Pune, India", "eligible", "location"),
    # stated and failed
    ("Must be authorized to work in the US on a permanent basis.", "Austin, TX", "ineligible",
     "no_sponsorship"),
    ("You must be authorized to work in the United States for any employer.", "Austin, TX",
     "ineligible", "no_sponsorship"),
    ("Please note that visa sponsorship is not available for this position.", "Austin, TX",
     "ineligible", "no_sponsorship"),
    ("Must be a US Person due to the nature of the work", "Austin, TX", "ineligible",
     "legal_status"),
    ("Must be an Australian citizen, and eligible to obtain and maintain a security clearance.",
     "Canberra", "ineligible", "legal_status"),
    ("US based applicants only", "Seattle", "ineligible", "applicant_location"),
    ("Currently enrolled at a university in Germany.", "Berlin", "ineligible", "enrolment"),
    ("Currently enrolled at a Danish university.", "Aarhus", "ineligible", "enrolment"),
    ("Remote. You must be based in the United States.", "Remote", "ineligible",
     "applicant_location"),
    # stated, but silent on sponsorship: not a confirmed rejection
    ("Must be authorized to work in the United States.", "Austin, TX", "likely_ineligible",
     "work_authorization"),
    ("Legally authorized to work in the United States.", "Austin, TX", "likely_ineligible",
     "work_authorization"),
    # permission is the only open question
    ("We offer visa sponsorship for this internship.", "Austin, TX", "permission_unconfirmed",
     "visa_offered"),
    ("Must be authorized to work in the US.\nWe provide visa sponsorship.", "Austin, TX",
     "permission_unconfirmed", "visa_offered"),
    (MONGODB, "Dublin", "permission_unconfirmed", "visa_possible"),
    (QATAR, "Doha, Qatar", "permission_unconfirmed", "visa_possible"),
    ("While we cannot guarantee your visa, we have been successful in sponsoring candidates.",
     "Austin, TX", "permission_unconfirmed", "visa_possible"),
    ("Build things.", "Berlin", "permission_unconfirmed", "location"),
    ("Build things.", "Remote", "permission_unconfirmed", "location"),
    ("Ability to work onsite in Pittsburgh, Monday through Friday.", "Pittsburgh",
     "permission_unconfirmed", "location"),
    ("You must be based in San Francisco, five days a week.", "San Francisco",
     "permission_unconfirmed", "location"),
    ("We offer visa sponsorship.\nWe cannot sponsor visas for interns.", "Austin, TX",
     "permission_unconfirmed", "permission_unclear"),
    ("E-Verify confirms a candidate's eligibility to work in the United States.", "Austin, TX",
     "permission_unconfirmed", "location"),
    ("Do you require visa sponsorship?", "Austin, TX", "permission_unconfirmed", "location"),
])  # fmt: skip
def test_who_may_apply(jd, loc, expected, rule):
    # with and without the extractor filing the sentence: the answer comes from the posting
    for filed in ([], [jd] if "\n" not in jd and "India" not in jd else []):
        state, rules = check(f"{GRAD}\n{jd}", loc, work_authorization=filed)
        if filed and rule == "location":  # the extractor insists that the sentence matters
            assert state == expected and rules.keys() & eligibility.PERMISSION
        else:
            assert state == expected and rule in rules, rules


def test_a_graduation_year_counts_only_with_a_sentence_that_says_so():
    """Seen live: Snowflake Warsaw was rejected for graduation year 2027, read from the season."""
    jd = "Software internship, summer 2027.\nMust be actively enrolled in a university program."
    for years in ([2027], [2028]):
        state, rules = check(jd, "Pune", graduation_years=years)
        assert state == "unknown" and rules["graduation_year"].verdict == "UNCERTAIN"
    state, rules = check("For the class of 2027.", "Pune", graduation_years=[2027])
    assert state == "ineligible" and rules["graduation_year"].quote == "For the class of 2027."
    # Datadog Paris: a full-time start suggests a date, but states none
    state, rules = check("Targeting a 2027 full-time start date", "Pune", graduation_years=[2027])
    assert state == "likely_ineligible" and rules["graduation_inferred"].quote


def test_missing_graduation_information_is_unknown():
    assert check("Build things.", "Pune")[0] == "unknown"


def test_postgraduate_only_needs_every_sentence_to_agree():
    for phd in ("Currently pursuing a Ph.D. in Computer Science.", "Pursuing a Master's degree."):
        assert check(f"{GRAD}\n{phd}", "Pune")[0] == "ineligible"
    assert check(f"{GRAD}\nPursuing a Ph.D. or bachelor's degree in CS.", "Pune")[0] == "eligible"
    state, rules = check(f"{GRAD}\nPursuing a Master's degree.\nUndergraduate students enrolled in "
                         "CS may apply.", "Pune")  # fmt: skip
    assert state == "unknown" and rules["degree_level"].verdict == "UNCERTAIN"


def test_branch_and_cgpa_are_named_never_decided():
    """Rubrik Bangalore: "Circuital branches only" and "CGPA 8 and above" were not reported."""
    state, rules = check(f"{GRAD}\nCircuital branches only\nCGPA 8 and above", "Bangalore")
    assert state == "likely_ineligible"
    assert rules["branch_only"].verdict == rules["cgpa"].verdict == "UNCERTAIN"
    assert check(f"{GRAD}\nCGPA 8 and above", "Bangalore")[0] == "unknown"


def test_explanation_shows_the_state_and_every_permission_sentence(acfg):  # noqa: F811
    d = explained(acfg, f"{GRAD}\n{MONGODB}", loc="Dublin")
    f = of(d, "visa_possible")
    assert (d.eligibility, d.outcome) == ("permission_unconfirmed", "not_prepared")
    assert len(f.evidence) == 2 and "sponsorship may be" in f.evidence[0]
    d = explained(acfg, "Must be authorized to work in the United States.", loc="Austin, TX")
    f = of(d, "work_authorization")
    assert (d.eligibility, d.outcome) == ("likely_ineligible", "rejected")
    assert d.summary.startswith("Probably ruled out") and "sponsor" in f.action
    d = explained(acfg, f"{GRAD}\nCircuital branches only", status="SHORTLISTED")
    assert (d.eligibility, d.outcome) == ("likely_ineligible", "held_back")


def test_preferences_never_change_eligibility(acfg):  # noqa: F811
    d = explained(acfg, GRAD, score=5, matched=(), title="Research Intern")
    assert d.outcome == "not_prepared" and d.eligibility == "eligible"
