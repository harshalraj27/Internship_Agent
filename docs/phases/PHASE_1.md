# Phase 1 — Candidate profile, projects, resume variants

Branch `phase-1` (local only, not pushed). Status: **complete** (2026-12-07). All 10 checklist
items have evidence below; 58 claims confirmed by the owner, both variants 28/28 covered. One owner
follow-up is open: the memory-limitation caveat (item 10).

## What was built

- **Projects** (`config/projects.yaml`, gitignored; example committed): `ia project add|list|sync`.
  Mirrored into the DB with an entry hash. A change or removal marks the project's claims STALE
  and flags the variants that use them; nothing is deleted (decision 004).
- **Repo fetch** (`profile/github.py`): unauthenticated REST + raw files pinned to the commit SHA,
  ETag re-syncs, a fixed selection rule, a cache with manifest, metrics digests for large results
  JSON, and a static pytest counter (decision 005). The `gh` CLI is never used.
- **Resume** (`profile/resume_tex.py`, `profile/variants.py`): a deterministic parser with line
  numbers, a reorder-only check for derived variants, Tectonic compile into
  `data/candidate/compiled/<id>/`, and page count + text comparison with the owner's PDF (pypdf).
- **Claim ledger** (`profile/claims.py`, `validator.py`, `wording.py`, `conflicts.py`): the full
  `claim_extract` contract (replaces the Phase 0 placeholder) and the truth validator, the CLAIM
  state machine, owner actions, the self-attested group confirm, coverage, the evidence query,
  and conflict detection with resolution notes (decision 006).
- **Caveat claims** (owner decision, 2026-12-07; SPEC §4.1): table `claim_caveats` links a
  confirmed limitation claim to the result claims it qualifies. Marked by the owner (`ia profile
  caveat`, audited); shown in review, the claims API, the evidence output and the Profile page.
  Phase 3's email validator enforces the rules (SPEC §4.3).
- **Retagging** (`ia profile retag`): adds skill tags to PROPOSED claims after new aliases, only
  when quote and text both mention the skill (decision 006).
- **DB**: migrations `0002` (projects, evidence_sources, claims, claim_skills, resume_variants,
  resume_versions, variant_bullets, bullet_claims, conflicts) and `0003` (claim_caveats).
- **CLI**: `ia project …`, `ia resume ingest|compile|check`,
  `ia profile extract|review|confirm|reject|edit|coverage|conflicts|conflict-add|conflict-resolve|evidence|retag|caveat`.
- **API**: `GET /profile/claims|evidence?skill=|conflicts|variants|projects`;
  `POST /profile/claims/{id}/confirm|reject|caveat|caveat/remove`, `PATCH /profile/claims/{id}`,
  `POST /profile/claims/confirm-group` (owner actions: JSON only + allowed Origin).
- **Dashboard**: a Profile page (TanStack Query) with projects, conflicts and their notes, per-variant
  coverage, and claims grouped by project with confirm, edit and reject, and caveat badges.
- **Resume files**: moved to `data/candidate/resumes/ml_genai.{tex,pdf}` (the `.tex` had a hidden
  `.txt`). `data/Resumes/` is now empty and was left in place.

## Patterns introduced (3–5 sentences each)

**Source-pinned claims.** Each claim stores the exact quote and a `source_ref` naming an
immutable version: `github:<repo>@<sha>:<path>` or `resume:<file>@<content-hash>:L<line>`. If
the repo or the project entry changes, the reference no longer describes the current version, so
the claim goes STALE instead of being edited in place. This lets every sentence in a future
email be traced to a fixed piece of text.

**Proposal/confirmation split.** AI output can only *propose*: the batch schema has no status
field, and the validator rejects unknown keys. Confirmation is a separate owner action that the
state machine records with `actor=owner`. This is the same "untrusted producer, trusted gate"
idea as the batch import from Phase 0, applied to facts.

**Conditional requests (ETags).** GitHub returns an `ETag` per response. Sending it back as
`If-None-Match` gets a `304 Not Modified` that costs no rate-limit quota, so syncing an unchanged
repo is free and fast. The cached body is reused in that case.

**Reorder-only diff.** Instead of a text diff, the derived variant is checked as a multiset of
the parent's lines: each content line (compared after stripping LaTeX) must come from the parent,
structural lines may repeat, and only listed lines may be new. Moving a `\\` is markup and
allowed; changing one word is new content and fails.

