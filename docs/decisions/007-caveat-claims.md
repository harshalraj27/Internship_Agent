# 007 — Caveat claims are links between claims, not a qualifier

**Context.** The owner confirmed C-AGENTIC-DEBUGGER-010 ("results are not comparable with
published HumanEvalFix scores…") but wants it treated as a limitation, never a selling point:
never cited alone in an email, and an email citing the 30/40 result must not compare it to
published scores or other models (SPEC §4.1, §4.3; enforced in Phase 3).

**Options.** (a) A new qualifier value `caveat`: no migration (the column is free text), but a
claim has one qualifier, so a caveat on an in-progress project couldn't be both, and it can't say
*which* results it qualifies. (b) A separate link table from the caveat to its targets.
(c) Defer storage entirely to Phase 3.

**Choice.** (b), approved by the owner. Migration `0003` adds `claim_caveats(caveat_id,
target_id)`. A claim is a caveat if it has links. `ia profile caveat <id> --on <target>…`
(`--remove` to unlink) is an owner action, audited. Rules: the caveat must be CONFIRMED; targets
exist, aren't REJECTED and are in the same project; no self-links, no chains. Links show in
`ia profile review`, `GET /profile/claims` (`caveat_for`, `caveats`), `GET /profile/evidence`
(`is_caveat`, `caveats`) and the Profile page.

**Why.** Phase 3 needs exactly one question answered per email: "does a cited claim have a
caveat?" A link table answers it with one query, lets one limitation cover several results
(30/40, 17/20, 13/20, 29-of-30), and keeps the limitation itself an ordinary sourced claim.
