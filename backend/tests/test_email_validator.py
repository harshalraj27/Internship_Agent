"""The §4.3 email validator on SYNTHETIC inputs ("Test Person", "Acme", "Widget Tracker").

The caveat case mirrors the real structure (a 30/40 benchmark result with an attached caveat
claim) with invented wording; the owner's real claims are not committed fixtures.
"""

from __future__ import annotations

import pytest

from ia.core.ai.schemas import ComposeClaim, ComposePage, EmailComposeInput, EmailComposeOutput
from ia.core.config import REPO_ROOT
from ia.outreach import validate

TAX = {"python": ["Python"], "fastapi": ["FastAPI"], "docker": ["Docker"], "pytorch": ["PyTorch"]}
CLAIMS = [
    ComposeClaim(id="C-W-001", text="Built Widget Tracker with FastAPI and Docker.",
                 kind="project", project="Widget Tracker", project_status="completed",
                 skills=["fastapi", "docker"]),
    ComposeClaim(id="C-W-002", text="Fixed 30/40 (75%) of the sampled benchmark tasks.",
                 kind="metric", project="Widget Tracker", project_status="completed",
                 caveats=["C-W-003"]),
    ComposeClaim(id="C-W-003", text="The results are not comparable with published scores.",
                 kind="project", project="Widget Tracker", project_status="completed",
                 caveat_of=["C-W-002"]),
    ComposeClaim(id="C-S-001", text="Building Sprocket Server, an inference service, in progress.",
                 kind="project", project="Sprocket Server", project_status="in_progress",
                 qualifier="in_progress"),
    ComposeClaim(id="C-R-001", text="Developed diffusion models during a research internship.",
                 kind="experience", project="Research", project_status="ended"),
]  # fmt: skip
JD = "Acme is hiring a Software Engineering Intern in Bengaluru. You will write Python services."
PAGE = "Acme builds search for 2,000 small teams. Our engineers use PyTorch every day."


def inp(**kw) -> EmailComposeInput:
    base = dict(
        kind="cold", word_limit=150, company="Acme", role_title="Software Engineering Intern",
        recipient_name="Pat Doe", jd_text=JD, claims=CLAIMS, skills_taxonomy=TAX,
        banned_phrases=validate.load_list(REPO_ROOT / "config" / "banned_phrases.txt"),
        comparison_terms=validate.load_list(REPO_ROOT / "config" / "comparison_terms.txt"),
    )  # fmt: skip
    return EmailComposeInput(**{**base, **kw})


def out(*sentences, subject="Software engineering internship at Acme") -> EmailComposeOutput:
    return EmailComposeOutput(subject=subject, sentences=list(sentences))


S_JOB = {"text": "I saw that Acme is hiring a Software Engineering Intern in Bengaluru.",
         "kind": "opportunity_fact",
         "jd_quote": "Acme is hiring a Software Engineering Intern in Bengaluru"}  # fmt: skip
S_FACT = {"text": "I built Widget Tracker with FastAPI and Docker.", "kind": "candidate_fact",
          "claim_ids": ["C-W-001"]}  # fmt: skip
S_CONN = {"text": "I would welcome a short conversation about the role.", "kind": "connective"}


def errs(o, i=None) -> list[str]:
    return validate.check(i or inp(), o)


def test_a_clean_email_passes():
    assert errs(out(S_JOB, S_FACT, S_CONN)) == []


@pytest.mark.parametrize(
    ("sentence", "needle"),
    [
        ({"text": "I built Widget Tracker with FastAPI.", "kind": "candidate_fact"}, "cite >=1"),
        ({**S_FACT, "claim_ids": ["C-NOPE"]}, "not in this task"),
        ({**S_FACT, "text": "I built Widget Tracker with FastAPI in 3 weeks."}, "numbers not in"),
        ({**S_FACT, "text": "I built Widget Tracker with FastAPI and PyTorch."}, "skill terms"),
        ({**S_JOB, "jd_quote": "Acme is hiring interns in Pune"}, "not found verbatim"),
        ({**S_JOB, "text": "Acme is hiring 5 interns in Bengaluru."}, "numbers not in the JD"),
        ({**S_JOB, "text": "I built search for Acme in Bengaluru."}, "may not state what"),
        ({"text": "I have 2 ideas for Acme.", "kind": "connective"}, "no numbers"),
        ({"text": "I enjoy Python work at Acme.", "kind": "connective"}, "no skill terms"),
        (
            {"text": "I improved latency for teams like Acme.", "kind": "connective"},
            "may not state",
        ),
        ({"text": "Hi Pat, I am writing about Acme.", "kind": "connective"}, "greeting"),
        ({"text": "See https://example.com for Acme.", "kind": "connective"}, "no URLs"),
        ({**S_CONN, "claim_ids": ["C-W-001"]}, "must not carry claim_ids"),
    ],
)
def test_sentence_rules(sentence, needle):
    e = errs(out(S_JOB, sentence))
    assert any(needle in x for x in e), e


def test_caveat_claim_is_never_cited_alone():
    s = {"text": "My results are not comparable with published scores.",
         "kind": "candidate_fact", "claim_ids": ["C-W-003"]}  # fmt: skip
    assert any("never cited on its own" in x for x in errs(out(S_JOB, s)))
    both = {**s, "text": "I fixed 30/40 (75%) of sampled tasks; the results are not comparable "
            "with published scores.", "claim_ids": ["C-W-002", "C-W-003"]}  # fmt: skip
    assert errs(out(S_JOB, both)) == []  # the caveat's own wording is allowed with its result


