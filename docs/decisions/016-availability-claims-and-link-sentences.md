# 016 — Availability claims and `link` sentences

**Context.** On 2026-12-09 the owner wanted the first Lab0 email to say "Summer 2027, Bengaluru
or remote" and to link the debugger repo. Both failed the validator: no confirmed claim states
availability, and every URL in a sentence was rejected. The owner chose an override for that one
email and asked for a structural fix for future emails.

**Choices (owner-specified).**

1. **Claim kind `availability`** — an owner statement, not something on the resume or in a repo.
   `ia profile attest "<text>"` stores the text verbatim in
   `data/candidate/statements/availability-<hash>.txt`, registers it as an `owner_statement`
   evidence source (`owner:availability@<hash>`), and creates a PROPOSED claim
   (`C-PROFILE-NNN`, audited as `claim_attest`). The owner confirms it with
   `ia profile confirm <id>`; only then can emails cite it. Same statement twice = same claim.
   Wording checks treat it like education/achievement (no project tense rules).
2. **Sentence kind `link`** — at most one per email. It contains exactly one URL, which must be
   exactly `https://github.com/<owner>/<repo>` for the `repo` of a cited claim's project in
   `projects.yaml`; all cited claims must come from that one project. The rest of the sentence
   (URL removed) follows the `candidate_fact` rules. Every other URL anywhere is still rejected.
   Composition inputs carry each claim's `repo_url`; inputs exported before this change get it
   filled from the projects table when an owner edit is re-validated (trusted data).
   Prompt version bumped to `email-v2`. The next phase's `x_dm` kind reuses this rule.

**Why safe.** The link can only point at the owner's own repo for a project the sentence is
actually about; no free-form URLs. Availability is still owner-confirmed like every other claim.

**Risk.** A private repo would give the recipient a 404; check the repo is public before citing.

**Update (owner, 2026-12-09).** Up to **two** `link` sentences per email (`validate.MAX_LINKS`), each to a
different repo, so one email can link both the debugger and the fact-verification repos. Each
link still follows every rule above. Prompt version `email-v3`. The daily send cap was raised from
5 to 10 in the owner's `config/settings.toml` (gitignored; the default stays 5).
