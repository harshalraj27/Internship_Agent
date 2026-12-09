"""Location buckets for discovered companies (rules, no AI).

  INDIA            an Indian place in the company's locations/regions
  REMOTE_FRIENDLY  "Remote"/"Fully Remote" in its regions or locations (or a remote HN post),
                   and no wording that limits remote work to another country
  ABROAD_ONSITE    everything else: eligibility UNCERTAIN (work authorization), never dropped
"""

from __future__ import annotations

import re
from typing import Any

from ia.opportunities import roles

INDIA, REMOTE, ABROAD = "INDIA", "REMOTE_FRIENDLY", "ABROAD_ONSITE"
BUCKETS = (INDIA, REMOTE, ABROAD)


def _has(text: str, term: str) -> bool:
    return re.search(r"(?<![a-z])" + re.escape(term.lower()) + r"(?![a-z])", text) is not None


def bucket(locations: str, regions: list[str] | None, settings: dict[str, Any],
           extra_text: str = "") -> tuple[str, str]:  # fmt: skip
    """(bucket, reason). `extra_text` is e.g. an HN post, checked for remote limits."""
    loc = " | ".join([locations or "", *(regions or [])])
    if roles.is_india(loc):
        return INDIA, "India in its locations"
    # YC's "Partly Remote" region means hybrid (some office time): not remote-friendly.
    low = f"{loc}\n{extra_text}".lower().replace("partly remote", "partly-onsite")
    cfg = settings.get("locations", {})
    for t in cfg.get("remote_excluding_terms", []):
        if _has(low, t):
            return ABROAD, f"remote limited to another country ('{t}')"
    for t in cfg.get("remote_terms", ["remote"]):
        if _has(low, t):
            return REMOTE, f"remote-friendly ('{t}')"
    return ABROAD, "onsite abroad: work authorization unknown"
