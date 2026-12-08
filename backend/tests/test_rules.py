"""Rules extractor on the real fixtures; SYNTHETIC input only where they can't cover a case."""

from ia.core.ai.base import get_spec, validate_output
from ia.core.ai.rules import _work_mode, find_skills, jd_extract
from ia.core.ai.schemas import JdExtractInput
from ia.core.config import load_config

from .conftest import JD_001, JD_002

SKILLS = load_config().config_dir / "skills.yaml"


def test_rules_on_mongodb_jd():
    out = jd_extract(JdExtractInput(jd_text=JD_001), SKILLS)
    assert out.is_internship is True
    # "Fluent in any one of the following programming languages: Java, Python, Go, ..." is an
    # either/or requirement (jd-v2): one group, and none of its options counted as required.
    [group] = out.skill_groups_one_of
    assert group.quote.startswith("Fluent in any one of the following programming languages")
    assert {"python", "java", "c++", "javascript", "node.js"} <= set(group.options)
    assert not set(group.options) & set(out.skills_required)
    assert out.export_control == []
    # "Graduation date in Fall 2027, Spring 2028, ... Summer 2029." -> every year, not the first.
    assert out.graduation_years == [2027, 2028, 2029]
    assert out.work_mode == "hybrid"
    assert out.duration_text == "12-week"
    assert out.work_authorization == ["Must be authorized to work in the United States."]
    assert any("Computer Science, Computer Engineering" in q for q in out.degree_requirements)


def test_rules_on_cloudflare_jd():
    out = jd_extract(JdExtractInput(jd_text=JD_002), SKILLS)
    # "We are not considering remote ..." + "In-Office": negated remote must not mean remote.
    assert out.work_mode == "onsite"
    assert out.duration_text == "12-14 weeks"
    assert out.graduation_years == []
    # EEO boilerplate ("citizenship") and export-licence text ("sponsorship") are not
    # work-authorization requirements.
    assert out.work_authorization == []
    assert any("Computer Science, Engineering" in q for q in out.degree_requirements)
    # "Technologies include: Typescript/Javascript, Go, Rust, C/C++ and Python." names the
    # stack; it requires nothing (jd-v2). The JD has no other skill requirement.
    assert {"python", "rust", "typescript"} <= set(out.skills_mentioned)
    assert out.skills_required == [] and out.skill_groups_one_of == []
    # Both export sentences, whole ("U.S. Export Administration" is not a sentence break).
    assert out.export_control == [
        "This position may require access to information protected under U.S. export control "
        "laws, including the U.S. Export Administration Regulations.",
        "Please note that any offer of employment may be conditioned on your authorization to "
        "receive software or technology controlled under these U.S. export laws without "
        "sponsorship for an export license.",
    ]


def test_one_of_options_repeated_as_required_is_invalid():
    from tests.test_free_api import GOOD

    inp = JdExtractInput(jd_text=JD_001)
    bad = {**GOOD, "skills_required": ["Python"]}  # also an option of the one-of group
    _, errors = validate_output(get_spec("jd_extract"), inp, bad)
    assert any("repeats one-of options" in e for e in errors)
    invented = {**GOOD, "export_control": ["Subject to ITAR."]}  # not in the JD
    _, errors = validate_output(get_spec("jd_extract"), inp, invented)
    assert any("export_control: quote not found" in e for e in errors)


def test_rules_output_passes_the_same_validator_on_both_fixtures():
    for jd in (JD_001, JD_002):
        inp = JdExtractInput(jd_text=jd)
        model, errors = validate_output(
            get_spec("jd_extract"), inp, jd_extract(inp, SKILLS).model_dump()
        )
        assert errors == [] and model is not None


def test_preferred_skills_are_separated():
    # SYNTHETIC: neither real fixture lists preferred skills, so this case needs its own input.
    jd = (
        "Software Engineering Intern\n"
        "Requirements: strong Python and SQL.\n"
        "Nice to have: experience with PyTorch.\n"
    )
    out = jd_extract(JdExtractInput(jd_text=jd), SKILLS)
    assert out.skills_required == ["python", "sql"]
    assert out.skills_preferred == ["pytorch"]


def test_work_mode_precedence():
    # SYNTHETIC one-liners for branches the fixtures don't reach (remote, unknown).
    assert _work_mode("this role is fully remote.") == "remote"
    assert _work_mode("no remote work. on-site in pune.") == "onsite"
    assert _work_mode("no location information here.") == "unknown"
    assert _work_mode("we build tools for remote teams.") == "unknown"


def test_skill_boundaries():
    # SYNTHETIC: alias edge cases ("java" must not match inside "javascript").
    skills = {"c++": ["c++"], "go": ["golang"], "java": ["java"], "javascript": ["javascript"]}
    assert find_skills("We use C++ and JavaScript.", skills) == ["c++", "javascript"]
    assert find_skills("javascript only", skills) == ["javascript"]
