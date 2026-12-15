# Phase 4 — Discovery, daily run, X assist, email approvals

Branch `phase-4` (from main `2e68b0e`), 11 commits, not pushed. The scope below is what the owner
set in chat on 2026-12-09. SPEC §6 Phase 4 was rewritten to match (owner, 2026-12-09).
Design: decision 018.

**Follow-up (owner, 2026-12-09):** sync ignores auto-replies, and outreach 5 (SuperKalam) is
back to SENT. Batch B20261209-003 was cancelled and both emails skipped (SureBright:
customer-introduction address; IMT Care: customer inbox, no skill data). `ia daily` now needs a
confirmed-claim skill match and a contact whose context is neutral or about hiring.
`ia daily --dry-run` lists the candidates.

## What was built

| Step | Commit | What |
|---|---|---|
| groundwork | `b00b405` | schema 0007, `discovery.yaml`, `companies.discovered.yaml`; doctor checks the GitHub token (rate limit, never the token) and shows Gmail days left in Testing mode |
| 0 | `86f7851` | `ia discover` (yc-oss + HN Algolia), `ia company import-yc <csv>`, board probes accepted only when verified |
| 1 | `91a4ed5` | enrichment limit covers every fetch; failed pages retried after 30 days |
| 2 | `141d046` | location buckets and ranking points, `fit_threshold` |
| 3 | `b600ac2` | `ia contact propose`: verbatim addresses on the exact company domain, founders without address as `proposed` |
| 4 | `92a1406` | X manual assist: `ia add-x`, `x_dm` (≤280 chars, quotes only the pasted post), `dm-copy/dm-sent/dm-reply` |
| 5 | `e64a9e0` | email defaults: lead project by rules, required claim, subject prefix/suffix |
| — | `362d23a` | research internship: never the lead; at most one supporting sentence (past tense, no results) when tags match |
| 6 | `172153a` | `ia daily`, `ia schedule install/remove/status/show` (Task Scheduler XML; not installed) |
| 7 | `7c20d9f` | dashboard: Today panels, Discover page, Contacts "Proposed" tab, Add from X page |
| 9 | `bdb7937` | approve by replying to an email: `ia approvals poll/list`, poller inside `ia serve` |

## Patterns introduced (3–5 sentences each)

- **Run key for a daily job.** `daily_runs.run_date` is unique, so a second `ia daily` on the
  same date does nothing unless `--force`. Each step's result goes into one JSON summary, and
  one failing step marks the run `partial` without stopping the others. This is what makes it safe
  for Task Scheduler to start the job late (StartWhenAvailable) or twice.
- **Evidence-bound contacts.** A proposed contact is stored with the URL and the exact quote
  where its address appeared, and the address must be a substring of that quote. Anything that
  would need a guess (pattern@domain, a name without an address) is either dropped or kept as
  `proposed`, which the queue refuses. The Contacts "Proposed" tab shows the quote next to each one.
- **Atomic consume.** An approval reply is applied with one
  `UPDATE … WHERE id=? AND status='open' AND decided_at IS NULL`. If two pollers see the same
  reply, only the one whose UPDATE changed a row continues; the other gets rowcount 0 and stops.
  A lock file (`data/approvals.lock`, stale after 15 min) also keeps two whole cycles from
  overlapping.
- **Commands from untrusted text.** An email reply is data. The parser takes only the owner's own
  text above the quote. It accepts exactly three first-line forms and nothing else; any other
  reply gets a "Not understood" note and changes nothing. The approval code (hash8) refers to the
  full content hash, and the send re-checks that hash against the live Gmail draft.

## Acceptance checklist and evidence

### SPEC §6 Phase 4 items
- [x] **Reply in a test thread → REPLIED and follow-up cancelled:** `tests/test_outreach.py`
  (fake Gmail, from Phase 3). Live: outreach 5 (SuperKalam) became REPLIED. **But** the
  "reply" came 5 s after the send from `askdoubt+noreply@superkalam.com`. It is almost
  certainly an auto-responder, and sync counted it as a reply (see Limitations).
