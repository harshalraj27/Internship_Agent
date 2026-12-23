"""What a posting says about who may apply, on sentences from real postings (public boards) and
short SYNTHETIC ones. The candidate studies in India and graduates in June 2028."""

from __future__ import annotations

import time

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


# ---- education conditions no rule can decide (e5). Before, all of these were "eligible".
@pytest.mark.parametrize(("line", "why"), [
    # the two sentences that showed the gap
    ("This one is for people deep into their dissertation.", "dissertation"),
    ("You study at TU Munich.", "named university"),
    ("You will be writing your thesis with us.", "dissertation"),
    ("Currently studying at University of Oxford, or University of Cambridge.", "named university"),
    ("Open to students of Stanford University.", "named university"),
    ("IIT Bombay students only.", "named university"),
    ("Must attend Carnegie Mellon University.", "named university"),
    ("PhD required.", "postgraduate"),
    ("M.Tech./M.S./Ph.D. in AI/ML or related disciplines.", "postgraduate"),
    ("We are looking for research-oriented M.S./Ph.D. scholars.", "postgraduate"),
    ("Must be enrolled in a graduate program.", "postgraduate"),
    ("Currently pursuing a graduate degree in Computer Science", "postgraduate"),
    ("Internships are open to graduate-level candidates.", "postgraduate"),
    ("Master's degree in Data Science or equivalent practical experience.", "postgraduate"),
    ("A completed BS degree, with an MS or PhD in progress", "already completed"),
    ("You hold a bachelor's degree.", "already completed"),
    ("This role is for recent graduates.", "already completed"),
    ("We take students in their final year of study.", "year of study"),
    ("Currently in your junior year of an undergraduate program", "year of study"),
    ("Current high school students.", "another kind"),
    ("You must be enrolled in a co-op program.", "another kind"),
    # degree names no rule knows
    ("Currently pursuing a Laurea in Informatica.", "no rule recognises"),
    ("Enrolled in a Kandidatuddannelse.", "no rule recognises"),
    ("Candidates for the Staatsexamen.", "postgraduate"),
    # a wish does not excuse the condition next to it
    ("You study at TU Munich; German is a plus.", "named university"),
    ("Nice to have: Rust\nRequirements:\nPhD required.", "postgraduate"),
    ("Good English is a plus\nPhD required.", "postgraduate"),
    ("Must be enrolled at TU Munich, German preferred.", "named university"),
    # nor does talk of the team, of pay or of something else that is not needed
    ("Our research team is looking for PhD students.", "postgraduate"),
    ("You study at TU Munich and will join our team.", "named university"),
    ("Apply if you are studying at TU Munich.", "named university"),
    ("PhD students only, $60 per hour.", "postgraduate"),
    ("PhD required, no work experience needed.", "postgraduate"),
])  # fmt: skip
def test_an_education_condition_no_rule_can_decide_is_unknown(line, why):
    state, rules = check(f"{GRAD}\n{line}", "Pune, India")
    r = rules["education_unclear"]
    assert (state, r.verdict) == ("unknown", "UNCERTAIN")
    assert why in r.reason and r.quote and r.quote in line


