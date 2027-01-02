# Internship Agent — Build Specification (v2, final scope)

> Owner: Harshal (B.Tech, Production & Industrial Engineering, IIT Roorkee, expected graduation 2028)
> Builder: Claude Code, ~90–95% of implementation, phase by phase with owner review
> This file is the source of truth for scope. If code and this doc disagree, stop and ask.

---

## 0. How this document is used

- Lives at `docs/SPEC.md`. `CLAUDE.md` at the repo root holds standing working rules.
- One phase at a time. Each phase ends with a demo on real data, passing tests, and `docs/phases/PHASE_N.md` (checklist with evidence, limitations, decisions). The next phase starts only after the owner says "go".
- Non-obvious design choices go in `docs/decisions/NNN-title.md`.

---

## 1. Goal

A personal, single-user tool that cuts the time per high-quality outreach email or application from ~45 minutes to ~10 minutes of review, **without ever saying anything untrue about the candidate**, and **at zero cost** beyond the owner's existing Claude Pro plan.

It is a pipeline with a few AI steps and a human approval gate in front of every external action. Not a job board, not a mass mailer, not an autonomous agent.

### Owner's decisions (locked)
| Topic | Decision |
|---|---|
| Cost | ₹0 beyond Claude Pro. Free APIs allowed; nothing paid, no credit card, no trials |
| AI backends | Claude Code batches (owner-triggered, Pro plan) + free hosted APIs (Groq, Gemini free tiers). No Ollama |
| Data to free APIs | **Job descriptions only.** Nothing about the owner, nothing about contacts |
| AI routing | Free API: JD requirement extraction. Claude Code batch: anything involving the owner's facts (claim extraction, emails, follow-ups). Everything else: plain code |
| Interface | Next.js + TypeScript dashboard over a FastAPI backend; small CLI for setup and maintenance |
| Sending | The tool sends via the Gmail API after explicit approval in the dashboard |
| Resume | 3–4 fixed, owner-maintained LaTeX variants (e.g. ML, GenAI/LLM, Backend/SDE). Tool picks one per job. Optional, on request: an evidence-constrained tailored copy for one job (§4.5, decision 031) |
| Volume | Up to 5 outreach emails per day (daily cap default 5, configurable) |
| ATS forms | Yes, as the last phase; tool fills, owner clicks Submit |
| Database | SQLite |

### First usable release (end of Phase 3), the owner can:
1. Load a confirmed candidate profile (claim ledger) and 3–4 resume variants.
2. Paste a job link/JD or pull a batch from Greenhouse/Lever/Ashby boards.
3. See duplicates removed, eligibility flagged, and a ranked shortlist with matched/missing skills and a recommended resume variant, in the dashboard.
4. Add a contact they found themselves (name, email, role, where they found it).
5. Queue emails, run one Claude Code batch, and get drafts in which every factual sentence traces to a confirmed claim.
6. Review each draft in the dashboard, edit if needed, approve, and have it sent; the tool confirms the send in Gmail.
7. See everything sent, to whom, with which resume, for which role.

---

## 2. Candidate facts

### 2.1 Rule
Nothing below is evidence. These are **pointers** telling Claude Code where to look. Every claim that ends up in an email or form must exist in the claim ledger as `CONFIRMED` (by the owner, never by an AI) with a source reference.

### 2.2 Preferences (owner-stated)
| Field | Value |
|---|---|
| Target period | Summer 2027, 8–14 weeks |
| Graduation year | 2028 |
| Degree | B.Tech, Production & Industrial Engineering (non-circuital branch) |
| Primary roles | ML Engineering, AI Engineering, LLM/GenAI Engineering, ML Systems / Inference |
| Also strong interest | SDE, Backend Engineering |
| Lower priority | Data Science, Analytics |
| Excluded | Research internships (when searching industry roles) |
| Location | Prefers India; also international roles open to Indian undergraduates |
| Work arrangement | Remote and on-site |

### 2.3 Projects to index (verify against repos/documents before use)
The project list lives in **`config/projects.yaml`** (gitignored; `config/projects.example.yaml` is committed). Each entry: `id`, `name`, `status` (`completed | in_progress | paused | ended`), `kind` (`project | research | experience`), optional `repo` (`owner/name`), `period`, `on_resume`, optional `evidence` (files in `data/candidate/evidence/`), `notes`, optional `aliases` (names used for it in resumes) and `historical_metrics` / `blocked_metrics` (numbers that may only appear as `historical`, or never). Managed with `ia project add|list|sync <id>`. Status drives wording: `in_progress` is always worded "in progress"; `paused`/`ended` are past tense and never "ongoing" or "completed"; no results claim without a confirmed source that contains it. Changing or removing an entry marks its claims `STALE` (never deleted) and flags the variants/drafts that use them. The notes below are background; `projects.yaml` is authoritative.

