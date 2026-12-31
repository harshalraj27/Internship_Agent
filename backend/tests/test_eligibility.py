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


def asks(*lines: str) -> list[eligibility.Reason]:
    return eligibility.unread_studies("\n".join(lines))


# e6: conditions that a word of preference in the same sentence used to hide
@pytest.mark.parametrize("line", [
    # as posted by Robinhood and Element Biosciences
    "Currently enrolled in a full-time graduate program, ideally in Business, Human Resources, "
    "Organizational Behavior, or a related field; prior HR experience (internship, co-op, or "
    "similar) preferred",
    "Junior or Senior year student in Bachelor/Master degree program in Biology/Molecular "
    "Biology/Genetics or a related field of study – Advanced Degrees are a plus",
    "Python is a plus, and you must be enrolled in a PhD program.",
    "You must be enrolled in a Master's program and German is a plus.",
    "Must be a PhD student, preferably in physics.",
    "Ideally you know Rust, and you must be a graduate student.",
    "Must be a rising senior, Python preferred, and must study at ETH Zurich.",
    "You are a master's student - teaching experience is a plus.",
    "Knowledge of Go is preferred and a Master's degree is required.",
])
def test_a_preference_hides_only_what_it_describes(line):
    assert check(f"{GRAD}\n{line}", "Pune, India")[0] == "unknown"


@pytest.mark.parametrize("line", [
    "Graduate degrees are preferred, but not a must.",
    "Ideally, you are pursuing a PhD.",
    "A Master's degree in CS, statistics, or a related field preferred.",
    "Must be enrolled in a Bachelor’s program, rising Junior or Seniors preferred.",
    "Enrolled in a bachelor's program, ideally in your third year of college.",
    "Currently enrolled in a bachelor's program and a master's degree is a plus.",
    "Desired level: 4th year undergraduate",
    "Final year student preferred.",
])
def test_a_preference_is_still_no_requirement(line):
    assert check(f"{GRAD}\n{line}", "Pune, India")[0] == "eligible"
    assert not asks(line)


@pytest.mark.parametrize("line", [
    "Minimum 5th semester completed; at least 12 months remaining before graduation",
    "You’re enrolled full time in Computer Science, Computer Engineering, or a related field as a "
    "rising undergraduate senior or a master’s student, or you have equivalent experience.",
    "We offer opportunities for students entering or currently in their junior or senior years at "
    "an accredited community college, college, or university",
    "Exceptional Junior level undergraduate.",
    "We are seeking exceptional rising college seniors to join our team.",
    "Senior or Graduate Student majoring in biomedical engineering, biology, or pharmacy.",
    "Minimum Education Level: Masters",
    "Candidates must be a 2L student pursuing a J.D. degree at an accredited university",
    "Currently a 1L or 2L at an ABA accredited law school.",
    "Currently enrolled in an ABA-accredited law school or a recent law graduate.",
    "Be in year 2 or 3 of your law degree during the internship.",
    "Current law students (JD) are eligible to apply.",
])
def test_wordings_the_audit_found_missing_are_unknown(line):
    state, rules = check(f"{GRAD}\n{line}", "Pune, India")
    assert state == "unknown" and rules["education_unclear"].verdict == "UNCERTAIN"


@pytest.mark.parametrize("line", [
    "Experience with AMS, ERP and MS Office required.",
    "Our customers are law students.",
    "You will build tools for graduate students.",
    "You will help students pass their JD exam.",
    "The first semester of the fiscal plan is busy.",
    "A 3L bottle is required for the lab.",
    "Work with senior level engineers.",
    "12 months remaining on the contract.",
    "Graduating within a year, potential path to full time.",
    "This is ideal for a rising college senior who sees brand as a craft.",
])
def test_words_that_only_look_like_studies_change_nothing(line):
    assert check(f"{GRAD}\n{line}", "Pune, India")[0] == "eligible"


