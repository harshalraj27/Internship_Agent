"""Live Gmail checks against the owner's real account. Run only on demand:

    uv run pytest -m live tests/test_live_gmail.py

Skipped until the owner has run `ia gmail auth`. Every message goes only to IA_OWNER_ADDRESS
(the owner's own inbox); the body is synthetic and says so. The send test also needs
IA_LIVE_GMAIL_SEND=1, so creating a draft and sending one are separate decisions.
"""

from __future__ import annotations

import os
import secrets
import time

import httpx
import pytest

from ia.core.config import load_config
from ia.outreach import gmail

# A minimal valid PDF, so the attachment path is exercised without any personal document.
TINY_PDF = (
    b"%PDF-1.1\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 72 72]>>endobj\n"
    b"trailer<</Root 1 0 R>>\n%%EOF\n"
)


@pytest.fixture
def live(tmp_path):
    cfg = load_config()
    owner = cfg.secrets().ia_owner_address
    if gmail.token_info(cfg) is None:
        pytest.skip("Gmail not connected (run `uv run ia gmail auth`)")
    if not owner:
        pytest.skip("IA_OWNER_ADDRESS not set")
    pdf = tmp_path / "test.pdf"
    pdf.write_bytes(TINY_PDF)
    with httpx.Client(timeout=60) as http:
        gm = gmail.Gmail(cfg, http)
        assert gm.profile()["emailAddress"].lower() == owner.lower(), "token is not the owner's"
        tag = secrets.token_hex(4)
        raw = gmail.build_message(
            sender=owner, to=owner, subject=f"[ia live test {tag}] round trip",
            body=f"Internship Agent live test {tag}.\nSynthetic text, sent only to yourself.\n",
            attachment=gmail.Attachment(pdf, "test.pdf"))  # fmt: skip
        yield gm, raw, tag


@pytest.mark.live
def test_live_draft_round_trip_keeps_the_hash(live):
    """The hash of what we build equals the hash of what Gmail stores (decision 015 risk)."""
    gm, raw, _ = live
    d = gm.create_draft(raw)
    stored = gm.get_draft_raw(d["id"])
    assert gmail.content_hash(gmail.normalize(stored)) == gmail.content_hash(gmail.normalize(raw))
    # The draft is left in Gmail Drafts for the owner to look at (this code never deletes mail).


@pytest.mark.live
def test_live_send_to_owner_only(live):
    if os.environ.get("IA_LIVE_GMAIL_SEND") != "1":
        pytest.skip("set IA_LIVE_GMAIL_SEND=1 to send one test email to yourself")
    gm, raw, tag = live
    d = gm.create_draft(raw)
    sent = gm.send_draft(d["id"])
    assert sent["id"]
    ids: list[str] = []
    for _ in range(10):  # Gmail search indexes new mail after a few seconds
        ids = gm.list_messages(f'in:sent subject:"ia live test {tag}"', 5)
        if sent["id"] in ids:
            break
        time.sleep(2)
    assert sent["id"] in ids
