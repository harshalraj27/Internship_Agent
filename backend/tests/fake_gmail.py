"""An in-memory stand-in for the Gmail API used by outreach tests. It stores real MIME bytes
(so normalize/hash run on them) and can be told to fail a send in a chosen way."""

from __future__ import annotations

from typing import Any

from ia.outreach.gmail import GmailError


class FakeGmail:
    def __init__(self, owner: str) -> None:
        self.owner = owner
        self.drafts: dict[str, tuple[bytes, str | None]] = {}
        self.sent: list[dict[str, Any]] = []  # {"id", "threadId", "raw"}
        self.inbox: list[dict[str, Any]] = []  # metadata dicts
        self.fail_send: str | None = None  # None | "timeout_after_send" | "timeout_before" | "400"
        self.opened: list[str] = []  # inbox messages whose body was read
        self.n = 0

    def _id(self, p: str) -> str:
        self.n += 1
        return f"{p}{self.n}"

    def create_draft(self, raw: bytes, thread_id: str | None = None) -> dict[str, Any]:
        did = self._id("d")
        self.drafts[did] = (raw, thread_id)
        return {"id": did}

    def update_draft(self, draft_id: str, raw: bytes, thread_id: str | None = None) -> dict:
        if draft_id not in self.drafts:
            raise GmailError("not found", status=404, definite=True)
        self.drafts[draft_id] = (raw, thread_id)
        return {"id": draft_id}

    def get_draft_raw(self, draft_id: str) -> bytes:
        if draft_id not in self.drafts:
            raise GmailError("not found", status=404, definite=True)
        return self.drafts[draft_id][0]

    def owner_edits_in_gmail(self, draft_id: str, old: str, new: str) -> None:
        """Edit the plain-text body the way a person would in Gmail (re-encodes the MIME)."""
        from email import policy
        from email.parser import BytesParser

        raw, t = self.drafts[draft_id]
        msg = BytesParser(policy=policy.default).parsebytes(raw)
        part = msg.get_body(preferencelist=("plain",))
        text = part.get_content()
        assert old in text
        part.set_content(text.replace(old, new), charset="utf-8")
        self.drafts[draft_id] = (msg.as_bytes(), t)

    def send_draft(self, draft_id: str) -> dict[str, Any]:
        if self.fail_send == "400":
            raise GmailError("HTTP 400 invalid", status=400, definite=True)
        if self.fail_send == "timeout_before":
            raise GmailError("POST /drafts/send: ReadTimeout")
        raw, thread = self.drafts.pop(draft_id)
        mid = self._id("m")
        msg = {"id": mid, "threadId": thread or self._id("t"), "raw": raw}
        self.sent.append(msg)
        if self.fail_send == "timeout_after_send":
            raise GmailError("POST /drafts/send: ReadTimeout")
        return {"id": mid, "threadId": msg["threadId"]}

    def _meta_of_sent(self, m: dict[str, Any]) -> dict[str, Any]:
        from email import policy
        from email.parser import BytesParser

        p = BytesParser(policy=policy.default).parsebytes(m["raw"])
        hs = {"from": self.owner, "to": str(p["To"]), "subject": str(p["Subject"]),
              "message-id": f"<{m['id']}@fake>"}  # fmt: skip
        if p["X-IA-Approval"]:
            hs["x-ia-approval"] = str(p["X-IA-Approval"])
        return {"id": m["id"], "thread_id": m["threadId"], "labels": ["SENT"],
                "internal_ms": m.get("internal_ms", 0), "headers": hs}  # fmt: skip

    # ---- step 9: messages to the owner's own address, and the owner's replies
    def send_message(self, raw: bytes, thread_id: str | None = None) -> dict[str, Any]:
        mid = self._id("m")
        msg = {"id": mid, "threadId": thread_id or self._id("t"), "raw": raw}
        self.sent.append(msg)
        return {"id": mid, "threadId": msg["threadId"]}

    def get_message_raw(self, msg_id: str) -> bytes:
        for m in self.sent:
            if m["id"] == msg_id:
                return m["raw"]
        for m in self.inbox:
            if m["id"] == msg_id and "raw" in m:
                self.opened.append(msg_id)
                return m["raw"]
        raise GmailError("not found", status=404, definite=True)

    def owner_replies(self, thread_id: str, body: str, at_ms: int, *, html: bool = False) -> str:
        """The owner replies in the thread from their own account (Gmail labels it SENT)."""
        from email.message import EmailMessage

        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = self.owner, self.owner, "Re: [Approve?] x"
        if html:
            m.set_content(body, subtype="html")
        else:
            m.set_content(body)
        mid = self._id("o")
        self.sent.append({"id": mid, "threadId": thread_id, "raw": m.as_bytes(),
                          "internal_ms": at_ms})  # fmt: skip
        return mid

    def thread_texts(self, thread_id: str) -> list[str]:
        from email import policy
        from email.parser import BytesParser

        out = []
        for m in self.sent:
            if m["threadId"] == thread_id:
                p = BytesParser(policy=policy.default).parsebytes(m["raw"])
                out.append(p.get_body(preferencelist=("plain", "html")).get_content())
        return out

    def list_messages(self, q: str, max_results: int = 20) -> list[str]:
        if q.startswith("in:sent"):
            return [m["id"] for m in self.sent if f"to:{self._to(m)}" in q][:max_results]
        if q.startswith("from:(mailer-daemon"):
            return [m["id"] for m in self.inbox if "mailer-daemon" in m["headers"]["from"]]
        if q.startswith("-from:me"):  # apply/mail.py
            return [m["id"] for m in self.inbox if "raw" in m][:max_results]
        if q.startswith("-in:spam"):  # opportunities/alerts.py; Gmail matches senders loosely
            return [m["id"] for m in self.inbox if "raw" in m][:max_results]
        return []

    def receive_mail(self, frm: str, subject: str, body: str, at_ms: int, *, html: bool = False,
                headers: dict[str, str] | None = None) -> str:  # fmt: skip
        """An email from someone else, with a body."""
        from email.message import EmailMessage

        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = frm, self.owner, subject
        m.set_content(body, subtype="html" if html else "plain")
        mid = self._id("r")
        hs = {"from": frm, "to": self.owner, "subject": subject, **(headers or {})}
        self.inbox.append({"id": mid, "thread_id": self._id("t"), "labels": ["INBOX"],
                           "internal_ms": at_ms, "headers": hs, "raw": m.as_bytes()})  # fmt: skip
        return mid

    def _to(self, m: dict[str, Any]) -> str:
        return self._meta_of_sent(m)["headers"]["to"]

    def get_message_meta(self, msg_id: str) -> dict[str, Any]:
        for m in self.sent:
            if m["id"] == msg_id:
                return self._meta_of_sent(m)
        for m in self.inbox:
            if m["id"] == msg_id:
                return m
        raise GmailError("not found", status=404, definite=True)

    def get_thread_meta(self, thread_id: str) -> list[dict[str, Any]]:
        out = [self._meta_of_sent(m) for m in self.sent if m["threadId"] == thread_id]
        return out + [m for m in self.inbox if m["thread_id"] == thread_id]

    def receive(self, thread_id: str | None, sender: str, at_ms: int = 1_800_000_000_000,
                **headers: str) -> None:  # fmt: skip
        mid = self._id("r")
        self.inbox.append({"id": mid, "thread_id": thread_id or self._id("t"), "labels": ["INBOX"],
                           "internal_ms": at_ms,
                           "headers": {"from": sender, **headers}})  # fmt: skip