**Caveat links.** A limitation is stored as its own confirmed claim, plus links to the results it
qualifies, instead of a flag on the result. That keeps the limitation quotable and sourced like
any fact, lets one caveat cover several results (30/40, 17/20, 13/20, 29-of-30), and lets a later
check ask "does this email cite a result that has a caveat?" with one query. Links can't chain
and the caveat must already be confirmed, so the graph stays one level deep and owner-approved.

## Acceptance checklist and evidence

| # | Item | Result |
|---|---|---|
| 1 | Every bullet in every variant has ≥1 claim with a line reference | Done: 28/28 OK in both variants |
| 2 | Debugger v1 metrics historical; in-progress worded as in progress | Done, tightened: owner moved v1 metrics to **blocked** (tests + conflict entries) |
| 3 | Conflicts listed, not auto-resolved | Done |
| 4 | All variants compile; mismatches with the owner's PDF reported | Done |
| 5 | `GET /profile/evidence?skill=transformers` → confirmed claims + sources only | Done: 2 confirmed claims with sources (real data) |
| 6 | Projects add/list/sync; change/removal → STALE + flags | Done |
| 7 | Repo fetch pinned to SHA, selective, cached | Done |
| 8 | Status-based wording rules enforced | Done |
| 9 | `backend_sde` reorder-only, 1 page | Done |
| 10 | Claims reviewed and confirmed by the owner | Done: 58/58 CONFIRMED by owner (audit), caveat marked; 1 follow-up open |

### 1. Coverage
```
$ uv run ia profile coverage --variant ml_genai
L94  subheading OK  C-PROFILE-001(C) C-PROFILE-002(C)
L147 bullet     OK  C-AGENTIC-DEBUGGER-002(C) C-AGENTIC-DEBUGGER-003(C) C-AGENTIC-DEBUGGER-004(C) …
L155 bullet     OK  C-AGENTIC-DEBUGGER-021(C) C-AGENTIC-DEBUGGER-022(C) C-AGENTIC-DEBUGGER-023(C) …
L168 bullet     OK  C-FACT-VERIFICATION-004(C) C-FACT-VERIFICATION-005(C)
L170 bullet     OK  C-FACT-VERIFICATION-005(C) C-FACT-VERIFICATION-007(C)
…
ml_genai: 28/28 lines OK, 0 unmapped, 0 with unbacked numbers
$ uv run ia profile coverage --variant backend_sde
backend_sde: 28/28 lines OK, 0 unmapped, 0 with unbacked numbers
```
`(C)` = CONFIRMED. Every number on every line (30/40, 75, 85, 65, 128, 8k, 121, 1.5B, 485, 0.49,
0.62, 0.23, ranks, percentages, years) sits in a confirmed claim backing that line.
`backend_sde` is covered by the same claims via bullet text hashes (reorder-only).
28 claim-bearing lines per variant: 4 subheadings, 2 project headings, 12 bullets, 4 achievement,
4 skill and 2 extracurricular lines. The headline is a label and is not counted. A line is OK only
with ≥1 CONFIRMED claim **and** every number on it inside a confirmed claim. The coverage logic is
tested in `tests/test_ledger.py::test_import_creates_proposed_claims_and_only_owner_confirms`
(UNMAPPED → NUMBERS_UNBACKED `['42']` → OK).

### 2. Historical metrics and in-progress wording
```
$ uv run pytest -q tests/test_claim_validator.py
19 passed
```
Covered cases: a historical 88.89% claim without the qualifier is rejected (accepted only as
`historical`), blocked 31/40 is rejected even as historical, and an in-progress claim needs
qualifier `in_progress` and the words "in progress" ("Completed …" fails). No in-progress project
exists yet; the inference platform will be added with `ia project add` (demo in item 6).

Owner decision (2026-12-07): the v1 numbers are now **blocked**, not historical, so they are
rejected everywhere, including as `historical`:
```
config/projects.yaml (agentic-debugger)
  historical_metrics: []
  blocked_metrics: ["31/40", "14/20", "88.89%", "0.04", "0.66"]
```
The debugger batch was re-queued with this list (B20261206-008 cancelled → B20261206-011, whose
task carries the new list). None of the five numbers appears in any of the 58 claims or quotes.
If 0.04 or 0.66 ever show up in a synced repo, the detector opens a conflict for manual resolution
(owner chose no automatic resolution).