def test_another_route_is_named_in_the_reason():
    [r] = asks("Rising undergraduate senior, or equivalent experience.")
    assert "it also names another route" in r.reason
    assert "another route" not in asks("Must be a rising undergraduate senior.")[0].reason


@pytest.mark.parametrize(("line", "condition"), [
    # as posted by Bitmovin
    ('Bitmovin wants to give top "computer science" and "software engineering" students from '
     "universities and technical schools like HTL valuable work experience and also support them "
     "in writing their diploma thesis during a paid internship.", False),
    ("We support students in writing their thesis.", False),
    ("You may write your thesis with us.", False),
    ("There is an opportunity to write your bachelor thesis during the internship.", False),
    ("Optional: write your thesis with us.", False),
    ("Thesis supervision is available.", False),
    ("You will write your master's thesis with us.", True),
    ("This internship requires you to write a thesis.", True),
    ("Applicants must be writing their bachelor thesis.", True),
    ("Looking for students who want to write their diploma thesis in our lab.", True),
    ("We support you in writing your thesis, which you must finish here.", True),
])
def test_a_thesis_is_a_condition_only_when_it_is_asked_for(line, condition):
    assert bool(asks(line)) is condition


def test_every_education_condition_is_kept_the_strictest_first(acfg):  # noqa: F811
    # as posted by ISO New England, which showed only the first of these
    year = ("To be eligible for the internship candidate must have completed at least the first "
            "year of college and be currently enrolled in a four year or graduate-level academic "
            "program.")  # fmt: skip
    wish = "A PhD in power systems is preferred."
    invite = "Exceptional undergraduates are encouraged to apply."
    lines = [year, wish, invite, "Minimum Education Level: PhD"]
    assert [r.quote for r in asks(*lines)] == ["Minimum Education Level: PhD", year]
    d = explained(acfg, "\n".join([GRAD, *lines]))
    shown = [(f.rule, f.state, f.evidence[0]) for f in d.findings if f.rule.startswith("education")]
    assert shown == [
        ("education_unclear", "unknown", "Minimum Education Level: PhD"),
        ("education_unclear", "unknown", year),
        ("education_note", "not_a_requirement", invite),
        ("education_note", "not_a_requirement", wish),
    ]
    assert d.eligibility == "unknown" and d.outcome == "held_back"


def test_contradicting_conditions_are_both_shown_and_a_stated_one_still_decides():
    lines = ["Must be currently enrolled in a PhD program.", "Open only to rising seniors."]
    el = eligibility.evaluate(title="Intern", location="Pune, India", jd_text="\n".join(lines),
                              ex=None, grad_year=2028, grad_month=6)  # fmt: skip
    got = {r.quote: r.verdict for r in el.reasons if r.quote}
    assert got[lines[0]] == "INELIGIBLE" and got[lines[1]] == "UNCERTAIN"
    assert el.verdict == "INELIGIBLE"


@pytest.mark.parametrize("text", [
    "ideally a PhD, " * 5000,
    "Must be a student, German is a plus, and " * 2500,
    "support them in writing their thesis and " * 2500,
    "\n".join(f"Must be a PhD student in field {i}." for i in range(3000)),
])
def test_long_wishes_and_many_conditions_stay_bounded(text):
    start = time.perf_counter()
    assert len(eligibility.unread_studies(text)) <= 10
    assert len(eligibility.education_notes(text)) <= 10
    assert time.perf_counter() - start < 20


# e7: a preference reaches no further than its own phrase, and another way in is shown as one


