# 017 — Superseding claims; edits validate against the ledger as it is now

**Context.** 2026-12-09: the owner replaced the availability claim (C-PROFILE-016) while four
emails were READY. The old rule re-validated owner edits against the claims frozen into the batch
task at export, so a STALE claim stayed citable and a newly confirmed one was "not in this task".

**Choices.**
1. `ia profile attest "<text>" --supersedes <id>`: the new claim records `supersedes`, the old
   one goes STALE with `stale_reason = "superseded by <new>"` (kept, never deleted). Only a
   PROPOSED/CONFIRMED claim of the same kind can be superseded.
2. `compose.trusted_input` rebuilds the claim list from the ledger (CONFIRMED, non-historical)
   at validation time. The JD and company pages stay exactly as exported.
3. A draft that cites any claim no longer CONFIRMED is skipped by `ia outreach drafts` and
   refused by send, even if it validated earlier.

**Why.** The claim ledger is the source of truth for what may be said; the batch snapshot was
only a convenience for Claude Code. Risk: an edit can now fail on a claim that was fine at
export (correct behaviour; the error names the claim).