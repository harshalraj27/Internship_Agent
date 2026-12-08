from ia.core.ai import cache
from ia.core.ai.base import get_spec
from ia.core.ai.schemas import JdExtractInput, JdExtractOutput
from ia.core.models import AiCache

from .conftest import JD_001

SPEC = get_spec("jd_extract")


def _out(**kw) -> JdExtractOutput:
    base = dict(
        is_internship=True,
        role_title=None,
        skills_required=["Python"],
        skill_groups_one_of=[],
        skills_preferred=[],
        skills_mentioned=[],
        export_control=[],
        graduation_years=[],
        degree_requirements=[],
        work_authorization=[],
        locations=[],
        work_mode="unknown",
        duration_text=None,
        is_research_role=False,
    )
    return JdExtractOutput(**{**base, **kw})


def test_crlf_and_lf_inputs_share_a_key():
    lf = JdExtractInput(jd_text=JD_001)
    crlf = JdExtractInput(jd_text=JD_001.replace("\n", "\r\n"))
    assert cache.cache_key(SPEC, lf) == cache.cache_key(SPEC, crlf)


def test_key_ignores_backend_and_model(session):
    inp = JdExtractInput(jd_text=JD_001)
    cache.put(session, SPEC, inp, _out(), backend="free_api", provider="gemini", model="m")
    hit = cache.get(session, SPEC, inp, allow_provisional=False)
    assert hit is not None and hit.provider == "gemini"
    assert session.query(AiCache).count() == 1


def test_provisional_hidden_unless_allowed(session):
    inp = JdExtractInput(jd_text=JD_001)
    cache.put(session, SPEC, inp, _out(), backend="rules", provisional=True)
    assert cache.get(session, SPEC, inp, allow_provisional=False) is None
    assert cache.get(session, SPEC, inp, allow_provisional=True).provisional


def test_real_result_replaces_provisional_but_never_the_reverse(session):
    inp = JdExtractInput(jd_text=JD_001)
    cache.put(session, SPEC, inp, _out(), backend="rules", provisional=True)
    cache.put(session, SPEC, inp, _out(skills_required=["SQL"]), backend="free_api")
    cache.put(session, SPEC, inp, _out(skills_required=["Go"]), backend="rules", provisional=True)
    hit = cache.get(session, SPEC, inp, allow_provisional=False)
    assert hit.backend == "free_api" and hit.output.skills_required == ["SQL"]
