# 032: Ask for any opportunity, not only an internship

**Context.** First emails and follow-ups asked whether the company takes interns. The owner wants
the ask open to any kind of work (2026-12-24).

**Choice.**
- Prompt `email-v7` and `writing_style.md`: the ask is "Are there any opportunities for me to work
  with your team?". No season, duration or list of options. `referral` and `application` emails
  stay about their job.
- First emails state the owner's area in one phrase and that they are currently enrolled at IIT
  Roorkee. `required_claims` is now the education claim (C-PROFILE-001). It was the availability
  claim (C-PROFILE-017), whose text is about a summer internship.
- No confirmed claim says the owner is available for full-time or part-time work, so emails ask
  the open question and never state that availability.
- This replaces part of decision 029: a company detail is now optional, and an email never says
  that the owner's work matches the company's. Hedges about the answer are out; the common ones
  are banned phrases.
- The repetition warning skips the ask, which is meant to be the same each time.
- The tracker shows "Open / any" as the role when there is no job posting. It is computed, not
  stored, so older rows show it too.

**Limits.** The validator does not check that the ask or the area phrase is present. The files in
`style_examples/` are emails the owner really sent and still ask about internships; the guide says
not to copy that part. Batches exported before this change carry the old instructions.
