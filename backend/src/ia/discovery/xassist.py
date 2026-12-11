"""X manual assist (Phase 4 step 4). The tool never opens, fetches or posts to X.

The owner pastes a post (URL + text) with `ia add-x` or the dashboard form:
  opportunity  a hiring post: becomes a job (the pasted text is the JD), contact = the poster
  company      a company worth a speculative note: added as a discovered company (source x)
The poster becomes a contact (source `x_post`, the post URL) with no email address. An `x_dm`
outreach for that contact is drafted by the usual batch (post_fact quotes the pasted text
exactly, 280 characters with the greeting). The owner then:
  copy   shows the DM text (DRAFTED = copied, ready to paste in X)
  sent   the owner sent it in X: SENT; counts toward the daily cap like an email
  reply  the person replied in X: REPLIED
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from ia.core import audit, states
from ia.core.config import Config
from ia.core.models import Contact, Outreach, XPost, utcnow
from ia.discovery import registry
from ia.outreach import compose, queue, style

_STATUS = re.compile(r"^/([A-Za-z0-9_]{1,15})/status/(\d+)")


class XError(Exception):
    pass


def parse_url(url: str) -> tuple[str, str]:
    """(canonical https://x.com/<handle>/status/<id>, handle) or XError."""
    p = urlsplit(url.strip())
    host = (p.hostname or "").lower().removeprefix("www.").removeprefix("mobile.")
    m = _STATUS.match(p.path)
    if host not in ("x.com", "twitter.com") or not m:
        raise XError("paste the post's URL: https://x.com/<handle>/status/<id>")
    return f"https://x.com/{m.group(1)}/status/{m.group(2)}", m.group(1)


def add_x(session: Session, cfg: Config, *, url: str, text: str, as_: str, company: str,
          name: str | None = None, website: str | None = None, title: str | None = None,
          location: str | None = None, posted_on: str | None = None) -> XPost:  # fmt: skip
    if as_ not in ("opportunity", "company"):
        raise XError("--as must be opportunity or company")
    canon, handle = parse_url(url)
    text = text.strip()
    if len(text) < 20:
        raise XError("paste the post text (at least 20 characters)")
    if session.scalar(select(XPost.id).where(XPost.url == canon)):
        raise XError(f"{canon} was already added")
    if as_ == "opportunity" and not (title and location):
        raise XError("an opportunity needs --title and --location")
    bucket = _bucket(cfg, location) if location else "ABROAD_ONSITE"
    found = registry.Found(name=company, source="x", website=website, link=canon,
                           one_liner=text[:200], location_bucket=bucket, is_hiring=True)
    res = registry.add(session, cfg, [found])
    if res["skipped"]:
        raise XError("; ".join(res["skipped"]))
    cid = (res["added"] or res["known"])[0]
    opp_id = None
    if as_ == "opportunity":
        from ia.opportunities import scout

        up, _ = scout.add_manual(session, cfg, company=company, title=title or "",
                                 location=location or "", url=canon, text=text)  # fmt: skip
        opp_id = up.opp.id
    who = (name or "").strip() or f"@{handle}"
    contact = session.scalar(select(Contact).where(Contact.source == "x_post",
                                                   Contact.name == who,
                                                   Contact.company_id == cid))  # fmt: skip
    if contact is None:
        contact = Contact(name=who, email=None, company_id=cid,
                          company_name=company.strip(),
                          greet_as=who.split()[0] if name else who,
                          source="x_post", source_url=canon,
                          found_on=utcnow().strftime("%Y-%m-%d"), status="active",
                          origin="owner", priority=20,
                          relevance_note="posted on X (pasted by the owner)")  # fmt: skip
        session.add(contact)
        session.flush()
    post = XPost(url=canon, handle=handle, text=text, posted_on=posted_on, classified_as=as_,
                 opportunity_id=opp_id, company_id=cid, contact_id=contact.id)  # fmt: skip
    session.add(post)
    session.flush()
    audit.record(session, actor="owner", action="x_post_add", entity_type="x_post",
                 entity_id=str(post.id), after=as_,
                 details={"url": canon, "company": cid, "contact": contact.id})  # fmt: skip
    return post


def _bucket(cfg: Config, location: str) -> str:
    from ia.discovery import buckets
    from ia.discovery import settings as dsettings

    return buckets.bucket(location, [], dsettings.load(cfg))[0]


def _dm(session: Session, oid: int) -> Outreach:
    o = session.get(Outreach, oid)
    if o is None or o.kind != "x_dm":
        raise XError(f"outreach {oid} is not an X DM")
    return o


def copy_text(session: Session, oid: int) -> str:
    """The DM text to paste in X. READY -> DRAFTED (copied); DRAFTED stays."""
    o = _dm(session, oid)
    if o.status not in ("READY", "DRAFTED"):
        raise XError(f"outreach {oid} is {o.status}; only READY/DRAFTED DMs can be copied")
    d = compose.last_draft(session, oid)
    if d is None or json_errors(d):
        raise XError(f"outreach {oid} has no valid draft")
    bad = compose.uncitable(session, d)
    if bad:
        raise XError(f"cites claims no longer CONFIRMED {bad}; edit it first")
    o.dm_copied_at = utcnow()
    if o.status == "READY":
        states.transition(session, "outreach", o, str(o.id), "DRAFTED", actor="owner",
                          details={"dm": "copied"})  # fmt: skip
    return d.body


def json_errors(d) -> list:  # noqa: ANN001
    import json

    return json.loads(d.errors_json or "[]") if not d.override_reason else []


def mark_sent(session: Session, cfg: Config, oid: int) -> Outreach:
    """The owner sent it in X. Counts toward the daily cap (all kinds together)."""
    o = _dm(session, oid)
    if o.status != "DRAFTED" or o.dm_copied_at is None:
        raise XError(f"outreach {oid} is {o.status}; copy it first (`ia outreach dm-copy`)")
    cap = cfg.outreach.daily_cap
    if queue.sent_today(session, cfg) >= cap:
        raise XError(f"daily cap reached ({cap}); mark it sent tomorrow, or raise the cap")
    now = utcnow()
    o.send_attempted_at = now
    states.transition(session, "outreach", o, str(o.id), "SENDING", actor="owner",
                      details={"dm": "sent in X by the owner"})  # fmt: skip
    o.sent_at = now
    states.transition(session, "outreach", o, str(o.id), "SENT", actor="owner")
    o.updated_at = now
    d = compose.last_draft(session, oid)
    if d is not None:
        style.save_dm_example(cfg, oid, d.body)
    return o


def mark_replied(session: Session, oid: int, note: str | None = None) -> Outreach:
    o = _dm(session, oid)
    if o.status != "SENT":
        raise XError(f"outreach {oid} is {o.status}; only a SENT DM can get a reply")
    states.transition(session, "outreach", o, str(o.id), "REPLIED", actor="owner",
                      details={"dm_reply": (note or "")[:500]})  # fmt: skip
    o.updated_at = utcnow()
    return o