@pytest.mark.parametrize("line", [
    "Must be a rising senior, final-year students preferred",
    "Currently pursuing a graduate degree, with PhD candidates preferred",
    "Currently pursuing a graduate degree, with PhD candidates preferred, in electrical "
    "engineering, power system engineering, or a related field.",
    # other education levels and conditions
    "Must be enrolled in a Master's program, PhD candidates preferred.",
    "You must study at TU Munich, master's students preferred.",
    "Must be writing your thesis, students from TU Munich preferred.",
    "You must be a law student, candidates with Python preferred.",
    "You are a rising senior, international students preferred.",
    # other words of preference and other punctuation
    "Must be a rising senior; final-year students preferred.",
    "Must be a rising senior – final-year students are preferred.",
    "Must be a rising senior - final-year students desired.",
    "Must be a rising senior (final-year students preferred).",
    "Must be a rising senior, final-year students are a plus.",
    "Must be a rising senior, ideally a final-year student.",
    "Must be a rising senior, preferred majors: physics.",
    "Must be a rising senior, nice to have: Go.",
    # the preference first
    "Final-year students preferred, must be a rising senior.",
    "PhD candidates preferred; must be a rising senior.",
    "PhD candidates preferred, currently a rising senior.",
    "Python is a plus, enrolled in a PhD program.",
    # more than one of either
    "Must be a rising senior and enrolled at ETH Zurich, PhD candidates preferred.",
    "Must be a rising senior, final-year students preferred, PhD candidates a plus.",
    "Must be enrolled in an engineering, math, or physics PhD program, Python preferred.",
])  # fmt: skip
def test_a_preference_never_hides_the_condition_beside_it(line):
    status, reasons = check(f"{GRAD}\n{line}", "Pune, India")
    assert status == "unknown"
    # which of the two rules names it depends on whether only postgraduates are asked for
    assert line in [reasons[r].quote for r in ("education_unclear", "degree_level")
                    if r in reasons and reasons[r].verdict == "UNCERTAIN"]  # fmt: skip
    assert all(line != s or "only a preference" in why or "another route" in why
               for why, s in eligibility.education_notes(line))  # fmt: skip


def test_all_conditions_of_a_mixed_sentence_are_kept():
    line = "Must be a rising senior and enrolled at ETH Zurich, PhD candidates preferred."
    (reason,) = eligibility.unread_studies(line)
    assert "named university" in reason.reason and "year of study" in reason.reason
    assert "postgraduate" not in reason.reason  # that is the preference


def test_the_preference_in_a_mixed_sentence_is_named_by_its_own_words():
    line = "Must be a rising senior, final-year students preferred"
    assert eligibility.education_notes(line) == [
        ("only a preference: “final-year students preferred”", line)]  # fmt: skip


@pytest.mark.parametrize("line", [
    "Master's, PhD candidates preferred.",
    "Rising seniors, final-year students and PhD candidates preferred.",
    "Master's students, PhD candidates and postdocs preferred.",
    "A Master's in CS, statistics, or a related field preferred.",
    "Must be enrolled in a bachelor's program, junior and senior standing preferred.",
    "Must be enrolled in a bachelor's program, master's in CS, statistics, or a related field "
    "preferred.",
    "Currently enrolled in a bachelor's program, with PhD candidates preferred.",
    "If you are pursuing a PhD, that is a plus.",
    "Students currently pursuing a Master's degree are preferred.",
    "Ideally, you are currently pursuing a PhD.",
    "Ideally a CS major, pursuing a PhD.",
    "A PhD is preferred, not required.",
    "A PhD, preferred.",
])  # fmt: skip
def test_a_list_that_is_only_preferred_is_still_no_condition(line):
    assert check(f"{GRAD}\n{line}", "Pune, India")[0] == "eligible"


