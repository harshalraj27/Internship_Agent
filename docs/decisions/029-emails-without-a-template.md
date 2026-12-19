# 029: First emails without a template

**Context.** The owner found the emails generic (2026-12-19). Measured on the last 22 first emails
sent: 21 have the same second sentence ("I'm a B.Tech student at IIT Roorkee, India."), 22 say
"The code is here", 22 share one availability sentence, 20 open with "I read" / "I saw" /
"Your YC page", and 19 quote "30 of 40". Causes:

- The writing guide gave one shape and literal example sentences; each was copied every time.
- A batch could not see earlier emails, so nothing showed the repetition. `style.py` looked at one
  email at a time.
- "Tied to something quoted from the company's pages" was satisfied by the tagline, and nothing
  asked for a link between that line and the owner's work.
- The newest three pages were given. For a company with more than three, the YC page (launch
  posts) was dropped in favour of pages like `/contact-sales`.

**Choice.**
- Prompt `email-v6`: pick one concrete detail that would not fit a competitor, then the closest
  claims, then say how they connect. With no real connection, write a shorter plain email.
- Each task carries `recent_emails`, the text of the last 10 emails of the same type.
- New style warnings, against those same 10: the opening two words, or a nearly identical sentence
  (word similarity >= 0.85, 6+ words), already used in 3 of them. Like the other style warnings
  (024) they cause one rewrite and never block.
- Engineering/blog pages first, then the YC page, then the newest.
- Claimed familiarity ("been following", "big fan", "I tried your") and filler ("impressed by",
  "innovative", "stood out to me") are banned phrases.
- Claims, quotes, numbers, caveats, the required availability claim and approvals are unchanged.

**Limits.** The validator checks numbers, skill names, quotes and project status. It cannot see an
invented detail with none of these: while testing, "my agent started as scripts" passed. The
prompt forbids it, but the owner still has to read each draft for it. Whether these emails get more
replies is unknown.
