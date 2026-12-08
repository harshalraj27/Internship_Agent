# 012 — Owner labels in the DB, and `ia eval jds`

**Context.** SPEC Phase 2 item 7 asked for 30 labelled JDs in `eval/labeled_jds.jsonl`. On
2026-12-08 the owner asked to label while browsing instead: relevant / maybe / no, plus
"eligibility correct" yes/no, on the Job detail page, stored in the DB.

**Choice.**
- **Table `jd_labels`**, one row per opportunity, with two independent parts:
  - `relevance`: relevant / maybe / no;
  - `eligibility_correct`: yes / no.
  Clicking the chosen value again clears it. A label with both parts cleared is deleted.
- **What the owner saw is stored with the label:** the verdict and rules version when
  `eligibility_correct` is set, the score when `relevance` is set. A later rules change then
  can't silently re-grade old judgements. The report counts these as "stale", and the page
  shows "verdict changed since".
- **Eligibility accuracy** = correct / judged, broken down by the verdict that was judged.
  UNCERTAIN counts as correct when the JD really leaves the question open.
- **Precision@10** ranks the jobs the Open roles tab shows by default: not CLOSED or SKIPPED,
  not INELIGIBLE, not research, ordered by current score. It reports two values:
  - strict: share labelled "relevant";
  - lenient: "relevant" + "maybe".
  Unlabelled jobs in the top 10 are reported and never counted as hits or misses.
- **Threshold:** the command refuses to report below 30 relevance labels (`--min-labels` to
  change).
- **Labels are owner actions:** same API guard (JSON + allowed origin) and an audit row each.

**Why the DB, not JSONL.** Labelling happens in the dashboard. The DB keeps the label next to
the verdict it judged and makes the report one query. A JSONL export can be added if the owner
wants labels in git. They are personal judgements, so `eval/` would then be gitignored.

**Limits.** 30 labels is a sanity check, not a benchmark. Precision@10 depends on which jobs
happen to be open on the day.
