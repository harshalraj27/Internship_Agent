# 008 — Company list in YAML; "posting open" is computed, never stored

**Context.** The owner wants every company tracked, flagged "posting open" or "speculative"
(SPEC §6 Phase 2). A flag written into `companies.yaml` would go stale the day a posting
closes, and the YAML is the owner's file.

**Options.** (a) A `status` field in the YAML, updated by the tool. (b) A DB-only list.
(c) YAML for what the owner decides (`id`, `name`, `ats`, `careers_url`, `size`/`stage`,
`public_pages`, `notes`, `mode`), and the flag computed on every scout into `company_targets`.

**Choice.** (c), the owner's decision (2026-12-07). `companies.yaml` is mirrored into
`companies` with an entry hash and audit rows, the same pattern as `projects.yaml`. A company is
`posting_open` when it has at least one relevant intern opportunity (target role family, not
CLOSED) that is not INELIGIBLE; otherwise `speculative`. `mode` is the owner's override:
`speculative_only` never fetches a board; `ignore` skips the company.

**Details.**
- `mode: auto` requires an `ats` board; a company with neither a board nor a `careers_url` is
  rejected at load time. The same board listed twice is rejected.
- `careers_url` and `public_pages` must pass a fetch check (HTTP 200, HTML, and the company name on
  the page) before they are added (`ia company check-urls` re-checks them).
- On 2026-12-07, 12 of the 15 approved no-board companies passed that check. Uber (404/403),
  Nutanix (403) and Zepto (202 bot challenge) were not added. On 2026-12-08 the owner dropped
  them for now; a comment in `companies.yaml` records this.
- `config/companies.yaml` is gitignored, like the other personal lists. The example file is
  committed.
- A failed board fetch never closes an opportunity. Only a successful fetch where the posting is
  missing does.

**Why.** The flag stays true to the latest data without the tool ever editing the owner's file,
and the owner keeps the one decision that matters, "don't bother with this company", in `mode`.
