"""Truth rules for proposed claims and status-driven wording (SYNTHETIC inputs)."""

import pytest

from ia.core.ai.base import get_spec, validate_output
from ia.core.ai.schemas import ClaimExtractInput, ProjectContext, ResumeLine, SourceDoc
from ia.profile import validator, wording

TAXONOMY = {"fastapi": ["fastapi"], "docker": ["docker"], "c": ["c language"], "python": ["python"]}
README = (
    "Widget Tracker. Served with FastAPI in Docker. Benchmark: 30/40 (75.0%) fixed; exit-code "
    "only: 31/40. Earlier README: 88.89% on 18 programs."
)
LINES = [
    ResumeLine(
        line=24,
        section="Projects",
        kind="bullet",
        text="Built a FastAPI service that tracked widgets with a 42-test pytest suite.",
    ),
    ResumeLine(
        line=25,
        section="Projects",
        kind="bullet",
        text="Reached 90% accuracy on the widget benchmark.",
    ),
]


def make_input(status: str = "completed", scope: str = "project") -> ClaimExtractInput:
    return ClaimExtractInput(
        scope=scope,
        project=None
        if scope == "profile"
        else ProjectContext(
            id="widget-tracker",
            name="Widget Tracker",
            status=status,
            kind="project",
            historical_metrics=["88.89%"],
            blocked_metrics=["31/40"],
        ),
        resume_file="main.tex",
        cover_lines=[24, 25],
        sources=[
            SourceDoc(
                source_id="R",
                kind="resume",
                ref="resume:main.tex@x",
                text="\n".join(f"L{x.line}: {x.text}" for x in LINES),
                lines=LINES,
            ),
            SourceDoc(
                source_id="S1", kind="repo_file", ref="github:o/n@abc:README.md", text=README
            ),
        ],
        skills_taxonomy=TAXONOMY,
    )


def claim(**kw):
    base = {
        "text": "Built a FastAPI service that tracked widgets.",
        "kind": "project",
        "qualifier": None,
        "source_id": "R",
        "source_quote": "Built a FastAPI service that tracked widgets",
        "skills": ["fastapi"],
        "resume_lines": [24],
    }
    return {**base, **kw}


def errors_for(inp, c):
    out, errs = validate_output(get_spec("claim_extract"), inp, {"claims": [c]})
    return errs


def test_valid_claims_pass():
    inp = make_input()
    assert errors_for(inp, claim()) == []
    metric = claim(
        text="Fixed 30/40 (75%) benchmark tasks.",
        kind="metric",
        source_id="S1",
        source_quote="Benchmark: 30/40 (75.0%) fixed",
        skills=[],
        resume_lines=[24],
    )
    assert errors_for(inp, metric) == []  # 75 == 75.0


def test_fabricated_number_is_rejected():
    errs = errors_for(make_input(), claim(text="Built a FastAPI service for 500 widgets."))
    assert any("numbers not in the quote: ['500']" in e for e in errs)


def test_quote_must_be_verbatim_and_within_one_resume_line():
    errs = errors_for(make_input(), claim(source_quote="Built a Flask service"))
    assert any("not found verbatim" in e for e in errs)
    spanning = "test pytest suite. Reached 90% accuracy"
    assert any(
        "not found verbatim" in e for e in errors_for(make_input(), claim(source_quote=spanning))
    )


def test_metric_needs_a_repo_source_not_the_resume():
    errs = errors_for(
        make_input(),
        claim(
            text="Reached 90% accuracy on the widget benchmark.",
            kind="metric",
            source_quote="Reached 90% accuracy on the widget benchmark.",
            skills=[],
            resume_lines=[25],
        ),
    )
    assert any("metric claims need a repo" in e for e in errs)


def test_result_numbers_outside_metric_claims_are_rejected():
    errs = errors_for(
        make_input(),
        claim(
            text="Reached 90% accuracy on the widget benchmark.",
            kind="project",
            source_quote="Reached 90% accuracy on the widget benchmark.",
            skills=[],
            resume_lines=[25],
        ),
    )
    assert any("result numbers" in e for e in errs)


