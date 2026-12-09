"""Environment checks for `ia doctor` and GET /doctor.

Each check returns OK / WARN / FAIL / SKIP with a detail line, and every FAIL carries
a one-line fix. `online=True` also calls each free provider's /models endpoint to check
the key and that the configured model still exists.
"""

from __future__ import annotations

import math
import shutil
import subprocess
import sys
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass

import httpx

from ia.core.ai import free_api
from ia.core.config import Config
from ia.core.db import migration_status

OK, WARN, FAIL, SKIP = "OK", "WARN", "FAIL", "SKIP"


@dataclass
class Check:
    name: str
    status: str
    detail: str
    fix: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def _run(exe: str, *args: str) -> str | None:
    """Run a resolved executable with list args (safe with spaces in paths)."""
    path = shutil.which(exe)
    if not path:
        return None
    try:
        out = subprocess.run([path, *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr) else ""


def check_python() -> Check:
    v = sys.version_info
    ver = f"{v.major}.{v.minor}.{v.micro}"
    if v >= (3, 12):
        return Check("Python", OK, f"{ver} ({sys.executable})")
    return Check("Python", FAIL, ver, "Install Python 3.12+ and run `uv sync` in backend/")


def check_tool(name: str, exe: str, args: tuple[str, ...], fix: str) -> Check:
    out = _run(exe, *args)
    if out is None:
        return Check(name, FAIL, "not found on PATH", fix)
    return Check(name, OK, out)


def check_node() -> Check:
    ver = _run("node", "--version")
    if ver is None:
        return Check("Node", FAIL, "not found on PATH", "Install Node LTS from nodejs.org")
    lts = _run("node", "-p", "process.release.lts || ''")
    if not lts:
        return Check("Node", WARN, f"{ver} (not an LTS release)", "Install the current Node LTS")
    return Check("Node", OK, f"{ver} (LTS {lts})")


def check_data_dir(cfg: Config) -> Check:
    try:
        for d in (cfg.data_dir, cfg.batches_dir, cfg.raw_dir, cfg.secrets_dir):
            d.mkdir(parents=True, exist_ok=True)
        probe = cfg.data_dir / f".write-test-{uuid.uuid4().hex}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as e:
        return Check("data/ writable", FAIL, str(e), f"Make {cfg.data_dir} writable")
    return Check("data/ writable", OK, str(cfg.data_dir))


def check_db(cfg: Config) -> Check:
    fix = "cd backend; uv run alembic upgrade head"
    try:
        current, head = migration_status(cfg)
    except Exception as e:  # noqa: BLE001 - doctor must never crash
        return Check("DB migrations", FAIL, f"cannot read DB: {e}", fix)
    if current == head:
        return Check("DB migrations", OK, f"at head ({head}) {cfg.db_path}")
    return Check("DB migrations", FAIL, f"at {current or 'nothing'}, head is {head}", fix)


def check_env_file(cfg: Config) -> Check:
    if cfg.env_file.exists():
        return Check(".env", OK, str(cfg.env_file))
    return Check(
        ".env",
        WARN,
        "missing; API keys can still come from environment variables",
        "Copy .env.example to .env in the repo root",
    )


def check_providers(cfg: Config, online: bool, client: httpx.Client | None = None) -> list[Check]:
    checks = []
    for i, p in enumerate(cfg.free_api.providers):
        name = f"{p.name} key/model"
        key = cfg.secret(p.key_env)
        if not key:
            checks.append(Check(name, SKIP, f"{p.key_env} not set (optional)"))
            continue
        if not online:
            checks.append(Check(name, OK, f"key present, model {p.model} (not checked offline)"))
            continue
        c = client or httpx.Client()
        try:
            checks.append(_check_provider_online(c, i, p, key, name))
        except httpx.HTTPError as e:
            checks.append(
                Check(
                    name,
                    WARN,
                    f"network error: {type(e).__name__}",
                    "Check your internet connection, then rerun `uv run ia doctor`",
                )
            )
        finally:
            if client is None:
                c.close()
    return checks


def _check_provider_online(c: httpx.Client, i: int, p, key: str, name: str) -> Check:
    """Two steps: the model must be listed by /models AND answer a tiny probe request.

    The probe matters: Gemini keeps retired models in /models but returns 404 when
    called. The probe sends a fixed one-line prompt and nothing else.
    """
    # Model names go stale (see config/settings.example.toml): pick, set, re-probe.
    fix_model = (
        f"Pick a model from {p.name}'s /models list, set free_api.providers[{i}].model "
        "in config/settings.toml, then rerun `uv run ia doctor` to re-probe"
    )
    status, models = free_api.list_models(c, p, key)
    if status in (401, 403):
        return Check(
            name,
            FAIL,
            f"key rejected (HTTP {status})",
            f"Create a new key and replace {p.key_env} in .env",
        )
    if status >= 400:
        return Check(
            name,
            WARN,
            f"/models returned HTTP {status}",
            "Retry later; the provider may be rate limiting",
        )
    if p.model not in models:
        sample = ", ".join(sorted(models)[:6])
        return Check(name, FAIL, f"model {p.model!r} not offered (e.g. {sample})", fix_model)

    probe = free_api.probe_model(c, p, key)
    if probe == 200:
        return Check(name, OK, f"key valid, model {p.model} answered a probe request")
    if probe in (429, 503):
        return Check(
            name,
            WARN,
            f"model {p.model} busy/rate limited (HTTP {probe})",
            "Retry later; extraction falls back to the next provider meanwhile",
        )
    return Check(
        name, FAIL, f"model {p.model} is listed but a call returned HTTP {probe}", fix_model
    )


def check_gmail(cfg: Config) -> list[Check]:
    """Offline: client JSON, token age (Testing-mode refresh tokens last ~7 days), owner
    address, signature. Never prints a secret."""

    from ia.outreach import gmail, personal

    out: list[Check] = []
    owner = cfg.secrets().ia_owner_address
    out.append(
        Check("Owner address", OK, owner)
        if owner
        else Check(
            "Owner address",
            WARN,
            "IA_OWNER_ADDRESS not set",
            "Add IA_OWNER_ADDRESS=<your Gmail> to .env",
        )
    )
    if not gmail.client_path(cfg).exists():
        out.append(
            Check(
                "Gmail",
                SKIP,
                "no OAuth client yet",
                f"Save the Desktop OAuth client JSON as {gmail.client_path(cfg)}",
            )
        )
    else:
        info = gmail.token_info(cfg)
        if info is None:
            out.append(
                Check(
                    "Gmail",
                    WARN,
                    "client present, not connected",
                    "Run `uv run ia gmail auth` and consent in your browser",
                )
            )
        else:
            got = info.get("obtained_at") or ""
            left = gmail.token_days_left(cfg)
            if left is not None and left <= 0:
                out.append(
                    Check(
                        "Gmail",
                        FAIL,
                        f"token from {got[:10]} expired (Testing mode: 7 days)",
                        "Run `uv run ia gmail auth` again",
                    )
                )
            elif left is not None and left < 1.5:
                out.append(
                    Check(
                        "Gmail",
                        WARN,
                        f"token: {math.ceil(left)} day(s) left (Testing mode, from {got[:10]})",
                        "Run `uv run ia gmail auth` again soon",
                    )
                )
            elif owner and info.get("account") and info["account"].lower() != owner.lower():
                out.append(
                    Check(
                        "Gmail",
                        FAIL,
                        f"connected as {info['account']}, not {owner}",
                        "Run `uv run ia gmail auth` with your own account",
                    )
                )
            else:
                days = ""
                if left is not None:
                    days = f"; token: {math.ceil(left)} days left (Testing mode)"
                out.append(
                    Check("Gmail", OK, f"connected as {info.get('account')} since {got[:10]}{days}")
                )
    me = personal.load(cfg)
    out.append(
        Check("Email signature", OK, str(me.path))
        if me.ready
        else Check(
            "Email signature",
            WARN,
            f"{me.path}: {me.error}" if me.error else f"{me.path} has no signature",
            'Write `signature = """..."""` there (see `ia outreach setup`)',
        )
    )
    return out


def check_github(cfg: Config, online: bool, client: httpx.Client | None = None) -> Check:
    """GITHUB_TOKEN (optional, read-only): OK with the remaining rate limit; never prints it."""
    tok = cfg.secrets().github_token
    if tok is None or not tok.get_secret_value().strip():
        return Check("GitHub token", SKIP, "GITHUB_TOKEN not set (optional: GitHub org members)")
    if not online:
        return Check("GitHub token", OK, "present (not checked offline)")
    fix = "Create a new fine-grained read-only token (no scopes) and replace GITHUB_TOKEN in .env"
    own = client is None
    c = client or httpx.Client(timeout=20)
    try:
        r = c.get("https://api.github.com/rate_limit", headers={
            "Authorization": f"Bearer {tok.get_secret_value().strip()}",
            "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "internship-agent/0.2"})  # fmt: skip
    except httpx.HTTPError as e:
        return Check("GitHub token", WARN, f"could not reach GitHub ({type(e).__name__})")
    finally:
        if own:
            c.close()
    if r.status_code == 401:
        return Check("GitHub token", FAIL, "rejected by GitHub (invalid or expired)", fix)
    if r.status_code != 200:
        return Check("GitHub token", FAIL, f"GitHub answered HTTP {r.status_code}", fix)
    core = (r.json().get("resources") or {}).get("core") or {}
    left, limit = core.get("remaining"), core.get("limit")
    if limit is not None and limit <= 60:
        return Check("GitHub token", FAIL, f"not applied (anonymous limit {limit}/h)", fix)
    return Check("GitHub token", OK, f"valid; rate limit {left}/{limit} requests left this hour")


def run_all(cfg: Config, *, online: bool = True) -> list[Check]:
    steps: list[Callable[[], Check | list[Check]]] = [
        check_python,
        lambda: check_tool("uv", "uv", ("--version",), "Install uv: winget install astral-sh.uv"),
        check_node,
        lambda: check_tool("npm", "npm", ("--version",), "Reinstall Node LTS (npm ships with it)"),
        lambda: check_tool("git", "git", ("--version",), "Install Git for Windows"),
        lambda: check_tool(
            "Tectonic",
            "tectonic",
            ("--version",),
            "Download tectonic.exe (GitHub tectonic-typesetting/tectonic releases) "
            "and add its folder to PATH; needed from Phase 1",
        ),
        lambda: check_data_dir(cfg),
        lambda: check_db(cfg),
        lambda: check_env_file(cfg),
        lambda: check_providers(cfg, online),
        lambda: check_gmail(cfg),
        lambda: check_github(cfg, online),
    ]
    results: list[Check] = []
    for step in steps:
        r = step()
        results.extend(r if isinstance(r, list) else [r])
    return results
