# 025 — One approval rule: APPROVED state, undo, send window everywhere, bulk only for opened

## Context

On 2026-12-12 the owner approved some emails on the dashboard (sent at once, 21:30 IST) and
others by email reply (held until 09:00). The pipeline then showed some SENT and some DRAFTED for
the same action. Approving one by one with a two-step confirm was also slow.

## Options

1. Keep two rules; explain in the UI.
2. One rule: approving never sends; a sender sends approved emails when allowed.
3. Like 2, plus bulk approve with no further checks.

## Choice

Option 2, plus bulk approve restricted to opened emails.

- New outreach status `APPROVED` (DRAFTED -> APPROVED -> SENDING; APPROVED -> DRAFTED is
  Undo; APPROVED -> CANCELLED). `send.approve` runs every check `approve_and_send` runs, except
  the daily cap, and writes the `approvals` row for the exact hash.
- `send.send_due` sends APPROVED emails oldest first, once all of these hold:
  - the undo period (`approvals.undo_seconds`, 60 s) has passed;
  - the time is inside `approvals.send_window` (09:00–21:00 IST);
  - the daily cap has room.

  It claims each email atomically (`UPDATE … WHERE status='APPROVED'`), so two loops never both
  send it. It re-reads the live Gmail draft, so an edit in Gmail after approval sends the email
  back to DRAFTED with the reason.
- It runs in `ia serve` every 15 s (`approvals.send_loop`) and in every `ia approvals poll`
  (the 09:00 task).
- Email `APPROVE <hash8>` replies become `send.approve` too, with the undo period counted from the
  reply's arrival. The `approved_held` rows from before this change convert themselves on the
  next poll.
- Bulk approve (`POST /outreach/approve-bulk`) accepts only emails whose exact content hash the
  owner opened on the dashboard (an `opened` email event, written by `POST /outreach/{id}/opened`
  when the full email is shown). An edit creates a new hash, so the edited email must be opened
  again.
- The CLI `ia outreach send` (owner typed the hash) skips the undo period but keeps the window
  and the cap.

## Why

There is one meaning of "approved" and one place that sends. Undo is possible until the send
starts. Bulk approval is fast but never approves an email the owner did not read. Opened state is
stored in `email_events`, so no migration was needed.
