# Project state

**Snapshot: 2026-12-29.** `main` is `6676e08`, which joined `feature/autopilot`,
`feature/resume-tailoring`, `feature/ui-redesign` and `chore/repo-hygiene` (PR #7), and the live app runs
it. Branch `feature/targeting` (decisions 039, 040) is ahead of `main` and is not merged. Sections that name no
branch describe 2026-12-19.

- This file records what was found by reading the code and running the checks named here. It is not
  a roadmap.
- **It is not the source of truth for live database state.** Counts and statuses change while the
  app runs. Query the app: `ia opp list`, `ia outreach list`, `ia profile review`, the dashboard.
- "Verified" means checked in the code or by running it. Anything else is labelled **Assumption**
  or **Not verified**.
- If this file and the code disagree, the code is right. Correct this file.

## Implemented

| Area | State | Evidence |
|---|---|---|
| Core: config, database, audit, state machines, AI router, cache, batches | done | [PHASE_0](phases/PHASE_0.md), tests |
| Claim ledger, GitHub sync, resume variants, conflicts | done | [PHASE_1](phases/PHASE_1.md), tests |
| Boards, extraction, eligibility, scoring, speculative targets | done | [PHASE_2](phases/PHASE_2.md), tests |
| Contacts, email batches, validation, Gmail drafts, approval, sending, sync, follow-ups | done and in real use | [PHASE_3](phases/PHASE_3.md), tests |
| Discovery, contact proposals, daily run, approval by email, X DM drafts | done | [PHASE_4](phases/PHASE_4.md), tests |
| Optional tailored resume for one job (CLI only; from `feature/resume-tailoring`) | built, tested, tried on one real job in an isolated copy | [decision 031](decisions/031-tailored-resumes.md), `tests/test_tailor.py` |
| Applications: wider discovery, fit reports, form answers, form filling, tracking from Gmail, daily summary (from `feature/autopilot`, needs migration `0011`) | built and tested; tried on 3 real jobs in a copy; no real form filled | [PHASE_5](phases/PHASE_5.md), decisions 032 to 035, [review](phases/PHASE_5_REVIEW.md) |
| India first, IIT founders, recipient's morning, open-issue finder (`feature/targeting`, no migration) | built and tested; tried on a copy of the live data | [decision 039](decisions/039-india-first-and-better-targets.md) |
| Broader skills, remote-country limits, job-alert emails, "Apply to these next" (`feature/targeting`, no migration) | built and tested; the alert reader has not seen a real alert | [decision 040](decisions/040-more-suitable-roles-and-applying-first.md) |
| India and remote first in the explorer, one strong role abroad for every three nearby in "Apply to these next" (no migration) | built and tested | [decision 041](decisions/041-jobs-abroad-and-visas.md) |
| Speculative emails written from the company's pages; one daily email instead of one per draft (no migration) | built and tested | [decision 042](decisions/042-speculative-emails-from-pages.md) |
| Dashboard: Today, review mode, map, results, weekly summary, snooze, search | done | [DASHBOARD](phases/DASHBOARD.md), build and lint |
| Dashboard redesign: eight sections, applications board, resume studio, automation centre (from `feature/ui-redesign`) | built, checked in a browser on a copy of the database | [decision 036](decisions/036-dashboard-redesign.md), [how it was joined](phases/UI_INTEGRATION.md) |
| Windows scheduled tasks (daily run, approvals poll, dashboard at logon) | installed on the owner's PC | Task Scheduler, 2026-12-19 |

## Partially implemented

- **Scoring evaluation.** `ia eval jds` and the labelling UI work, but it needs 30 labelled jobs and
  the live database had none. Eligibility accuracy and ranking quality are therefore unmeasured.
- **Emails without a template** (decision 029). Code and tests are done. Whether it
  earns more replies is unknown.
- **X posts, manual outreach records and company snooze.** Built and tested, but their live tables
  were empty at the snapshot, so they have no real-world use yet.

## Unfinished

In the spec, with no code in the repository:

- Google Calendar events.
- The analytics "Overview" described in the spec. The Results and Wrapped pages cover part of it.

## Known bugs

All were found by reading the code.

| # | Problem | Effect | What to do now |
|---|---|---|---|
| 1 | A crashed daily run leaves `daily_runs.status = 'running'` | later runs that day report "already done" | fixed: a run older than 3 hours is continued |
| 2 | The help text of `ia schedule install` does not mention the dashboard-at-logon task | the owner may not expect it | `uv run ia schedule show` lists all three |
| 3 | `.claude/launch.json` (`sandbox-api`) has a temporary path hard-coded from an old session | that entry fails elsewhere | edit the path before use |

Known limits, accepted by design or not solved:

- The email validator cannot detect an invented detail that has no number, skill name or quote
  (decision 029).
- Gmail tokens expire about every 7 days while the Google app is in Testing mode.
- The skill matcher misses a bare "Go". The role classifier reads job titles only. Match scores
  saturate at 100. Skip reasons do not affect ranking.
- `REVISE` by email leaves the old Gmail draft in place.
- Adding a job by hand, pushing drafts and creating approval requests hold the database write lock
  during one network request at a time (decision 030).
- "Delivery delayed" notices are recognised by English subjects only. Other languages still count as
  bounces (decision 030).
- Batch IDs use the UTC date, so early-morning IST batches carry the previous day's date.

## Technical debt

- The only automated frontend test is `npm test` (`lib/stages.ts` and `lib/deadlines.ts`). Otherwise
  lint, type check and build are the frontend gates. CI runs all of them and the backend tests on pull
  requests (decision 035). No test drives the pages in a browser.
- `IA_TEST_SENDER` is in `.env.example` and `core/config.py`, but nothing uses it.
- `config/discovery.yaml` is committed with values specific to the current owner (a claim ID,
  project IDs, variant IDs, a subject suffix).
- `ruff format --check` would reformat 42 files. Some layouts are deliberate, so do not run the
  formatter across the repository.
- `cli_outreach.py`, `compose.py` and `queue.py` have CRLF line endings in the working copy, while
  `.gitattributes` asks for LF. Git converts them on commit.
- There is no backup command. The README gives a manual one.
- `frontend/README.md` is the untouched create-next-app text.
- Documents that no longer match the code:
  - `SPEC.md` §3.2 lists `matching/` and `tracking/` packages that do not exist.
  - `SPEC.md` §5.4 describes a different AI cache key (decision 001 is right), and the spec does not
    list the `PUBLIC_COMPANY` data class.
  - `PHASE_4.md` says the scheduled tasks are not installed and that the live approval round trip
    was not verified. The tasks are installed, and approval requests with status `sent` exist.
  - `DASHBOARD.md` says the work is not pushed. It was merged in pull request 1.

## Test baseline

Tests and ruff were run on 2026-12-19 on the content of `fee2bb5` plus the dashboard port
fix. The other rows were measured earlier that day, before the fixes of decision 030, which did not touch the frontend:

| Check | Result |
|---|---|
| `uv run pytest` | **418 passed** (386 before the fixes of decision 030), 3 deselected (`live`), 2 warnings (httpx deprecation), about 2.5 minutes |
| Line coverage of `ia` | 84% (12,033 statements, 1,983 missed), measured in a clean clone. Weakest: the CLI modules (17–49%), `profile/conflicts.py` (20%), `runner.py` (30%) |
| `uv run ruff check src tests` | passes |
| `npm run lint`, `npx tsc --noEmit`, `npm run build` | pass (the build was run in a clean clone after `npm ci`) |
| Generated API files | `openapi.json` matches the backend |

On branch `feature/resume-tailoring` (2026-12-20): **473 passed**, 3 deselected, ruff passes. The 55 new
tests are `tests/test_tailor.py`; one needs Tectonic and is skipped without it.

With the open ask and the selection step (decisions 037 and 038, 2026-12-24, same branch): **486 passed**, 3 deselected, ruff passes.

On branch `feature/autopilot` (2026-12-24): **889 passed**, 3 deselected, ruff, tsc and build pass. The form
tests use the installed Edge and are skipped without it.

On branch `feature/ui-redesign` (2026-12-23): `npx eslint app components lib`, `npx tsc --noEmit`, `npm run build`
and `npm test` (7 tests) pass. No backend file changed, so the backend suite was not run.

On branch `integration/consolidation` (2026-12-25): **990 passed**, 3 deselected, ruff,
eslint, tsc, build and `npm test` (10 tests) pass. The pages were checked in a browser on a copy of the database.

On branch `feature/targeting` (2026-12-30): **1075 passed**, 3 deselected, ruff, eslint, tsc, build and
`npm test` (10 tests) pass.

Any new failure is a regression. The `live` tests were not run. `DASHBOARD.md` records an earlier
baseline of 364.

## Important architectural decisions

The full list is in [decisions/](decisions/). The ones most likely to be broken by accident:

| Decision | Rule |
|---|---|
| [001](decisions/001-cache-key.md) | the AI cache key is task, prompt version, schema and input, not the model |
| [002](decisions/002-plain-httpx-no-sdks.md) | plain httpx for AI providers, no SDKs |
| [006](decisions/006-claim-validator-and-wording.md), [007](decisions/007-caveat-claims.md) | claims are checked against their source; caveats restrict wording |
| [015](decisions/015-outreach-design.md) | outreach states, content hash, no automatic retry of a send |
| [016](decisions/016-availability-claims-and-link-sentences.md), [017](decisions/017-superseding-claims.md) | owner statements are claims too; a replaced claim becomes STALE |
| [018](decisions/018-discovery-daily-and-email-approvals.md), [025](decisions/025-one-approval-rule.md) | one approval rule for dashboard, email and CLI |
| [019](decisions/019-domain-fit-and-queue-gates.md), [020](decisions/020-fit-first-discovery-and-contact-search.md) | gates before the daily run queues an email |
| [030](decisions/030-reliability-fixes.md) | `transition()` is atomic; a stuck send is checked in Gmail, never resent; no network request while holding the write lock |
| [024](decisions/024-writing-style.md), [029](decisions/029-emails-without-a-template.md) | style problems cause one rewrite and never block |
| [043](decisions/043-work-authorization-abroad.md) | jobs abroad: the two work-authorization questions are answered from the owner's statement; an AI-sounding form answer is left to the owner |

Personal data goes only to Claude Code batches. Free APIs receive public text only.

## Outstanding tasks

Only work that already exists in the repository or the spec. The order is not a priority.

1. Check the first real sends with the code of decision 030. It was tested only against a fake Gmail.
   Nothing had been sent with it at this snapshot.
2. Label 30 jobs so that `ia eval jds` can measure the scoring.
3. Go live with Phase 5: the blockers and the order are in [PHASE_5_REVIEW](phases/PHASE_5_REVIEW.md).
4. Decide whether calendar events are still wanted.

## Uncommitted changes

None at this snapshot. Unmerged: `feature/targeting`.
Always check `git status`: anything uncommitted
belongs to the owner, so do not discard it.
