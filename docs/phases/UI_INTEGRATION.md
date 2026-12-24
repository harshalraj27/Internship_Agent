# Joining `feature/ui-redesign` with `feature/autopilot`

Done on branch `integration/consolidation` on 2026-12-24 (redesign `a774101`), as rehearsed the same day in
a throwaway clone.

## The seven conflicts

| File | Autopilot | Redesign | Resolution |
|---|---|---|---|
| `docs/PROJECT_STATE.md` | CI exists, Phase 5 rows | dashboard row, `npm test` | Two spots. One debt line naming CI and `npm test`; keep both test records and both rows |
| `frontend/app/applications/page.tsx` (both added it) | Real application records: approve, submit, link emails | Board of all roles and messages by stage | Board stays at `/applications`. Autopilot's list moves to `/applications/queue`, tab "Approve and submit". The board reads the real applications too |
| `frontend/app/health/page.tsx` (deleted / changed) | "Job sources" table | Page removed; checks went to Settings | Stay deleted. The sources table replaces the simpler one in Automation Centre and keeps its open-role count, board filter and search |
| `frontend/app/opportunities/[id]/view.tsx` | "Why this decision", Prepare application | Thin wrapper around `JobView` | Take the wrapper. Both parts go into `components/job.tsx` |
| `frontend/app/opportunities/page.tsx` | "Why?" button and `DecisionPane` | Explorer with its own reading pane | Take the explorer. `JobView` shows the full `DecisionView`; `DecisionPane` is removed |
| `frontend/app/page.tsx` | Applications strip from `/digest` | Command Centre | Take Command Centre and add the strip under the pipeline |
| `frontend/components/app-shell.tsx` | One link, Applications | Eight sections with tabs | Take the redesign; add the second Applications tab |

## Changes made outside the conflicts

Git merged these without a conflict, and the result would have been wrong:

- `lib/stages.ts` says the backend has no applied or interview state. It has now: all ten application statuses
  get a stage. A role with an email and an application shows once, at the one that got further.
  "Contacted" becomes "Sent".
- `components/job.tsx`: "Can you take it?" must read `decision.eligibility`, not the three-value verdict.
  Otherwise "probably not" and "allowed if you get a permit" both read "Not certain" or "No".
- `lib/automation.ts`: name the new daily steps (mail, applications, claude), and show "Skipped: reason".
- `apply/digest.py`: the summary email links to `/applications/queue`.
- `docs/decisions/032-dashboard-redesign.md` becomes 036: 032 is taken.
- CI runs `npm test`. After merging, run `npm ci`: the redesign adds `motion` and a font.

## API

Between the two schemas nothing is removed or retyped. `OpportunityDetail` gains `decision`, and there are
12 new operations. The generated types on autopilot are current and fit the redesign unchanged.

Changed after the merge:

- `OpportunityRow` and `FitReport` now carry `eligibility`, the job page's five-way answer, so a list row
  and the page agree. The filter and the order still use the three-way `verdict`.
- "New jobs that fit" leaves out jobs that have an application. The digest gained `preparing`, so the daily
  email still tells about those being prepared.

Left as it is, worth a later change:

- The dashboard finds deadlines itself and so does the backend. They agree on the one stored
  posting that states a date. Add `deadline` to the row and delete `lib/deadlines.ts`.
