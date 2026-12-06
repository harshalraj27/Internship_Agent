"""Content hashing with deterministic normalization.

Hashes must not change because Windows wrote CRLF or a dict came out in another order,
so: text -> LF line endings, no BOM; JSON -> sorted keys, no extra whitespace, UTF-8.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def normalize_text(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").lstrip("﻿")


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(data: str | bytes) -> str:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def hash_json(obj: Any) -> str:
    return sha256_hex(canonical_json(obj))
