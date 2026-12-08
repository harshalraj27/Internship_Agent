# 014 — One owner approval: sending each email

**Context.** On 2026-12-08 the owner asked to reduce owner approvals to one: sending each email.
Before this, three other steps waited on the owner:
- company pages proposed by Claude Code;
- size/stage proposals;
- (planned) contacts.

Speculative emails were blocked until pages were approved. The owner's rule: "Each email send
stays an explicit per-email approval. Nothing else may block the pipeline."

**Choice.**

| Item | Before | Now |
|---|---|---|
| Company page (`ia company pages-propose`) | `proposed`, owner approves | Accepted automatically if the fetch check passes (HTTP 200, HTML, company name on the page) **and** the generic-page rule passes. Otherwise stored as `generic` and never quoted. The owner can hide (`rejected`) or approve a `generic` page; a hidden page stays hidden on re-fetch. |
| Size/stage proposal | `proposed`, owner approves | Accepted when every quote is found verbatim on the fetched page, and the number or stage keyword is in its quote. The owner can reject it, or set values directly (`owner_edit`, no quote). |
| Contact | (planned: owner adds) | The owner adds contacts by form or CSV. A source note is required; there is no extra approval. |
| Claim | Owner confirms | Unchanged (Phase 1). Claims are the truth base of every email. |
| Email send | Owner approves, bound to content hash | Unchanged. This is the one gate that blocks anything. |

**Generic-page rule** (`opportunities/pages.py`, deterministic):
- The page is a home page (empty path or a locale like `/en-us`, unless the host is `blog.`,
  `tech.`, `engineering.` and similar).
- Its last path segment is a careers/jobs/pricing/contact/legal/sign-up page, or the path
  starts with `careers` or `jobs`.
- It has fewer than 120 words (JS shells and teasers have nothing to quote).

**Why this is still safe.**
- **What a speculative email may say about a company** is limited to exact quotes of stored
  page text (`company_fact` + `page_quote` + page id, SPEC §4.3). An auto-accepted page
  changes *where* quotes may come from, not the rule that they are verbatim.
- **The owner still reads every email before it is sent**, with the quoted page and URL shown
  next to the sentence.
- **Size/stage only moves a ranking.** It never appears in an email.
- **Pages already approved or rejected by the owner** keep that decision. Pages still
  `proposed` from before this decision are re-checked with `ia company pages-review`.

**Risks.**
- A page that passes the rule can still be marketing text. The validator only checks that a
  quote is verbatim, not that it is interesting; the owner sees it at send time.
- A company's own page can overstate (e.g. headcount "1,000+"). The number taken is the one
  in the quote, and the owner can edit it.
