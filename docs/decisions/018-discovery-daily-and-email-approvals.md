# 018 — Phase 4: automatic discovery, the daily run, and approval by email reply

**Context.** Before Phase 4 the owner found every company and contact by hand. Phase 4 lets the
tool find companies and published addresses each morning and queue a few first emails, while
keeping the rules: zero cost, free APIs see only public job/company text, no guessed or
constructed addresses, no LinkedIn, no automation of X, and nothing sent without a per-email
approval from the owner.

**Choices.**

1. **Sources: free and public only.** yc-oss `hiring.json` (a GitHub-hosted mirror of the YC
   directory), the monthly HN "Who is hiring?" thread through the Algolia API, the owner's CSV,
   and X posts the owner pastes. Discovered companies go to `config/companies.discovered.yaml`;
   the owner's `companies.yaml` is never written. A board (Greenhouse/Lever/Ashby) is linked only
   if the company's own site links to it or its postings mention the company's domain. Name
   matching was dropped after it matched Apollo to Apollo.io and Weekday to its clients' jobs.
2. **Location buckets, not a filter.** INDIA / REMOTE_FRIENDLY / ABROAD_ONSITE. Abroad companies
   are kept with eligibility UNCERTAIN (work authorization) and lose points (−6). Ranking adds
   small points (INDIA +6, REMOTE +2, YC batch +4, intern posting +6). Order uses the unclamped
   total (`_raw_score`), because many companies hit the 0–100 display ceiling.
3. **Contacts: verbatim only.** An address is used only if it appears verbatim on a fetched page,
   HN post or public GitHub profile, on the company's exact domain. Role inboxes are ranked below
   people. press@, support@ and similar are excluded or last. Founder names without an address are
   stored as `proposed` and can never be emailed. Each contact keeps its evidence (URL + quote).
4. **Email defaults** (`compose` block): a lead project chosen by rules from the company text.
   The research internship is never the lead. It may add one supporting sentence (past tense,
   no results) when the company's tags match EV/energy/battery/time-series/generative modelling.
   C-PROFILE-017 is a required claim, plus a fixed subject prefix/suffix. The validator enforces all of it.
5. **`ia daily`** runs these steps once per local date (`daily_runs` row as the key):
   sync, scout, discover, enrich, propose contacts, queue, export one batch. It queues at most
   `daily_cap − sent today − emails already in flight`, best first, at or above `fit_threshold`
   (55). It skips any company already contacted (any outreach, cancelled included) and
   companies the owner hid. It never sends.
6. **X is manual assist.** The tool never opens X (x.com/twitter.com are blocked hosts). The owner
   pastes a post. The tool keeps the text and drafts a ≤280-character DM that may quote only that
   post. The owner copies it, sends it in X and marks it sent. Marking it sent counts toward the cap.
7. **Approval by email reply** (step 9). This is a second way to give the same per-email approval;
   the dashboard approval stays. Each DRAFTED email gets one request email to the owner's own
   address. Five safety rules were accepted by the owner:
   1. An `X-IA-Approval: request|status` header plus stored message IDs, so the tool's own
      messages are never parsed.
   2. Only text above the quote counts. Its first non-empty line must be exactly
      `APPROVE <hash8>`, `SKIP` or `REVISE: <notes>`. HTML-only replies are converted.
   3. hash8 stands for the full hash. Each cycle re-reads the stored and the Gmail draft;
      any change supersedes the request.
   4. Approval is consumed atomically (`UPDATE … WHERE status='open' AND decided_at IS NULL`),
      and a lock file stops two pollers.
   5. Sends happen only 09:00–21:00 IST and stay under the cap; otherwise they are held. The
      48 h limit is measured on the reply's arrival.

   The actual send goes through `send.approve_and_send` with the full hash, so cap, cool-down and
   live-draft checks are identical to the dashboard path. A reply counts only if Gmail labels it
   SENT (written from the owner's account). SKIP cancels the email. REVISE adds DRAFTED → QUEUED
   and passes the notes to the next batch as owner notes.
8. **Gmail stays in Testing mode** (owner decision C, 2026-12-09): weekly re-auth, no
   Personal-mode project. From day 6 the token status appears on Today and in approval emails.

**Why.** Each automatic step either only reads public data or only prepares work; the one
irreversible action (a send) still needs the owner's exact approval, now possible from a phone.