@pytest.mark.parametrize("line", [
    # met by a bachelor's student, or read by an existing rule
    "Bachelor's degree required.",
    "Currently enrolled students.",
    "Currently pursuing a Bachelor's, Master's or PhD degree in Computer Science.",
    "Pursuing or recently completed a degree in Computer Science or a related field",
    "Currently pursuing a B.S. or higher in Computer Science",
    "Must be enrolled in an accredited college or university program during the internship.",
    "Students enrolled in undergraduate or masters programs are welcome to apply.",
    "At least 1 year of university education, or equivalent work experience.",
    "For final-year students of the class of 2028.",  # the graduation date answers this
    # wishes and invitations
    "Master's preferred.",
    "Pursuing a degree in CS; a PhD is a plus.",
    "PhD students are also encouraged to apply.",
    "Nice to have:\n- Master's degree in Machine Learning\n- Experience writing a thesis",
    # said to be unnecessary
    "No particular degree is required.",
    "A PhD is not required.",
    # incidental mentions
    "You will work with researchers from Stanford University.",
    "Our founders met at MIT and hold PhDs.",
    "Jane Doe (CTO & Co-founder): PhD in Computer Science from Harvard University.",
    "Our customers are schools, colleges and universities.",
    "We build tools that help students learn.",
    "Read recent academic research and present it to the team.",
    "Experience through coursework, a thesis, research or student teams.",
    "Write your own SQL queries to test a hypothesis.",
    # words that only look like degrees
    "Astera is seeking an AMS Design Engineer Intern for mixed-signal systems.",
    "Work with MS Office, master data and a Scrum Master.",
    "Work with junior and senior engineers.",
    "Working towards a proficiency in Python.",
    "The rate is $57/hr for Bachelors.\nMaster's $61/hour",
    "Grow while pursuing a career in robotics.",
])  # fmt: skip
def test_other_mentions_of_education_change_nothing(line):
    state, rules = check(f"{GRAD}\n{line}", "Pune, India")
    assert state == "eligible" and "education_unclear" not in rules


def test_an_unread_condition_never_softens_a_stated_one():
    unread = "You study at TU Munich."
    for jd, loc, expected in [
        ("Currently pursuing a Ph.D. in Computer Science.", "Pune, India", "ineligible"),
        ("Must be a US Person.", "Austin, TX", "ineligible"),
        ("You must be graduating in 2026.", "Pune, India", "ineligible"),
        ("Must be authorized to work in the United States.", "Austin, TX", "likely_ineligible"),
        # permission is no longer the only open question
        ("We offer visa sponsorship for this internship.", "Austin, TX", "unknown"),
    ]:
        text = jd if "graduating" in jd else f"{GRAD}\n{jd}"
        assert check(f"{text}\n{unread}", loc)[0] == expected, jd


def test_a_degree_condition_with_another_route_is_unknown():
    state, rules = check(f"{GRAD}\nPursuing a Master's degree or equivalent practical experience.",
                         "Pune, India")  # fmt: skip
    assert state == "unknown" and rules["degree_level"].verdict == "UNCERTAIN"
    assert "another route" in rules["degree_level"].reason
    state, _ = check(f"{GRAD}\nPursuing a Master's degree or an equivalent degree.", "Pune, India")
    assert state == "ineligible"  # an equivalent degree is still a postgraduate one


def test_conflicting_education_conditions_are_unknown():
    state, rules = check(f"{GRAD}\nPursuing a Bachelor's degree.\nPhD required.", "Pune, India")
    assert state == "unknown" and rules["education_unclear"].quote == "PhD required."


def test_several_conditions_in_one_posting_are_each_reported():
    state, rules = check("You graduate in 2028.\nMinimum CGPA of 8.\nPursuing a Bachelor's degree."
                         "\nOpen only to final-year students.", "Pune, India")  # fmt: skip
    assert state == "unknown"
    assert rules["graduation_year"].verdict == "ELIGIBLE"
    assert rules["cgpa"].verdict == rules["education_unclear"].verdict == "UNCERTAIN"


def test_an_unread_education_condition_is_explained_and_not_prepared(acfg):  # noqa: F811
    line = "This one is for people deep into their dissertation."
    for status in ("NEW", "SHORTLISTED"):
        d = explained(acfg, f"{GRAD}\n{line}", status=status)
        f = of(d, "education_unclear")
        assert d.outcome == "held_back" and (f.state, f.effect) == ("unknown", "held_back")
        assert f.evidence == [line] and f.requirement == "Studies the posting asks for"
        assert "ask the employer" in f.action


@pytest.mark.parametrize("text", [
    "You study " + "at the " * 3000 + "must (a, b) student of Aaa " * 2000,
    "a" * 60_000 + "!",
    "(" * 20_000 + " must be a student at Stanford University",
])
def test_a_hostile_posting_does_not_hang_the_check(text):
    start = time.perf_counter()
    eligibility.unread_studies(text)
    assert time.perf_counter() - start < 20  # 2 s here; 80 s before the text was read in pieces
