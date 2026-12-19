# 030: Reliability fixes from the audit (findings 1-6)

**Context.** An audit on 2026-12-19 reproduced six failures with a fake Gmail. This records how each
was fixed and why. Approval rules, validators and the database schema are unchanged. Tests:
`tests/test_reliability.py` (1-5) and `tests/test_write_lock.py` (6). Each test failed before its fix.

## 1. A draft deleted in Gmail stopped every later send

`send._check` turns Gmail's 404 into a `SendError`, so the email goes back to DRAFTED with the reason
and the next one is sent. The approvals poll skips such an email until the owner resets the draft.
Other Gmail errors (timeout, 5xx, 401) still stop the cycle: they are not about one email, and the
next cycle retries.

## 2. A skip could be overwritten by an approval in progress

`states.transition()` now checks and writes in one statement:
`UPDATE ... SET status = new WHERE id = ? AND status = old`. This is called compare-and-swap. If
another process changed the status after it was read, no row matches, `StaleTransition` is raised and
the whole transaction is rolled back, including the approval row. It applies to every entity that
uses `transition()`. Callers that wait for Gmail first (approve, push drafts, send) turn it into
their usual error.

## 3. A crash during a send left the email in SENDING

`send_due` first settles emails that have been in SENDING for more than 5 minutes (a send times out
after 60 s). It uses the existing `reconcile`, which only reads Gmail:

| Gmail says | Result |
|---|---|
| draft gone, message found in Sent | SENT, with its IDs |
| draft still there, or gone with no sent message | NEEDS_MANUAL_CHECK: the owner decides |
| no answer (network, 5xx, 401) | stays SENDING, tried again next time |

It never sends. We considered returning the email to DRAFTED when the draft still exists. We did not:
decision 015 says an unknown outcome goes to the owner. A request approved by email is no longer
reported as "Not sent" while its email is in SENDING.

## 4. "Delivery delayed" counted as a bounce

Known "still trying" subjects (Gmail, Postfix, Exim, Exchange; matched at the start of the subject)
are stored as a `delayed` event. The email stays SENT. Everything else from a mail daemon is still a
bounce, including a failure notice that follows a delay. Subjects in other languages are not
recognised and still count as bounces. Emails already marked BOUNCED are not changed.

## 5. A rolled-back export blocked batches for the rest of the day

The batch number is now the first one free both in the database and on disk. The leftover folder is
not deleted or reused.

## 6. The daily run held SQLite's write lock during network requests

SQLite allows one writer at a time. The old steps kept one transaction open over all their requests,
so an approval waited 5 seconds and failed. Committing after each company was not enough: one company
can take a dozen requests after its first write. The rule is now **request first, then write, then
commit one complete unit**:

| Step | Unit committed together |
|---|---|
| scout | one board: its fetch record, its jobs, its closed jobs. Then the pages. Then each job's extraction, eligibility and score |
| discover | one source, with its "already read" row |
| enrich | the YC page; then the site pages, probe result and "tried" marker |
| contacts | one company's contacts and its marker |
| contacts (deep) | the site pages; then links, contacts and marker |

- **If it stops halfway:** finished units stay (before, the whole step was rolled back). Markers are
  saved only with the data they describe, so an unfinished company or source is tried again.
- **Visible difference:** during a scout, a new job can be listed for a while without a score.
- `targets.compute`, `queue_targets` and `recheck_context` do not commit, because `ia daily
  --dry-run` relies on rolling them back.
- **Not changed:** `add_manual` (one job, started by the owner) still holds the lock during its one
  AI call. So do the Gmail calls in `push_drafts` and the approval requests, one email at a time.
