# 034: Thin evidence, stated conditions, and what is prepared automatically

**Status.** Implemented on branch `feature/autopilot` after the owner's pre-deployment review.

**Context.** Seven open jobs scored exactly 92. Three of them, and other jobs near the top, had
conditions the owner may not meet that were shown as "not stated".

## Fit score

92 was the ceiling for a job outside India (30 + 25 + 20 + 15 + 2). A job reached it when every
skill read from it matched, and all seven had only one or two skills to match. One matched skill
counted as much as eight.

A skill or project result above neutral (0.5) is now pulled towards neutral by one imaginary unit
(`evidence_prior: 1` in `scoring.yaml`): `(matched + 0.5) / (total + 1)`. A full match on 1 skill
counts 0.75, on 5 counts 0.92. Results at or below neutral stay as they were, so a missing skill
never gains points. This is additive smoothing, applied in one direction. The weights did not change.

| 144 open jobs, copy of the live data | Before | After |
|---|---|---|
| Score of 90 or more | 8 | 0 |
| Score of 60 or more | 55 | 48 |
| Different scores | 70 | 73 |

Rejected: rescaling scores to spread them (invents differences), lowering the constant dimensions
(changes the owner's weights), a cap on thin jobs (a cliff).

**Limit.** Jobs with equal evidence still tie. The rest of the clustering comes from how few skills
are read from each posting. Only 30 labelled jobs (`ia eval jds`) can show whether the order is right.

## Eligibility rules (version e2)

Read from the posting's own sentences, in addition to the extractor's fields:

| Condition | Result |
|---|---|
| Graduation window, by month ("before Summer 2028") | outside: INELIGIBLE. One month outside: UNCERTAIN, ask the employer. The two readings disagree: UNCERTAIN |
| Only postgraduate degrees named | INELIGIBLE |
| Student of a university in another country | INELIGIBLE, or UNCERTAIN when another route is named |
| Visa sponsorship offered | still UNCERTAIN, but recorded |

On the 144 jobs: 15 more are INELIGIBLE and 1 wrong rejection is gone. The deciding sentence of each changed job was read by hand.

## What is prepared without asking

Geography stays 10 points of the score, as the owner set. It is a preference, not proof of
eligibility. Work permission decides whether the tool spends effort by itself:

- India, remote with no country named, or a posting that offers visa sponsorship: prepared.
- Any other job abroad: listed, not prepared, until the owner shortlists it. `[apply] abroad = true`
  turns this off.
- Research internships, and jobs where no skill of the owner was found: not prepared unless shortlisted.
- A posting that names a condition the owner may not meet (graduation window, enrolment): not
  prepared even when shortlisted. The Prepare button still works.
