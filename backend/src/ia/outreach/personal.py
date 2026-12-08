"""The owner's personal outreach settings: data/candidate/outreach.toml (gitignored, written by
the owner only; Claude Code never writes a signature or a name).

    signature = '''
    <your name>
    <one line the owner chooses>
    '''
    attachment_name = "Firstname_Lastname_Resume.pdf"   # file name recipients see
    default_variant = "ml_genai"                        # for speculative emails (no JD)
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from ia.core.config import Config


@dataclass
class Personal:
    signature: str | None
    attachment_name: str
    default_variant: str | None
    path: Path
    error: str | None = None  # the file exists but is not valid TOML

    @property
    def ready(self) -> bool:
        return bool(self.signature and self.signature.strip())


def load(cfg: Config) -> Personal:
    path = cfg.candidate_dir / "outreach.toml"
    raw: dict = {}
    error = None
    if path.exists():
        try:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
        except tomllib.TOMLDecodeError as e:
            error = f"not valid TOML ({e}); expected: signature = '''...'''"
    sig = raw.get("signature")
    return Personal(
        signature=sig.strip("\n") if isinstance(sig, str) else None,
        attachment_name=str(raw.get("attachment_name") or "Resume.pdf"),
        default_variant=raw.get("default_variant"),
        path=path,
        error=error,
    )