### 3. Conflicts
```
$ uv run ia profile conflicts
agentic-debugger:blocked_metric:88.89%               resolved   blocked_metric   (owner: "Present in repo as v1 historical result; blocked — never usable in claims, resume, or emails.")
agentic-debugger:historical_metric:88.89%            resolved   historical_metric (owner: stays historical/blocked; superseded by the blocked entry)
fact-verification:wording:structural-reranking       resolved   wording          (owner edited resume: "cross-encoder reranking")
research-internship-ddpm:wording:conditional-neglect resolved   wording          (owner edited resume: "addressing conditional neglect")
agentic-debugger:blocked_metric:14/20                resolved   blocked_metric   (owner note: exit-code-only column)
agentic-debugger:blocked_metric:31/40                resolved   blocked_metric   (owner note: exit-code-only column)
agentic-debugger:source:128MB                        resolved   source_check     (owner note: README mem_limit="128m", "a 128MB memory ceiling")
agentic-debugger:source:485-tests                    resolved   source_check     (static count = 485, see item 7)
fact-verification:attribution:f1                     resolved   attribution      (owner note: polarity-aware = signal accumulation; README ~0.49 approx.)
agentic-debugger:resume_number:75                    withdrawn  number_mismatch  (detector bug: 75 vs README 75.0; fixed, kept with reason)
```
Resolution notes are your words from chat, recorded as owner actions. They are shown in review
(CLI and Profile page) and stay listed.

### 4. Compile and comparison
```
$ uv run ia resume compile
ml_genai: compile OK, pages 1, pdf ...\data\candidate\compiled\ml_genai\ml_genai.pdf
  owner PDF pages 1, word similarity 1.0 (496 vs 496 words)
backend_sde: compile OK, pages 1, pdf ...\data\candidate\compiled\backend_sde\backend_sde.pdf
```
The reference PDF is now the post-edit compile (owner decision; the original is kept as
`data/candidate/resumes/ml_genai.pre-edit.pdf`). Against the original, similarity was 0.993
before the wording edits (icon glyphs only: XeTeX gives the FontAwesome icons no copy-paste text)
and 0.9889 after them. Remaining log warnings: two 0.56 pt overfull boxes
(same as before) and the missing FontAwesome ToUnicode maps. The compile-only fix to
`ml_genai.tex` (CRLF kept, no content change):
```diff
-\input{glyphtounicode}
+\ifdefined\pdfgentounicode
+  \input{glyphtounicode}
+\fi
 ...
-\pdfgentounicode=1
+\ifdefined\pdfgentounicode
+  \pdfgentounicode=1
+\fi
```
Owner-approved wording edits (2026-12-07; CRLF kept; `backend_sde` inherits both):
```diff
-... requested energy and parking duration while mitigating conditional neglect.}
+... requested energy and parking duration while addressing conditional neglect.}
-... \textbf{FAISS} dense retrieval followed by structural reranking; ablation studies ...
+... \textbf{FAISS} dense retrieval followed by cross-encoder reranking; ablation studies ...
```

### 5. Evidence endpoint
Real data, API restarted on the new code (`/health`: db_revision 0003 = head):
```
$ curl "http://127.0.0.1:8000/profile/evidence?skill=transformers"     (fields abridged)
C-PROFILE-011                  skill       is_caveat=False caveats=[]  resume:ml_genai.tex@be08c1718788:L197
C-RESEARCH-INTERNSHIP-DDPM-006 experience  is_caveat=False caveats=[]  resume:ml_genai.tex@be08c1718788:L131
$ curl "http://127.0.0.1:8000/profile/evidence?skill=c%2B%2B"
6 items, including C-AGENTIC-DEBUGGER-006 metric caveats=['C-AGENTIC-DEBUGGER-010']
```
Every item is CONFIRMED and carries `source_ref` + `source_quote`. The DDPM claim is there
because of the "transformer" alias + retag. Before review the same call returned `[]`. Test
`test_api_evidence_returns_confirmed_only_and_guards_owner_actions`: PROPOSED → `[]`; after
confirm → only that claim, with `source_ref …:L24` and its quote; form POST → 415; foreign Origin
→ 403.

### 6. Projects add/list/change/remove (scratch copy via `IA_HOME`, real files untouched)
```
$ ia project add --id sla-inference-platform ... --status in_progress
{'added': ['sla-inference-platform'], ...}       # appended block; file header comment kept
$ (status in_progress -> paused); ia project list
DB mirror: {'changed': ['sla-inference-platform']}
$ (entry removed); ia project list
DB mirror: {'removed': ['sla-inference-platform']}
audit: ('owner','project_add',…), ('owner','project_change',…,'{"fields": ["status"]}'), ('owner','project_remove',…)
projects rows kept: … ('sla-inference-platform', 'paused', removed=1)
```
STALE and flags on real claims: `tests/test_projects.py::test_change_marks_claims_stale_and_flags_variants_never_deletes`
(the claim goes STALE with its reason, the variant is flagged, the claim count is unchanged).

