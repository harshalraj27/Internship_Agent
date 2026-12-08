# 015 — Outreach design: state machine, follow-ups as rows, exact-email approval

**Context.** Phase 3 (+ the essential part of Phase 4) sends real email from the owner's Gmail.
The two failure modes that matter: an email goes out that the owner did not see in exactly that
form, or the same email goes out twice. Everything below serves those two.

**Choices.**

1. **One state machine for every email** (`core/states.py` `OUTREACH`):
   QUEUED → AWAITING_AI (in an exported batch) → READY (validated) → DRAFTED (Gmail draft exists)
   → SENDING → SENT → REPLIED / BOUNCED, plus NEEDS_HUMAN_EDIT, NEEDS_MANUAL_CHECK, CANCELLED.
   SPEC said rows start in AWAITING_AI; I added QUEUED so queuing and exporting are separate
   steps (several emails go into one batch). Every transition is checked against the table and
   written to `audit_log`.
2. **Follow-ups are outreach rows** of kind `followup` with `parent_id`, not a separate
   `follow_ups` table. They reuse the same batch, validator, draft, approval and send code; a
   partial unique index allows only one follow-up per parent. SPEC §7 listed `follow_ups`; this
   replaces it.
3. **Gmail via plain httpx** (owner decision, as decision 002): OAuth loopback + PKCE on
   127.0.0.1, scopes `gmail.compose` + `gmail.readonly` only. `compose` can create, update and
   send drafts; nothing in the code deletes mail.
4. **Approval is bound to a content hash** of the email *as Gmail has it*: normalized To/Cc,
   subject, plain-text body (CRLF→LF, trailing spaces stripped), and each attachment's name +
   SHA-256, as canonical JSON → SHA-256. The dashboard shows the live hash; the send endpoint
   re-fetches the draft and refuses unless live == shown == stored-at-validation. Editing in
   Gmail after it was shown therefore voids the approval.
5. **Never resend.** `SENDING` is committed before `drafts.send`. A definite 4xx goes back to
   DRAFTED (nothing was sent). A timeout or 5xx runs reconcile: draft gone and a sent message to
   that recipient with that subject after the attempt → SENT; otherwise NEEDS_MANUAL_CHECK, which
   only the owner resolves ("it is / is not in Sent"). No code path calls send twice.
6. **Daily cap counts attempts** (`send_attempted_at` since local midnight, Asia/Kolkata), so an
   unknown-outcome send still uses up a slot.
7. **Comparison terms**: a term from `config/comparison_terms.txt` is allowed in a sentence only if
   it appears in a claim that sentence cites (owner decision: ban comparison language, don't
   require citing the caveat). Without this, the owner's own claims that mention a benchmark name
   could never be cited.
8. **Follow-up word limit 90** — my choice (the owner set the other four limits). Configurable in
   `[outreach.word_limits]`.
9. **Reply/bounce detection** by thread ID (messages in the thread not from the owner = reply);
   bounces from mailer-daemon messages, matched by `X-Failed-Recipients` or the thread.

**Risks.** Gmail may re-encode a draft (e.g. line wrapping); normalization is tested against
the fake and must be confirmed on the first real draft. Reconcile matches on recipient +
subject + time, so two identical emails to one person in one minute would be ambiguous (the
7-day cooldown prevents that).