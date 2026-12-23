# 035: Explaining each decision, and CI

**Status.** Implemented on branch `feature/autopilot`.

## Explanations

**Context.** The dashboard listed the eligibility reasons, but not why a job was held back or not
prepared, which sentence in the posting mattered, or what would settle an open question.

**Options.** (a) Store an explanation when a job is scored. (b) Compute it when a job is opened, from
what the rules stored. (c) Let an AI write it.

**Choice: (b)**, in `apply/explain.py`. It cannot go stale, needs no migration and cannot invent
anything. It adds no rule and changes no score. The conditions that stop automatic preparation live in
one place, `pipeline.holds`, which both the daily run and the explanation call. A test checks for every
example that the explanation says what the pipeline does.

Each finding has the requirement, a state, the posting's own words, the rule, its effect, and an action:

| State | Meaning |
|---|---|
| confirmed | the posting states it and it is met |
| failed | the posting states it and a fact on file contradicts it |
| unknown | not stated, not clear, or nothing on file. Never counted as passed or failed |
| not a requirement | the owner's own preference or setting |

- Evidence is always a verbatim sentence, the title or the location. Without one, the finding says why.
- If the posting mentions a subject but no rule could decide, the sentence is shown and the state stays
  unknown. If the description is unreadable, it never says "not stated".
- A missing skill is "no confirmed claim of yours shows it", which is unknown, not failed.

**Where it is shown.** `GET /opportunities/{id}` returns `decision`. `components/decision.tsx` shows it on
the job page and in a pane beside the Opportunities list ("Why?").

**In the redesign.** `feature/ui-redesign` has its own reading pane, `JobView` in `components/job.tsx`.
When that branch merges, keep its Opportunities page and replace the content of its block "The rules it was
checked against" with `<DecisionView decision={o.decision} />`. `DecisionPane` can then be deleted.
This has not been tried on that branch.

## A bug this showed (rules version e3)

The AI reader had filed "Ability to work onsite in Pittsburgh, Monday through Friday" under work
authorization, and the rule rejected the job. A quote now counts only if it speaks of permission,
residence or status, and an offer of sponsorship is not a requirement. On a copy of the live data this
changed 1 of 76 open jobs, from ineligible to uncertain. Weights are unchanged.

Left as it was, for the owner to judge: "Must be authorized to work in Ireland... Company sponsorship may be
available" and "employment in Qatar requires certain permissions (visa and permits)" still reject a job.

## CI

`.github/workflows/ci.yml` runs on pull requests and on pushes to `main`. No secrets, read-only token,
actions pinned to a commit.

- **Backend on Windows**, because the app imports `msvcrt`. The runner also has Edge, which the form
  tests need. **Frontend on Linux**, which is cheaper.
- Each test used to run every migration, which took over 28 minutes on the runner. The tests now migrate one
  database per run and copy it. Migrations still run for real there and in `tests/test_migrations.py`.
- Tectonic is not installed there, so the one test that builds a real PDF is skipped. It is listed in
  the log. Run it locally.
- In a private repository Windows minutes count double against the free monthly allowance.
- The same file is on `chore/repo-hygiene`, because a pull request runs only the workflows it contains.
  The files are identical, so they merge into one.
