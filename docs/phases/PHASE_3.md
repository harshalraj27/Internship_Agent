# Phase 3 — Outreach and Gmail (+ the essential part of Phase 4)

Branch `phase-3` (from main `3f5c81c`). The first real email was sent on 2026-12-09 (IST).

## What was built

- **One owner approval** (decision 014). Company pages and size/stage proposals are accepted
  automatically when they pass the rules (the owner keeps hide/reject/edit). Contacts need a
  source note but no approval. Claims stay owner-confirmed. **Sending each email** is the only
  approval that blocks the pipeline.
- **Contacts.** Added with a form, CSV paste or `ia contact import`; the source is required and
  emails are never guessed. Rows without an email are kept but never emailed. You can blacklist
  a contact (`ia contact blacklist`) and set its greeting (`ia contact greet`). A contact added
  before its company was tracked is linked when an email to it is queued.
- **Outreach queue.** Kinds: cold, referral, application, speculative, plus followup. A daily cap
  of 5 shared by all kinds, counting send *attempts* since local midnight (Asia/Kolkata). A 7-day
  cooldown per contact (override only with a typed reason). No duplicate kind per contact per
  job or company.
- **Composition only through Claude Code batches** (`email_compose`, prompt `email-v2`), checked
  by the deterministic §4.3 validator: sentence kinds candidate_fact / opportunity_fact /
  company_fact / connective / link; caveat rules; numbers and skills only from cited claims or
  quotes; word limits per kind (cold 150, referral 170, application 120, speculative 150,
  followup 90). A second failure → NEEDS_HUMAN_EDIT. Owner edits are re-validated; failing
  edits need a typed override reason (audited).
- **Gmail** via plain httpx: OAuth loopback + PKCE, scopes `gmail.compose` + `gmail.readonly`.
  Drafts carry the resume PDF. The approval is bound to the hash of the draft *as Gmail stores
  it*. Sending is safe: SENDING is committed first, a definite 4xx → DRAFTED, a timeout or 5xx →
  reconcile → SENT or NEEDS_MANUAL_CHECK. The code never sends twice and never deletes mail.
- **From Phase 4:** `ia sync` and the dashboard Sync button detect replies by thread and bounces
  (mailer-daemon/postmaster, `X-Failed-Recipients`). One follow-up after 7 days, composed by
  batch with the same approval, suppressed on reply, bounce, a closed job or follow-ups disabled.
  A Pipeline view with status counts by kind.
- **Dashboard.** **Today** (`/`, the main screen) shows sent today / cap, a setup banner, approval
  cards and batch commands, plus anything needing attention, replies and follow-ups.
  - Each card shows the recipient, why this person, the contact source, the attachment (name,
    sha256, variant), and the sentences with their claim or quote on hover.
  - It also shows the exact email read back from Gmail, "This exact email is sent from <me> to
    <them>", and a two-step Approve & send.
  - Also new: **Contacts**, **Pipeline**, an **outreach detail** page (edit + re-validate, reset,
    cancel, resolve a manual check, events); Health moved to `/health`.
- **Late additions** (owner, 2026-12-09, decision 016):
  - claim kind `availability`, an owner statement via `ia profile attest`;
  - sentence kind `link` (one per email, exactly a cited project's GitHub repo URL).
- Doctor: owner address, Gmail (token age), email signature (an invalid `outreach.toml` is
  reported, not raised).

## Patterns introduced (3–5 sentences each)

- **State machine for emails.** Every outreach row moves through one table of allowed
  transitions (`core/states.py`: QUEUED → AWAITING_AI → READY → DRAFTED → SENDING → SENT →
  REPLIED/BOUNCED, plus NEEDS_HUMAN_EDIT, NEEDS_MANUAL_CHECK, CANCELLED). A transition that is
  not in the table raises, and every transition writes `audit_log`. Because of this, "what
  happened to this email" is answerable from the audit log, and impossible jumps (DRAFTED → SENT
  without SENDING) can't happen by accident.
- **Content hashing for approval.** The approval is not "yes to outreach 1" but "yes to *this*
  email". The app normalizes the draft Gmail holds into recipients, subject, plain body (line
  endings and trailing spaces normalized) and each attachment's name + SHA-256, then hashes the
  canonical JSON. Send re-fetches the draft and refuses unless live hash == shown hash == hash at
  validation. Any edit, in the dashboard or in Gmail, changes the hash and voids the approval.