def test_historical_metric_requires_historical_qualifier():
    base = dict(
        text="Scored 88.89% on 18 programs.",
        kind="metric",
        source_id="S1",
        source_quote="Earlier README: 88.89% on 18 programs",
        skills=[],
        resume_lines=[],
    )
    assert any(
        "qualifier must be 'historical'" in e for e in errors_for(make_input(), claim(**base))
    )
    assert errors_for(make_input(), claim(**base, qualifier="historical")) == []


def test_blocked_metric_is_never_allowed():
    c = claim(
        text="Reached exit code 0 on 31/40 tasks.",
        kind="metric",
        source_id="S1",
        source_quote="exit-code only: 31/40",
        skills=[],
        resume_lines=[],
    )
    assert any("blocked metric" in e for e in errors_for(make_input(), c))
    assert any(
        "blocked metric" in e for e in errors_for(make_input(), {**c, "qualifier": "historical"})
    )


def test_in_progress_claims_must_say_in_progress():
    inp = make_input(status="in_progress")
    errs = errors_for(inp, claim(text="Completed a FastAPI service that tracked widgets."))
    assert any("qualifier must be 'in_progress'" in e for e in errs)
    assert any('must say "in progress"' in e for e in errs)
    ok = claim(
        text="Building a FastAPI service that tracks widgets (in progress).",
        qualifier="in_progress",
    )
    assert errors_for(inp, ok) == []


@pytest.mark.parametrize("status", ["ended", "paused"])
@pytest.mark.parametrize(
    "text",
    [
        "Ongoing work on a FastAPI service that tracked widgets.",
        "Completed a FastAPI service that tracked widgets.",
        "Building a FastAPI service that tracked widgets.",
    ],
)
def test_ended_and_paused_projects_are_past_tense(status, text):
    errs = errors_for(make_input(status=status), claim(text=text))
    assert any("past tense" in e for e in errs)


def test_skills_must_be_canonical_and_in_the_quote():
    errs = errors_for(make_input(), claim(skills=["docker", "kafka"]))
    assert any("'docker' is not mentioned in the quote" in e for e in errs)
    assert any("'kafka' is not a canonical name" in e for e in errs)


def test_profile_scope_allows_only_self_attested_kinds_and_single_letter_skill():
    inp = make_input(scope="profile")
    lines = [
        ResumeLine(line=37, section="Technical Skills", kind="line", text="Languages: Python, C")
    ]
    inp = inp.model_copy(
        update={
            "cover_lines": [37],
            "sources": [
                SourceDoc(
                    source_id="R",
                    kind="resume",
                    ref="resume:main.tex@x",
                    text="L37: Languages: Python, C",
                    lines=lines,
                )
            ],
        }
    )
    good = claim(
        text="Languages: Python, C",
        kind="skill",
        source_quote="Languages: Python, C",
        skills=["python", "c"],
        resume_lines=[37],
    )
    assert errors_for(inp, good) == []
    assert any("profile scope" in e for e in errors_for(inp, {**good, "kind": "project"}))


def test_batch_output_cannot_carry_a_status():
    errs = errors_for(make_input(), {**claim(), "status": "CONFIRMED"})
    assert any("status" in e and "Extra inputs" in e for e in errs)


def test_numbers_normalisation():
    assert validator.numbers("75% of 180,000+ and 10.0, 0.62, Qwen2.5") == {
        "75",
        "180000",
        "10",
        "0.62",
    }


def test_wording_rules_directly():
    assert wording.check("Worked on X (in progress).", "in_progress", "project") == []
    assert wording.check("Designed X.", "ended", "experience") == []
    assert wording.check("Designed X.", "ended", "skill") == []  # skills aren't status-worded
    assert wording.check("Currently designing X.", "ended", "experience")
