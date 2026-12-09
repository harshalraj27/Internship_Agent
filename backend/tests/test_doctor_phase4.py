"""Doctor: GitHub token check (never prints the token) and Gmail token days left."""

from __future__ import annotations

import json
import time

import httpx
import respx

from ia.core import doctor
from ia.outreach import gmail

FAKE = "ghp_SYNTHETICtoken0000000000000000000000"


def test_github_token_absent_is_skip(cfg):
    assert doctor.check_github(cfg, online=True).status == doctor.SKIP


@respx.mock
def test_github_token_ok_shows_rate_limit_not_token(cfg, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", FAKE)
    respx.get("https://api.github.com/rate_limit").mock(return_value=httpx.Response(
        200, json={"resources": {"core": {"limit": 5000, "remaining": 4990}}}))  # fmt: skip
    c = doctor.check_github(cfg, online=True)
    assert c.status == doctor.OK and "4990/5000" in c.detail
    assert FAKE not in c.detail and FAKE not in (c.fix or "")
    sent = respx.calls.last.request.headers["Authorization"]
    assert sent == f"Bearer {FAKE}"


@respx.mock
def test_github_token_invalid_is_fail_with_fix(cfg, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", FAKE)
    respx.get("https://api.github.com/rate_limit").mock(return_value=httpx.Response(401))
    c = doctor.check_github(cfg, online=True)
    assert c.status == doctor.FAIL and c.fix and FAKE not in c.detail + c.fix


def _token(cfg, days_ago: float) -> None:
    got = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days_ago * 86400))
    p = gmail.token_path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"obtained_at": got, "account": "owner@example.com"}), "utf-8")


def test_gmail_days_left_only_in_testing_mode(cfg):
    _token(cfg, 2.2)
    assert int(gmail.token_days_left(cfg)) == 4
    cfg.outreach.gmail_testing_mode = False
    assert gmail.token_days_left(cfg) is None


def test_doctor_shows_days_left_and_fails_when_expired(cfg):
    gmail.client_path(cfg).parent.mkdir(parents=True, exist_ok=True)
    gmail.client_path(cfg).write_text("{}", "utf-8")
    _token(cfg, 1.0)
    g = next(c for c in doctor.check_gmail(cfg) if c.name == "Gmail")
    assert g.status == doctor.OK and "6 days left" in g.detail
    _token(cfg, 7.5)
    g = next(c for c in doctor.check_gmail(cfg) if c.name == "Gmail")
    assert g.status == doctor.FAIL and "ia gmail auth" in g.fix
