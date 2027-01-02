# 038: Choose first, then use a fixed template

**Replaced by decision 042** for companies with a stored page.

**Context.** The owner wants first emails tailored per company without looser writing rules
(2026-12-24): tailoring comes from which projects are shown, never from saying something about
the company.

**Choice.**
- `outreach/selection.py` runs when a speculative email's task is built. It matches term lists
  (`discovery.yaml compose.selection`) against stored facts: YC tags, one-liner and description,
  or the approved pages when there are none. Output: area phrase, up to two finished projects in
  order, whether to mention the current project, a rationale with quotes and sources, and a
  confidence. It is saved in the task input with the email's lines (`shape`).
- Plain code, not an AI step: the same facts give the same answer, and it needs no second batch.
- Fewer than two distinct matching terms = low confidence = the default (debugger, fact-checker,
  "backend and ML", current project wanted).
- The email is fully templated. Every line, including one approved line per project, and the
  subject are the owner's text in the config, with the claims behind it. The batch step only
  copies them. The task carries no company pages.
- The area is one of three phrases, fixed in the schema: "backend and ML", "backend and LLM
  systems", "ML systems and infrastructure".
- The validator checks that the lines and subject are exactly the task's, that the ask is in the
  first two sentences, that every cited claim is still CONFIRMED, and, for an owner's edit, that a
  changed line says nothing about the company.
- One person is greeted: the first name when a shared inbox greets several founders.
- The current-project line needs CONFIRMED claims listed under `selection.current.claims`.
  `ia profile attest --kind project --project <id>` records an owner's statement about a project
  that has no repo in the ledger. Such a claim on an in-progress project is marked in progress.
- Repetition warnings are off for these emails, because their shape repeats on purpose. This
  replaces decision 029 for speculative emails. Emails about a job, follow-ups and DMs keep the
  rules of decision 037.

**Limits.** With two finished projects the pair is always the same and only the order changes.
"About the company" is a word check (you/your, the company's name, "similar to"); an indirect claim
can pass. An inbox with no known founder is still greeted as "<Company> team". On 2026-12-24 about
three quarters of the discovered companies had too few facts and would get the default.
