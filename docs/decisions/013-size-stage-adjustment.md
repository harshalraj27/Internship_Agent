# 013 — Size/stage as additive points, with quoted proposals

**Context.** The Phase 2 `size_stage` signal (owner-supplied only) mapped bigger or
later-stage companies to higher values. It was one of the renormalized signals. On 2026-12-08
the owner asked for the opposite preference: startups (about 20–500 people, seed to Series C)
get a bonus, very large companies (more than 5,000) a mild penalty, with weights in
`scoring.yaml`. The owner also asked for proposed values for every company, from public
information that can be verified, each marked "proposed" for owner approval.

**Options for the score.**
1. Keep a renormalized 0..1 signal (startup 1.0, mid 0.5, large 0.3). Renormalization means
   that a company with data is pulled toward that value while a company without data isn't
   touched. "Mid-size" would then be a penalty, and the effect size would depend on how many
   other signals exist.
2. **Additive points after the weighted score.** Startup `+startup_points` (8), more than
   `large_employees_over` (5,000) `large_points` (−4), anything else or no data 0. The result
   is clamped to 0..100.

**Choice.** Option 2: "bonus" and "penalty" are then exactly what the number does.
- **Startup test:** employees within `[20, 500]` and stage in `startup_stages`. A side that is
  unknown passes, but at least one must be known.
- **Large test:** more than 5,000 employees; stage is not considered.
- **No score from an adjustment alone:** a company with no signal data stays unscored.
- **Display:** shown separately ("size / stage (points)") in the CLI, the Shortlist and the
  Company page.

**Where values come from.**
- **Owner YAML wins:** `size`/`stage` in `companies.yaml` are approved by definition.
- **Otherwise an approved proposal** in `company_profiles`: employees and stage, each with a
  URL and an exact quote. `ia company profile-propose` fetches the page and checks three
  things:
  - the quote is verbatim (whitespace-squashed);
  - the headcount appears in the employees quote;
  - the stage keyword appears in the stage quote (e.g. "Series B", "NYSE"/"traded as" for
    public).
- **Only approved values count:** approve or reject on the Company page or with
  `ia company profile-approve|reject`. Approving recomputes the speculative scores.

**Side fix.** `web.fetch_page` used to glue table cells together ("Number of
employees6,200"), so infobox rows could not be quoted. It now puts a space before each cell.
Board JDs keep the old conversion, so their content hashes and the extraction cache don't
change. Already-stored company pages keep their old text until re-fetched.

**Sources (open, 2026-12-08).** Wikipedia refused the tool's generic User-Agent: HTTP 403,
"Please respect our robot policy", for both the search API and an article page. Its policy wants
contact details in the User-Agent. Wikidata and SEC EDGAR were not tested. Adding the owner's email to every request is the owner's decision, so no
proposals were made yet; see PHASE_2.md follow-ups.
