"""No paid-provider SDK may be in the dependency lockfile (zero-cost rule)."""

import re
import tomllib
from pathlib import Path

LOCK = Path(__file__).resolve().parents[1] / "uv.lock"
DENY = re.compile(
    r"^(openai|anthropic|groq|google-genai|google-generativeai|google-cloud-aiplatform|"
    r"cohere|mistralai|together|replicate|langchain.*|llama-index.*|litellm)$"
)


def test_lockfile_has_no_paid_provider_sdk():
    lock = tomllib.loads(LOCK.read_text(encoding="utf-8"))
    names = [p["name"] for p in lock["package"]]
    assert len(names) > 10  # sanity: we actually parsed the lockfile
    offenders = [n for n in names if DENY.match(n)]
    assert offenders == []
