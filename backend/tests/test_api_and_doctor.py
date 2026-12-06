import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from ia.api.app import create_app
from ia.core import doctor, states
from ia.core.config import load_config
from ia.core.models import AuditLog, Batch


@pytest.fixture
def client(cfg):
    return TestClient(create_app(cfg), base_url="http://127.0.0.1:8000")


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["db_revision"] == body["db_head"] == "0001"


def test_foreign_host_header_rejected(cfg):
    evil = TestClient(create_app(cfg), base_url="http://attacker.example")
    assert evil.get("/health").status_code == 400


def test_cors_only_for_dashboard_origin(client):
    ok = client.get("/health", headers={"Origin": "http://localhost:3000"})
    bad = client.get("/health", headers={"Origin": "http://evil.example"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert "access-control-allow-origin" not in bad.headers


def test_doctor_endpoint_every_fail_has_a_fix(client):
    checks = client.get("/doctor").json()
    names = {c["name"] for c in checks}
    assert {
        "Python",
        "uv",
        "Node",
        "npm",
        "git",
        "Tectonic",
        "data/ writable",
        "DB migrations",
        "Gmail token",
    } <= names
    assert all(c["fix"] for c in checks if c["status"] == "FAIL")


def test_doctor_db_not_migrated(tmp_path, monkeypatch):
    monkeypatch.setenv("IA_DATA_DIR", str(tmp_path / "fresh"))
    c = doctor.check_db(load_config())
    assert c.status == "FAIL" and "alembic upgrade head" in c.fix


@respx.mock
def test_doctor_provider_checks(cfg, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gk")
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    respx.get("https://groq.test/v1/models").mock(return_value=httpx.Response(401))
    respx.get("https://gemini.test/v1/models").mock(
        return_value=httpx.Response(200, json={"data": [{"id": "models/other-model"}]})
    )
    groq, gemini = doctor.check_providers(cfg, online=True)
    assert groq.status == "FAIL" and "GROQ_API_KEY" in groq.fix
    assert gemini.status == "FAIL" and "providers[1].model" in gemini.fix


@respx.mock
def test_doctor_listed_model_must_also_answer_probe(cfg, monkeypatch):
    # Real case seen 2026-12-06: a retired Gemini model is still listed by /models but 404s.
    monkeypatch.setenv("GROQ_API_KEY", "gk")
    monkeypatch.setenv("GEMINI_API_KEY", "mk")
    for host, model in (("groq", "g-model"), ("gemini", "m-model")):
        respx.get(f"https://{host}.test/v1/models").mock(
            return_value=httpx.Response(200, json={"data": [{"id": f"models/{model}"}]})
        )
    respx.post("https://groq.test/v1/chat/completions").mock(return_value=httpx.Response(200))
    respx.post("https://gemini.test/v1/chat/completions").mock(return_value=httpx.Response(404))
    groq, gemini = doctor.check_providers(cfg, online=True)
    assert groq.status == "OK"
    assert gemini.status == "FAIL" and "listed but a call returned HTTP 404" in gemini.detail
    assert "providers[1].model" in gemini.fix


def test_provider_names_must_be_unique():
    from pydantic import ValidationError

    from ia.core.config import FreeApiConfig

    p = {"name": "gemini", "base_url": "https://x.test", "key_env": "K", "model": "m"}
    with pytest.raises(ValidationError, match="unique"):
        FreeApiConfig(providers=[p, {**p, "model": "m2"}])


def test_default_provider_order_from_settings():
    names = [(p.name, p.model) for p in load_config().free_api.providers]
    assert names == [
        ("gemini", "gemini-3.5-flash"),
        ("gemini-lite", "gemini-3.5-flash-lite"),
        ("groq", "openai/gpt-oss-120b"),
    ]


def test_doctor_provider_skip_without_key(cfg):
    assert [c.status for c in doctor.check_providers(cfg, online=True)] == ["SKIP", "SKIP"]


def test_invalid_transition_raises_and_valid_one_is_audited(session):
    b = Batch(id="B1", task_type="jd_extract", status="EXPORTED", dir="x", item_count=0)
    session.add(b)
    with pytest.raises(states.InvalidTransition):
        states.transition(session, "batch", b, "B1", "PENDING", actor="system")
    states.transition(session, "batch", b, "B1", "CANCELLED", actor="owner")
    log = session.query(AuditLog).one()
    assert (log.before, log.after, log.actor) == ("EXPORTED", "CANCELLED", "owner")
