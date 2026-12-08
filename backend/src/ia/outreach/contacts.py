"""Contacts: added by the owner (dashboard form, CLI, or CSV import). A source note is required.
No extra approval (decision 014). The tool never guesses, permutes or scrapes addresses: an
email is stored only as the owner typed it, after a syntax check. No email = not sendable.

CSV columns (header row; extra columns ignored):
  company, contact_name, email, role, source, found_on, relevance_note  (+ optional source_url)
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ia.core import audit
from ia.core.models import Company, Contact

_EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ContactError(Exception):
    pass


def normalize_email(email: str | None) -> str | None:
    if email is None or not email.strip():
        return None
    e = email.strip().lower()
    if not _EMAIL.match(e):
        raise ContactError(f"not an email address: {email!r}")
    return e


def match_company(session: Session, name: str) -> Company | None:
    """Exact (case-insensitive) name or id match against tracked companies."""
    n = name.strip().lower()
    return session.scalar(
        select(Company).where((func.lower(Company.name) == n) | (Company.id == n))
    )


def set_greeting(session: Session, contact_id: int, greet_as: str) -> Contact:
    """Owner: what follows "Hi " in emails to this contact (e.g. "Onkar and Lakshya")."""
    c = session.get(Contact, contact_id)
    if c is None:
        raise ContactError(f"no contact {contact_id}")
    g = " ".join(greet_as.split()).rstrip(",")
    if not g:
        raise ContactError("greeting is empty")
    before, c.greet_as = c.greet_as, g
    audit.record(session, actor="owner", action="contact_greeting", entity_type="contact",
                 entity_id=str(c.id), before=before, after=g)  # fmt: skip
    return c


def link_company(session: Session, c: Contact) -> Company | None:
    """Link a contact added before its company was tracked (exact name match only)."""
    co = match_company(session, c.company_name)
    if co is not None and c.company_id is None:
        c.company_id = co.id
        audit.record(session, actor="system", action="contact_link_company", entity_type="contact",
                     entity_id=str(c.id), after=co.id)  # fmt: skip
    return co


def greeting_for(name: str, company: str) -> str:
    """'Hi <first name>,' for one person; 'Hi <Company> team,' for several or a shared inbox."""
    clean = re.sub(r"\(.*?\)", "", name).strip()
    if not clean or "," in clean or " and " in clean.lower() or "&" in clean:
        return f"{company} team"
    return clean.split()[0]


def add(
    session: Session,
    *,
    name: str,
    company: str,
    source: str,
    email: str | None = None,
    role: str | None = None,
    source_url: str | None = None,
    found_on: str | None = None,
    relevance_note: str | None = None,
    greet_as: str | None = None,
) -> Contact:
    if not name.strip():
        raise ContactError("name is required")
    if not company.strip():
        raise ContactError("company is required")
    if not source or not source.strip():
        raise ContactError("source is required (where you found this person or address)")
    if found_on and not _DATE.match(found_on.strip()):
        raise ContactError(f"found_on must be YYYY-MM-DD, got {found_on!r}")
    e = normalize_email(email)
    if e and session.scalar(select(Contact).where(Contact.email == e)):
        raise ContactError(f"a contact with {e} already exists")
    comp = match_company(session, company)
    row = Contact(
        name=name.strip(),
        email=e,
        role=(role or "").strip() or None,
        company_id=comp.id if comp else None,
        company_name=comp.name if comp else company.strip(),
        greet_as=(greet_as or "").strip() or greeting_for(name, comp.name if comp else company),
        source=source.strip(),
        source_url=(source_url or "").strip() or None,
        found_on=(found_on or "").strip() or None,
        relevance_note=(relevance_note or "").strip() or None,
        status="active",
    )
    session.add(row)
    session.flush()
    audit.record(session, actor="owner", action="contact_add", entity_type="contact",
                 entity_id=str(row.id), after="active",
                 details={"company": row.company_name, "has_email": e is not None})  # fmt: skip
    return row


def set_status(session: Session, contact_id: int, status: str) -> Contact:
    if status not in ("active", "blacklisted"):
        raise ContactError("status must be active or blacklisted")
    c = session.get(Contact, contact_id)
    if c is None:
        raise ContactError(f"no contact {contact_id}")
    before, c.status = c.status, status
    audit.record(session, actor="owner", action="contact_status", entity_type="contact",
                 entity_id=str(c.id), before=before, after=status)  # fmt: skip
    return c


@dataclass
class ImportReport:
    added: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # already present
    failed: list[str] = field(default_factory=list)


def import_csv(session: Session, path: Path) -> ImportReport:
    """Owner's CSV. Rows with an email become sendable contacts; rows without one are kept as
    contacts without email (never sent to). Duplicates by email (or by name+company when there
    is no email) are skipped, so re-running the import is safe."""
    rep = ImportReport()
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for n, row in enumerate(csv.DictReader(fh), start=2):
            r = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            name, company = r.get("contact_name") or r.get("name", ""), r.get("company", "")
            label = f"line {n} {company}/{name[:30]}"
            try:
                e = normalize_email(r.get("email"))
            except ContactError as err:
                rep.failed.append(f"{label}: {err}")
                continue
            dup = (
                session.scalar(select(Contact).where(Contact.email == e))
                if e
                else session.scalar(
                    select(Contact).where(Contact.name == name, Contact.company_name == company)
                )
            )
            if dup is not None:
                rep.skipped.append(f"{label}: already contact {dup.id}")
                continue
            try:
                c = add(session, name=name, company=company, source=r.get("source", ""),
                        email=e, role=r.get("role"), source_url=r.get("source_url"),
                        found_on=r.get("found_on"),
                        relevance_note=r.get("relevance_note"))  # fmt: skip
            except ContactError as err:
                rep.failed.append(f"{label}: {err}")
                continue
            rep.added.append(f"{label} -> contact {c.id}" + ("" if e else " (no email)"))
    return rep
