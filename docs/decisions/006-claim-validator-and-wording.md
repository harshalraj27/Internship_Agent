# 006 — Claim validator, status wording, and coverage

**Context.** Claims are proposed by a Claude Code batch and later feed outreach. The truth rule
(CLAUDE.md §1) has to be enforced by code, not by trusting the batch.

**Choice.** `claim_extract` output has no status field (extra keys are rejected), so a batch can
only ever create PROPOSED claims; CONFIRMED needs an owner action (audit `actor=owner`).
`ia.profile.validator` runs on every row against the trusted DB copy of the input:

1. `source_quote` is verbatim (whitespace-insensitive) in the named source; resume quotes must sit
   inside one resume line, which gives the claim its `:L<line>` reference.
2. Every number in the claim is in the quote (`75` = `75.0`; numbers glued to words such as
   `Qwen2.5` or a handle are names, not numbers).
3. Result numbers (`%`, `x/y`, `0.xx`) belong in `metric` claims, which need a repo, computed or
   evidence source. The resume alone backs education/achievement numbers (self-attested) only.
4. `blocked_metrics` never appear; `historical_metrics` only with qualifier `historical`.
5. Wording by project status (`wording.py`): in_progress → says "in progress"; paused/ended →
   past tense, never "ongoing/currently/completed", no leading -ing verb.
6. Skills are canonical names from `skills.yaml` that the quote mentions.

Owner edits go through rules 2, 4 and 5 too, and send a confirmed claim back to PROPOSED.

**Retagging after new aliases (2026-12-07).** `ia profile retag` (dry run; `--apply` writes) adds
a skill to a PROPOSED claim only when both its source quote and its text mention the skill, using
the rule-6 matcher. Requiring the text too keeps incidental mentions out (e.g. a quote containing
a ```` ```python ```` fence). It only adds, never removes, skips claims that are not PROPOSED,
and audits each change as `actor=system`. First use: "transformer" → transformers and
"diffusion" / "diffusion architecture" → diffusion models.

**Coverage.** A resume line is OK only if it has ≥1 CONFIRMED claim and every number on the line
appears in one of those confirmed claims (`NUMBERS_UNBACKED` otherwise). Bullets link to claims by
a hash of the bullet text, so the same bullet in a reordered variant keeps its claims.

**Conflicts.** Detectors (blocked/historical metric present in the repo, resume number absent
from the repo, test-count mismatch) only open conflicts; the owner resolves with a note, and
resolved ones stay listed. A detector conflict that stops reproducing is marked `withdrawn` with a
reason (e.g. the 75 vs 75.0 false positive fixed during the build), never deleted.

**Owner-action API guard.** Until the per-install token (Phase 3), mutating `/profile` routes
require `Content-Type: application/json` (forces a CORS preflight, so another site can't fire a
form POST at 127.0.0.1) and reject a foreign `Origin`.

**Why.** Each rule is a few lines of deterministic code with a test, and each failure message
says exactly what to fix, which is what the batch "fix once" loop needs.
