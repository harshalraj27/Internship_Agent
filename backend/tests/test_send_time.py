"""The recipient's morning (decision 039): it only delays an approved email inside the send window,
and for a day at most. SYNTHETIC data and a fake Gmail; nothing real is sent."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from ia.core.db import session_scope
from ia.core.models import Company, Contact, DiscoveredCompany, Outreach
from ia.outreach import send, window

from .test_outreach import drafted, env, tcfg  # noqa: F401  (fixtures)

US = "United States of America | America / Canada | Remote | Partly Remote"


def ist(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=window.IST).astimezone(UTC)


def place(s, bucket, locations):
    if s.get(Company, "acme-hq") is None:
        s.add(Company(id="acme-hq", name="Acme HQ", mode="speculative_only", origin="discovered",
                      entry_json="{}", entry_hash="x"))  # fmt: skip
        s.flush()
    m = s.get(DiscoveredCompany, "acme-hq") or DiscoveredCompany(company_id="acme-hq",
                                                                 source="yc_oss", tags_json="[]")
    m.location_bucket, m.locations = bucket, locations
    s.add(m)
    s.flush()
    return window.zone(s, "acme-hq")


@pytest.mark.parametrize(("bucket", "where", "approved", "goes"), [
    ("INDIA", "Peak XV portfolio", ist(15, 10), ist(15, 10, 1)),  # in the morning: right away
    ("INDIA", "Peak XV portfolio", ist(15, 13), ist(16, 9)),
    ("REMOTE_FRIENDLY", "New York City, NY, USA | " + US, ist(15, 10), ist(15, 18, 30)),
    ("REMOTE_FRIENDLY", "San Francisco, CA, USA | " + US, ist(15, 10), ist(15, 20)),
    ("REMOTE_FRIENDLY", "San Francisco, CA, USA | " + US, ist(15, 22), ist(16, 20)),
    ("REMOTE_FRIENDLY", "London, England, United Kingdom | Europe", ist(15, 9), ist(15, 13, 30)),
    ("REMOTE_FRIENDLY", "Remote | Remote | Fully Remote", ist(15, 15), ist(15, 15, 1)),
])  # fmt: skip
def test_when_an_approved_email_goes_out(cfg, session, bucket, where, approved, goes):
    tz = place(session, bucket, where)
    at = window.eta(cfg, approved, approved, tz)
    assert at == goes and window.in_window(cfg, at)


def test_it_never_leaves_the_window_and_waits_a_day_at_most(cfg, session):
    for where in ("Austin, TX, USA", "Tokyo, Japan", "Sydney, Australia", "Singapore, Singapore"):
        tz = place(session, "REMOTE_FRIENDLY", where)
        for hour in range(24):
            approved = ist(15, hour, 7)
            at = window.eta(cfg, approved, approved, tz)
            assert window.in_window(cfg, at), (where, hour)
            assert at <= window.next_open(cfg, approved + window.MAX_WAIT), (where, hour)
    late = ist(17, 15)  # the PC was off for two days
    assert window.eta(cfg, ist(15, 13), late, tz) == late


def test_the_settings_file_is_not_read_at_every_step(cfg, monkeypatch):
    reads, load = [], window.dsettings.load
    monkeypatch.setattr(window.dsettings, "load", lambda c: reads.append(1) or load(c))
    window.eta(cfg, ist(15, 13), ist(15, 13), window.ZoneInfo("Asia/Kolkata"))  # waits till 09:00
    assert len(reads) < 10  # each read takes about 10 ms, and the dashboard asks per email


def test_send_due_holds_it_and_the_typed_command_does_not(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    with session_scope(env) as s:
        place(s, "INDIA", "Bengaluru, KA, India")
        o = s.get(Outreach, o1)
        o.company_id = s.get(Contact, o.contact_id).company_id = "acme-hq"
        h = send.compose.last_draft(s, o1).content_hash
    label = send.approve(env, gm, o1, h, via="test", now=ist(15, 13))
    assert label == "sends tomorrow 09:00"
    held = send.send_due(env, gm, now=ist(15, 14)).held[o1]
    assert held == "held for the recipient's morning: sends tomorrow 09:00" and not gm.sent
    assert send.send_due(env, gm, now=ist(16, 9), only=None).sent == [str(o1)]


def test_the_typed_command_sends_at_once(env):  # noqa: F811
    gm, o1, _ = drafted(env)
    with session_scope(env) as s:
        place(s, "INDIA", "Bengaluru, KA, India")
        o = s.get(Outreach, o1)
        o.company_id = s.get(Contact, o.contact_id).company_id = "acme-hq"
        h = send.compose.last_draft(s, o1).content_hash
    send.approve(env, gm, o1, h, via="cli", now=ist(15, 13))
    at = ist(15, 13) + timedelta(seconds=5)
    assert send.send_due(env, gm, now=at, only=o1, grace=False).sent == [str(o1)]
