# Phase 2 — Opportunities, matching, shortlist, speculative targets

Status: **accepted by the owner on 2026-12-08, with item 7 (eval) deferred**. Merged into `main`
locally (merge commit c991837, not pushed). Follow-ups requested at acceptance were built on
`phase-2-followups`; see "Follow-ups (2026-12-08)" at the end.

## What was built

- **jd_extract v2** (`prompt_version jd-v2`):
  - `skill_groups_one_of` holds quote + options. Options are never also required.
  - `skills_mentioned` lists technologies that are named but not required.
  - `export_control` holds exact quotes.
  - Rules fallback: the sentence splitter keeps "U.S." and "e.g." together.
  - Validator: every quote, export clause included, must be verbatim.
- **Companies** (`config/companies.yaml`, gitignored; example committed):
  - 47 companies: 35 `auto` with a public board, 12 `speculative_only` with a careers URL only.
  - Mirrored into `companies` with an entry hash and audit rows.
  - `mode` is the owner's override (decision 008).
- **Boards** (`opportunities/boards.py`):
  - Greenhouse, Lever and Ashby public APIs.
  - Each raw response is saved gzipped under `data/raw/boards/`.
  - A `board_fetches` row holds the counts: total, India, interns, relevant FT in India.
- **Role classifier** (`opportunities/roles.py`): hard exclusions, then a role-noun gate, then
  soft exclusions, then families. Tested on 553 real public titles (decision 009).
- **Scout pipeline** (`opportunities/scout.py`):
  - Prefilter: intern, target family, and either no year or 2027 in the title.
  - Dedupe: same source id, then canonical URL, then company|title|location.
  - The JD is stored by content hash.
  - Extraction is skipped when the input hash and prompt version are unchanged.
  - Eligibility and scoring run after extraction.
  - A posting that leaves its board becomes CLOSED, but never because a fetch failed.
  - Manual add never fetches LinkedIn, Unstop, Internshala or claude.ai.
- **Eligibility** (`opportunities/eligibility.py`, rules `e1`): per-rule verdicts with the JD
  quote; the worst verdict wins (decision 010).
- **Scoring** (`opportunities/scoring.py`, `config/scoring.yaml`): 5 dimensions, weights
  30/25/20/15/10, a recommended resume variant, and a template explanation (decision 010).
- **Speculative targets** (`opportunities/targets.py`):
  - A `posting_open` / `speculative` / `ignored` flag, computed on every scout.
  - The hiring-signal score is renormalized over the signals that have data, and a per-signal
    breakdown is stored.
- **Company pages** (`opportunities/pages.py`):
  - Fetch check: 200 + HTML + company name on the page.
  - Proposed pages wait for owner approve/reject.
  - Owner-listed `public_pages` are approved by definition.
  - The text is stored verbatim for Phase 3 quotes.
- **DB**:
  - Migration `0004` adds: companies, board_fetches, opportunities, opportunity_sources,
    jd_extractions, eligibility_results, match_assessments, company_targets, company_pages.
  - New OPPORTUNITY state machine: NEW / SHORTLISTED / SKIPPED / CLOSED.
- **CLI**:
  - `ia scout`, `ia add`.
  - `ia opp list|show|shortlist|skip`.
  - `ia targets`.
  - `ia company list|pages|pages-propose|pages-approve|pages-reject|check-urls`.
- **API**:
  - `GET /opportunities`, `GET /opportunities/{id}`, `POST /opportunities` (manual add).
  - `POST /opportunities/{id}/status`.
  - `GET /companies`, `GET /companies/{id}`.
  - `POST /companies/{id}/pages/decide`.
  - Owner actions accept JSON only, from an allowed Origin.
- **Dashboard**:
  - **Opportunities**: filters plus Add job.
  - **Shortlist**: tabs **Open roles** and **Speculative targets** (per-signal bars and shares).
  - **Job detail**: eligibility reasons with quotes, score breakdown, extracted requirements,
    provenance, JD.
  - **Company detail**: signals, pages with approve/reject, opportunities, board history.

## Patterns introduced (3–5 sentences each)

**Layered dedupe keys.** A posting can arrive several ways: the same board again, the same page
added by hand, or the same job under two ids. Each way has its own key: `(source,
external_id)`, then the canonical URL (https, lower-case host, no fragment or tracking
parameters, job-id parameters kept), then a hash of normalized company|title|location. The
first key that matches wins, and a match adds an `opportunity_sources` row instead of a new
opportunity. Provenance therefore keeps every place a job was seen, while the shortlist shows
it once.