### 7. Repo fetch
```
$ uv run ia project sync agentic-debugger --reselect
harshalraj27/self-improving-agentic-debugger @ a31dcfdb05381600c1ba46d361c0ef7390d1c627 (2026-12-05T18:10:11Z)
  API calls: 3 (counted by GitHub: 0)  unchanged since last sync: True  downloaded: 0  reused from cache: 39
  tree files: 189  selected: 39  skipped: 150
$ uv run ia project sync fact-verification --reselect
harshalraj27/Decomposed-Evidence-Consolidation-Adversarial-Fact-Checking @ adab5ac3f4ba0e9746a6dc9cc51875c3f3792075
  API calls: 3 (counted by GitHub: 0)  ...  downloaded: 0  reused from cache: 25
  tree files: 135  selected: 25  skipped: 110
```
The first fetch made 3 counted calls per repo and downloaded 42 / 25 files. Its selection was
later tightened: fixture code is now skipped. Each skip reason is listed in `manifest.json`
(datasets, `.jsonl`, images, `fixtures/`, oversized files, "not selected"). The three FV results
JSONs (0.6–1.7 MB) have metrics digests.

**485 tests.** Counted statically at `a31dcfd`:
```
$ uv run ia project count-tests agentic-debugger --size VALIDATED=11 --size REGRESSION=7 --size NAMES=40 --basis "..."
test files 22, test functions 214, static count (parametrize expanded) 485, unresolved 0,
sizes used {'VALIDATED': 11, 'WRONG': 24, 'REGRESSION': 7, 'NAMES': 40}
```
- `WRONG` (24) is a literal dict in the test file.
- `VALIDATED`/`REGRESSION` (11/7) are category counts in `tests/fixtures/v2/validation/v2/manifest.json`.
- `NAMES` (40) is the benchmark count in `data/validation/v3/manifest.json`.

Both manifests were fetched at the same SHA with `ia project fetch-file`. The result is
**exactly 485**, so no "~485" change is proposed. Caveat: this is an AST count, not a pytest
collection (the repo was not run).

Tests: `tests/test_github.py`, 5 passed. They cover the selection rule, SHA-pinned raw URLs, a
second sync with 0 downloads and 0 counted calls, the 403 rate-limit message naming
GITHUB_TOKEN, `GH_TOKEN` ignored with no subprocess, and the parametrize counter.

### 8. Wording rules
`tests/test_claim_validator.py` (19 passed) covers ended/paused × "Ongoing…/Completed…/Building…"
(all rejected) and in-progress rules. `wording.check` is also applied to owner edits.

### 9. `backend_sde`
```
$ uv run ia resume check
ml_genai: pages 1, owner PDF pages 1, text similarity to owner PDF 1.0
backend_sde: pages 1
  reorder-only vs ml_genai: PASS
    allowed new line L80: \small \textbf{Software Engineering | Backend Systems | Machine Learning} \\ \vspace{1pt}
    markup-only change L197: \textbf{Backend \& Systems:} FastAPI, Docker, Git, GitHub Actions, Linux, Uvicorn, pytest\\
    markup-only change L199: \textbf{LLM Frameworks:} Llama-3, Qwen2.5, llama.cpp, Ollama, ChromaDB}
    not carried over from parent: Machine Learning | Generative AI | Optimization
```
Order (owner decision, 2026-12-07): Education → Projects (Agentic Code Debugger, then
Retrieval-Augmented Fact Verification, under one "Projects" heading) → Research Experience →
Achievements → Technical Skills (Languages, Backend & Systems, Machine Learning, LLM Frameworks)
→ Extracurriculars. Same 215 lines as the parent; the Research block moves after Projects. Both
wording edits are inherited (checked in the compiled PDF text).

### 10. Owner review
Batches processed in Claude Code against the edited resume (`ml_genai.tex@be08c1718788`); each
validated with 0 errors before writing and imported VALID (`uv run ia batch import <id>`):

| Batch | Scope | Sources | Lines | Claims |
|---|---|---|---|---|
| B20261206-007 | profile (education, achievements, skills, extracurriculars) | resume | 13 | 15 |
| B20261206-009 | fact-verification | resume + 7 repo files (Readme, results digests, configs) | 5 | 10 |
| B20261206-010 | research-internship-ddpm | resume only (self-attested, no results) | 4 | 8 |
| B20261206-011 | agentic-debugger | resume + 7 repo files (README, configs, computed test count) | 6 | 25 |

Cancelled (files and rows kept): -003 to -006 (embedded the pre-edit resume) and -008 (embedded
the old historical-metrics list). Re-queuing an identical task is refused.

