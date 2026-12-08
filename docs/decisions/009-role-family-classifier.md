# 009 — Title role-family classifier: hard exclusions, role-noun gate, soft exclusions

**Context.** Board titles decide which postings become opportunities and which full-time roles
count as hiring signals. The owner asked to exclude sales, account, customer success,
solutions, customer-facing architects, recruiting, HR and marketing, and to test the
classifier on real titles.

**Options.** (a) One exclusion list checked against the whole title. (b) An AI classifier.
(c) Ordered regex rules that tell the *role* apart from the *team*.

**What failed first.** Option (a), run against 5,910 real titles from 32 boards, mislabelled
team words as roles. "Software Engineer, Stripe Tax", "Data Scientist, Marketing" and
"Software Engineer, Backend, Accounting" were excluded. Bare "AI" also pulled
"AI Success Manager" and "AI Deployment Strategist" into ML.

**Choice.** (c), deterministic, in `opportunities/roles.py`:
1. **Hard exclusions**: the role itself is not engineering. This covers sales, solutions,
   forward-deployed, customer, support, partner and account engineers; customer-facing
   architects; success managers; developer advocates and GTM roles; PM, designer, UX/market
   research and technical writing; recruiter, sourcer and compensation roles.
2. **Role-noun gate**: does the title name an engineering role (engineer, developer, scientist,
   MTS, SDE, researcher, full-stack…)? If it doesn't, **soft exclusions** apply: team words such as
   marketing, finance, tax, people, legal, content, risk and operations.
3. **Families**, most specific first: genai → ml_systems → ml → data_eng → data_science →
   security → mobile → frontend → (any other AI title) → infra → backend → sde. A title with
   neither a role noun nor "intern" is `other`.

Targets: ml, genai, ml_systems, data_science, backend, sde. Only interns in those families become
opportunities (data_eng, infra, frontend, mobile and security do not, for now).

**Evidence.** `tests/fixtures/board_titles.tsv` holds 553 real public titles: every intern title
plus full-time titles near the boundaries. Each row's expected family was reviewed by hand, and
`tests/test_roles.py` requires all 553 to match.

**Limits.** A title-only classifier can't see the JD. "Software Engineer – Customer Experience
Engineering" stays `sde`, and "Business Systems Engineer" counts as non-engineering. A new
phrasing needs a new rule and a fixture row.
