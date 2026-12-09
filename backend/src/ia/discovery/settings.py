"""config/discovery.yaml (committed; nothing personal in it)."""

from __future__ import annotations

from typing import Any

import yaml

from ia.core.config import Config


class SettingsError(Exception):
    pass


def load(cfg: Config) -> dict[str, Any]:
    path = cfg.config_dir / "discovery.yaml"
    if not path.exists():
        raise SettingsError(f"{path} not found (it is committed with the code)")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    for key in ("yc", "hn", "locations", "probe", "contacts", "compose", "daily", "approvals"):
        data.setdefault(key, {})
    data.setdefault("extra_sources", [])
    return data
