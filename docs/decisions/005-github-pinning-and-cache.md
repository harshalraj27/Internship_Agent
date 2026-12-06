# 005 — Repo evidence: unauthenticated REST + raw files pinned to the commit SHA

**Context.** Claims about projects must cite the repo at a fixed version. The owner asked for no
`gh` CLI login and no paid service; unauthenticated GitHub allows 60 API requests/hour.

**Options.** (a) `git clone` each repo. (b) `gh api` with the owner's login. (c) REST for
metadata + tree, `raw.githubusercontent.com/<owner>/<repo>/<sha>/<path>` for contents.

**Choice.** (c). Three API calls per sync (repo → default branch, branch → commit SHA,
recursive tree at that SHA). Contents come from raw URLs at the SHA, which don't use API quota.
Every request after the first sends `If-None-Match`; GitHub answers 304 without counting it, so
re-syncing an unchanged repo costs 0 quota (observed: "API calls: 3 (counted by GitHub: 0)").
Files are cached under `data/repos/<owner>__<name>/<sha>/files/` with `manifest.json` listing
what was selected and what was skipped, with reasons. Claim `source_ref`s look like
`github:<owner>/<name>@<sha>:<path>`. If the branch moves to a new SHA, the project's claims go
STALE (they cited the old version).

Selection is a fixed rule, not AI: READMEs/docs, results/eval files, configs, `test_*.py`, and up
to 25 "key" source files by name; datasets, weights, images, archives, `.jsonl`, `fixtures/`,
anything over 2 MB are skipped. JSON results over 200 KB get a deterministic "metrics digest"
(`json.path = number`) so a batch task never carries a 1.6 MB file. Extra files (e.g. a data
manifest needed to size parametrized tests) are fetched explicitly with `ia project fetch-file`.

Auth: `GITHUB_TOKEN` from `.env` if the owner adds one (fine-grained, read-only); `GH_TOKEN` and
the `gh` login are never read (tested).

**Why.** Reproducible citations, zero cost, tiny quota use, and no local clones of the owner's
repositories (CLAUDE.md: don't reuse or modify the Debugger repo).
