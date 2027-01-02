# 043: Work authorization abroad is answered from the owner's statement

**Context.** Decision 032 never stores or fills a sensitive answer. On 2027-01-02 the owner said
they may work only in India and asked that applications be filled in accordingly.

**Choice.** `authorized_only_in_india = true` in `data/candidate/application.toml` (not in git).
For a job with a place outside India it answers two plain yes/no questions: "are you authorized to
work there?" (No) and "will you need sponsorship?" (Yes). Without the line nothing changes.

Still left to the owner: every other sensitive question, jobs in India or remote with no country,
options other than a plain Yes and No, and wordings where yes and no could be swapped ("without
sponsorship", "where you live", two questions in one). The owner checks the form and submits it.

**Also fixed.** `ia apply prepare` never read the real form (it passed no HTTP client), so the
application had only the usual questions. It reads it now, and earlier applications with only the
usual questions are read again in the next run.

**Written answers** follow the same rules as the emails: plain words, no invented feelings, and
the style check that sends an AI-sounding text back.

**Risk.** Many employers reject on these two answers. They are true, so the alternative is not to
apply.
