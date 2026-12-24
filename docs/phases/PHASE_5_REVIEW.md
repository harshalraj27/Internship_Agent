# Phase 5: pre-deployment review (2026-12-23)

**Verdict: not ready to go live yet.** The code is ready to merge. Four things only the owner can do
come first (see Blockers). Nothing was merged, pushed, restarted, scheduled or changed in the live
database during this review.

## 1. What a merge to `main` contains

`feature/autopilot` is built on `feature/resume-tailoring`, so merging it also merges tailoring.

| Commit | Content |
|---|---|
| `70318b8` | **Resume tailoring** (from the other branch): `profile/tailor.py`, `pdf_checks.py`, `ia resume tailor/build/approve/status`, a new batch type, 55 tests. No API or dashboard, no migration |
| `bb6391d` | wider discovery (public list, Oracle and Amazon boards), dates, source health, migration `0011` |
| `84cb8a2` | non-software titles are off target; faster skill search |
| `3f02d7e` | fit report, application emails |
| `77291cf` | form answers, preparation pipeline, Claude runner (off) |
| `dd2e7a5` | tests for them |
| `ddded61` | form filling; adds the Playwright package |
| `20772d4` | API, commands, daily summary |
| `d787946` | dashboard pages |
| `028003e` | documentation |
| review commits | everything in this file |

How the application code uses tailoring: it runs tailoring for each prepared job, falls back to the
fixed resume if tailoring fails, and approves through `tailor.approve`, so the hash check is the same.

## 2. The three prepared applications

They were picked because **the owner had shortlisted them** (Perplexity and Notion on 8 December,
Blacksmith on 14 December). The shortlist goes before everything else, and no shortlisted job is in
India. Of 147 open scored jobs, 3 are in India: one scored 45, one is INELIGIBLE (2027 graduates of
circuital branches), one is a research internship.

| Job | What the posting says | Finding |
|---|---|---|
| Perplexity, Belgrade | "currently enrolled at a Serbian university" or self-taught; in the office | Very likely not eligible. Now held back |
| Notion, San Francisco or New York | "Must graduate before Summer 2028" | The owner graduates in June 2028, so probably not. Was shown as "not stated", now held back |
| Blacksmith, New York | a degree in CS, engineering or similar; nothing on visas or graduation year | Not excluded. The right to work in the US is unknown. Ask before applying |

None is confirmed as eligible. The rules and the effect of location are in
[decision 034](../decisions/034-fit-evidence-and-automatic-preparation.md). With them, no job in the
copy is prepared automatically except those the owner shortlisted: 25 of the 39 on the shortlist
qualify, and all are abroad.

## 3. Fit scores

Cause, change and before/after numbers: decision 034. Live scores change at the first daily run.

## 4. Claude runner (still off)

| Question | Result |
|---|---|
| Login | Pro subscription through claude.ai, checked with all other Claude variables removed. This sign-in ends 2027-01-02 |
| Paid API | With an API key set, Claude Code switches to it silently. Every `ANTHROPIC_*` and `CLAUDE_CODE_USE_*` variable is now removed, and the run refuses to start unless `claude auth status` shows a subscription |
| Usage | Anthropic's pages do not say how `claude -p` counts. Assume the same 5-hour and weekly limits as normal use |
| Extra charges | If paid extra usage is on at claude.ai, work can continue past the limit and cost money. The app cannot see this |
| Limits | 12 tasks per run, 10 minutes per task, one run at a time, stops at the second timeout (new) and at the plan limit |
| Safety | one real test call: no tools, nothing written, no process left after a timeout |

When it is switched on, it first takes **every waiting batch**. The live database has 14 waiting
email tasks in 3 batches, more than one run's limit. Their drafts would then be put in Gmail (not
sent). Process or cancel them first.

## 5. Gmail

