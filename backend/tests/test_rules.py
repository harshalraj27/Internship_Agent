from ia.core.ai.base import get_spec, validate_output
from ia.core.ai.rules import find_skills, jd_extract
from ia.core.ai.schemas import JdExtractInput
from ia.core.config import load_config

from .conftest import SYNTHETIC_JD

SKILLS = load_config().config_dir / "skills.yaml"


def test_rules_extract_on_synthetic_jd():
    out = jd_extract(JdExtractInput(jd_text=SYNTHETIC_JD), SKILLS)
    assert out.is_internship is True
    assert set(out.skills_required) >= {"python", "sql"}
    assert out.skills_preferred == ["pytorch"]
    assert out.graduation_years == [2028]
    assert out.work_mode == "hybrid"
    assert out.locations == ["Bengaluru, India"]
    assert out.duration_text == "10-12 weeks"
    assert any("Computer Science" in q for q in out.degree_requirements)
    assert any("authorized to work" in q for q in out.work_authorization)


def test_rules_output_passes_the_same_validator():
    inp = JdExtractInput(jd_text=SYNTHETIC_JD)
    out = jd_extract(inp, SKILLS)
    model, errors = validate_output(get_spec("jd_extract"), inp, out.model_dump())
    assert errors == [] and model is not None


def test_skill_boundaries():
    skills = {"c++": ["c++"], "go": ["golang"], "java": ["java"], "javascript": ["javascript"]}
    assert find_skills("We use C++ and JavaScript.", skills) == ["c++", "javascript"]
    assert find_skills("javascript only", skills) == ["javascript"]  # 'java' must not match
