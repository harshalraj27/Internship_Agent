"""Gmail over plain httpx (no Google SDK, decision 002/015). Scopes: gmail.compose (create and
send drafts) + gmail.readonly (find sent messages, replies, bounces). Nothing is ever deleted.

OAuth: installed-app ("Desktop") client, loopback redirect on 127.0.0.1 with PKCE (S256) and a
random `state`. The owner runs `ia gmail auth` and consents in their own browser; the tool only
receives the code on 127.0.0.1. Files (gitignored, under data/secrets/):
  gmail_client.json  the Desktop OAuth client the owner downloaded from Google Cloud
  gmail_token.json   refresh + access token (never printed)
In "Testing" mode Google expires refresh tokens after about 7 days: `ia doctor` warns and the
error says to re-run `ia gmail auth`.

Content hash: what the owner approves is the NORMALIZED message: recipients, subject, the
text/plain body (line endings and trailing spaces normalized) and the SHA-256 of each
attachment. Gmail may re-encode MIME (boundaries, transfer encoding, Date/Message-ID), so raw
bytes are never compared.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import getaddresses
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

from ia.core.config import Config
from ia.core.hashing import canonical_json

SCOPES = (
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.readonly",
)
API = "https://gmail.googleapis.com/gmail/v1/users/me"
AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"


class GmailError(Exception):
    """`definite` = Google answered with a client error, so the request had no effect (a send
    that got a 4xx did not send). Timeouts, 5xx and network errors are not definite."""

    def __init__(self, msg: str, *, status: int | None = None, definite: bool = False) -> None:
        super().__init__(msg)
        self.status, self.definite = status, definite


class NotAuthorized(GmailError):
    pass


def client_path(cfg: Config) -> Path:
    return cfg.secrets_dir / "gmail_client.json"


def token_path(cfg: Config) -> Path:
    return cfg.secrets_dir / "gmail_token.json"


def load_client(cfg: Config) -> dict[str, str]:
    p = client_path(cfg)
    if not p.exists():
        raise NotAuthorized(f"no OAuth client: save the Desktop client JSON as {p}")
    raw = json.loads(p.read_text(encoding="utf-8"))
    c = raw.get("installed") or raw.get("web")
    if not c or "client_id" not in c:
        raise NotAuthorized(f"{p} is not a Desktop OAuth client JSON (no 'installed' key)")
    return {"client_id": c["client_id"], "client_secret": c.get("client_secret", ""),
            "token_uri": c.get("token_uri", TOKEN_URI),
            "auth_uri": c.get("auth_uri", AUTH_URI)}  # fmt: skip


def _save_token(cfg: Config, tok: dict[str, Any]) -> None:
    cfg.secrets_dir.mkdir(parents=True, exist_ok=True)
    p = token_path(cfg)
    p.write_text(json.dumps(tok, indent=1), encoding="utf-8")


def token_info(cfg: Config) -> dict[str, Any] | None:
    """Non-secret facts about the stored token (for doctor/status)."""
    p = token_path(cfg)
    if not p.exists():
        return None
    t = json.loads(p.read_text(encoding="utf-8"))
    return {"obtained_at": t.get("obtained_at"), "account": t.get("account"),
            "scopes": t.get("scope", "").split()}  # fmt: skip


TESTING_TOKEN_DAYS = 7


def token_days_left(cfg: Config, now: float | None = None) -> float | None:
    """Days until the refresh token expires, when the OAuth app is in Testing mode (Google
    expires those 7 days after consent). None if not in Testing mode, not connected, or the
    consent time is unknown."""
    import calendar
    import time

    if not cfg.outreach.gmail_testing_mode:
        return None
    info = token_info(cfg)
    got = (info or {}).get("obtained_at") or ""
    try:
        t0 = calendar.timegm(time.strptime(got, "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return None
    return TESTING_TOKEN_DAYS - ((now if now is not None else time.time()) - t0) / 86400


def token_warning(cfg: Config, now: float | None = None) -> str | None:
    """From day 6 of a Testing-mode token (2 days or less left): one line for Today and for
    that day's approval emails."""
    left = token_days_left(cfg, now)
    if left is None or left > 2:
        return None
    if left <= 0:
        return "Gmail token expired (Testing mode): run `uv run ia gmail auth`"
    return (f"Gmail token: about {left * 24:.0f} h left (Testing mode): "
            "run `uv run ia gmail auth` before it expires")  # fmt: skip