@pytest.mark.parametrize("jd, ways", [
    ("Must be a rising senior, or equivalent experience.", ["or equivalent experience"]),
    ("Must be a rising senior.\nOr equivalent experience.", ["Or equivalent experience"]),
    ("Must be a rising senior.\nOr you have equivalent experience.",
     ["Or you have equivalent experience"]),
    ("Must be a rising senior; or you have equivalent experience.",
     ["or you have equivalent experience"]),
    ("You’re enrolled full time in Computer Science as a rising undergraduate senior or a "
     "master’s student, or you have equivalent experience.",
     ["or you have equivalent experience"]),
    ("Must be a graduate student, or equivalent practical experience, or self-taught.",
     ["or equivalent practical experience", "or self-taught"]),
])  # fmt: skip
def test_another_way_in_is_shown_apart_and_the_condition_stays(jd, ways):
    status, reasons = check(f"{GRAD}\n{jd}", "Pune, India")
    assert status == "unknown"  # the condition is not dropped
    assert "it also names another route" in reasons["education_unclear"].reason
    assert [why for why, _ in eligibility.education_notes(jd)] == [
        f"another route the posting names: “{way}”" for way in ways]  # fmt: skip


@pytest.mark.parametrize("jd", [
    "Must hold a Master's degree or equivalent degree.",
    "PhD, or foreign equivalent, is required.",
    "Must be a graduate student with experience in Python or equivalent experience in R.",
    "Must be a graduate student; 2 years of Python or equivalent experience.",
    "Must be a graduate student and have equivalent experience.",
    "Must be a graduate student, or equivalent experience preferred.",
    "Must be a graduate student, or equivalent experience is not accepted.",
    "Must be a graduate student.\n3 years of Go.\nOr equivalent experience.",
    "Must be a graduate student; only applicants with a work permit will be considered.",
    "Must be a graduate student, only applicants with a work permit will be considered.",
])  # fmt: skip
def test_wording_that_only_looks_like_another_way_in(jd):
    (reason,) = eligibility.unread_studies(jd)
    assert "another route" not in reason.reason
    assert not [why for why, _ in eligibility.education_notes(jd) if "another route" in why]


def test_only_a_real_way_in_softens_a_postgraduate_only_posting():
    firm = "Currently pursuing a PhD in Computer Science"
    assert check(f"{firm}.")[0] == "ineligible"
    assert check(f"{firm}, or you have equivalent experience.")[0] == "unknown"
    assert check(f"{firm}.\nOr you have equivalent experience.")[0] == "unknown"
    limit = "only applicants with a permit will be considered."
    assert check(f"{firm}; {limit}")[0] == "ineligible"


# e8: the postgraduate-only rule reads preferences the way the rest of the rules do


@pytest.mark.parametrize("line", [
    "If you're pursuing a PhD, that's a plus.",
    "If you’re pursuing a PhD, that’s a plus.",
    "If you're pursuing a PhD, that would be a plus.",
    "If you're pursuing a PhD, that'd be a plus.",
    "If you're pursuing a PhD, it's a plus.",
    "If you're pursuing a PhD, that's definitely a huge plus.",
    "If you are pursuing a Master's, or a PhD, that's a plus.",
    "If you're pursuing a PhD – that's a plus.",
    "Pursuing a PhD (that's a plus).",
    "Pursuing a PhD is an advantage.",
    "Pursuing a PhD is an asset.",
    "Pursuing a PhD is desirable.",
    "A plus if you have started or are pursuing a PhD.",
    "Plus if you are pursuing a PhD.",
    "It's a plus if you're pursuing a PhD.",
    "Are you pursuing a PhD? That's a plus.",
    "Pursuing a PhD is not required.",
    "Pursuing a PhD isn't required.",
    "Pursuing a PhD is not necessary, but it's a plus.",
    "Nice to have:\n- Currently pursuing a PhD",
    "In addition, the following would be an advantage:\n- Currently pursuing a PhD",
])  # fmt: skip
def test_a_phd_that_is_only_a_plus_rejects_nobody(line):
    assert check(f"{GRAD}\n{line}", "Pune, India")[0] == "eligible"


