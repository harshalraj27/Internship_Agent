# Test fixtures (real, owner-approved)

| File | Source | Fetched | Approved |
|---|---|---|---|
| `jd_public_001.txt` | Greenhouse public board API, `mongodb` job 8209134, "2027 - Software Engineering Intern, AMER" | 2026-12-06 | owner, 2026-12-06 |
| `jd_public_002.txt` | Greenhouse public board API, `cloudflare` job 8245197, "Software Engineer Intern (2027)" (Lisbon) | 2026-12-06 | owner, 2026-12-06 |

Converted from the API's HTML `content` to plain text (tags stripped, entities decoded, UTF-8, LF).
The first four lines (Title / Location / URL / Updated) come from the API's metadata fields.
These are public postings; they contain nothing about the owner.

## `board_titles.tsv`

553 job titles (title only, no descriptions) from the public Greenhouse, Lever and Ashby board
APIs of the 32 companies scanned on 2026-12-07: every intern title plus full-time titles near
the classifier's exclusion boundaries (sales/solutions/forward-deployed/customer engineers,
team words like tax/marketing, "AI" titles). Each row's expected family was reviewed by hand.
Titles are public and contain nothing about the owner.

## `phase4/` (owner-approved 2026-12-10)

Layouts of real public pages fetched 2026-12-09. Names, bios and the inbox local part are
placeholders; phone numbers and street addresses are removed; domains are kept.

- `yc_founders_block.txt`: the founders block of a YC company page (SureBright).
- `site_footer_inbox.txt`: a company home-page footer with a shared inbox (IMT Care).
