"""Configuration: TOML settings (non-secret) + .env secrets.

Load order for settings: config/settings.example.toml (defaults, committed), then
config/settings.toml (owner overrides, gitignored) merged on top.
Secrets come only from environment variables or the repo-root .env file and are wrapped
in SecretStr so they never print by accident.
"""

from __future__ import annotations

import os
import tomllib
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/src/ia/core/config.py -> parents[4] is the repo root.
REPO_ROOT = Path(__file__).resolve().parents[4]


class ApiConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8000
    allowed_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]


class BatchConfig(BaseModel):
    size: int = 10


class OutreachConfig(BaseModel):
    """Phase 3 outreach rules (non-personal). Personal values (signature, attachment file name)
    live in data/candidate/outreach.toml, which only the owner writes."""

    daily_cap: int = 5  # emails sent per local day, all kinds together (follow-ups too)
    cooldown_days: int = 7  # no second email to the same contact within this, unless overridden
    followup_after_days: int = 7
    followups_enabled: bool = True
    timezone: str = "Asia/Kolkata"  # where "today" is, for the daily cap
    # Google OAuth app publishing status "Testing": refresh tokens expire 7 days after consent
    # (developers.google.com/identity/protocols/oauth2#expiration). Set false after moving the
    # app to Personal mode or production.
    gmail_testing_mode: bool = True
    word_limits: dict[str, int] = {
        "cold": 150,
        "referral": 170,
        "application": 120,
        "speculative": 80,  # fixed shape (decision 038)
        "followup": 90,
        "x_dm": 50,  # the 280-character limit is the real bound (validate.dm_chars)
    }


class ApplyConfig(BaseModel):
    """Preparing applications (decision 032). Nothing here ever submits one."""

    # Opt-in: False = `ia daily` and `ia apply prepare` start nothing by themselves. A job the
    # owner starts (Prepare application, `ia apply start`) is prepared either way. This does not
    # switch off reading application emails or finding jobs (decision 032).
    enabled: bool = False
    min_score: float = 60  # `ia daily` prepares jobs at or above this fit score
    per_day: int = 3  # new applications started per run
    daily_target: int = 2  # applications you aim to submit a day; shown, never enforced
    # False: a job outside India is prepared by itself only if it is remote with no country named or
    # its JD offers visa sponsorship. Others stay listed with their Prepare button, also when
    # shortlisted (decision 039).
    abroad: bool = False
    max_waiting: int = 9  # stop starting new ones while this many wait for the owner
    # True: the app runs `claude -p` (the owner's Claude plan, no tools) on its own batches.
    # False: the owner tells Claude Code "process batch <id>".
    run_claude: bool = False
    claude_model: str | None = None  # None = the CLI's default
    claude_timeout_s: int = 600  # per task
    claude_tasks_per_run: int = 12
    browser_channel: str = "msedge"  # installed browser used to fill forms: msedge | chrome


class ProviderConfig(BaseModel):
    name: str
    base_url: str
    key_env: str
    model: str
    requests_per_minute: int = 10  # spacing: one request every 60/rpm seconds
    tokens_per_minute: int | None = None  # spaces out large requests; None = not limited
    # Requests sent today (UTC day, counted from ai_calls). None = no cap known. Set it from the
    # provider's own rate-limit page; when reached, the provider is skipped until tomorrow.
    requests_per_day: int | None = None
    # After a 429 the provider gets no request for this long (it was wasting one per JD).
    cooldown_s: float = 900
    timeout_s: float = 60


class FreeApiConfig(BaseModel):
    providers: list[ProviderConfig] = []

    @field_validator("providers")
    @classmethod
    def _unique_names(cls, v: list[ProviderConfig]) -> list[ProviderConfig]:
        names = [p.name for p in v]
        if len(names) != len(set(names)):
            raise ValueError(f"free_api.providers names must be unique, got {names}")
        return v


class Secrets(BaseSettings):
    """Values read from the environment / .env. Unknown keys are ignored."""

    model_config = SettingsConfigDict(extra="ignore", env_file_encoding="utf-8")

    groq_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    # Optional fine-grained, read-only, public-repos token. Never taken from the gh CLI.
    github_token: SecretStr | None = None
    ia_owner_address: str | None = None
    ia_test_sender: str | None = None


class Config(BaseModel):
    root: Path
    data_dir: Path
    env_file: Path
    api: ApiConfig = ApiConfig()
    batch: BatchConfig = BatchConfig()
    free_api: FreeApiConfig = FreeApiConfig()
    outreach: OutreachConfig = OutreachConfig()
    apply: ApplyConfig = ApplyConfig()

    @property
    def config_dir(self) -> Path:
        return self.root / "config"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "ia.db"

    @property
    def db_url(self) -> str:
        # as_posix() keeps the URL valid even with spaces / backslashes in the path.
        return f"sqlite:///{self.db_path.as_posix()}"

    @property
    def batches_dir(self) -> Path:
        return self.data_dir / "batches"

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def repos_dir(self) -> Path:
        return self.data_dir / "repos"

    @property
    def candidate_dir(self) -> Path:
        return self.data_dir / "candidate"

    @property
    def resumes_dir(self) -> Path:
        return self.candidate_dir / "resumes"

    @property
    def evidence_dir(self) -> Path:
        return self.candidate_dir / "evidence"

    @property
    def secrets_dir(self) -> Path:
        return self.data_dir / "secrets"

    def secrets(self) -> Secrets:
        return Secrets(_env_file=self.env_file if self.env_file.exists() else None)

    def secret(self, env_name: str) -> str | None:
        """Return a secret by its env-var name, or None if absent/empty. Never log the result."""
        value = getattr(self.secrets(), env_name.lower(), None)
        if isinstance(value, SecretStr):
            value = value.get_secret_value()
        return value or None


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], val)
        else:
            out[key] = val
    return out


def load_config(root: Path | None = None) -> Config:
    """Build a Config. `IA_DATA_DIR` and `IA_ENV_FILE` env vars override paths (used by tests)."""
    root = Path(root or os.environ.get("IA_HOME") or REPO_ROOT).resolve()
    raw: dict[str, Any] = {}
    for name in ("settings.example.toml", "settings.toml"):
        path = root / "config" / name
        if path.exists():
            raw = _deep_merge(raw, tomllib.loads(path.read_text(encoding="utf-8")))

    data_dir = Path(
        os.environ.get("IA_DATA_DIR") or root / raw.get("paths", {}).get("data_dir", "data")
    )
    env_file = Path(os.environ.get("IA_ENV_FILE") or root / ".env")
    return Config(
        root=root,
        data_dir=data_dir.resolve(),
        env_file=env_file,
        api=ApiConfig(**raw.get("api", {})),
        batch=BatchConfig(**raw.get("batch", {})),
        free_api=FreeApiConfig(**raw.get("free_api", {})),
        outreach=OutreachConfig(**raw.get("outreach", {})),
        apply=ApplyConfig(**raw.get("apply", {})),
    )


@lru_cache(maxsize=1)
def get_config() -> Config:
    return load_config()