# ---------------------------------------------------------------- OAuth (owner runs it)


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def authorize(
    cfg: Config,
    *,
    http: httpx.Client,
    open_browser: Callable[[str], Any] = webbrowser.open,
    timeout_s: float = 300,
) -> str:
    """Run the loopback consent flow; store the token; return the account address."""
    client = load_client(cfg)
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(24)
    got: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            if q.get("state") == state and ("code" in q or "error" in q):
                got.update(q)
                msg = "Internship Agent: you can close this tab and return to the terminal."
            else:
                msg = "Unexpected request."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(msg.encode())

        def log_message(self, *a: Any) -> None:  # keep the code out of the console
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    redirect = f"http://127.0.0.1:{server.server_port}/"
    url = client["auth_uri"] + "?" + urlencode({
        "client_id": client["client_id"], "redirect_uri": redirect, "response_type": "code",
        "scope": " ".join(SCOPES), "state": state, "code_challenge": challenge,
        "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent",
    })  # fmt: skip
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        print(f"Opening Google consent in your browser. If it does not open, visit:\n{url}\n")
        open_browser(url)
        deadline = time.monotonic() + timeout_s
        while not got and time.monotonic() < deadline:
            time.sleep(0.2)
    finally:
        server.shutdown()
    if not got:
        raise NotAuthorized("no answer from the browser within the time limit")
    if "error" in got:
        raise NotAuthorized(f"consent refused: {got['error']}")
    r = http.post(client["token_uri"], data={
        "client_id": client["client_id"], "client_secret": client["client_secret"],
        "code": got["code"], "code_verifier": verifier, "redirect_uri": redirect,
        "grant_type": "authorization_code",
    })  # fmt: skip
    if r.status_code != 200:
        raise NotAuthorized(f"token exchange failed: HTTP {r.status_code}")
    tok = r.json()
    if not tok.get("refresh_token"):
        raise NotAuthorized("Google returned no refresh token; run `ia gmail auth` again")
    granted = set(tok.get("scope", "").split())
    if not set(SCOPES) <= granted:
        raise NotAuthorized(f"missing scopes: {sorted(set(SCOPES) - granted)}")
    tok["expires_at"] = time.time() + float(tok.get("expires_in", 3600)) - 60
    tok["obtained_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    _save_token(cfg, tok)
    account = Gmail(cfg, http).profile()["emailAddress"]
    tok["account"] = account
    _save_token(cfg, tok)
    return account


# ---------------------------------------------------------------- API client


class Gmail:
    def __init__(self, cfg: Config, http: httpx.Client) -> None:
        self.cfg, self.http = cfg, http

    def _token(self) -> str:
        p = token_path(self.cfg)
        if not p.exists():
            raise NotAuthorized("Gmail is not connected: run `uv run ia gmail auth`")
        tok = json.loads(p.read_text(encoding="utf-8"))
        if tok.get("access_token") and tok.get("expires_at", 0) > time.time():
            return tok["access_token"]
        client = load_client(self.cfg)
        try:
            r = self.http.post(client["token_uri"], data={
                "client_id": client["client_id"], "client_secret": client["client_secret"],
                "refresh_token": tok["refresh_token"], "grant_type": "refresh_token",
            })  # fmt: skip
        except httpx.HTTPError as e:
            raise GmailError(f"token refresh failed: {type(e).__name__}") from None
        if r.status_code != 200:
            raise NotAuthorized(
                "Gmail authorization expired or was revoked (Testing-mode tokens last ~7 "
                "days): run `uv run ia gmail auth`",
                status=r.status_code, definite=True)  # fmt: skip
        new = r.json()
        tok["access_token"] = new["access_token"]
        tok["expires_at"] = time.time() + float(new.get("expires_in", 3600)) - 60
        _save_token(self.cfg, tok)
        return tok["access_token"]

    def _call(self, method: str, path: str, **kw: Any) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self._token()}"}
        try:
            r = self.http.request(method, API + path, headers=headers, **kw)
        except httpx.HTTPError as e:
            raise GmailError(f"{method} {path}: {type(e).__name__}") from None
        if r.status_code >= 400:
            detail = ""
            try:
                detail = r.json().get("error", {}).get("message", "")[:200]
            except ValueError:
                pass
            raise GmailError(f"{method} {path}: HTTP {r.status_code} {detail}".strip(),
                             status=r.status_code, definite=400 <= r.status_code < 500)  # fmt: skip
        return r.json() if r.content else {}

    def profile(self) -> dict[str, Any]:
        return self._call("GET", "/profile")

    def create_draft(self, raw: bytes, thread_id: str | None = None) -> dict[str, Any]:
        msg: dict[str, Any] = {"raw": b64(raw)}
        if thread_id:
            msg["threadId"] = thread_id
        return self._call("POST", "/drafts", json={"message": msg})

    def update_draft(self, draft_id: str, raw: bytes, thread_id: str | None = None) -> dict:
        msg: dict[str, Any] = {"raw": b64(raw)}
        if thread_id:
            msg["threadId"] = thread_id
        return self._call("PUT", f"/drafts/{draft_id}", json={"id": draft_id, "message": msg})

    def get_draft_raw(self, draft_id: str) -> bytes:
        d = self._call("GET", f"/drafts/{draft_id}", params={"format": "raw"})
        return unb64(d["message"]["raw"])

    def send_draft(self, draft_id: str) -> dict[str, Any]:
        return self._call("POST", "/drafts/send", json={"id": draft_id}, timeout=60)

    def send_message(self, raw: bytes, thread_id: str | None = None) -> dict[str, Any]:
        """Used only for approval requests/status notes to the owner's own address."""
        msg: dict[str, Any] = {"raw": b64(raw)}
        if thread_id:
            msg["threadId"] = thread_id
        return self._call("POST", "/messages/send", json=msg, timeout=60)

    def get_message_raw(self, msg_id: str) -> bytes:
        d = self._call("GET", f"/messages/{msg_id}", params={"format": "raw"})
        return unb64(d["raw"])

    def list_messages(self, q: str, max_results: int = 20) -> list[str]:
        d = self._call("GET", "/messages", params={"q": q, "maxResults": max_results})
        return [m["id"] for m in d.get("messages", [])]

    def get_message_meta(self, msg_id: str) -> dict[str, Any]:
        d = self._call("GET", f"/messages/{msg_id}", params={
            "format": "metadata",
            "metadataHeaders": ["From", "To", "Subject", "Date", "Message-ID",
                                "X-Failed-Recipients", "X-IA-Approval", "Auto-Submitted",
                                "X-Autoreply", "X-Autorespond", "Precedence"],
        })  # fmt: skip
        return _meta(d)

    def get_thread_meta(self, thread_id: str) -> list[dict[str, Any]]:
        d = self._call("GET", f"/threads/{thread_id}", params={
            "format": "metadata",
            "metadataHeaders": ["From", "To", "Subject", "Date", "Message-ID",
                                "X-Failed-Recipients", "X-IA-Approval", "Auto-Submitted",
                                "X-Autoreply", "X-Autorespond", "Precedence"],
        })  # fmt: skip
        return [_meta(m) for m in d.get("messages", [])]


