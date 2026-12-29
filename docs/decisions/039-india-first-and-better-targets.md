# 039: India first, better targets, and open issues

**Context.** By 2026-12-28, 42 first emails had brought 2 replies and no interview; the one interview
came from a Wellfound application. At least 13 of the 42 went to on-site companies abroad, where
an internship needs a visa. The owner approved these changes that night (2026-12-29).

**Choice.**
- **Reading order** (`fit.reading_order`): company pages are read, and stored pages searched for
  addresses, India first, then remote-friendly, then abroad on-site. Same number of requests per run.
  A company without pages no longer uses up one of the run's contact searches.
- **Shared inboxes** (`contacts_auto.is_excluded`): an address made of several words is refused when
  one of them is an excluded inbox (`billing-support@`, `help-events@`). Words of up to three letters
  count only alone, because "dev" is also a first name. A few more inbox names were added to
  `excluded_locals`. Contacts already stored are checked again when a company is picked.
- **IIT founders** (`discovery/iit.py`): a rule finds "IIT Roorkee" or another IIT in stored public
  pages, only next to a founder. It keeps the quote and its URL. It orders the queue (Roorkee first,
  other IITs as a tie-break) and is never added to the score. It is separate from the owner's alumni
  tick (decision 028) and is never put into an email by itself.
- **Keka** (`opportunities/boards.py`): a careers system common in India. Only the public job list
  under `/careers`, which its robots.txt allows, and only for a portal the company's own page links to.
- **No on-site companies abroad** in the automatic email queue or the automatic contact search. The
  owner can still queue one by hand.
- **Recipient's morning** (`outreach/window.py`): an approved email waits for 08:00–12:00 where the
  company is, when that is known. It only ever waits *inside* the send window and never longer than a
  day. US west coast mornings fall outside the window, so those go in its last hour. The typed
  `ia outreach send` does not wait.
- **The research internship is not cited** in first emails (`compose.supporting.terms: []`), until the
  owner has reworded it. This replaces that part of decision 018.
- **Automatic preparation** (still off): with `[apply] abroad = false`, a shortlisted job abroad
  without a visa offer also waits for the owner. This replaces that part of decision 034, because the
  shortlist had been filled in bulk. A job whose description was never read is not prepared. An India or
  remote job that names no skills is not held back for that alone.
- **Open issues** (`ia issues`, `discovery/issues.py`): lists open, unassigned issues without a pull
  request in a target company's active public repositories, in a language the owner has a confirmed
  claim for. Newcomer labels first, then recent ones opened by a maintainer. Read-only: it posts
  nothing and stores nothing. The organisation must be the company's own (by name, or its profile links
  to the company's site).

**Why not.** Putting "IIT founder" into the score would hide weak skill matches. Searching LinkedIn for
alumni is not allowed (rule 8). Keka portals are not guessed, because a wrong one shows another
company's jobs.

**Limits.**
- An IIT mention is found only on pages already read. A page naming two people can credit the wrong one,
  which is why the quote is shown.
- Newer Keka pages don't show their portal ID, so they stay unread. Companies probed before this change
  are not probed again for Keka.
- A company's place comes from its listed locations. "Remote" alone gives no time zone, so no wait.
- The issue finder skips an issue if its author, or a comment from the last 90 days, says they are
  fixing it. It goes by common phrases, so read the comments yourself before starting.
- Without `GITHUB_TOKEN`, GitHub allows 60 requests an hour and 10 searches a minute: about 20 companies
  an hour.
- Whether any of this brings more replies is unknown until emails go out.