- **Idempotent send (never resend).** The row is committed as SENDING *before* calling Gmail.
  If Gmail answers with a definite client error, nothing was sent and the row returns to DRAFTED.
  If the outcome is unknown (timeout, 5xx), the app does not retry. It looks in Gmail Sent for
  that recipient + subject after the attempt time; if it isn't found, it stops at
  NEEDS_MANUAL_CHECK and waits for the owner.
- **Structured AI output, checked deterministically.** The batch writes sentences, each with a
  kind and its evidence (claim IDs, an exact JD/page quote, or a repo URL). The validator checks
  every sentence against the trusted task input in the DB, not the batch file. The model never
  decides what is true; it only picks and phrases facts that are already confirmed.

## Acceptance checklist and evidence

### 1. Integration test with the owner's Gmail, sending only to the owner's own address

```
> $env:IA_LIVE_GMAIL_SEND="1"; uv run pytest -m live tests/test_live_gmail.py -v
tests/test_live_gmail.py::test_live_draft_round_trip_keeps_the_hash PASSED [ 50%]
tests/test_live_gmail.py::test_live_send_to_owner_only PASSED            [100%]
2 passed in 9.39s
```
The round-trip test shows Gmail stores a draft (with a PDF attachment) whose normalized hash
equals the one we built. That hash mismatch was the main risk in decision 015.

### 2. Editing a draft after it was shown voids the approval

- Tests: `test_outreach.py::test_draft_approve_send_and_edits_void_approval` (edit in Gmail →
  409 "changed since it was shown") and `test_api_outreach.py::test_dashboard_path_to_one_sent_email`
  (a wrong hash → 409, the live hash → SENT).
- Real: the Lab0 draft went through three versions, and the hash shown changed each time:
  `1488a987` → `53791eab` → `c7dc41ab`. Only the last one could send.

### 3. Simulated timeout after send → no duplicate, state reconciled

`test_outreach.py::test_timeout_after_send_reconciles_without_duplicate` checks two cases:
- the send times out but Gmail did send → reconcile finds it → SENT, one message;
- not sent → NEEDS_MANUAL_CHECK, no retry.

`test_definite_error_returns_to_drafted_and_daily_cap` covers the 4xx path and the cap.

### 4. Caveat rules

`test_email_validator.py`:
- `test_caveat_claim_is_never_cited_alone`;
- `test_caveated_result_bans_comparison_language_anywhere`: a 30/40-style result next to
  "published scores", "benchmark" or a model name fails; the term is allowed only inside a
  claim cited by that same sentence.

### 5. First real email (owner-approved, per email)