def _meta(m: dict[str, Any]) -> dict[str, Any]:
    hs = {h["name"].lower(): h["value"] for h in m.get("payload", {}).get("headers", [])}
    return {"id": m["id"], "thread_id": m.get("threadId"), "labels": m.get("labelIds", []),
            "internal_ms": int(m.get("internalDate", 0)), "headers": hs}  # fmt: skip


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode()


def unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# ---------------------------------------------------------------- MIME and the content hash


@dataclass
class Attachment:
    path: Path
    name: str


def build_message(*, sender: str, to: str, subject: str, body: str,
                  attachment: Attachment | None = None, in_reply_to: str | None = None,
                  headers: dict[str, str] | None = None) -> bytes:  # fmt: skip
    m = EmailMessage(policy=policy.SMTP)
    m["From"], m["To"], m["Subject"] = sender, to, subject
    for k, v in (headers or {}).items():
        m[k] = v
    if in_reply_to:
        m["In-Reply-To"] = m["References"] = in_reply_to
    m.set_content(body, charset="utf-8")
    if attachment is not None:
        m.add_attachment(attachment.path.read_bytes(), maintype="application",
                         subtype="pdf", filename=attachment.name)  # fmt: skip
    return m.as_bytes()


def _norm_body(text: str) -> str:
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "\n".join(lines).strip("\n")


def normalize(raw: bytes) -> dict[str, Any]:
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    to = sorted(a.lower() for _, a in getaddresses(msg.get_all("To", []) + msg.get_all("Cc", [])))
    body_part = msg.get_body(preferencelist=("plain",))
    body = _norm_body(body_part.get_content()) if body_part is not None else ""
    atts = []
    for part in msg.iter_attachments():
        data = part.get_payload(decode=True) or b""
        atts.append({"name": part.get_filename(), "sha256": hashlib.sha256(data).hexdigest()})
    return {"to": to, "subject": " ".join(str(msg.get("Subject", "")).split()), "body": body,
            "attachments": sorted(atts, key=lambda a: (a["sha256"], a["name"] or ""))}  # fmt: skip


def content_hash(normalized: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(normalized).encode()).hexdigest()