Review and audit trail (`data/ia.db`, `audit_log`):
```
claude_batch  claim_propose        58
system        claim_retag           4   (transformer/diffusion aliases; quote AND text rule)
owner         transition → CONFIRMED 58   (19:49–20:04 UTC; one per claim, incl. a group confirm)
owner         claim_confirm_group   1
owner         claim_caveat_add      1   C-AGENTIC-DEBUGGER-010 → -004, -005, -006, -009
non-owner transitions to CONFIRMED: 0
$ GET /profile/claims  → Counter({'CONFIRMED': 58})
```
Caveat (owner decision): C-AGENTIC-DEBUGGER-010 ("results are not comparable with published
HumanEvalFix scores…") is a caveat on the 30/40 (-004), Python 17/20 (-005), C++ 13/20 (-006) and
"29 of 30 from the first patch" (-009) claims. Rules for Phase 3 are in SPEC §4.1/§4.3: never cited
alone; an email citing these results must not compare them to published scores or other models.

**Open owner follow-up:** you asked to mark the memory limitation (CLI/API read but never write
memory) as a caveat on "only verified fixes are stored". Both halves are one claim,
C-AGENTIC-DEBUGGER-017, and a claim can't be a caveat on itself. Splitting it needs your edit of
-017 (which sends it back to PROPOSED) plus a new claim for the limitation (claims are only
created by a batch). Not done.

Screenshots (gitignored, they show personal claims): `data/phase1_evidence/profile_caveat_badge.jpg`
(the amber "caveat for …" badge on -010) and `data/phase1_evidence/profile_results_with_caveats.jpg`
(-004/-005/-006 showing "caveats: C-AGENTIC-DEBUGGER-010").

### Tests overall
```
$ uv run pytest -q
91 passed, 1 deselected
$ uv run ruff check . ; uv run ruff format --check .
All checks passed! / 53 files already formatted
$ npx tsc --noEmit ; npm run lint            (frontend, after npm run gen:api)
no errors
```
Phase 0 had 45; Phase 1 adds 46 (incl. retag ×2 and caveats ×2; the health test now expects head 0003).

## Limitations

- **Caveat rules are stored, not enforced yet.** Nothing sends email in Phase 1; the checks that
  use the links (never cite a caveat alone, no comparison language) are Phase 3 (SPEC §4.3). The
  comparison check will be a phrase/model-name list, so it is lexical, not semantic.
- **Caveat links are not re-checked on later changes.** If a linked claim is edited (back to
  PROPOSED), goes STALE or is rejected, the link stays; Phase 3 should ignore links to claims that
  aren't CONFIRMED.
- **Marking caveats is CLI/API only.** The Profile page shows them but has no control to add one.
- **No command removes a single skill tag.** Retag only adds; a wrong tag is fixed by rejecting
  the claim. The weakest tag today is python/c++ on the benchmark-composition claim
  (C-AGENTIC-DEBUGGER-008).
- **The test count is static, not a pytest run.** Fixture-driven params are only sized when
  supplied.
- **Number matching is token-based.** "8k" counts as 8, and model names like "Qwen2.5" are
  ignored on purpose.
- **Conflict detection is narrow.** `number_mismatch` only checks that a resume number appears
  somewhere in the synced repo sources, not in the same context. Attribution and wording issues
  are found by review and recorded as owner-raised conflicts.
- **The Profile page has no automated frontend tests** (deferred, as agreed in Phase 0). It was
  checked in the browser: loads, shows projects, conflicts and coverage.
- **The batch id date is UTC**, so batches made after midnight IST are still dated 2026-12-06.

## Decisions

- `docs/decisions/004-projects-yaml.md`: the YAML is the source of truth, hash-based
  STALE, `notes` excluded from the hash, `blocked_metrics` added next to `historical_metrics`.
- `docs/decisions/005-github-pinning-and-cache.md`: REST + raw pinned to the SHA, ETags,
  selection rule, digests, `fetch-file`, no `gh`.
- `docs/decisions/006-claim-validator-and-wording.md`: validator rules, coverage definition,
  conflicts with `withdrawn`, the owner-action API guard, retagging.
- `docs/decisions/007-caveat-claims.md`: caveats as links between claims (not a qualifier).
- Smaller choices:
  - `GITHUB_TOKEN` was added to `.env.example` as an empty optional placeholder.
  - `data/Resumes/` (now empty) was left in place.
  - Claim ids look like `C-<PROJECT>-NNN` / `C-PROFILE-NNN`.
  - The headline is a label and needs no claim.
