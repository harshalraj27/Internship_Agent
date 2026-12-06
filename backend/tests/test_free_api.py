"""free_api behaviour with mocked HTTP (respx): fallback chain, caching, logging, redaction."""

import json

import httpx
import respx

from ia.core.ai.router import run_task
from ia.core.models import AiCall

from .conftest import SYNTHETIC_JD

GROQ = "https://groq.test/v1/chat/completions"
GEMINI = "https://gemini.test/v1/chat/completions"

GOOD = {
    "is_internship": True,
    "role_title": "Software Engineering Intern",
    "skills_required": ["Python", "SQL"],
    "skills_preferred": ["PyTorch"],
    "graduation_years": [2028],
    "degree_requirements": [
        "Pursuing a degree in Computer Science or a related field, graduating in 2028."
    ],
    "work_authorization": ["You must be authorized to work in India."],
    "locations": ["Bengaluru, India"],
    "work_mode": "hybrid",
    "duration_text": "10-12 weeks",
    "is_research_role": False,
}


def chat(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def statuses(session):
    return [(c.provider, c.status) for c in session.query(AiCall).order_by(AiCall.id)]


@respx.mock
def test_429_falls_through_to_next_provider_then_caches(session, cfg, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gk")
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    respx.post(GROQ).mock(return_value=httpx.Response(429, text="slow down"))
    gem = respx.post(GEMINI).mock(return_value=chat(json.dumps(GOOD)))

    r1 = run_task(session, cfg, "jd_extract", {"jd_text": SYNTHETIC_JD})
    assert (r1.status, r1.provider, r1.cache_hit) == ("ok", "gemini", False)
    r2 = run_task(session, cfg, "jd_extract", {"jd_text": SYNTHETIC_JD})
    assert (r2.status, r2.cache_hit) == ("ok", True)
    assert gem.call_count == 1  # second run made no HTTP call
    assert statuses(session) == [
        ("groq", "rate_limited"),
        ("gemini", "ok"),
        ("gemini", "cache_hit"),
    ]


@respx.mock
def test_markdown_fenced_json_is_accepted(session, cfg, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    respx.post(GEMINI).mock(return_value=chat("```json\n" + json.dumps(GOOD) + "\n```"))
    assert run_task(session, cfg, "jd_extract", {"jd_text": SYNTHETIC_JD}).status == "ok"


@respx.mock
def test_invented_quote_is_invalid_output(session, cfg, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    bad = {**GOOD, "work_authorization": ["Visa sponsorship is available."]}  # not in the JD
    respx.post(GEMINI).mock(return_value=chat(json.dumps(bad)))
    res = run_task(session, cfg, "jd_extract", {"jd_text": SYNTHETIC_JD})
    assert res.status == "provisional" and res.backend == "rules"
    call = session.query(AiCall).filter_by(provider="gemini").one()
    assert call.status == "invalid_output" and "not found verbatim" in call.error


@respx.mock
def test_all_fail_gives_provisional_rules_then_api_upgrades_it(session, cfg, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    route = respx.post(GEMINI).mock(return_value=chat("not json"))
    r1 = run_task(session, cfg, "jd_extract", {"jd_text": SYNTHETIC_JD})
    assert r1.status == "provisional"
    assert ("groq", "no_key") in statuses(session)

    route.mock(return_value=chat(json.dumps(GOOD)))
    r2 = run_task(session, cfg, "jd_extract", {"jd_text": SYNTHETIC_JD})
    assert (r2.status, r2.provider) == ("ok", "gemini")  # provisional did not block a retry
    r3 = run_task(session, cfg, "jd_extract", {"jd_text": SYNTHETIC_JD})
    assert r3.cache_hit and r3.provider == "gemini"


@respx.mock
def test_api_key_never_stored_in_error_text(session, cfg, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "SECRET-KEY-123")
    respx.post(GEMINI).mock(return_value=httpx.Response(400, text="bad key SECRET-KEY-123"))
    run_task(session, cfg, "jd_extract", {"jd_text": SYNTHETIC_JD})
    errors = " ".join(c.error or "" for c in session.query(AiCall))
    assert "SECRET-KEY-123" not in errors and "***" in errors


@respx.mock
def test_request_wraps_jd_as_untrusted_and_sends_no_extra_fields(session, cfg, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    route = respx.post(GEMINI).mock(return_value=chat(json.dumps(GOOD)))
    run_task(session, cfg, "jd_extract", {"jd_text": SYNTHETIC_JD, "company": "Acme"})
    body = json.loads(route.calls.last.request.content)
    user = body["messages"][1]["content"]
    assert user.startswith("<<<UNTRUSTED_DATA")
    sent = json.loads(user.splitlines()[1])
    assert set(sent) == {"jd_text", "title", "company"}
    assert body["model"] == "m-model" and body["temperature"] == 0