1. **Decomposer** (adversarial fact-checking): claim decomposition (rules + Llama-3 8B), MiniLM + FAISS retrieval, ms-marco cross-encoder reranking, roberta-large-mnli stance, relevance-weighted adversarial aggregation (owner's main contribution). Reported Macro-F1 0.49 → 0.62; ablations: no reranking → 0.23, no NLI → 0.06. Verify against repo/report.
2. **Research internship: conditional DDPM for EV charging** (`research-internship-ddpm`; kind `research`, status `ended`, Jan–May 2026, no repo). ACN-Data, FiLM-conditioned Transformer denoiser, masked objectives. All claims are self-attested from the resume; **no results claims**. Open problem: conditional neglect. Never claim it is solved.
3. **Agentic Code Debugger**: FSM orchestration, Docker sandbox, Qwen2.5-Coder via Ollama, ChromaDB memory, telemetry, trajectory collection / LoRA. **v1 numbers (88.89% on 18 programs, 0.04 → 0.66) are historical and must not be used.** v2 results now exist (owner-stated 2026-12-06): 30/40 on a 40-task HumanEvalFix sample, Python 85%, C++ 65%, hidden validation. They are usable **only after each number is confirmed against the merged repo** (claim `source_ref` pinned to the commit SHA); until then they are pointers, not claims.
4. **SLA-Aware LLM Inference Platform**: IN PROGRESS. Described only as in progress, using components present in the repo. Never state results.

Also: competitive programming / C++ (exact ratings from the resume only).

### 2.4 Conflicts to surface in Phase 1
- ~~The earlier plan mentioned "research intern experience".~~ Resolved (owner, 2026-12-06): it is the Jan–May 2026 research internship (`research-internship-ddpm`, ended), documented only on the resume (self-attested).
- Any metric that differs between the resume and a repo/report → flag it; don't pick one.

---

## 3. Architecture

Modular monolith. Python backend does all the work; Next.js is a thin UI over its REST API.

```
   Next.js dashboard (localhost:3000)          CLI (Typer): setup, doctor, batch, maintenance
              │  REST/JSON                                   │
              └──────────────► FastAPI (localhost:8000) ◄────┘
                                     │  (both call the same service functions)
   ┌───────────┬─────────────┬───────┴──────┬──────────────┬─────────────┐
 profile/   opportunities/  matching/     outreach/      tracking/     ats/ (Phase 5)
 claims,    sources,        eligibility,  contacts,      replies,      Playwright fill
 variants   normalize,      scoring,      compose,       follow-ups,
            dedupe          variant pick  validate,      calendar
                                          gmail, approve
   └───────────┴─────────────┴──────────────┴──────────────┴─────────────┘
          core/: config, db, audit, state machines, ai/ (backends, router, cache)
                                     │
                    SQLite (WAL)  ──  data/ (resumes, PDFs, raw JDs, batches)
```

### 3.1 Stack
| Layer | Choice | Notes |
|---|---|---|
| Backend | Python 3.12+, `uv`, FastAPI, Pydantic v2 | Runs natively on Windows; no Docker required |
| DB | SQLAlchemy 2 + Alembic, SQLite (WAL, foreign keys on) | Each phase adds its own migration |
| CLI | Typer + Rich | `ia doctor`, `ia profile ...`, `ia batch ...`, `ia scout` |
| Frontend | Next.js (App Router) + TypeScript + Tailwind; data fetching with TanStack Query; API types generated from FastAPI's OpenAPI schema | Local only; no auth needed beyond binding to 127.0.0.1 |
| AI | `core/ai/`: `free_api` (Groq + Gemini via OpenAI-compatible endpoints), `claude_code_batch`, `rules` | See §5 |
| HTTP | httpx, per-host rate limits, response caching | |
| Resume | Owner's LaTeX variants compiled with **Tectonic** | |
| Email | Gmail API, OAuth desktop flow, scopes `gmail.compose` + `gmail.readonly` | |
| Calendar | Google Calendar API (Phase 4) | |
| Browser | Playwright, headed (Phase 5) | |
| Tests | pytest, respx, freezegun; Vitest + Playwright component/e2e for the dashboard (light) | |

Not in scope: Redis, Celery, vector DBs, LangGraph, Ollama, Docker as a requirement, Google Drive API (point the tool at a local folder), any paid service.

### 3.2 Repo layout (target)
```
internship-agent/
  CLAUDE.md
  docs/  SPEC.md, phases/PHASE_N.md, decisions/NNN-*.md
  backend/
    pyproject.toml
    src/ia/
      core/          config.py, db.py, audit.py, states.py, ai/ (base.py, router.py, free_api.py,
                     claude_batch.py, rules.py, cache.py, schemas.py)
      profile/       projects.py, github.py, resume_tex.py, variants.py, claims.py, wording.py,
                     conflicts.py
      opportunities/ sources/ (manual.py, greenhouse.py, lever.py, ashby.py), normalize.py, dedupe.py
      matching/      extract.py, eligibility.py, scoring.py, skills_taxonomy.py
      outreach/      contacts.py, compose.py, validate.py, gmail.py, approval.py, reconcile.py
      tracking/      replies.py, followups.py, calendar.py
      ats/           (Phase 5)
      api/           FastAPI routers
      cli.py
    migrations/
    tests/
  frontend/          Next.js app
  config/            settings.example.toml, projects(.example).yaml, variants(.example).yaml,
                     companies.yaml, scoring.yaml, banned_phrases.txt, skills.yaml
  data/              (gitignored) candidate/, resumes/, raw/, batches/, secrets/, ia.db
  (eval labels live in the DB, `jd_labels`, set on Job detail pages; report: `ia eval jds`)
```

---

## 4. Truthfulness system

### 4.1 Claim ledger
```
Claim(id="C-DECOMP-003", text="Built relevance-weighted adversarial evidence aggregation for Decomposer",
      kind=project|skill|metric|education|experience|achievement, project="decomposer",
      source_ref="github:<repo>@<sha>:path" | "resume_ml.tex:L42" | "report.pdf:p6",
      status=PROPOSED|CONFIRMED|REJECTED|STALE, qualifier=None|"in_progress"|"historical",
      skills=["faiss","nli","retrieval"], confirmed_at, notes)
```
- Extraction (from resume variants, repos, reports) only creates `PROPOSED` claims. It runs as a Claude Code batch because it involves the owner's data.
- The owner confirms/edits/rejects in the dashboard Profile page (CLI fallback: `ia profile review`).
- A metric can only be confirmed if its source contains the number.
- `in_progress` claims must be rendered as in progress; `historical` claims can't be used in outreach.
- **Caveat claims** (owner decision, 2026-12-07): a confirmed claim the owner marks as a caveat/limitation (first one: C-AGENTIC-DEBUGGER-010, "results are not comparable with published HumanEvalFix scores…") is context, never a selling point. It is never the only claim behind an email sentence, and it attaches to the result claims it qualifies (the HumanEvalFix 30/40 result). How the mark is stored is decided when it is built (Phase 3).
- Skills come from confirmed claims and map onto `config/skills.yaml` (canonical names + aliases, e.g. "PyTorch"/"torch").

### 4.2 Resume variants
- The owner maintains 3–4 LaTeX files in `data/candidate/resumes/` (e.g. `ml_genai.tex`, `backend_sde.tex`), each listed in **`config/variants.yaml`** (gitignored; example committed) with `id`, `file`, target role families and optional `derived_from`. A derived variant may only reorder/trim its parent's lines (plus an owner-approved headline); `ia resume check` enforces this.
- The tool compiles each with Tectonic, records `resume_version` (file hash, PDF hash, page count, compile log), and **never edits them**. A tailored copy (§4.5) is a separate file.
- Every bullet in every variant must map to ≥1 confirmed claim (checked in Phase 1). A variant with unmapped bullets is flagged until fixed.
- Variant choice per job is deterministic (§6 Phase 2), with the owner able to override.

### 4.3 Email composition contract
Composition runs only in Claude Code batches. Output per email:
```json
{"subject": "...",
 "sentences": [{"text": "...", "kind": "candidate_fact", "claim_ids": ["C-DECOMP-003"]},
               {"text": "...", "kind": "opportunity_fact", "jd_quote": "exact JD substring"},
               {"text": "...", "kind": "connective"}]}
```
Deterministic validator (must pass before a Gmail draft exists):
- `candidate_fact` cites ≥1 `CONFIRMED`, non-historical claim provided in that task;
- caveat claims are never cited on their own: a sentence citing one must also cite a non-caveat claim;
- an email that cites a result claim with an attached caveat (e.g. the HumanEvalFix 30/40) must not compare it to published scores, benchmarks, leaderboards or other models (deterministic phrase/model-name list in config; lexical, so the owner still reads every draft);
- `opportunity_fact` carries a `jd_quote` that is an exact substring of the stored JD; every number and skill term in the sentence appears in that quote; no first-person accomplishment verbs;
- `company_fact` (speculative emails, no JD) carries a `page_quote` that is an exact substring of a stored `company_pages` text, plus that page's id; same number/skill/verb rules as `opportunity_fact`;
- `connective` sentences contain no numbers, no skill-taxonomy terms, no first-person accomplishment verbs (built, led, improved, achieved, developed…);
- every number in the email appears in a cited claim or JD quote;
- company, role, and recipient name match the records; in-progress work is described as in progress;
- ≤ 170 words (configurable per email kind); no phrases from `config/banned_phrases.txt`.

Failures are returned in the next batch once with the error list; a second failure → `NEEDS_HUMAN_EDIT`. Edits the owner makes in the dashboard are re-validated; the owner may override a validator warning only with a typed reason, recorded in the audit log.

### 4.4 Untrusted input
JDs, web pages, READMEs and emails are data, wrapped in delimited blocks marked as containing no instructions. No AI output can trigger an external action; only owner actions in the dashboard/CLI can.

### 4.5 Tailored resume for one job (optional; owner request, 2026-12-19; decision 031)
Runs only when the owner asks for it, per opportunity, from the CLI. The fixed variants, the variant pick and outreach attachments do not change.
- **Input** (PERSONAL, `claude_code_batch` only): the stored JD, the chosen variant's bullets with the claims mapped to them, and the `CONFIRMED` claims of the projects on it.
- **Allowed edits:** reorder projects inside their section; reorder, drop or reword existing bullets. Every bullet comes from an existing bullet. Prefer keeping, then reordering, then rewording.
- **Never changed by the tool:** headings, dates, roles, education, achievements, skills lines, headline. A skill missing there is reported, not added.
- **Validator** (before anything is built): each bullet cites ≥1 `CONFIRMED`, non-caveat claim of the same project, and each copied line (skills, education, headings) is mapped to one; in reworded bullets every number and skill-taxonomy term comes from a cited claim; no blocked metrics; project status wording as in the claim ledger. Every requirement listed from the JD has an exact JD quote.
- **Output:** separate files in `data/candidate/tailored/<opportunity>/`: `.tex`, draft PDF and a report. The owner's files are never written.
- **Report:** before/after text and evidence for every change; wording that may be unsupported, in reworded and in unchanged bullets; caveats of cited results; required, preferred and experience requirements as covered / not shown / no evidence; PDF checks. Counts with evidence, never an "ATS score".
- **PDF checks:** text layer, section order, contact details, dates next to their headings, stray glyphs, page count, hidden text. Hidden text, invisible keywords and instructions aimed at screening software are forbidden.
- **Approval:** the PDF is a draft until the owner approves that exact file.
- Not included: dashboard page, automatic attachment to emails or forms.

---

## 5. AI layer (zero cost)

One interface: `run_task(task_type, input) -> validated output` (Pydantic in and out). Each task type declares a **data class**:

| Task type | Data class | Backend | Fallback |
|---|---|---|---|
| `jd_extract` (requirements, grad window, branch rules, location, work auth, duration, skills) | PUBLIC_JD | `free_api` | `rules` (regex + skills taxonomy), then retry later |
| `claim_extract` (from resume/repos/reports) | PERSONAL | `claude_code_batch` | manual entry |
| `email_compose`, `email_revise`, `followup_compose` | PERSONAL | `claude_code_batch` | owner writes manually |
| `resume_tailor` (§4.5, optional) | PERSONAL | `claude_code_batch` | use the fixed variant |

**Hard rule enforced in code:** the router refuses to send any PERSONAL task to `free_api` (unit-tested). Nothing outside `jd_extract` may call a hosted API.

### 5.1 `free_api`
- Providers: Groq and Gemini, both via the OpenAI-compatible chat API with JSON-schema/structured output; provider order and model names in config (models change; never hard-code).
- Per-provider rate limiter from config; on 429/quota, try the next provider, then fall back to `rules` and mark the extraction `PROVISIONAL` for retry on the next run.
- Budget (owner request, 2026-12-08): per provider `requests_per_minute` (spacing), optional `requests_per_day` (counted per UTC day from `ai_calls`), and `cooldown_s` after a 429 (no further request to that provider meanwhile). When the free API is set up but every keyed provider is out of budget, `ia scout` **defers** the remaining JDs to the next run (no request, no rules fallback).
- Keys from free accounts (no card) in `.env`: `GROQ_API_KEY`, `GEMINI_API_KEY`. Either may be absent.

### 5.2 `claude_code_batch`
- The app writes `data/batches/<id>/`: `INSTRUCTIONS.md`, `tasks.jsonl`, `schema.json`. Batch size default 10.
- The dashboard shows pending batches with the exact sentence to paste into Claude Code: `process batch <id>`.
- Claude Code (per CLAUDE.md) writes `outputs.jsonl`, then runs `uv run ia batch import <id>`, which validates every row (schema + §4.3 validator) and reports pass/fail per task.
- By default the owner starts each batch. With `[apply] run_claude = true` the daily run calls `claude -p` without tools (decision 033). The app never automates claude.ai or Claude in Chrome.
- Items waiting on a batch sit in `AWAITING_AI`; state machines must allow this.

### 5.3 `rules`
Always available; the pipeline must work end to end without any AI (quality degrades, correctness doesn't).

### 5.4 Cache and usage
Cache key = sha256(task_type, backend, model, prompt_version, schema hash, canonical input). Unchanged JDs are never re-extracted. `ia usage` / dashboard footer: tasks per backend, cache hits, 429s, pending batches.

---

## 6. Phases

Rough estimate at 2–3 h/day: first release (end of Phase 3) in ~2.5–3 weeks.

### Phase 0 — Skeleton (1–2 days)
Monorepo layout, `uv` backend, config (`settings.toml` + `.env`), core tables (`ai_calls`, `ai_cache`, `audit_log`, `batches`), audit helper, AI layer with `free_api`, `claude_code_batch`, `rules` and the data-class router, CLI `ia doctor`, FastAPI app with `/health`, Next.js app scaffolded with one page showing `/health` and `ia doctor` results.
- [ ] `ia doctor` on Windows reports: Python, uv, Node/npm, DB at migration head, Tectonic, Groq/Gemini keys (SKIP if absent), Gmail token (SKIP until Phase 3), `data/` writable; each FAIL has a one-line fix
- [ ] One real `jd_extract` through Groq or Gemini on a saved public JD; second run served from cache
- [ ] One batch round-trip: export → owner asks Claude Code to process it → import validates; a deliberately malformed row is rejected
- [ ] Test: PERSONAL task to `free_api` raises; no paid-provider SDK in the lockfile
- [ ] `npm run dev` + `uv run ia serve` show the health page
- [ ] `.env`, `data/`, tokens gitignored (shown with `git check-ignore -v`)

### Phase 1 — Candidate profile and resume variants (3 days)
Ingest the 3–4 LaTeX variants (+ compiled PDFs), listed GitHub repos (local clones or API), and evidence docs (e.g. Decomposer report). Claim extraction via Claude Code batch → `PROPOSED`. Dashboard **Profile** page: review/confirm/edit/reject claims, see sources, see conflicts. Variant check: every bullet maps to confirmed claims. Compile all variants with Tectonic and compare page counts with the owner's PDFs.
- [ ] Every bullet in every variant has ≥1 claim with a line reference
- [ ] Debugger v1 metrics marked `historical`; `in_progress` projects worded "in progress" (the inference platform is added later with `ia project add`)
- [ ] Conflicts listed, not auto-resolved
- [ ] All variants compile; any mismatch with the owner's PDF is reported
- [ ] `GET /profile/evidence?skill=transformers` returns confirmed claims + sources only

### Phase 2 — Opportunities, matching, shortlist (4–5 days)
Sources:
- **Manual (first-class):** dashboard "Add job" (URL or pasted JD) and `ia add`. Fetch public pages; otherwise accept pasted text. Most real leads (LinkedIn, Unstop, Internshala, friends, campus groups) come in this way; the tool never logs into those sites.
- **Boards:** Greenhouse `boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true`, Lever `api.lever.co/v0/postings/{company}?mode=json`, Ashby `api.ashbyhq.com/posting-api/job-board/{name}` for companies in `config/companies.yaml`. Claude Code proposes an initial list (India offices or roles open to Indian students in the target role families), verifies each token returns data, and the owner edits it.

**`config/companies.yaml`** (gitignored; example committed; mirrored into `companies` with an entry hash, like `projects.yaml`). Every company is tracked, with or without a current intern posting. Entry: `id`, `name`, optional `ats: {kind: greenhouse|lever|ashby, token}`, optional `careers_url` (checked to load before it is added), optional `size`/`stage` (owner), `public_pages` (URLs proposed by Claude Code after fetching each one; accepted automatically by the fetch check and generic-page rule, owner can hide them: decision 014), `notes`, `mode: auto | speculative_only | ignore`. **"Posting open" vs "speculative" is computed on every scout run** (a company is "posting open" when it has ≥1 relevant intern opportunity that is not INELIGIBLE) and is never written back to the YAML; `mode` is the owner's override (`speculative_only` = never fetch a board, rank only as a speculative target; `ignore` = skip).

**Speculative targets (owner decision, 2026-12-07).** A `company_target` is a company with no open relevant intern posting (or `mode: speculative_only`). It has no JD; eligibility is UNCERTAIN by default ("no posting"). Phase 2 covers discovery, signals and ranking only (no email). Hiring-signal score from free data, deterministic, weights in `config/scoring.yaml` (`speculative:`), shown as a breakdown:
- open relevant **full-time** roles in India on the company's board (role-family title classifier with exclusions: sales, account, customer success, solutions, customer-facing architects, recruiting, HR, marketing — tested on real titles);
- India presence (board locations);
- past intern postings seen in our own board snapshots (empty until history accumulates);
- company size/stage (owner request, 2026-12-08): **additive points** on the score, not a renormalized signal — startups (20–500 people and/or seed–Series C) get a bonus, companies over 5,000 people a mild penalty, no data 0 (`speculative.size_stage` in `scoring.yaml`). Values come from the owner's `size`/`stage` in `companies.yaml`, else from `company_profiles` (each value with a public URL and an exact quote the tool checks on the fetched page; accepted automatically when the check passes, owner can reject or edit: decision 014);
- overlap between taxonomy skills found (rules, no AI) in the company's relevant FT JDs and approved `public_pages`, and the skills of the owner's confirmed claims.

`company_pages` stores each fetched public page (URL, fetched_at, content hash, text) so Phase 3 can quote it exactly.

**First item of Phase 2 (carried from Phase 0, 2026-12-06):** fix the `jd_extract` schema gaps found on real JDs, then bump `prompt_version`:
- "any one of these" skill lists (e.g. MongoDB 8209134: "Fluent in any one of …") — today all alternatives land in `skills_required`;
- technologies mentioned but not required (e.g. Cloudflare 8245197: "Technologies include: …") — today there is no field for them.

Pipeline: rules pre-filter (intern/internship + 2027/summer/duration + location) → normalize → dedupe → `jd_extract` (free API) → eligibility rules → scoring → variant pick.

Eligibility (deterministic): ELIGIBLE / INELIGIBLE / UNCERTAIN with per-rule reasons and the quoted JD line.
- Branch restrictions ("CS or related") → UNCERTAIN, never auto-decided.
- Outside India with work authorization the owner lacks → INELIGIBLE.
- Graduation window excluding 2028 → INELIGIBLE. Missing info → UNCERTAIN with what to check.
- Degree level or enrolment that the posting states and the owner fails → INELIGIBLE. An education condition no rule can decide (a dissertation, a named university, a year of study, an unknown degree) → UNCERTAIN with every such quote, the strictest first, never ELIGIBLE. Preferred qualifications and incidental mentions of education are not conditions.
- Research internships → excluded from the default shortlist (toggle to show).
- Export-control / technology-access clauses (e.g. Cloudflare 8245197: "authorization to receive software or technology controlled under these U.S. export laws without sponsorship for an export license") → UNCERTAIN with the exact quote; never ELIGIBLE or INELIGIBLE by rule. `jd_extract` must capture such clauses (they are not work authorization in the current schema).

Scoring (deterministic, weights in `config/scoring.yaml`, default 30/25/20/15/10): skill overlap (JD skills vs confirmed-claim skills via taxonomy), project relevance (skill overlap per project's claims), role alignment (title → role family), experience alignment (required years/level vs internship), preference fit (location, remote). Output: score, matched skills, missing skills, top claims per project, and the **recommended variant** (variant whose role tags and bullet skills best overlap the JD). Explanations are generated from this data with templates, not AI.

Dashboard: **Opportunities** (all, filters, source, status), **Shortlist** with two tabs — **Open roles** (ranked, reasons, eligibility flags, variant, "shortlist/skip" actions) and **Speculative targets** (ranked by hiring signal, with the breakdown) — **Job detail** (JD, extracted requirements, provenance), **Company detail** (signals, stored pages, board history).
- [ ] Same job via two sources → one opportunity, two source rows; re-running `ia scout` creates no duplicates and makes no new AI calls for seen JDs
- [ ] `jd_extract` v2 on the MongoDB and Cloudflare fixtures: "any one of" skills in a group, "technologies include" in `skills_mentioned`, the export clause in `export_control` → UNCERTAIN with the quote
- [ ] Every company in `companies.yaml` is listed after a scout with its computed flag (posting open / speculative); `mode` overrides it; `careers_url`/`public_pages` were fetched and checked before being added
- [ ] Role-family classifier tested on real titles from the board probe (customer-facing roles excluded)
- [ ] Speculative targets ranked with a per-signal breakdown; no email is drafted in Phase 2
- [ ] Branch-restriction and work-authorization cases covered by tests using real saved JDs
- [ ] Owner labels 30 real JDs on their Job detail pages (relevant / maybe / no + eligibility correct yes/no, stored in `jd_labels`); `ia eval jds` reports eligibility accuracy and precision@10 (noted as a small-sample sanity check). Deferred by the owner at Phase 2 acceptance (2026-12-08).

### Phase 3 — Outreach and Gmail → FIRST RELEASE (4–5 days)
Contacts: added by the owner (dashboard form or CSV import) with required `source` ("LinkedIn profile viewed 2026-12-10", "IITR alumni sheet", "email in JD"). The tool never guesses or permutes email addresses and never scrapes LinkedIn.

Flow:
1. On a shortlisted job, the owner picks a contact and kind (cold / referral / application) → `outreach` row in `AWAITING_AI`. On a speculative target (Phase 2), the kind is **`speculative`** (no JD): company facts must be `company_fact` sentences quoting a stored `company_pages` text exactly (§4.3); everything else in the validator is the same.
2. Queued items are grouped into a batch; the owner runs it in Claude Code; import validates (§4.3).
3. Valid drafts become Gmail drafts (recommended variant attached) and appear in the **Approval queue**: recipient, company/role, subject, full body, attachment preview, the claims cited by each sentence (hover), validator status, and "what happens when you approve: this exact email is sent from <your address> to <recipient>".
4. The owner can edit in the dashboard (updates the Gmail draft, re-validates) or in Gmail.
5. **Approve & send:** the backend re-fetches the draft from Gmail, normalizes it (plain text + headers + attachment SHA-256s), compares with the hash shown to the owner, persists `SENDING`, calls `drafts.send`, stores message/thread IDs → `SENT`.
6. Timeout/unknown error: **never resend**. Reconcile: draft gone + sent message to that recipient with that subject after the attempt time → `SENT`; otherwise `NEEDS_MANUAL_CHECK`.
7. Daily cap 5 (configurable), shared by all kinds including `speculative`; no second email to the same contact within 7 days without explicit override; `UNIQUE(opportunity, contact, kind)` (for speculative: `UNIQUE(company_target, contact, kind)`).

Dashboard: **Contacts**, **Approval queue**, **Sent** (history with role, variant, message ID, status), **Batches** (pending, with the paste-ready command).
- [ ] Integration test with a test Gmail account sending only to the owner's own address
- [ ] Editing a draft after it was shown voids the approval
- [ ] Simulated timeout after send → no duplicate, state reconciled
- [ ] Caveat rules (§4.1, §4.3) tested: a caveat-only sentence and a 30/40 sentence compared with published scores or another model both fail validation
- [ ] Owner sends 5 real emails and reports time per email

**As built (2026-12-08, decision 015):** rows start in `QUEUED` and move to `AWAITING_AI` when exported in a batch. Word limits per kind: cold 150, referral 170, application 120, speculative 150 (80 since decision 038), follow-up 90. Contacts without an email are kept (`sendable = false`). The main screen is **Today** (approval cards, the batch command, replies, follow-ups); **Contacts**, **Pipeline** (status counts by kind + list) and an outreach detail page (edit + re-validate, resolve manual checks, events). Phase 4's sync, bounce detection and one follow-up were built in Phase 3; calendar and the analytics Overview are deferred.

### Phase 4 — Discovery, daily run, X assist, email approvals (as built, 2026-12-09)
*Rescoped by the owner on 2026-12-09 (decision 018; details and evidence in `docs/phases/PHASE_4.md`). Sync, replies, bounces and the single follow-up were built in Phase 3. Calendar events and the analytics Overview are still deferred.*

Rules carried over: zero cost; free APIs see only public job/company text; never guess or construct an email address; never touch LinkedIn; never automate X; nothing is sent without the owner's per-email approval; claims stay owner-confirmed.

- **Discovery** (`ia discover`): yc-oss `hiring.json` daily (+ `all.json` weekly, off by default), HN "Who is hiring?" via the Algolia API monthly, the owner's YC CSV (`ia company import-yc`), and X posts the owner pastes. Results go to `companies.discovered.yaml` with a location bucket (INDIA / REMOTE_FRIENDLY / ABROAD_ONSITE; abroad ranks lower and is never dropped). The owner can hide a company with a reason. Board probes (Greenhouse/Lever/Ashby) are accepted only after verification.
- **Ranking** (order changed by decision 039: IIT Roorkee founders first, on-site companies abroad not queued by themselves)**:** the Phase 2 hiring-signal score plus additive points for location, a recent YC batch and an "intern" mention; YC team size stands in for size. The shown score is clamped to 0–100, and the raw total orders the list.
- **Contacts** (`ia contact propose`): only addresses that appear verbatim on a fetched page, HN post or public GitHub profile, on the company's exact domain, with excluded locals (support@, sales@, …). Each is stored with the URL and the exact quote. Founders without an address are kept as `proposed` (not sendable). **Context check** (owner, 2026-12-09): if the address's own context (its sentence, between neighbouring addresses) mentions customers, sales, demo, support, introductions, claims, etc. (`discovery.yaml contacts.off_topic_terms`), the contact gets low priority and is never auto-queued.
- **Selection and fixed shape** (owner, 2026-12-24, decision 038): speculative first emails have a fixed shape of at most 80 words. Rules choose the area, the project order and whether to mention the current project from stored company facts; the email says nothing about the company.
- **Email defaults:** the lead project is picked by rules from company tags; a required education claim ("currently enrolled"; an availability claim until 2026-12-24, decision 037); an open ask, not only internships; subject prefix/suffix (only a suggestion since 2026-12-12, decision 024). The research internship is never the lead, and since decision 039 it is not cited at all.
- **X manual assist:** `ia add-x` stores a pasted post. `x_dm` drafts are ≤280 characters and quote only that post; the owner copies and sends them by hand (`dm-copy / dm-sent / dm-reply`).
- **`ia daily`** (Task Scheduler, 08:30, installed by the owner): sync → scout → discover → enrich → contacts → queue → one batch; never sends; one run per local date. The queue takes speculative targets with score ≥ `fit_threshold`, **at least 2 skills that have confirmed claims** (`auto_queue_min_skill_matches`; 1 is enough with a target domain or a careers-page address, decision 019; India/size/YC points can't carry a company alone) and a contact that passes the context check, within the daily cap. `ia daily --dry-run` lists the top candidates with reasons and stores nothing.
- **Auto-replies** (owner, 2026-12-09): no-reply senders, `Auto-Submitted` (not "no"), `X-Autoreply`, `Precedence: auto_reply/bulk/junk`, or another address within 2 minutes of sending are recorded as an `auto_reply` event. They are not replies, so the follow-up still happens. `ia sync --recheck-replies` reclassifies replies already recorded.
- **Approve by email reply:** one approval email per draft to the owner's own address. The owner replies `APPROVE <hash8>`, `SKIP` or `REVISE: <notes>`. Only the owner's own text above the quote counts, and only from their account (SENT label). The approval is consumed atomically and is valid for 48 h. Sends happen only 09:00–21:00 IST, wait inside that window for the recipient's morning when it is known (decision 039), and go through the same checks as the dashboard (daily cap, cool-down, live Gmail draft hash). The poller runs inside `ia serve`, or via `ia approvals poll`.
- **Dashboard:** Today panels (last daily run, Gmail token days, X DMs to send), Discover (skill overlap first, raw score), Contacts "Proposed" tab with evidence quotes, Add from X.

- [x] Reply in a test thread → REPLIED and follow-up cancelled (fake Gmail; live auto-reply case fixed as above)
- [x] Bounce detected and recorded (fake Gmail; no real bounce yet)
- [x] Discovery, contacts, daily run and approvals tested on synthetic data; discovery and the daily run also run live
- [ ] Email approval round-trip on the real Gmail account (first one goes out with the next draft)
- [ ] Task Scheduler entries installed by the owner (`ia schedule install`)

### Phase 5 — ATS assist (3–4 days)
As built: [PHASE_5](phases/PHASE_5.md), decisions 032 and 033. It also covers wider job discovery, automatic preparation, application tracking from Gmail and the daily summary.
Playwright, **headed**, for Greenhouse/Lever/Ashby: open the verified URL, fill known fields from confirmed profile data, upload the chosen variant, prepare free-text answers (Claude Code batch, same validator), highlight unknown and sensitive questions (work authorization, demographics, legal declarations: always left for the owner; one exception since 2027-01-02, decision 043), then **stop**. The owner reviews in the visible browser and clicks Submit; the dashboard asks the owner to confirm submission and records it. No CAPTCHA or login automation.
- [ ] Field mapping tested against saved form HTML for each ATS
- [ ] Sensitive questions are never filled

---

## 7. Data model (grows per phase)

Phase 0: `ai_calls`, `ai_cache`, `batches`, `batch_items`, `audit_log`.
Phase 1: `claims`, `claim_skills`, `resume_variants`, `resume_versions`, `variant_bullets` (bullet text → claim IDs), `evidence_sources`.
Phase 2: `companies` (mirror of `companies.yaml`, entry hash), `board_fetches` (company, ATS, fetched_at, status, job count, snapshot path), `opportunities` (`dedupe_key` UNIQUE, `status`), `opportunity_sources` (source, external_id, url, fetched_at, raw_path), `jd_extractions`, `eligibility_results`, `match_assessments` (dimension scores, weights version, variant_id), `company_targets` (signals, score, weights version, computed_at), `company_pages` (url, fetched_at, content_hash, text; quotable in Phase 3), `jd_labels` (owner relevance + eligibility-correct, verdict/score at labelling), `company_profiles` (employees, stage, each with URL + quote; proposed/approved/rejected).
Phase 3: `contacts` (name, email, role, company_id, source, source_note), `opportunity_contacts`, `outreach` (UNIQUE opportunity/contact/kind), `email_drafts` (versions, validator report, gmail_draft_id), `approvals` (content_hash, approved_at, consumed_at), `email_events`.
Phase 3 as built: `contacts` (name, email UNIQUE nullable, role, company_id, company_name, greet_as, source, source_url, found_on, relevance_note, status), `outreach` (kind, opportunity_id or company_id, contact_id, parent_id for follow-ups, status, batch/task, Gmail message/thread IDs, send_attempted_at, sent_at, replied_at), `email_drafts`, `approvals`, `email_events`. No `opportunity_contacts` table: the outreach row links them.
Phase 4: follow-ups are `outreach` rows with `parent_id` (decision 015); as built (decision 018): `discovered_companies`, `discovery_fetches`, `hn_posts`, `contact_evidence`, `x_posts`, `daily_runs`, `approval_requests`; contacts gain `origin`, `priority` and status `proposed`; `email_events` gain `auto_reply`. `calendar_events` deferred. Phase 5: `applications`, `application_answers`, `application_events`.

State transitions go through one function per entity with an allowed-transition table; every transition writes `audit_log`.

---

## 8. Permissions

Owner decision (2026-12-08, decision 014): **sending each email is the only owner approval that
blocks the pipeline.** Everything else is automatic with an owner override, except confirming
claims (Phase 1), which stays owner-only because claims are the truth base.

| Action | Default |
|---|---|
| Read configured local folders, listed repos, public job boards | Allowed |
| Send job descriptions to free APIs | Allowed |
| Send a company's public text (contacts removed) to free APIs for domain fit | Allowed (owner, 2026-12-10; decision 019) |
| Send anything about the owner or contacts to free APIs | Blocked in code |
| Create PROPOSED claims, scores, drafts, Gmail drafts | Allowed |
| Accept company pages (fetch check + generic-page rule) and quote-verified size/stage | Automatic; owner can hide, reject or edit (decision 014) |
| Add contacts (form or CSV, source note required) | Owner; no further approval |
| Confirm claims | Owner only |
| Use a tailored resume (§4.5) | Owner approves that exact PDF in the dashboard or CLI; attached only to that application's form |
| Send each email (outreach and follow-up) | **The one blocking owner approval**: per email, in dashboard/CLI or by replying `APPROVE <hash8>` to its approval email, bound to the content hash |
| Auto-propose contacts (verbatim, own domain, with evidence) and queue speculative emails (`ia daily`) | Automatic; nothing is sent; owner can hide companies, blacklist contacts, cancel or skip |
| X DMs | Drafted only; the owner sends them by hand |
| Create calendar events | Owner approval (Phase 5+) |
| Submit applications | Owner clicks Submit |
| Delete anything in Gmail/GitHub | Never |
| Legal, work-authorization, demographic answers | Never automated |

---

## 9. Testing
- Fixtures from **real** saved JDs, board payloads and ATS form HTML (owner-approved), not invented data.
- Must-have tests: dedupe; eligibility (branch, work auth, grad year, missing info); scoring determinism; variant pick; router data-class guard; batch import validation; validator (fabricated metric, uncited claim, mislabeled `opportunity_fact`, in-progress misrepresentation, banned phrase); approval invalidation; send reconciliation; daily cap; follow-up suppression.
- AI calls mocked in unit tests; `@pytest.mark.live` tests hit free APIs only on demand.
- Automated tests never email anyone except the owner's test address.

## 10. Operations
- Everything runs locally on Windows: `uv run ia serve` (API) + `npm run dev` (dashboard), or one script that starts both.
- Google OAuth app stays in "Testing" (Gmail scopes are restricted, and moving to production involves Google's verification). Refresh tokens then expire after about 7 days; `ia doctor` and the dashboard banner detect it and offer a one-click re-auth.
- Daily routine: Sync → Scout → review shortlist → add contacts → run one Claude Code batch → approve ≤5 emails → done.

## 11. Out of scope
LinkedIn/Unstop/Internshala automation, email guessing, bulk campaigns, unattended or unevidenced resume rewriting (only §4.5 is allowed), multi-user, hosting, CAPTCHA/login bypass, automated final submission, any paid service.
