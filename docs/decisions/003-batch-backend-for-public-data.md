# 003 — `jd_extract` may also run as a Claude Code batch

**Context.** Phase 0 needs a batch round-trip, but the batch task types in the spec
(`claim_extract`, `email_compose`) are PERSONAL and can't be exercised before Phase 1 data exists.

**Choice.** The data-class table allows `claude_code_batch` for PUBLIC_JD as well:

| Data class | Allowed backends |
|---|---|
| PUBLIC_JD | free_api, rules, claude_code_batch |
| PERSONAL | claude_code_batch, rules |

`jd_extract`'s default plan is still free_api → rules; batch is only used when exported
explicitly (`ia batch export`). A valid batch row is written to the same AI cache, so the next
`run_task` for that JD is a cache hit with backend `claude_code_batch`.

**Why.** Claude Code is the owner's own Pro plan, so it may see any data class. This only widens
where public data may go, never where personal data may go; the PERSONAL row is unchanged and
unit-tested (`tests/test_router_guard.py`).

**Batch import trust.** Import validates each row against the input copy stored in `batch_items`
at export time, not against `tasks.jsonl` on disk, so editing the task file can't change what a
row is checked against.