The live token is from 13 December and has expired (Google ends them after 7 days in Testing mode).
Reconnecting is in the [README](../../README.md#gmail). The controlled test sends synthetic emails through
the real Gmail client against a simulated Gmail server: token refresh, search, headers, raw message,
status change. It proves an interview and a rejection reach the right job, instructions inside an
email have no effect, a friend's email is not opened, and only read requests are made. **The real
mailbox was not read.**

## 6. Form filling

- No code path can click or press a key; a test lists every browser call that is used.
- A page that submits itself when a field changes is stopped while the tool types (new). The test form
  does send itself without this guard. A page that sends data by script without a form submit cannot be
  stopped this way. (Extended on 2026-12-24 to delayed and scripted sending, and on
  2026-12-25 to last until the owner allows sending in the tool's own tab; the present behaviour and
  its limits are in [decision 032](../decisions/032-applications.md).)
- A resume is attached only after the owner approves that exact PDF **and** starts the form. The
  checked bytes are the ones attached (new: before, the file was read a second time).
- Greenhouse, Lever, Ashby and similar sites host many employers. Only the page with this job's own
  number is filled (new).
- **Attaching can upload the file at once** on some portals. "Open and fill the form" is therefore the
  consent to that upload.
- No real form has been filled.

## 7. Backup and migration

Rehearsed on copies of the live database (45 MB, 40 tables, 33,452 rows), opened read-only:

| Step | Time | Result |
|---|---|---|
| Backup | 0.3 s | integrity ok, no broken references |
| `0010` to `0011` | 0.9 s | 3 new empty tables, old data identical |
| Upgrade again | 0.7 s | no change |
| Downgrade to `0010`, upgrade again | 0.8 s, 0.7 s | old data identical |
| Restore the backup | | identical |

Steps are in the README. A downgrade deletes the application tables, so later on restore or export first.

## 8. Tests

`uv run pytest` in 4 parallel groups: **612 passed**, 3 deselected (`live`) at the review. Later
results are in [PHASE_5](PHASE_5.md). ruff, tsc, eslint and
`next build` pass, and the generated API files match the backend.

## 9. Other branches

- **`chore/repo-hygiene`**: merges without conflict.
- **`feature/ui-redesign`**: committed in its own worktree as `a774101` during this review. Checked against
  that commit; its folder was not changed. Seven files conflict with this branch: `app/applications/page.tsx` (both
  created it), `app/health/page.tsx` (deleted there, extended here), `app/page.tsx`,
  `opportunities/[id]/view.tsx`, `opportunities/page.tsx` (since decision 035), `app-shell.tsx`, `PROJECT_STATE.md`. Both use decision number 032. It
  changes no backend file.
- When it merges: its board and this branch's preparation page both need a place under Applications,
  the Sources list moves to its Automation or Settings page, and its decision gets number 036. Its
  notes that deadlines and submitted forms are not tracked are then out of date.

## Blockers

1. **The scheduled tasks already run from the main folder**: the daily run at 08:30 and approvals every
   10 minutes. New code there without the migration would fail at the next run. Pause them during the change.
2. **Gmail must be reconnected.** Until then replies and application emails are not read.
3. **14 waiting email tasks** must be processed or cancelled before the Claude runner is switched on.
4. **The first real form needs the owner watching.**

## Recommended order

1. Merge `chore/repo-hygiene`, then `feature/autopilot` (this includes tailoring).
2. Pause the three `InternshipAgent` tasks in Task Scheduler and stop the dashboard.
3. In the main folder: switch to `main`, back up, `uv sync`, `uv run alembic upgrade head`.
4. Reconnect Gmail, run `uv run ia doctor`, start the dashboard, turn the tasks on again.
5. Leave `run_claude = false` for the first week. Review the shortlist: most of it is abroad.
6. Fill one real form together. Then merge `main` into the redesign and resolve the seven files (decision 035 says how for Opportunities).
7. Before switching the runner on: turn off paid extra usage at claude.ai and sign in again before
   2 January.

**Going back:** return to the previous commit and restore the backup.
