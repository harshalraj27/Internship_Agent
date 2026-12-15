# 020 - Fit-first discovery, deeper contact search, "Needs a contact" (owner, 2026-12-10)

**Context.** Speculative targets need no posting, but hiring status was a gate twice: the YC pool
came only from hiring.json, and an HN post became a company only if it was India/remote AND
mentioned interns or new grads. Contacts, not companies, were the bottleneck.

**Choice.**
- YC pool: all.json, weekly. isHiring only adds `hiring_points` (2). HN: every post with a
  "Company | ..." header counts; the same 2 points.
- Order: fit (target domain, then matched skills up to 3, so a large company's long job ads do not
  win), then the best contact's priority, then
  the hiring-signal score. Page fetching and contact search use the same order.
- Contact search (`contact_sources.py`) for the 20 best-fit companies without an address: YC page
  data, contact/about/team pages, linked GitHub profiles and the org's README, SECURITY.md and
  CONTRIBUTING.md, founders' personal sites. Verbatim and own-domain only; LinkedIn/X never fetched.
  Addresses on another domain (a founder's personal one) are shown to the owner, not used.
- "Needs a contact": top 5 on Today and in the owner email. With no batch the list is emailed
  alone, and only when it differs from the previous run's.

**Cutoff.** `fit_threshold` (55) is on the hiring-signal score, which counts India presence, so it
blocked good-fit companies. Owner, 2026-12-10: it no longer applies to companies in a target
domain (skill gate and usable contact still do); it stays for "other" and unclassified ones.