The owner approved hash `c7dc41ab…` in chat; the send re-checked it against Gmail first:
```
live hash matches shown: True | matches validated: True
result: SENT
outreach 1: SENT | sent_at 2026-12-08 19:37:55 UTC (2026-12-09 01:07 IST) | msg 1a25729a8860ca80
approval 1 c7dc41ab consumed True sent
events: ['draft_saved', 'draft_saved', 'draft_saved', 'send_attempt', 'sent']
gmail labels: ['SENT'] | to: founders@lab0.ai
```
Speculative email to Lab0: 129 words. It quotes Lab0's YC page twice; cites C-PROFILE-001 and
C-AGENTIC-DEBUGGER-001/002/004/007/011; has one `link` sentence to the debugger repo (checked
public: HTTP 200 without signing in). One connective sentence ("summer 2027 … Bengaluru or
remote") was sent under an **owner override**, with the reason recorded in the draft and the
audit log. C-PROFILE-016 (availability) was proposed so future emails can cite it instead.

### 6. Owner sends 5 real emails and reports time per email: **done (sent); time per email not reported**

Updated 2026-12-09 (from the DB). 8 real emails, each approved on the dashboard for its exact hash:
```
outreach 1: speculative SENT Lab0        | sent 2026-12-08 19:37 UTC | domain lab0.ai
outreach 2: speculative SENT Coulomb AI  | sent 2026-12-09 09:18 UTC | domain coulomb.ai
outreach 3: speculative SENT Cardboard   | sent 2026-12-09 09:14 UTC | domain cardboard.ai
outreach 4: speculative SENT Optifye.ai  | sent 2026-12-09 09:14 UTC | domain optifye.ai
outreach 5: speculative REPLIED SuperKalam | sent 2026-12-09 09:14 UTC | domain kalam.in
outreach 6: speculative SENT RamAIn      | sent 2026-12-09 10:11 UTC | domain ramain.ai
outreach 7: speculative SENT Vahan       | sent 2026-12-09 10:11 UTC | domain vahan.ai
outreach 8: speculative SENT Landeed     | sent 2026-12-09 10:11 UTC | domain landeed.com
```
The SuperKalam "reply" arrived 5 s after sending from a no-reply address: an auto-responder,
not a person (see PHASE_4 limitations). The owner has not reported a time per email yet.

### Phase 4 essentials (fake Gmail; no live reply or bounce yet)

- `test_reply_bounce_and_followups`: a reply in the thread → REPLIED and the pending follow-up is
  cancelled; a mailer-daemon bounce → BOUNCED; a follow-up is queued after 7 days and suppressed
  by reply, bounce or disabled follow-ups.
- `test_followup_is_composed_in_thread_without_attachment`: the follow-up stays in the same
  thread ("Re:", In-Reply-To) with no attachment.

### Dashboard (browser check)

I checked Today, Contacts, Pipeline and Health against the real API, and the approval card with
the real Lab0 draft (recipient, why this person, source, attachment, cited claims, exact body,
"This exact email is sent from harshal_r@me.iitr.ac.in to founders@lab0.ai").
`npx tsc --noEmit` and `npm run lint` are clean.

### Tests overall

```
> uv run pytest -q
240 passed, 3 deselected
> uv run ruff check .
All checks passed!
```

## Limitations

- Reply and bounce detection were tested only on a fake Gmail. The first real reply or bounce
  will be the live check.
- Reconcile matches on recipient + subject + time. Two identical emails to one person within
  minutes would be ambiguous; the 7-day cooldown prevents that.
- The validator is lexical. It can't judge tone or whether a paraphrase of a quote is fair, so
  the owner still reads every email (that is the approval).
- Attachment choice: the speculative default is `default_variant` (backend_sde for now).
  There's no per-company variant choice yet beyond re-queueing.
- Coulomb's `/JoinUs` page wasn't stored: the page doesn't contain the exact name "Coulomb AI".
  Its YC page was stored.
- The Gmail token can be revoked in Testing mode after 7 days (Google's policy for unverified
  apps); doctor warns after 6 days, then run `ia gmail auth` again.
- Size/stage (decision 013, auto-accepted per 014):
  - **Not found on the companies' own pages, for the owner to fill**
    (`ia company profile-edit`): adobe, anyscale, cohere (only "Series A through D"), coinbase,
    cred, databricks, datadog, druva, elastic, fampay (ambiguous "60+/100+ members"), flipkart,
    glean, hasura, inmobi (only a 2008 Series B), lyft, meesho (several series on the homepage),
    notion, nvidia, okta, perplexity, phonepe, pinterest, ramp, razorpay, sarvam, scale-ai,
    snowflake, stripe, together-ai, twilio.
  - Employees are also missing for several companies whose stage was found.
  - **Conflict:** Rubrik's accepted page says 3000 employees, but another of its pages says
    "Over 1,600 Rubrikans". Owner to decide.

## Decisions

- 014 — One owner approval: sending each email.
- 015 — Outreach design: state machine, follow-ups as outreach rows, exact-email approval,
  never resend, the cap counts attempts, the comparison-term exemption, follow-up limit 90.
- 016 — Availability claims and `link` sentences.

## Owner actions

- Confirm the availability claim: `uv run ia profile confirm C-PROFILE-016`.
- Send 4 more emails and note the time each takes (checklist item 6). Coulomb, Cardboard,
  Optifye and SuperKalam are linked to tracked companies with stored pages.
- Fill the missing size/stage values above (optional; they only adjust target ranking).
- Delete the two synthetic live-test drafts/emails addressed to yourself, if you like.
