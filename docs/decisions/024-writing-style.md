# 024: Emails that sound like a student

**Context.** The owner found composed emails too AI-sounding (2026-12-12).

**Choice.**
- `config/writing_style.md` and `config/style_examples/*.md` go into every composition batch's
  INSTRUCTIONS.md. The examples are messages the owner really sent, so the folder is gitignored
  (contact names). They are for voice only: facts still come from the task, and where an example
  breaks a rule, the rule wins. The first three DMs marked sent with `dm-sent` are added
  automatically; DMs recorded through "X founders" have no stored text, so they are not.
- Banned phrases stay hard errors (the company's own name is exempt). Everything else in
  `outreach/style.py` is a warning, computed from the draft each time and never stored.
- A first draft with warnings is returned as `style: ...` for one rewrite in the same batch. If
  the rewrite still has warnings, it goes on and the owner sees them. If it breaks a truth rule,
  the first version is kept. A row that fails validation gets its style warnings in the same
  round, so it is never sent back twice.
- The subject pattern is now a suggestion. Claim, number, quote and caveat rules are unchanged.

**Limits.** The warnings are regexes. "list of three" can misfire, and a stiff email can pass all
of them: 4 of the 9 emails sent on 2026-12-11 trip a warning. The guide and examples matter more
than the checks. "Uniform" means every non-link sentence is within 3 words of every other.
