"""Dashboard step 10: favicons only from the company's own site, cached, served from the cache.
HTTP is mocked (respx); nothing leaves the machine."""

from __future__ import annotations

import shutil
from datetime import timedelta

import httpx
import respx
from fastapi.testclient import TestClient

from ia.api.app import create_app
from ia.core.config import REPO_ROOT
from ia.core.db import session_scope
from ia.core.models import DiscoveredCompany, utcnow
from ia.discovery import favicons

from .test_outreach import env  # noqa: F401  (fixture)
from .test_targets import tcfg  # noqa: F401  (fixture)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
SVG = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"
JSON = {"Content-Type": "application/json"}


def site(s, cid="delta", url="https://www.delta.test"):
    s.merge(DiscoveredCompany(company_id=cid, source="yc_oss", location_bucket="INDIA",
                              website=url))  # fmt: skip
    s.flush()


def test_own_site_rule():
    assert favicons.own_site("https://www.delta.test", "https://delta.test/a.png")
    assert favicons.own_site("https://delta.test", "https://cdn.delta.test/a.png")
    assert not favicons.own_site("https://delta.test", "https://cdn.example/delta.test.png")
    assert not favicons.own_site("https://delta.test", "http://delta.test/a.png")  # https only
    assert not favicons.own_site("https://delta.test", "https://notdelta.test/a.png")
    assert favicons.kind(PNG) == "png" and favicons.kind(SVG) is None


@respx.mock(assert_all_called=False)
def test_fetch_skips_other_hosts_and_svg(env, respx_mock):  # noqa: F811
    home = ('<link rel="icon" href="https://cdn.example/x.png">'
            '<link rel="icon" type="image/svg+xml" href="/icon.svg">'
            '<link rel="apple-touch-icon" href="/apple.png">')  # fmt: skip
    cdn = respx_mock.get("https://cdn.example/x.png").respond(200, content=PNG)
    respx_mock.get("https://www.delta.test/icon.svg").respond(200, content=SVG)
    respx_mock.get("https://www.delta.test/apple.png").respond(200, content=PNG)
    respx_mock.get("https://www.delta.test").respond(200, html=home)  # last: matches any path
    with session_scope(env) as s:
        site(s)
        with httpx.Client() as http:
            r = favicons.fetch_one(s, env, http, "delta")
    assert r.status == "ok" and r.url == "https://www.delta.test/apple.png"
    assert not cdn.called  # never asked another host
    path, mime = favicons.cached(env, "delta")
    assert path.read_bytes() == PNG and mime == "image/png"
    assert not any("google" in str(c.request.url) for c in respx_mock.calls)


@respx.mock(assert_all_called=False)
def test_redirect_off_site_is_refused_and_not_retried_soon(env, respx_mock):  # noqa: F811
    evil = respx_mock.get("https://evil.example/").respond(200, html="")
    respx_mock.get("https://delta.test/favicon.ico").respond(404)
    respx_mock.get("https://delta.test").respond(301, headers={"Location": "https://evil.example/"})
    with session_scope(env) as s:
        site(s, url="delta.test")  # no scheme: https is assumed
        with httpx.Client() as http:
            assert favicons.fetch_one(s, env, http, "delta").status == "none"
            assert favicons.fetch_one(s, env, http, "delta").status == "skipped"  # tried today
            later = utcnow() + timedelta(days=favicons.RETRY_DAYS + 1)
            assert favicons.fetch_one(s, env, http, "delta", now=later).status == "none"
    assert not evil.called and favicons.cached(env, "delta") is None


@respx.mock(assert_all_called=False)
def test_api_serves_only_the_cache(env, respx_mock):  # noqa: F811
    shutil.copy(REPO_ROOT / "config" / "discovery.yaml", env.config_dir / "discovery.yaml")
    c = TestClient(create_app(env), base_url="http://127.0.0.1:8000")
    assert c.get("/companies/delta/favicon").status_code == 404
    assert c.get("/companies/delta/fit").json()["icon"] is False
    assert respx_mock.calls.call_count == 0  # viewing never fetches
    favicons.folder(env).mkdir(parents=True, exist_ok=True)
    (favicons.folder(env) / "delta.png").write_bytes(PNG)
    favicons._write_index(env, {"delta": {"at": utcnow().isoformat(), "url": "u",
                                          "file": "delta.png"}})  # fmt: skip
    r = c.get("/companies/delta/favicon")
    assert r.status_code == 200 and r.content == PNG and r.headers["content-type"] == "image/png"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert c.get("/companies/delta/fit").json()["icon"] is True
    favicons._write_index(env, {"delta": {"at": "x", "file": "../ia.db"}})
    assert c.get("/companies/delta/favicon").status_code == 404  # no path tricks
