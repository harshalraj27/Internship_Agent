# 019 - Domain fit and stricter `ia daily` gates (owner, 2026-12-10)

**Context.** One matched skill let weak companies through (MixRank on "time series" alone), and
one queued-up address sat on a fraud-warning page. Needing two skills everywhere would also drop
good fits whose public text is short.

**Choice.**
- Skill gate: 2 matched skills; or 1 plus a target domain; or 1 plus an address that appears on
  the company's careers/jobs/join page. 0 skills never passes.
- Domain: a free-API task (`company_domain`) picks one domain from `config/scoring.yaml` and must
  quote the text it relied on; the quote and the domain name are checked. It gates, it does not
  change the score.
- Context terms gain fraud*, scam*, suspicious, phishing, impersonat*, and the address of the
  source page is checked too: the fraud wording was in Mashgin's URL, not near the address.
- contactus@/contact@/info@/hello@ are low priority (never auto-queued) unless on a careers page.

**Data sent to the free API.** New data class `PUBLIC_COMPANY`: a company's own public text only
(owner's Phase 4 rule: "free APIs only see public job/company text"). Emails, phone numbers and
known people's names are removed first; the input model refuses text that still has an email.
PERSONAL stays blocked.

**Cache and budget.** The cache key contains the exact text, so only changed text is sent again.
At most `max_per_run` requests per daily run, after job descriptions; a 429 stops that provider.

**Limits.** The first page text can be thin or marketing-heavy, and the classification is one
model's reading of it. `redact` only knows names we stored: other names on a public page stay.