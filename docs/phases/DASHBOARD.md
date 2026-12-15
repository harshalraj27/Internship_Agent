# Dashboard usability (after Phase 4)

Branch `dashboard-usability`, 8 commits (2026-12-13 to 2026-12-14), not pushed. This is not a
SPEC §6 phase: Phase 5 (Playwright) is still to come. It is the owner's 3-step dashboard plan,
approved in chat on 2026-12-13, plus the one-approval rule that step 1 needed. Design notes:
decisions 025, 026 and 027.

## What was built

| Step | Commit | What |
|---|---|---|
| 1 | `cf3d981` | one approval rule: `APPROVED` state, 60 s Undo, send window (09:00–21:00 IST) and daily cap for every approval, bulk approve only for opened emails (decision 025) |
| 1 | `879edcf` | shadcn/ui theme (dark first, light too), grouped sidebar, Today with a status strip, compact approval queue, bulk approve, Approved list with Undo |
| 1 | `3ae0f1c` | Outreach page: status chips with counts, search, empty and loading states |
| 2 | `f6272a6` | backend: manual outreach log (migration 0009), 7-day cross-channel duplicate warning, skip reasons, reply outcomes, follow-ups due, edit preview, Gmail re-connect (decision 026) |
| 2 | `3ef5f27` | fix: company page 500 (the `_domain` meta key was read as a signal) |
| 2 | `06dadcc` | UI: keyboard review (j/k move, o open, a approve, x select, e edit, s then 1–5 skip, ? help), inline edit with live validation, skip reasons, duplicate warning, replies inbox, follow-ups due, Log outreach dialog, company contact history, Re-connect Gmail |
| 3 | `da190ab` | backend: `GET /results`, `GET /search`, `GET /contacts?company_id=`; fix for the local-date duplicate check |
| 3 | `1e36232` | UI: Results page, company overview, add-contact forms, inline fields instead of browser pop-ups, Ctrl+K search, waiting count in the tab title, copy buttons (decision 027) |

New frontend packages (step 1, all free/MIT): `radix-ui`, `shadcn`, `cn` (shadcn's class-name
merger), `class-variance-authority`, `lucide-react`, `next-themes`, `sonner`, `recharts`,
`tw-animate-css`, `geist`, `@fontsource-variable/jetbrains-mono`. Nothing was added in steps 2–3.
`cmdk` was left out on purpose (search is built from the existing Dialog).

## Patterns introduced (3–5 sentences each)

- **Approve now, send later, one sender.** Approving only moves an email to `APPROVED` and
  records the exact content hash. A loop in `ia serve` (every 15 s) and the 09:00 poll send
  approved emails once the 60 s Undo period has passed, the time is inside the window and the cap
  has room. Each send claims its row with `UPDATE … WHERE status='APPROVED'`, so two loops can
  never both send it. Because approving never sends, the dashboard and the email-reply route now
  behave the same.
- **Bulk approve gated by "opened".** When the full email is shown on the dashboard, the API
  stores an `opened` event for that exact hash. Bulk approve accepts only emails whose current
  hash was opened. An edit makes a new hash, so an edited email must be read again before it can
  be bulk-approved.
- **The server is the only validator.** The inline editor calls `POST /outreach/{id}/preview`
  while you type. It runs the same validator and style checks as the real save and stores
  nothing. The browser never has its own copy of the rules, so the two can't disagree.
- **Warnings computed on read.** The duplicate warning is not stored. It is computed for each
  unsent email when the list is read, from sent emails, X DMs and manual entries in the last
  7 days. It always reflects the current data, and it warns without blocking.
- **First-contact counting.** Results count one row per first contact. A follow-up and its reply
  belong to the first email, and bounced emails are left out of the rate. For manual entries the
  time to reply runs to when the outcome was tagged, so it is shown with "≈".

## Checklist and evidence

### Backend tests and lint (run 2026-12-14, 02:30 IST)
```
uv run ruff check src tests
All checks passed!
uv run pytest -q
364 passed, 3 deselected, 2 warnings in 134.18s (0:02:14)
```
New test files: `tests/test_manual.py` (manual log, duplicate warning, cap, and the local-date
regression `test_logged_today_counts_before_utc_midnight`) and `tests/test_results.py` (by channel,
reply to a follow-up, contacts by company, search). `tests/test_approvals.py` and
`tests/test_api_outreach.py` cover APPROVED, Undo, window, cap and opened-only bulk approve.

### Frontend
```
eslint app components lib   -> exit 0
tsc (check config)          -> exit 0
next build                  -> success, all routes including /results (step 3, separate dist dir)
```

### Live API (owner restarted `ia serve`; read-only GETs, 2026-12-14)
```
GET /results?weeks=12
email: contacted 22, bounced 0, replied 0, rate 0.0 · linkedin: 0 · x: 0 · weeks 12
GET /search?q=influx
[{"kind":"company","label":"InfluxData","sub":"influxdata","href":"/companies/influxdata"}]
```

### Browser checks (sandbox copy of the data, API :8100, web :3100)
Every click test ran against a copy. The real DB was never approved, edited or queued from a
test. The copy was deleted afterwards because it included the Gmail token.
- Ctrl+K: "influx" → InfluxData. "#24" then Enter → `/outreach/24`. One dialog only.
- Add contact: a bad email shows "Not an email address." and disables Add. A founder chip fills
  name and role. The toast's "Queue email" made sandbox #32 QUEUED.
- Discover hide with an inline reason; X "Mark sent" inline confirm; tab title "(1) Today".
- At 390 px, `scrollWidth` was 390 on `/`, `/results`, `/companies/lamin`, `/discover`.

### Screenshots
`docs/screenshots/before/` and `after/` (step 1), `step2/`, `step3/`: dark and light at 1440,
and 390 px for the pages that changed most.

## Limitations

- **No channel comparison yet.** 22 emails and no replies; no LinkedIn or X entries. Each card
  says the sample is too small below 20 contacts.
- **Manual time to reply is an upper bound** (tag time, not reply time).
- **Light-mode chart contrast.** Orange and aqua are below 3:1 against white (validator WARN).
  The legend, card labels and table view carry identity, so colour is never the only cue.
- **Skip reasons are stored but not used** by the ranking yet.
- **Search is simple:** substring match, at most 20 rows per kind, no fuzzy matching.
- **Re-connect Gmail** only opens Google's consent page; the owner still clicks through it, and
  Testing-mode tokens still expire every 7 days.
- 390 px screenshots come from the in-app browser (headless Edge was unreliable at that width).

## Owner-only next steps

1. Six emails (#24, #25, #26, #28, #29, #31) are APPROVED and go out from 09:00 IST today while
   `ia serve` runs. Undo on Today → Approved if you want to stop any.
2. Log LinkedIn and X outreach with **Log outreach** so Results can compare channels.
3. Tag reply outcomes as replies come in.
4. Decide whether to push `dashboard-usability` and merge it into `main`.
