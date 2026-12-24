# Phase 5: applications on autopilot

Branch `feature/autopilot`, 2026-12-23. Not merged, and never run on the live database.
Reasons: decisions [032](../decisions/032-applications.md) and
[033](../decisions/033-headless-claude-runner.md).

## What a day looks like

`ia daily` (08:30) reads Gmail, finds new companies, reads their boards, scores the jobs, prepares the
applications you started (and up to 3 more by itself with `[apply] enabled = true`), writes the batches and emails you one summary. You then:

1. open **Applications** in the dashboard, read the fit report, and correct or add answers;
2. approve the resume shown;
3. choose **Open and fill the form**, answer the red and orange fields, allow sending in the
   browser's **Internship Agent** tab, and click Submit yourself.

Gmail then moves the application to submitted, interview, rejected or offer. `[apply] enabled` decides only
who starts an application: reading Gmail and finding jobs happen either way.

## What was built

| Part | Where |
|---|---|
| Job sources, dates, changes, reposts, source health | `discovery/listings.py`, `opportunities/{boards,dates,sources}.py` |
| Fit report with evidence per requirement | `apply/report.py` |
| Form answers | `apply/answers.py` |
| Pipeline, approval | `apply/pipeline.py` |
| Form filling | `apply/fill.py` |
| Application emails | `apply/mail.py` |
| Daily summary | `apply/digest.py`, `outreach/batch_mail.py` |
| Claude runner | `core/ai/claude_run.py` |
| Dashboard | Applications pages, a line on Today, job sources on Health |
| Why a job was rejected, held back or not prepared | `apply/explain.py`, `components/decision.tsx` |
| Migration `0011` | 3 new tables, 5 new columns on `opportunities` |

## Patterns

**Resumable pipeline.** `pipeline.advance()` keeps no "current step". It looks at what is stored for
each application (questions? a valid resume result? a built PDF?) and does only what is missing. A
run that stops halfway is therefore continued by the next one, and running it twice changes nothing.

**Trusted sender.** An email changes a status only if it comes from the employer's domain or a known
application system. The words decide what happened, the sender decides whether to believe it. A
friend writing "you got an interview" is ignored.

## Checklist

| Check | Result |
|---|---|
| `uv run pytest`, in 4 parallel groups | 632 passed, 3 deselected (`live`), after the [review](PHASE_5_REVIEW.md) and [decision 035](../decisions/035-eligibility-explanations-and-ci.md) |
| `uv run ruff check src tests` | passes |
| `npx tsc --noEmit`, `npx next build`, eslint on the source | pass |
| Migration `0011` up, down and restore with data | `tests/test_migrations.py` |
| New posting to interview through the real `ia daily`, fake Gmail and fake Claude | `tests/test_apply_e2e.py` |
| Sensitive questions never filled | 18 real labels in `tests/test_apply.py`, and in a real browser in `tests/test_apply_fill.py` |
| Field reading on live Greenhouse, Lever and Ashby forms | one form each, read only, nothing typed |
| Real jobs, real Claude, real PDF build, on a copy of the live data | 3 of 3 applications READY |

**Differs from the spec's exit check.** Filling is tested on a local form page, not on saved form
HTML of each application system. Live forms were only read.

## Not tested for real

- Filling a real job site's form. It could upload a resume, which needs the owner's approval.
- Application emails from the real Gmail account. The token had expired.
- The daily run on the live database.

## Limits

- All 3 jobs picked from the real data were outside India, from the owner's shortlist. The review found
  that two of them name conditions the owner probably does not meet.
- The fit score comes mostly from skill words. Jobs with one matched skill no longer reach 92
  (decision 034), but only 30 labelled jobs (`ia eval jds`) can show whether the order is right.
- None of the 3 companies had a public contact, so no email was prepared for them.
