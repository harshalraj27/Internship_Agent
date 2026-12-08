"""The httpx Gmail client against mocked Google endpoints (no network). SYNTHETIC values."""

from __future__ import annotations

import json
import threading
import time
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx

from ia.outreach import gmail

CLIENT = {"installed": {"client_id": "cid.apps.test", "client_secret": "sec",
                        "auth_uri": "https://accounts.test/auth",
                        "token_uri": "https://oauth.test/token"}}  # fmt: skip


@pytest.fixture
def gcfg(cfg):
    cfg.secrets_dir.mkdir(parents=True, exist_ok=True)
    gmail.client_path(cfg).write_text(json.dumps(CLIENT), encoding="utf-8")
    return cfg


def _token(cfg, expires_at):
    gmail.token_path(cfg).write_text(json.dumps({
        "refresh_token": "r1", "access_token": "a1", "expires_at": expires_at,
        "scope": " ".join(gmail.SCOPES)}), encoding="utf-8")  # fmt: skip


@respx.mock
def test_refresh_then_call_and_error_classes(gcfg):
    _token(gcfg, time.time() - 10)  # expired access token -> refresh
    respx.post("https://oauth.test/token").mock(
        return_value=httpx.Response(200, json={"access_token": "a2", "expires_in": 3600})
    )
    prof = respx.get(f"{gmail.API}/profile").mock(
        return_value=httpx.Response(200, json={"emailAddress": "owner@example.test"})
    )
    with httpx.Client() as http:
        g = gmail.Gmail(gcfg, http)
        assert g.profile()["emailAddress"] == "owner@example.test"
        assert prof.calls[0].request.headers["Authorization"] == "Bearer a2"
        respx.post(f"{gmail.API}/drafts/send").mock(return_value=httpx.Response(
            400, json={"error": {"message": "Invalid draft"}}))  # fmt: skip
        with pytest.raises(gmail.GmailError) as e:
            g.send_draft("d1")
        assert e.value.definite and e.value.status == 400
        respx.post(f"{gmail.API}/drafts/send").mock(side_effect=httpx.ReadTimeout("slow"))
        with pytest.raises(gmail.GmailError) as e:
            g.send_draft("d1")
        assert not e.value.definite  # unknown outcome: never retried, reconciled instead
        respx.post(f"{gmail.API}/drafts/send").mock(return_value=httpx.Response(503))
        with pytest.raises(gmail.GmailError) as e:
            g.send_draft("d1")
        assert not e.value.definite
    assert "a2" in gmail.token_path(gcfg).read_text(encoding="utf-8")


@respx.mock
def test_revoked_refresh_token_says_reauth(gcfg):
    _token(gcfg, 0)
    respx.post("https://oauth.test/token").mock(
        return_value=httpx.Response(400, json={"error": "invalid_grant"})
    )
    with httpx.Client() as http, pytest.raises(gmail.NotAuthorized, match="ia gmail auth"):
        gmail.Gmail(gcfg, http).profile()


def test_no_client_or_token(cfg):
    with httpx.Client() as http, pytest.raises(gmail.NotAuthorized, match="ia gmail auth"):
        gmail.Gmail(cfg, http).profile()
    with pytest.raises(gmail.NotAuthorized, match="Desktop client JSON"):
        gmail.load_client(cfg)


def test_hash_ignores_mime_encoding_but_not_content(tmp_path):
    pdf = tmp_path / "r.pdf"
    pdf.write_bytes(b"%PDF-1.4 SYNTHETIC")
    kw = dict(sender="o@example.test", to="Pat <pat@acme.test>", subject="Hello Acme",
              body="Hi Pat,\n\nLine one.  \r\nLine two.\n",
              attachment=gmail.Attachment(pdf, "R.pdf"))  # fmt: skip
    a = gmail.normalize(gmail.build_message(**kw))
    b = gmail.normalize(gmail.build_message(**{**kw, "body": "Hi Pat,\n\nLine one.\nLine two."}))
    assert a == b and a["to"] == ["pat@acme.test"]
    c = gmail.normalize(gmail.build_message(**{**kw, "subject": "Hello Acme!"}))
    pdf2 = tmp_path / "r2.pdf"
    pdf2.write_bytes(b"%PDF-1.4 OTHER")
    d = gmail.normalize(
        gmail.build_message(**{**kw, "attachment": gmail.Attachment(pdf2, "R.pdf")})
    )
    hashes = {gmail.content_hash(x) for x in (a, c, d)}
    assert len(hashes) == 3


@respx.mock
def test_oauth_loopback_with_pkce_and_state(gcfg):
    seen = {}

    def browser(url):
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        seen.update(q)
        assert q["code_challenge_method"] == "S256" and q["access_type"] == "offline"
        assert set(q["scope"].split()) == set(gmail.SCOPES)

        def hit():
            with httpx.Client() as c:  # a wrong state is ignored, the right one accepted
                c.get(q["redirect_uri"], params={"state": "evil", "code": "x"})
                c.get(q["redirect_uri"], params={"state": q["state"], "code": "the-code"})

        threading.Thread(target=hit).start()

    tok = respx.post("https://oauth.test/token").mock(return_value=httpx.Response(200, json={
        "access_token": "a1", "refresh_token": "r1", "expires_in": 3600,
        "scope": " ".join(gmail.SCOPES)}))  # fmt: skip
    respx.get(f"{gmail.API}/profile").mock(
        return_value=httpx.Response(200, json={"emailAddress": "owner@example.test"})
    )
    respx.route(host="127.0.0.1").pass_through()
    with httpx.Client() as http:
        acct = gmail.authorize(gcfg, http=http, open_browser=browser, timeout_s=10)
    assert acct == "owner@example.test"
    body = parse_qs(tok.calls[0].request.content.decode())
    assert body["code"] == ["the-code"] and len(body["code_verifier"][0]) >= 43
    assert gmail.token_info(gcfg)["account"] == "owner@example.test"