**Content-addressed JDs + extraction skip.** A JD's text is saved as
`data/raw/jds/<sha256>.txt`, and each extraction stores the hash of its exact input and the
prompt version. On the next scout, if both match and the result was not provisional, the stored
result is reused and the router is never called, so no AI call and no `ai_calls` row. A changed
JD or a new prompt version produces a new hash, so re-extraction happens exactly when it
should.

**Rules with quotes (explainable verdicts).** Each eligibility rule returns
`{rule, verdict, reason, quote}`. The overall verdict is the worst one, so a single INELIGIBLE
reason always explains a rejection. The quote is copied from the JD, never paraphrased, and the
export-control rule also scans the raw JD as a backstop so it doesn't depend on the extractor.
When the owner labels JDs, a wrong verdict points at the rule that caused it.

**Renormalized weighted score.** A speculative company is scored only on the signals we have
data for: the weights of missing signals are dropped and the rest rescaled to sum to 1. Without
this, a company with no public board would be ranked low for our lack of data, not for lack of
hiring. Each signal's value, note, weight and share is stored, so the dashboard shows why a
score is what it is.

**Computed flag vs owner override.** "Posting open" is derived from current data on every run
and never written back to the owner's YAML. `mode` in the YAML is the only manual lever. This
keeps the YAML a statement of intent ("track this company, never scan that one") and the DB a
statement of fact ("today it has an eligible posting").

## Acceptance checklist and evidence

All commands run on 2026-12-07 from `backend/`. Tests make no live calls. "Real DB" means a
read-only query against `data/ia.db` (the DB was backed up to
`data/backups/ia.pre-0004.20261207T022045.db` before migration 0004). Scout-run numbers come
from the real scout runs in this session (35 boards, 3 runs: 105 `board_fetches` rows, all ok).

| # | Item | Status |
|---|------|--------|
| 1 | Two sources → one opportunity; rerun: no duplicates, no new AI calls | done |
| 2 | jd_extract v2 on MongoDB and Cloudflare fixtures | done |
| 3 | Every company listed with computed flag; mode overrides; URLs checked | done (3 careers URLs failed, companies left out) |
| 4 | Role classifier on real titles, customer-facing excluded | done |
| 5 | Speculative targets ranked with breakdown; no email | done |
| 6 | Branch and work-authorization tests on real saved JDs | done |
| 7 | Owner labels 30 JDs; accuracy and precision@10 | **pending on the owner** |

### 1. Dedupe and no repeat AI calls

```
$ uv run pytest -q tests/test_scout.py -k "two_sources or same_company or closes_and_reopens or speculative_only"
4 passed, 23 deselected in 3.01s
```
`test_same_job_two_sources_one_opportunity_and_rerun_makes_no_ai_calls` sends the same job
through a board and a manual add. The result is one opportunity, two `opportunity_sources`
rows, and an unchanged `ai_calls` count on rerun.

Real runs:
- **First scout:** 35/35 boards ok and 78 new opportunities. Extraction: free API ok 72,
  cache_hit 6.
- **Second scout:** upserts were `same_source` 78 and extractions `reused` 78. `ai_calls` stayed
  at 160.
- **After the eligibility/scoring fixes:** eligibility and scores were recomputed from stored
  extractions. `ai_calls` was still 160.

Real DB now:
```
opportunities [(78,)]
sources [(78,)]
sources per opp >1 [(0,)]
ai_calls [(160,)]
jd_extractions by prompt [('jd-v2', 0, 78)]     # all jd-v2, none provisional
```
`ai_calls` (160) includes the Phase 0/1 rows. The point is that it did not move between runs.

### 2. jd_extract v2 on the real fixtures

```
$ uv run pytest -q tests/test_rules.py tests/test_scout.py -k "mongodb or cloudflare or one_of or export"
7 passed, 27 deselected in 0.26s
```
- **MongoDB fixture:**
  - "Fluent in any one of the following programming languages …" becomes one
    `skill_groups_one_of` group; none of its options is also in `skills_required`.
  - `export_control == []`.
  - `work_authorization == ["Must be authorized to work in the United States."]`, so it is
    INELIGIBLE with that quote.
- **Cloudflare fixture:**
  - "Technologies include: …" goes to `skills_mentioned`, with `skills_required == []`.
  - Both export sentences are captured whole ("U.S." does not break the sentence).
  - The verdict is UNCERTAIN with the quote.
