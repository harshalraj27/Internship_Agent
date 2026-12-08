"""free_api behaviour with mocked HTTP (respx): fallback chain, caching, logging, redaction."""

import json

import httpx
import respx

from ia.core.ai.router import run_task
from ia.core.models import AiCall

from .conftest import JD_001

GROQ = "https://groq.test/v1/chat/completions"
GEMINI = "https://gemini.test/v1/chat/completions"

# A valid output for the real fixture JD_001 (MongoDB). Quotes are verbatim from it,
# including the curly apostrophe in "Bachelor’s".
GOOD = {
    "is_internship": True,
    "role_title": "2027 - Software Engineering Intern, AMER",
    "skills_required": [],
    "skill_groups_one_of": [
        {
            "quote": "Fluent in any one of the following programming languages: Java, Python, "
            "Go, C++, Javascript, Node.js - or a comparable object-oriented programming language.",
            "options": ["Java", "Python", "Go", "C++", "JavaScript", "Node.js"],
        }
    ],
    "skills_preferred": [],
    "skills_mentioned": [],
    "export_control": [],
    "graduation_years": [2027, 2028, 2029],
    "degree_requirements": [
        "In the process of receiving a Bachelor’s or Master's degree in Computer Science, "
        "Computer Engineering, or a related field."
    ],
    "work_authorization": ["Must be authorized to work in the United States."],
    "locations": ["Austin", "New York City", "San Francisco"],
    "work_mode": "hybrid",
    "duration_text": "This is a 12-week internship starting in May or June 2027.",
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

    r1 = run_task(session, cfg, "jd_extract", {"jd_text": JD_001})
    assert (r1.status, r1.provider, r1.cache_hit) == ("ok", "gemini", False)
    r2 = run_task(session, cfg, "jd_extract", {"jd_text": JD_001})
    assert (r2.status, r2.cache_hit) == ("ok", True)
    assert gem.call_count == 1  # second run made no HTTP call
    assert statuses(session) == [
        ("groq", "rate_limited"),
        ("gemini", "ok"),
        ("gemini", "cache_hit"),
    ]


@respx.mock
def test_429_cools_the_provider_down_for_later_inputs(session, cfg, monkeypatch):
    # Live run 2026-12-06: gemini said "exceeded your current quota" once per JD, 53 times.
    monkeypatch.setenv("GROQ_API_KEY", "gk")
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    groq = respx.post(GROQ).mock(return_value=httpx.Response(429, text="quota"))
    respx.post(GEMINI).mock(return_value=chat(json.dumps(GOOD)))
    run_task(session, cfg, "jd_extract", {"jd_text": JD_001, "company": "A"})
    run_task(session, cfg, "jd_extract", {"jd_text": JD_001, "company": "B"})  # new input
    assert groq.call_count == 1
    assert statuses(session) == [("groq", "rate_limited"), ("gemini", "ok"), ("gemini", "ok")]


@respx.mock
def test_daily_cap_skips_the_provider_without_a_request(session, cfg, monkeypatch):
    from ia.core.ai import quota

    monkeypatch.setenv("GROQ_API_KEY", "gk")
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    cfg.free_api.providers[0].requests_per_day = 1
    session.add(AiCall(task_type="jd_extract", data_class="PUBLIC_JD", backend="free_api",
                       provider="groq", input_hash="x", status="ok"))  # fmt: skip
    session.add(AiCall(task_type="jd_extract", data_class="PUBLIC_JD", backend="free_api",
                       provider="groq", input_hash="y", status="cache_hit"))  # fmt: skip
    session.flush()
    assert quota.used_today(session, "groq") == 1  # cache hits are not requests
    assert quota.blocked(session, cfg) == {"groq": "daily_quota"}
    groq = respx.post(GROQ).mock(return_value=chat(json.dumps(GOOD)))
    respx.post(GEMINI).mock(return_value=chat(json.dumps(GOOD)))
    res = run_task(session, cfg, "jd_extract", {"jd_text": JD_001})
    assert (res.provider, groq.call_count) == ("gemini", 0)


def test_quota_available_only_while_some_provider_can_take_a_request(session, cfg, monkeypatch):
    from ia.core.ai import free_api, quota

    assert not quota.available(session, cfg)  # no keys at all...
    assert not quota.exhausted(session, cfg)  # ...is "free API not in use", not "out of budget"
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    assert quota.available(session, cfg) and not quota.exhausted(session, cfg)
    free_api.start_cooldown(cfg.free_api.providers[1])
    assert quota.blocked(session, cfg) == {"groq": "no_key", "gemini": "cooldown"}
    assert not quota.available(session, cfg) and quota.exhausted(session, cfg)


@respx.mock
def test_markdown_fenced_json_is_accepted(session, cfg, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    respx.post(GEMINI).mock(return_value=chat("```json\n" + json.dumps(GOOD) + "\n```"))
    assert run_task(session, cfg, "jd_extract", {"jd_text": JD_001}).status == "ok"


@respx.mock
def test_invented_quote_is_invalid_output(session, cfg, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    bad = {**GOOD, "work_authorization": ["Visa sponsorship is available."]}  # not in the JD
    respx.post(GEMINI).mock(return_value=chat(json.dumps(bad)))
    res = run_task(session, cfg, "jd_extract", {"jd_text": JD_001})
    assert res.status == "provisional" and res.backend == "rules"
    call = session.query(AiCall).filter_by(provider="gemini").one()
    assert call.status == "invalid_output" and "not found verbatim" in call.error


@respx.mock
def test_all_fail_gives_provisional_rules_then_api_upgrades_it(session, cfg, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    route = respx.post(GEMINI).mock(return_value=chat("not json"))
    r1 = run_task(session, cfg, "jd_extract", {"jd_text": JD_001})
    assert r1.status == "provisional"
    assert ("groq", "no_key") in statuses(session)

    route.mock(return_value=chat(json.dumps(GOOD)))
    r2 = run_task(session, cfg, "jd_extract", {"jd_text": JD_001})
    assert (r2.status, r2.provider) == ("ok", "gemini")  # provisional did not block a retry
    r3 = run_task(session, cfg, "jd_extract", {"jd_text": JD_001})
    assert r3.cache_hit and r3.provider == "gemini"


@respx.mock
def test_api_key_never_stored_in_error_text(session, cfg, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "SECRET-KEY-123")
    respx.post(GEMINI).mock(return_value=httpx.Response(400, text="bad key SECRET-KEY-123"))
    run_task(session, cfg, "jd_extract", {"jd_text": JD_001})
    errors = " ".join(c.error or "" for c in session.query(AiCall))
    assert "SECRET-KEY-123" not in errors and "***" in errors


@respx.mock
def test_request_wraps_jd_as_untrusted_and_sends_no_extra_fields(session, cfg, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    route = respx.post(GEMINI).mock(return_value=chat(json.dumps(GOOD)))
    run_task(session, cfg, "jd_extract", {"jd_text": JD_001, "company": "Acme"})
    body = json.loads(route.calls.last.request.content)
    user = body["messages"][1]["content"]
    assert user.startswith("<<<UNTRUSTED_DATA")
    sent = json.loads(user.splitlines()[1])
    assert set(sent) == {"jd_text", "title", "company"}
    assert body["model"] == "m-model" and body["temperature"] == 0