def test_caveated_result_bans_comparison_language_anywhere():
    res = {"text": "I fixed 30/40 (75%) of the sampled benchmark tasks.",
           "kind": "candidate_fact", "claim_ids": ["C-W-002"]}  # fmt: skip
    assert errs(out(S_JOB, res)) == []
    cmp1 = {**res, "text": "I fixed 30/40 (75%) of the tasks, which outperforms GPT-4."}
    e = errs(out(S_JOB, cmp1))
    assert any("comparison terms" in x and "outperforms" in x for x in e), e
    cmp2 = {"text": "That is on par with the leaderboard at Acme.", "kind": "connective"}
    assert any("comparison terms" in x for x in errs(out(S_JOB, res, cmp2)))
    e = errs(out(S_JOB, res, subject="Acme: better than published scores"))
    assert any(x.startswith("subject: comparison term") for x in e)
    # without the caveated result, the same connective is not a caveat problem
    assert not any("comparison" in x for x in errs(out(S_JOB, S_FACT, cmp2)))


def test_in_progress_and_ended_wording():
    bad = {"text": "I completed Sprocket Server, an inference service.",
           "kind": "candidate_fact", "claim_ids": ["C-S-001"]}  # fmt: skip
    e = errs(out(S_JOB, bad))
    assert any("in progress" in x for x in e), e
    ok = {**bad, "text": "I am building Sprocket Server, an inference service, in progress."}
    assert errs(out(S_JOB, ok)) == []
    ended = {"text": "I am currently developing diffusion models in a research internship.",
             "kind": "candidate_fact", "claim_ids": ["C-R-001"]}  # fmt: skip
    assert any("past tense" in x for x in errs(out(S_JOB, ended)))


def test_company_fact_for_speculative_emails():
    i = inp(kind="speculative", jd_text=None, role_title=None,
            pages=[ComposePage(page_id=7, url="https://acme.test/blog", text=PAGE)])  # fmt: skip
    s = {"text": "Acme builds search for 2,000 small teams.", "kind": "company_fact",
         "page_id": 7, "page_quote": "Acme builds search for 2,000 small teams"}  # fmt: skip
    assert errs(out(s, S_FACT, S_CONN), i) == []
    assert any("not one of this task" in x for x in errs(out({**s, "page_id": 8}), i))
    assert any(
        "not found verbatim" in x
        for x in errs(out({**s, "page_quote": "Acme builds search for 3,000"}), i)
    )
    assert any("needs a job" in x for x in errs(out(S_JOB, S_FACT), i))


def test_whole_email_rules():
    long = {"text": " ".join(["word"] * 40) + " Acme.", "kind": "connective"}
    e = errs(out(S_JOB, long, long, long, long))
    assert any("words; the limit for cold is 150" in x for x in e)
    e = errs(out(S_FACT, {"text": "I hope this email finds you well.", "kind": "connective"},
                 subject="Internship question"))  # fmt: skip
    assert any("banned phrases" in x for x in e)
    assert any("company name 'Acme' must appear" in x for x in e)
    assert any("subject: numbers" in x for x in errs(out(S_JOB, subject="Acme intern, 2027")))


# ------------------------------------------------------------------ link sentences

REPO = "https://github.com/example/widget-tracker"
LINK_CLAIMS = [
    CLAIMS[0].model_copy(update={"repo_url": REPO}),
    *CLAIMS[1:3],
    CLAIMS[3].model_copy(update={"repo_url": "https://github.com/example/sprocket"}),
    CLAIMS[4],
]
S_LINK = {"text": f"The code for Widget Tracker is at {REPO}.", "kind": "link",
          "claim_ids": ["C-W-001"]}  # fmt: skip


def test_link_to_the_cited_projects_repo_passes():
    assert errs(out(S_JOB, S_FACT, S_LINK, S_CONN), inp(claims=LINK_CLAIMS)) == []


@pytest.mark.parametrize(
    ("sentence", "needle"),
    [
        ({**S_LINK, "text": "The code is at https://github.com/example/other."}, "must be exactly"),
        ({**S_LINK, "text": f"See {REPO} and {REPO}/issues."}, "exactly one URL"),
        ({**S_LINK, "text": "The code is on GitHub."}, "exactly one URL"),
        ({**S_LINK, "claim_ids": ["C-R-001"]}, "exactly one project that has a repo"),
        ({**S_LINK, "claim_ids": ["C-W-001", "C-S-001"]}, "exactly one project"),
        ({**S_LINK, "claim_ids": []}, "must cite >=1 claim"),
        ({**S_LINK, "text": f"It has 40 tests, see {REPO}."}, "numbers not in the cited claims"),
        ({**S_FACT, "text": f"I built Widget Tracker ({REPO})."}, "no URLs"),
        ({**S_CONN, "text": f"More at {REPO}."}, "no URLs"),
    ],
)
def test_link_rules(sentence, needle):
    found = errs(out(S_JOB, sentence, S_CONN), inp(claims=LINK_CLAIMS))
    assert any(needle in e for e in found), found


S_LINK2 = {"text": "Sprocket Server, in progress, is at https://github.com/example/sprocket.",
           "kind": "link", "claim_ids": ["C-S-001"]}  # fmt: skip


def test_two_links_to_different_repos_pass():
    assert errs(out(S_JOB, S_LINK, S_LINK2, S_CONN), inp(claims=LINK_CLAIMS)) == []


def test_same_repo_linked_twice_fails():
    found = errs(out(S_JOB, S_LINK, S_LINK, S_CONN), inp(claims=LINK_CLAIMS))
    assert "each repo is linked at most once per email" in found


def test_at_most_two_links_per_email():
    found = errs(out(S_JOB, S_LINK, S_LINK2, S_LINK, S_CONN), inp(claims=LINK_CLAIMS))
    assert "at most 2 link sentences per email" in found