@pytest.mark.parametrize("line", [
    "Must be pursuing a PhD.",
    # the plus is something else
    "Currently pursuing a PhD; if you know Go, that's a plus.",
    "Currently pursuing a PhD, and if you know Go, that's a plus.",
    "Must be pursuing a PhD, it's a plus if you know Go.",
    "Must be pursuing a PhD. If you know Go, that's a plus.",
    "Currently pursuing a PhD, work experience not required.",
    # a condition that is praised is still one
    "Must be pursuing a PhD, that's a plus.",
    "Must be pursuing a PhD. That's a plus.",
    # the opposite of a preference
    "Pursuing a PhD is not a plus, it is required.",
    "Pursuing a PhD is required, not just a plus.",
    "Pursuing a PhD is not optional.",
    # the same words with another meaning
    "Currently pursuing a PhD plus two years of Python.",
    "Currently pursuing a PhD to give our customers a competitive advantage.",
    "Currently pursuing a PhD, and take advantage of our mentoring.",
])  # fmt: skip
def test_a_phd_that_is_asked_for_still_decides(line):
    assert check(f"{GRAD}\n{line}", "Pune, India")[0] == "ineligible"


@pytest.mark.parametrize("line", [
    "Must be a rising senior; if you're pursuing a PhD, that's a plus.",
    "Must be a rising senior, and if you're pursuing a PhD, that's a plus.",
    "Must be a rising senior. If you're pursuing a PhD, that's a plus.",
    "Must be a rising senior, a plus if you're pursuing a PhD.",
    "If you're pursuing a PhD, that's a plus, but you must be a rising senior.",
    "You must be a rising senior, that's a plus.",
    "You are a rising senior, it's a plus that you know Go.",
    "Rising senior, prior experience not required.",
    "You are a rising senior who is a huge asset to teams.",
])  # fmt: skip
def test_a_plus_leaves_the_other_condition_in_place(line):
    status, reasons = check(f"{GRAD}\n{line}", "Pune, India")
    assert status == "unknown"
    assert "year of study" in reasons["education_unclear"].reason


def test_a_line_of_dashes_is_no_sentence():
    assert check(f"{GRAD}\n---\nIf you're pursuing a PhD, that's a plus.\n--",
                 "Pune, India")[0] == "eligible"  # fmt: skip


# e9: where a remote job is open to, said without a "must"
@pytest.mark.parametrize(("jd", "ruled_out"), [
    ("This position is fully remote and can be based anywhere in the U.S.", True),
    ("Core Platform, Paris / Hybrid / Remote (Europe)", True),
    ("Remote within Canada.", True),
    ("You can work remotely from anywhere in the United States.", True),
    ("Our team is remote across Europe and Asia.", False),
    ("Remote (Europe or India)", False),
    ("Work from anywhere in the world, remote in the US or abroad worldwide.", False),
    ("We are a remote company with an office in the United States.", False),
    ("Remote (we use Slack in US hours)", False),
    ("Location: Remote, USA", True),
    ("Remote - Europe", True),
    ("Remote (US or Canada)", True),
    ("Our team is fully remote within Europe.", False),
    ("Remote (US time zones)", False),
    ("Remote (US preferred)", False),
    ("Remote (American company)", False),
    ("Remote (Bangalore) or remote (US)", False),
    ("Remote (Europe).\nRemote (India).", False),
    ("You will work with customers remote in the US.", False),
])  # fmt: skip
def test_remote_jobs_open_only_to_another_country(jd, ruled_out):
    state, rules = check(f"{GRAD}\n{jd}", "Remote")
    assert ("applicant_location" in rules) == ruled_out, rules
    assert (state == "ineligible") == ruled_out
    # the extractor files the country as a location; the posting's own field still says remote
    assert ("applicant_location" in check(f"{GRAD}\n{jd}", "Remote", locations=["U.S."])[1]
            ) == ruled_out  # fmt: skip
    # the same words in a job that is in India say nothing about who may apply
    assert "applicant_location" not in check(f"{GRAD}\n{jd}", "Pune, India")[1]