- `test_one_of_options_repeated_as_required_is_invalid`: the validator rejects output that lists
  a one-of option as required as well.
- `test_export_backstop_fires_even_if_extractor_missed_it`: the clause is still caught when the
  extractor misses it.
- Real run: job #71 (Cloudflare, Lisbon) shows `export_control: UNCERTAIN` with the clause on
  its detail page.

### 3. Companies: flags, mode, checked URLs

```
$ uv run pytest -q tests/test_targets.py tests/test_boards.py
14 passed in 2.93s
```
`test_flags_are_computed_and_mode_overrides` covers this item. `test_speculative_only_company_is_not_fetched`
(in test_scout) checks that no board request is made.

Real DB:
```
companies by mode [('auto', 35), ('speculative_only', 12)]
targets by flag [('posting_open', 13), ('speculative', 34)]
```
That is 47 companies, each with a computed flag. `ia company list` prints them with board, mode,
flag and score.

`posting_open` means at least one relevant intern posting that is not INELIGIBLE. All 13 such
companies today qualify only through UNCERTAIN postings outside India.

**Careers URLs:**
- `ia company check-urls` checked the 15 owner-named no-board companies; 12 loaded.
- Left out: **Uber** (404/403), **Nutanix** (403) and **Zepto** (202 with no page body).
- Hasura's careers URL redirects to promptql.io; this is noted in the YAML.

**public_pages:**
- Each candidate was fetched and checked: 200, HTML, and the company name on the page.
- 28 passed and are stored as `proposed` (`pages by status [('proposed', 28)]`), so none is used
  until the owner approves it.
- 9 companies had no page that passed:

| Company | Result |
|---|---|
| flipkart | 403 |
| swiggy | timeout |
| razorpay | 403 |
| cred | 403 |
| groww | 403 |
| zeta | 404 |
| snowflake | 403 |
| mongodb | 404 |
| coinbase | 403 |

### 4. Role-family classifier on real titles

```
$ uv run pytest -q tests/test_roles.py
23 passed in 0.04s
```
- `tests/fixtures/board_titles.tsv` holds 553 real titles from the public boards (fetched
  2026-12-07), each labelled by hand.
- Main families: customer_facing 270, ml 72, non_engineering 66, sde 45, other_eng 18,
  data_science 14, ml_systems 10.
- Named cases include:
  - customer_facing: "Sales Engineering Intern (London), Summer 2027", "Account Executive,
    Product Sales (Data)", "Customer Success Engineer, India", "Solutions Engineer Intern 2027
    (USA)", "Specialist Solutions Architect - AI/ML", "Forward Deployed Engineer, India".
  - recruiting_hr: "Intern - People Partner", "Engineering Compensation Partner".
  - marketing: "Internal Communications Intern (Summer 2027)".
- Team names in a title no longer exclude a role: "Software Engineer, Stripe Tax" is sde.

### 5. Speculative targets ranked, with breakdown, no email

```
$ uv run ia targets        (top rows)
| company  | flag        | score | ft_roles_india | india_presence | intern_history | size_stage | skill_overlap |
| mongodb  | speculative | 80.3  | 1.00           | 1.00           | 0.50           | n/a        | 0.32          |
| zscaler  | speculative | 74.5  | 1.00           | 1.00           | 0.00           | n/a        | 0.47          |
| rubrik   | speculative | 73.9  | 1.00           | 1.00           | 0.00           | n/a        | 0.43          |
| okta     | speculative | 73.5  | 1.00           | 1.00           | 0.00           | n/a        | 0.41          |
| sarvam   | speculative | 68.8  | 0.90           | 1.00           | 0.00           | n/a        | 0.36          |
| meesho   | speculative | 62.9  | 0.70           | 1.00           | 0.00           | n/a        | 0.47          |
```
- `n/a` means no data. That signal's weight is dropped and the rest are renormalized
  (`test_score_renormalizes_over_available_signals`).
- The 12 `speculative_only` companies show `-` (no score) until their pages are approved, because
  they have no board and no approved page.
- The dashboard's **Shortlist → Speculative targets** tab and **Company detail** show the same
  breakdown: value, note, weight and share per signal. Checked in the browser on
  `/companies/mongodb`.
- There is no email code in Phase 2: the real DB has no email or draft tables
  (`emails/drafts tables []`).

### 6. Branch and work authorization on real saved JDs