- [x] **Bounce detected and recorded:** `tests/test_outreach.py` (fake Gmail). No real bounce yet.

### Discovery (live, 2026-12-09)
```
buckets [('ABROAD_ONSITE', 483), ('INDIA', 35), ('REMOTE_FRIENDLY', 495)]
hidden ['rivia-ai', 'morphle-labs', 'infer']
targets scored 786 at 100: 127
```
Verified boards include circuithub, hackerrank, deepgram, bolna (each "postings mention the
company's domain" or "linked from the company site").

### Daily run (live)
```
daily 2026-12-09 ok B20261209-002 {"steps": {"sync": {...}, "scout": {"boards": 45}, "discover": {"new": 0, ...},
  "enrich": {"pages": 19, "probed": 38, ...}, "queue": {"queued": ["9: surebright -> manish@surebright.com (score 100.0)",
  "10: imt-care -> connect@imt.care (score 100.0)"]}}}
```
Room was 2 (cap 10, 8 sent today). B20261209-002 was cancelled and re-exported as
**B20261209-003** after the research-internship rule changed.

### Doctor
```
│ Gmail                 │ OK     │ connected as harshal_r@me.iitr.ac.in │
│ GitHub token          │ OK     │ valid; rate limit 4996/5000 requests │
```

### Dashboard (browser check against the live DB, API on :8001)
Discover lists the companies best first with bucket, YC batch, score (raw total in brackets),
eligibility reason, board and hide. Contacts → Proposed shows 186 auto contacts with their
quotes; founder names show "no address: not sendable". Today shows
"2026-12-09: ok · batch B20261209-002 · Gmail token: 7 days left (Testing mode)", the discovery
counts, "founder names without an address: 154" and the two queued emails. Add from X form renders.

### Email approvals (fake Gmail; no request has been sent live yet)
`tests/test_approvals.py`, 7 tests: parse (quote cut, HTML-only, strict first line), request →
APPROVE → one send + "Sent ✓ … IST" note, never twice; wrong hash / non-command / stranger in
thread / reply after 48 h; held at night and at the cap, sent in the window; SKIP → CANCELLED;
REVISE → QUEUED with notes in the next batch input; Gmail edit voids the request; lock + atomic
consume.

### Tests overall
```
uv run pytest -q
287 passed, 3 deselected, 1 warning
```
`ruff check src tests`: all checks passed. Frontend: `tsc --noEmit` and `eslint` clean.

## Limitations

- **Auto-replies count as replies.** `ia sync` marked SuperKalam REPLIED from a no-reply
  auto-responder, which also suppresses its follow-up. Needs a rule (no-reply senders,
  `Auto-Submitted`/`X-Autoreply` headers); not fixed here.
- **Scores saturate.** 127 of 786 scored companies show 100; ordering uses the raw total, but
  the displayed score says little at the top. 276 remote companies have no score inputs.
- **Weak contacts at the top.** Several high-scoring companies have no address. Some addresses
  that were found are customer inboxes (e.g. IMT Care's connect@). Others appear in a
  non-hiring context (SureBright's CEO address next to "make the introduction").
- **REVISE leaves the old Gmail draft.** The tool never deletes in Gmail, so the old draft stays
  in Drafts; the new version gets a new draft and a new request.
- **Approvals live check not done.** The first real request email goes out the next time
  `ia serve` runs (or `ia approvals poll`) while an email is DRAFTED.
- Task Scheduler entries are generated (`ia schedule show`) but not installed.

## Owner-only next steps

1. `process batch B20261209-003` (SureBright, IMT Care), then approve or skip each send.
2. Optionally `uv run ia schedule install` (daily 08:30; approvals poll every 10 min 09:00–21:00).
3. Paste a real X post through Add from X to check step 4 end to end.
4. Look at the proposed fixtures (real page layout, placeholder names) before they are saved.
5. Re-auth Gmail weekly (`uv run ia gmail auth`) while in Testing mode (decision C).