```
$ uv run pytest -q tests/test_scout.py -k "eligibility or work_authorization or remote or research"
16 passed, 11 deselected in 0.92s
```
- **MongoDB (real JD):**
  - work_authorization is INELIGIBLE with "Must be authorized to work in the United States.";
  - graduation_year 2028 is ELIGIBLE;
  - branch is UNCERTAIN with the "Computer Science, Computer Engineering …" quote.
- **Cloudflare (real JD):** branch is UNCERTAIN; export_control is UNCERTAIN.
- **Regressions from the live run** (each has a test):
  - An export clause that the extractor filed under `work_authorization` stays UNCERTAIN
    (Cloudflare #71 was INELIGIBLE before the fix).
  - "US - Remote" counts as outside India, not as remote with no country (Coinbase).
  - The research flag comes from the title only. The extractor had marked "Machine Learning
    Engineer Intern" as research; after the fix, research-flagged went from 15 to 5.
  - Skills-section claims are not treated as a project for project relevance.

Real DB:
```
verdicts [('INELIGIBLE', 30), ('UNCERTAIN', 48)]
research [(0, 73), (1, 5)]
```
- No posting is ELIGIBLE today. Every relevant 2027 intern posting on these boards is outside
  India and at least UNCERTAIN on location or work authorization.
- Top open role: #69 Perplexity "Internship - Search Backend Infra Engineer", Belgrade, score
  84.5, UNCERTAIN.

### 7. 30 labelled JDs: pending on the owner

`eval/labeled_jds.jsonl` doesn't exist yet, and no accuracy or precision@10 report has been run.
Nothing is claimed for this item. What's needed:
- the owner labels 30 real JDs, each with `opportunity_id`, true eligibility and relevance 0–3;
- a small `ia eval jds` command (not built yet) reports eligibility accuracy and precision@10
  against the stored results.

This should be reported as a small-sample sanity check, as SPEC says.

### Dashboard (browser check)

- `/shortlist` renders both tabs.
- `/opportunities/71` and `/opportunities/9` render: eligibility reasons with quotes, the score
  breakdown, and the variant.
- `/companies/postman` and `/companies/mongodb` render: signals, pages, opportunities, board
  history.
- After moving the dynamic routes to Suspense server wrappers, these loads raise no new console
  errors. The only errors listed are from page loads before the fix.

### Tests overall

```
$ uv run pytest -q
158 passed, 1 deselected in 21.97s
$ uv run ruff check .        -> All checks passed!
$ npx tsc --noEmit; npm run lint   (frontend) -> no output
```

## Limitations

- **No ELIGIBLE roles today.** Every relevant 2027 intern posting found is outside India. The
  open-role shortlist is all UNCERTAIN, ranked by score. The speculative list is the more useful
  one right now.
- **The classifier reads titles only.** A vague title ("Engineer II") lands in `other_eng`. A
  customer-facing role with an engineering-sounding title can slip through.
- **A bare "Go" is missed by the rules extractor.** `skills.yaml` has `go: [golang]`, and
  `find_skills` matches aliases only, so the rules fallback finds Go only when a JD says
  "Golang". Free-API output "Go" is still mapped to `go` by the scorer's canonicalization.
  Adding `go` as an alias would also match the English word "go", so I left it alone.
- **Twelve speculative_only companies are unscored** until their proposed pages are approved
  (there is no board data). Even then only `skill_overlap` comes from pages, so they rank on one
  signal.
- **Many proposed pages are marketing or blog pages.** They passed the fetch check, but their
  value as quote sources for Phase 3 is the owner's call.
- **`intern_history` comes only from our own snapshots** (3 so far, one day). It means little
  until weeks of history accumulate.
- **Location text from boards is used as-is.** For example, one Figma location contains a
  non-ASCII separator that the Windows console shows as "�". This is display only.
- **The free API failed often on the first run:** 53 rate-limited, 19 http_error and 5 timeout
  rows. The router fell through to the next provider each time and all 78 extractions ended
  non-provisional, but a larger scout would hit the limits harder.
- **The detail pages have no frontend tests** (as in Phase 1). They were checked in the browser.

## Decisions

- `docs/decisions/008-companies-flag-computed.md`: "posting open" is computed per run and never
  written to YAML; `mode` is the override.
- `docs/decisions/009-role-family-classifier.md`: hard exclusions, then the role-noun gate,
  then soft exclusions, then families; the real-title fixture.
- `docs/decisions/010-eligibility-and-scoring.md`: rules `e1`, worst verdict wins, export
  clauses and branch never auto-decided, research from the title only, scoring dimensions and
  renormalization.
- Smaller choices:
  - Board snapshots are gzipped under `data/raw/boards/`.
  - Owner-listed `public_pages` count as approved.
  - Pages proposed by the system are audited with actor `system`.
  - Manual add refuses linkedin, unstop, internshala and claude.ai hosts.

## Owner actions

1. **Approve or reject the 28 proposed pages.** Use the Company detail page or
   `ia company pages-approve|pages-reject`. Companies: phonepe, postman, browserstack,
   atlassian, nvidia, adobe, sprinklr, juspay, hasura, meesho, sarvam, atlan, rubrik, okta,
   zscaler, inmobi, druva, glean, together-ai, anyscale, observe-ai, databricks, stripe, gitlab,
   elastic, twilio, cloudflare, datadog.
2. **Decide on Uber, Nutanix and Zepto.** Their careers URLs failed the check, so they were not
   added. Give another URL, or leave them out.
3. **Optionally add `size`/`stage`** for companies in `companies.yaml`.
4. **Label 30 JDs (item 7).** Then I build `ia eval jds` and report the numbers.
5. **Review this phase.** The branch `phase-2` is local only: not pushed, not merged.

(Items 2 and 5 were done on 2026-12-08: the owner dropped Uber, Nutanix and Zepto, and
accepted the phase. `ia eval jds` now exists.)

## Follow-ups (2026-12-08)

Requested at acceptance, built on branch `phase-2-followups` (local commits).

| # | Request | Status |
|---|---------|--------|
| 1 | Size/stage: startup bonus, large-company penalty, proposed values for all 47 | Scoring and the propose/approve flow are built and tested. **Proposals: none yet.** Wikipedia refuses the tool (see below); the source needs an owner decision |
| 2 | Labelling buttons on Job detail + `ia eval jds` | done; runs once 30 labels exist |
| 3 | Drop Uber, Nutanix, Zepto | done (they were never added; recorded) |
| 4 | Free-API spacing and deferral | done |

**1. Size/stage** (decision 013):
- Additive points after the weighted score: +8 for startups (20–500 people and/or seed–Series C),
  −4 above 5,000 people, 0 for no data.
- Values come from the owner YAML, else an approved `company_profiles` proposal whose quotes the
  tool checks on the fetched page.

```
$ uv run pytest -q tests/test_targets.py      (11 adjustment cases, 6 stage-normalization
                                               cases, the quote-checked propose -> approve flow)
$ uv run ia targets --recompute --limit 6     (real DB; no company has size/stage yet)
| mongodb | speculative | 80.3 | 1.00 | 1.00 | 0.50 | 0.32 | n/a | 0 |
| zscaler | speculative | 74.5 | 1.00 | 1.00 | 0.00 | 0.47 | n/a | 0 |
```

Source problem: the tool's fetcher got HTTP 403 from Wikipedia, on both the search API and an
article page, with "Please respect our robot policy". Wikipedia wants contact details in the
User-Agent, and putting the owner's email there is the owner's call.

**2. Labels and eval** (decision 012):
- Migration 0005. The real DB was backed up to `data/backups/ia.pre-0005.20261208T153420.db`
  first.
- The label bar renders on `/opportunities/69` (checked in the browser; it was not clicked, so
  no label was written to the owner's DB).

```
$ uv run ia eval jds        (real DB)
labels: 0 with relevance, 0 with an eligibility judgement
need 30 relevance labels before reporting (have 0); label jobs on their detail page
```
`test_labels_set_in_parts_snapshot_the_verdict_and_feed_eval` covers:
- the owner guard, 404, setting each part separately, the stored verdict;
- accuracy per verdict, precision@10;
- clearing a label.

**4. Free-API budget** (decision 011):
- Root cause from the real `ai_calls`: `gemini` returned "You exceeded your current quota" 53
  times on 2026-12-06, once per JD.
- Now a 429 starts a cool-down (`cooldown_s`, default 900). `requests_per_day` is an optional
  cap; no value is set until the owner copies their real limits.
- When every keyed provider is out of budget, `ia scout` marks the remaining JDs `deferred` and
  extracts them next run.
- Tests:
  - `test_429_cools_the_provider_down_for_later_inputs`;
  - `test_daily_cap_skips_the_provider_without_a_request`;
  - `test_quota_available_only_while_some_provider_can_take_a_request`;
  - `test_scout_defers_when_every_keyed_provider_is_out_of_budget`.

```
$ uv run pytest -q
182 passed, 1 deselected
```
