# Internship Agent

A personal, single-user tool that runs on one Windows PC. It finds companies and open internships,
prepares truthful, personalized outreach emails, and tracks what was sent. Every factual sentence
about the candidate must trace to a claim the owner has confirmed, and nothing is sent until the
owner approves that exact email.

It is a pipeline with a few AI steps and a human gate. It is not a mass mailer, a job board or an
autonomous agent, and it uses no paid service beyond the owner's Claude plan.

| Document | For |
|---|---|
| [AGENTS.md](AGENTS.md) | mandatory rules for any AI coding assistant |
| [CLAUDE.md](CLAUDE.md) | Claude-specific rules, batch processing, the full command list |
| [docs/PROJECT_STATE.md](docs/PROJECT_STATE.md) | current status, known problems, uncommitted work |
| [docs/SPEC.md](docs/SPEC.md) | scope, as agreed with the owner |
| [docs/decisions/](docs/decisions/) | why things are the way they are (001–029) |
| [docs/phases/](docs/phases/) | what each phase built, with evidence |

**On a machine with real data, read [Safety before you run anything](#safety-before-you-run-anything) first.**

## Features

- **Profile:** a ledger of claims about the candidate, each with a source and an exact quote;
  resume variants in LaTeX; detection of conflicts between sources.
- **Open roles:** finds companies hiring interns, reads their public Greenhouse, Lever, Ashby,
  Oracle and Amazon boards, removes duplicates, extracts
  requirements, checks eligibility and ranks the rest. Jobs can also be added by hand.
- **Companies without a posting:** discovers startups (YC directory, Hacker News "Who is hiring?",
  investor portfolio pages, CSV) and ranks them by fit and hiring signals.
- **Contacts:** added by the owner, or proposed from addresses that appear verbatim on public
  pages. Addresses are never guessed.
- **Email drafting:** written in Claude Code batches, then checked by a deterministic validator.
- **Approval and sending:** in the dashboard, by replying to an email, or in the CLI, with undo, a
  send window and a daily cap.
- **Tracking:** replies, bounces, one follow-up per email, results by channel, a weekly summary.
- **Applications:** prepares the best new jobs (fit report, tailored resume, form answers), fills
  the form in a visible browser after approval, and follows the result in Gmail. The owner submits.
- **X (Twitter):** drafts short DMs that the owner sends by hand. The tool never opens X.

## Architecture

A modular monolith. The Python backend does the work; the dashboard is a thin client over its API.

```
 Next.js dashboard (localhost:3000)        `ia` CLI (Typer)        Windows Task Scheduler
          │ REST/JSON                          │                      │ ia daily, ia approvals poll,
          ▼                                    │                      │ ia up (at logon)
 FastAPI (127.0.0.1:8000) ── ia serve ─────────┴──────────────────────┘
   + approvals poller thread + sender thread
          │
 profile/        claims, projects, GitHub sync, resume variants, conflicts
 opportunities/  boards, scout, eligibility, scoring, speculative targets, company pages
 discovery/      YC, HN, portfolios, contact proposals, domain fit, the daily run
 outreach/       contacts, queue, compose, validate, style, Gmail, approvals, send, sync
 core/           config, db, audit, state machines, ai/ (router, free API, batches, rules, cache)
          │
 SQLite (data/ia.db)      config/*.yaml|toml|txt|md      data/ (resumes, pages, batches, secrets)
```

**Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, SQLite (WAL), Typer, httpx; Next.js 16,
React 19, TypeScript, Tailwind 4, TanStack Query; Tectonic for LaTeX.

**AI is used in three ways.** The backend is chosen by what kind of data a task contains
(`core/ai/base.py`), and the router refuses anything else:

| Task | Data class | Backend |
|---|---|---|
| `jd_extract` | public job text | free API (Gemini, Groq), then rules |
| `company_domain`, `company_domain_batch` | public company text, contacts removed | free API |
| `claim_extract`, `email_compose`, `resume_tailor` | personal | Claude Code batch only |

**Status changes** go through one function, `core/states.py:transition()`, which checks an
allowed-move table and writes `audit_log`. A few atomic updates in `outreach/send.py` claim a row
first and write the audit entry themselves.

## Repository structure

```
backend/
  src/ia/            the application (packages listed above)
    api/             FastAPI routers: profile, opportunities, outreach, discovery, reach
    cli.py           CLI entry point; cli_profile, cli_opps, cli_outreach, cli_discovery add to it
    runner.py        `ia up` / `ia down`
    schedule.py      Task Scheduler definitions
  migrations/        Alembic revisions 0001–0011
  tests/             pytest suite; fake_gmail.py replaces Gmail
frontend/
  app/               pages: Command Centre (/), opportunities, x, applications
                     (board, and queue to approve and submit), map, discover,
                     companies, pipeline (messages), contacts, results, wrapped, resume, profile
                     (claims), automation, settings, plus company/job/outreach details
  components/, lib/  UI; lib/api-types.ts is generated from the API schema
  scripts/           screenshot helpers and sandbox_api.py
config/              settings, scoring, discovery, skills, writing style, banned phrases
docs/                spec, decisions, phase notes, screenshots
data/                gitignored: database, resumes, stored pages, batches, secrets, logs
```

**Entry points:** the `ia` command (`ia.cli:app`), `python -m ia` (used by scheduled tasks),
`ia.api.app:create_app`, and `frontend/app/page.tsx`.

## Installation

Needs Windows, Git, [uv](https://docs.astral.sh/uv/), Node.js (LTS) with npm, and
[Tectonic](https://github.com/tectonic-typesetting/tectonic/releases) on `PATH` if you compile
resumes. uv provides Python 3.12. Run everything in PowerShell. Keep quotes around paths that
contain spaces.

```powershell
git clone https://github.com/harshalraj27/Internship_Agent.git
```
```powershell
cd Internship_Agent\backend
```
```powershell
uv sync
```
```powershell
uv run alembic upgrade head
```
```powershell
uv run ia doctor --offline
```
```powershell
cd ..\frontend
```
```powershell
npm ci
```

`alembic upgrade head` is for a new, empty database here. On an existing one, see
[Database setup](#database-setup). `ia doctor` lists each check with a fix; without `--offline` it
also probes the configured AI models. On a fresh clone, missing Gmail and API-key items show as
WARN or SKIP, which is fine.

All `uv run ...` commands below run from `backend/`.

## Environment configuration

Run the `Copy-Item` commands in this section from the repository root, on a new setup only. They
overwrite a file that already exists.

### Secrets: `.env` in the repository root

```powershell
Copy-Item .env.example .env
```

Never put real values in `.env.example`; it is committed.

| Variable | Needed for |
|---|---|
| `GROQ_API_KEY`, `GEMINI_API_KEY` | free-tier job and company text extraction. Optional |
| `IA_OWNER_ADDRESS` | the owner's Gmail address. Required for drafts, approvals and sending |
| `GITHUB_TOKEN` | optional read-only token: GitHub organization members and higher rate limits |
| `IA_TEST_SENDER` | present in `.env.example`, but no code uses it |

Other variables the code reads from the environment:

| Variable | Effect |
|---|---|
| `IA_DATA_DIR` | use another data folder (and so another database) |
| `IA_ENV_FILE` | use another `.env` file |
| `IA_HOME` | use another repository root (config, data and `.env` together) |
| `IA_NO_AUTOSTART` | stops `ia daily` from also starting the API and dashboard |
| `NEXT_PUBLIC_API_URL` | API address used by the dashboard (default `http://127.0.0.1:8000`) |
| `IA_NEXT_DIST` | Next.js build folder; `ia up` sets it to `.next-prod` |
| `IA_LIVE_GMAIL_SEND` | `1` lets the live Gmail test send one email to the owner |

### Settings: `config/`

Copy the examples. The copies are gitignored. Resume `.tex` files go in `data/candidate/resumes/`.

```powershell
Copy-Item config\projects.example.yaml config\projects.yaml
```
```powershell
Copy-Item config\variants.example.yaml config\variants.yaml
```
```powershell
Copy-Item config\companies.example.yaml config\companies.yaml
```

| File | Contains |
|---|---|
| `settings.example.toml` | defaults: API port, batch size, daily cap, word limits, AI providers. Put overrides in `settings.toml`, which is merged on top |
| `projects.yaml`, `variants.yaml`, `companies.yaml` | personal: projects, resume variants, tracked companies |
| `companies.discovered.yaml` | written by the tool. Do not edit by hand |
| `scoring.yaml` | eligibility facts, score weights, thresholds, target domains |
| `discovery.yaml` | sources, contact rules, email defaults, daily schedule, send window |
| `skills.yaml` | canonical skill names and aliases |
| `writing_style.md`, `style_examples/` | voice guide and examples for drafting (examples are gitignored) |
| `banned_phrases.txt`, `comparison_terms.txt` | word lists enforced by the email validator |

`discovery.yaml` is committed but tuned to the current owner: `compose` names specific projects,
resume variants and a required claim ID. Anyone else must change those values.

### Email identity and Gmail

1. Write `data/candidate/outreach.toml`:

   ```toml
   signature = """
   <Your Name>
   <one line you choose>
   """
   attachment_name = "<Your_Name>_Resume.pdf"
   default_variant = "<a variant id from variants.yaml>"
   ```
2. Set `IA_OWNER_ADDRESS` in `.env`.
3. Create a Desktop OAuth client in Google Cloud with the Gmail API enabled. Save its JSON as
   `data/secrets/gmail_client.json`.
4. Run `uv run ia gmail auth` and consent in the browser. The scopes are `gmail.compose` and
   `gmail.readonly`.

`uv run ia outreach setup` shows which of these are missing.

<a id="gmail"></a>**Reconnecting Gmail.** While the Google app is in "Testing" mode the token expires after
about 7 days. The dashboard and `uv run ia doctor` show how long is left. To reconnect, use
**Re-connect Gmail** in the dashboard, or run this from `backend/`:

```powershell
uv run ia gmail auth
```

Google opens in your browser. Choose the account in `IA_OWNER_ADDRESS` and allow both permissions.
Nothing is lost while disconnected: the next `ia daily` reads the last 30 days of application emails.

## Database setup

SQLite at `data/ia.db`, opened in WAL mode with foreign keys on. The schema is in
`backend/src/ia/core/models.py`, and it changes only through `backend/migrations/versions/`.

```powershell
uv run alembic current
```
```powershell
uv run alembic upgrade head
```

**Before migrating a database that holds data, back it up.** There is no backup command. This makes
a consistent copy, including rows still in the WAL (run from `backend/`; `data/backups/` must exist
and the target name must be new):

```powershell
uv run python -c "import sqlite3; s = sqlite3.connect('../data/ia.db'); d = sqlite3.connect('../data/backups/ia.before-change.db'); s.backup(d); d.close()"
```

| Area | Tables | Relationships |
|---|---|---|
| Core | `ai_calls`, `ai_cache`, `batches`, `batch_items`, `audit_log` | a batch has items; each item keeps the trusted copy of its input |
| Profile | `projects`, `evidence_sources`, `claims`, `claim_skills`, `claim_caveats`, `resume_variants`, `resume_versions`, `variant_bullets`, `bullet_claims`, `conflicts` | a claim points to one evidence source; caveats link a limitation to the results it qualifies; resume lines link to claims |
| Opportunities | `companies`, `company_state`, `company_profiles`, `company_pages`, `company_targets`, `board_fetches`, `opportunities`, `opportunity_sources`, `jd_extractions`, `eligibility_results`, `match_assessments`, `jd_labels` | most rows belong to a company or an opportunity |
| Outreach | `contacts`, `outreach`, `email_drafts`, `approvals`, `email_events`, `approval_requests`, `manual_outreach` | an outreach row is one email to one contact, for a job or a company; a follow-up points to its parent; drafts are versioned; an approval is bound to one content hash |
| Discovery | `discovered_companies`, `discovery_fetches`, `hn_posts`, `contact_evidence`, `x_posts`, `daily_runs` | contact evidence stores the URL and exact quote where an address was found |

**Upgrade order.** Stop the dashboard and pause the `InternshipAgent` tasks in Task Scheduler, back up,
switch the code, `uv sync`, `uv run alembic upgrade head`, `npm ci` in `frontend/`, `uv run ia doctor`,
then start them again.
The tasks run whatever code is in this folder, so do not leave new code there without its migration.

**Going back.** With everything stopped, switch to the old code, move `ia.db`, `ia.db-wal` and `ia.db-shm`
out of `data/`, and copy the backup to `data/ia.db`. `alembic downgrade 0010` also works, but it deletes
the application tables.

## The research pipeline

**Open roles** (`uv run ia scout`)

1. Fetch every company board marked `mode: auto`, keeping a raw snapshot.
2. Keep relevant internship titles and merge duplicates (posting ID, then URL, then
   company + title + location).
3. Extract requirements with the free API. Quotes must appear verbatim in the job text. The rules
   fallback gives a provisional result. If every configured provider is out of quota, the
   remaining jobs wait for the next run.
4. Eligibility by rules: ELIGIBLE, INELIGIBLE or UNCERTAIN, with the quote. Missing information is
   UNCERTAIN, never a guess.
5. Score from confirmed claims and the weights in `scoring.yaml`, and recommend a resume variant. A
   broader skill counts when a confirmed one is an example of it (`config/implied_skills.yaml`).

`uv run ia alerts` adds internships named in the job-alert emails LinkedIn, Wellfound, Internshala and
Unstop send you. It reads only those emails and never opens the sites. Create the alerts on each site
first, to the Gmail account this tool reads; `ia daily` then does it by itself. The dashboard's "Apply to
these next" shows what to apply to today, against `[apply] daily_target` ([decision 040](docs/decisions/040-more-suitable-roles-and-applying-first.md)).

**Companies without a posting** (`uv run ia discover`)

1. Collect companies from the YC directory mirror, the HN hiring thread and portfolio pages.
   Put each in a location bucket: India, remote-friendly or abroad.
2. Store public pages. A page is quotable in an email only when its status is `approved`. Generic
   pages (careers, home, marketing) are kept for signals and contacts only.
3. Accept a job board only if the company's site links to it or its postings name the company's
   domain.
4. Propose contacts: an address must appear verbatim in fetched text, and be on the company's own
   domain or be published by a founder on their own site or GitHub profile. A founder without an
   address is stored as `proposed` and cannot be emailed.
5. Classify the product domain (`uv run ia domains`) and score the company.

**The daily run** (`uv run ia daily`) does all of it once per local date: sync, scout, discover,
rank, enrich, domains, contacts, deeper contact search, queue, one batch, and a "Batch ready" email
to the owner. It never contacts anyone else. A company is queued only if it passes the skill and
contact gates in `scoring.yaml` and `discovery.yaml`, and only while there is room under the daily
cap. Indian companies are read first, a founder from IIT Roorkee puts a company at the front, and
on-site companies abroad are left for you to queue by hand
([decision 039](docs/decisions/039-india-first-and-better-targets.md)). `uv run ia daily --dry-run`
lists the candidates with reasons and stores nothing.

`uv run ia issues` lists open issues in those companies' public code that you could fix before writing
to them. It only reads GitHub and posts nothing. Check the comments before you start: someone may
already be on it.

```powershell
uv run ia opp list
uv run ia profile gaps
uv run ia opp show <id>
uv run ia opp shortlist <id>
uv run ia targets
uv run ia add --company "X" --title "T" --location "L" --file jd.txt
uv run ia company pages <company-id>
uv run ia company hide <company-id> --reason "why"
```

## Factual claim verification

A claim is one sentence about the candidate with a source, an exact quote, skill tags and a status.

```
PROPOSED ──owner──► CONFIRMED ──source changed or superseded──► STALE
    └─────owner──► REJECTED        (an owner edit returns a claim to PROPOSED)
```

1. `ia project sync <id>` fetches a public GitHub repository at a pinned commit and exports a
   `claim_extract` batch. `ia profile extract` does the same for education, achievements and skills.
2. Importing that batch creates **PROPOSED** claims only. `profile/validator.py` first checks that
   the quote is verbatim, that every number is in the quote, that results come from a repository or
   evidence file, and that wording matches the project's status (in-progress work says so).
3. Only the owner confirms. `ia profile attest "<text>"` records an owner statement such as
   availability, also as PROPOSED.

Emails may cite only claims that are CONFIRMED and not `historical`. This is checked when the email
is validated and again when drafts are pushed, when the email is approved and when it is sent.
Numbers in a project's `blocked_metrics` can never enter a claim. A result with a linked caveat
bans comparison language in the whole email.

```powershell
uv run ia profile review --status PROPOSED
uv run ia profile confirm <claim-id>
uv run ia profile coverage
uv run ia profile conflicts --no-detect
uv run ia profile retag
uv run ia resume ingest
uv run ia resume compile
uv run ia resume check
```

`retag` is a dry run that shows new skill tags after `config/skills.yaml` changes; `--apply` writes them.

### Tailored resume for one job (optional)

```powershell
uv run ia resume tailor 27     # writes a batch; then tell Claude Code: process batch <id>
uv run ia resume build 27      # draft PDF and report in data/candidate/tailored/27/
uv run ia resume approve 27    # you type the start of the PDF's SHA-256
uv run ia resume status 27     # is that approval still valid?
```

It chooses, orders and rewords existing bullets from confirmed claims, and lists what the job asks
for that you have no evidence of. Your own resume files are only read, and nothing is attached to
emails. Any failed check blocks approval. A changed PDF, resume, job description or cited claim
cancels it. Rules: [SPEC.md](docs/SPEC.md) §4.5; reasons:
[decision 031](docs/decisions/031-tailored-resumes.md).

### Applications

Open a job and choose **Prepare application**; the next `ia daily` (or `ia apply prepare`) prepares it.
Then open **Applications**, approve the resume, and choose **Open and fill the form**. The same steps
exist as `ia apply list|show|start|prepare|approve|fill|status|note`. A note on a submitted application
(**Before the interview**) appears on the home page and in the daily email once there is an interview.

**Automatic preparation** is off by default. Set `enabled = true` under `[apply]` in
`config/settings.toml` to let `ia daily` and `ia apply prepare` also start the best new jobs, up to 3 per
run, your shortlist first: jobs in India, remote jobs, and jobs that offer visa sponsorship
([decision 039](docs/decisions/039-india-first-and-better-targets.md)). While it is off:

- applications you started still move on;
- `ia apply prepare --new` is the exception for one run, and asks before it starts anything;
- **the rest of the daily run is unchanged.** It still finds and scores jobs, and reads the last 30 days
  of Gmail for application emails (only from application systems, or naming a company you have a job at).
  Such an email can add an application to your list as submitted, interview or rejected. To stop that,
  the daily run itself has to be stopped or Gmail disconnected.

**Form filling.** The tool never clicks Submit or anything else, and never answers legal, work permit or
personal questions. It attaches the approved resume, and **some portals upload it at once**. From the
first thing it types, it also blocks the ways a page usually sends itself: a form submit, a form post, or
a request with two or more of the answers it filled in. Clicks and keys on the page do not change that, so
you can check and correct everything first.

To submit, open the browser's **Internship Agent** tab, choose **Allow this website to send**, then click
the site's own button. From that moment the site can send anything on its page, even before you click.
Nothing is typed while sending is allowed. For a form with several steps, choose **Protect again and
continue filling** after each step.

If something was blocked, or the page moved to another address, the tool types nothing more in that run.
That also happens when you click Submit or Next, or open a link, before allowing it. It cannot stop
every page: see the limits in [decision 032](docs/decisions/032-applications.md).

Details that your resume does not state go in `data/candidate/application.toml`:

```toml
phone = "..."
[answers]
"how did you hear" = "Company careers page"
```

By default you process each batch in Claude Code. Set `run_claude = true` under `[apply]` in
`config/settings.toml` to let the daily run do it
([decision 033](docs/decisions/033-headless-claude-runner.md)). Before that, turn off paid extra usage at
claude.ai under Settings > Usage, and process or cancel old batches: it takes every waiting one.

## The email generation pipeline

```
QUEUED ─export─► AWAITING_AI ─import─► READY ─push─► DRAFTED ─approve─► APPROVED ─► SENDING ─► SENT
                      │                                  ▲        undo │       │              ├─► REPLIED
                      └─ fails twice ─► NEEDS_HUMAN_EDIT └─────────────┘       └─ unknown     └─► BOUNCED
                                                                                  result ─► NEEDS_MANUAL_CHECK
```

Any email can be CANCELLED before it starts sending. `core/states.py` has the full table.

1. **Queue** (`outreach/queue.py`): by the owner, by `ia daily`, or as a follow-up that is due. It
   refuses duplicates, inactive contacts and contacts emailed within 7 days, unless the owner types
   an override reason.
2. **Compose** (`outreach/compose.py`): the export gives each task the confirmed claims, the job
   text or approved company pages, the writing guide and the owner's recent emails. The assistant
   returns a subject and sentences, each labelled with its kind and evidence.
3. **Render:** the app, not the AI, adds the greeting, signature and attachment.
4. **Validate**, described next.

Kinds are `cold`, `referral` and `application` (for a job), `speculative` (a company without a
posting), `followup` and `x_dm`.

```powershell
uv run ia contact add --help
uv run ia outreach queue <contact-id> --kind speculative --company <company-id>
uv run ia outreach queue <contact-id> --kind cold --job <opportunity-id>
uv run ia outreach variant <outreach-id> <variant-id>
uv run ia outreach list
```

## Style and quality validation

**Hard rules** (`outreach/validate.py`). Any failure rejects the draft:

| Sentence kind | Must have |
|---|---|
| `candidate_fact` | one or more confirmed claims; every number and known skill term is in them; correct tense for the project's status |
| `opportunity_fact` | an exact quote from the job description |
| `company_fact` | an exact quote from an approved company page |
| `post_fact` | an exact quote from the pasted X post (DMs only) |
| `link` | exactly one URL, equal to the cited project's repository; at most two link sentences per email |
| `connective` | no numbers, no skill terms, no accomplishments |

Across the whole email: the word limit for its kind, the company name present, no banned phrase,
required claims cited, no comparisons next to a caveated result.

**Style warnings** (`outreach/style.py`), such as em dashes, lists of three, uniform sentence
length, or an opening or sentence already used in three of the last ten emails. A first draft with
warnings is returned once for a rewrite. After that the warnings are shown to the owner and do not
block.

**What this cannot catch:** an invented detail with no number, skill name or quote can pass. The
owner must read every draft.

Owner edits are validated the same way. The owner may override an error by typing a reason, which
is stored. An override never allows a claim that is not CONFIRMED.

## Batch lifecycle

AI work on personal data is a file hand-off. The app never launches Claude.

```
EXPORTED ──import──► IMPORTED                   all rows VALID or NEEDS_HUMAN_EDIT
    │          └───► PARTIAL ──import again──►  some rows failed once or are missing
    └── cancel ────► CANCELLED                  files are kept; its emails go back to QUEUED
```

1. **Export** writes `data/batches/<id>/` with `INSTRUCTIONS.md`, `tasks.jsonl` and `schema.json`
   (at most 10 tasks by default). IDs look like `B20261209-003`.
2. **Process:** in Claude Code, opened in this repository, say `process batch <id>`. It writes
   `outputs.jsonl`, one `{"task_id", "output"}` object per line. The rules are in
   [CLAUDE.md](CLAUDE.md#processing-a-batch).
3. **Import** validates each row against the copy of the input in the database, not the file. A row
   that fails may be corrected once; a second failure becomes `NEEDS_HUMAN_EDIT`.

```powershell
uv run ia outreach export
uv run ia batch list
uv run ia batch import <batch-id> --no-drafts
uv run ia batch cancel <batch-id> --reason "why"
```

Without `--no-drafts`, importing an email batch also creates Gmail drafts if Gmail is connected.

## Exporting and approving emails

1. `uv run ia outreach drafts` (or the import in the previous step) turns READY emails into Gmail
   drafts, reads each one back and stores a **content hash** of recipients, subject, body and
   attachments. This never sends.
2. The owner approves that exact hash in one of three ways:
   - **Dashboard:** Command Centre, or full-screen review. Bulk approval accepts only emails that were opened.
   - **Email reply:** the app mails the owner one request per draft. Reply with `APPROVE <hash8>`,
     `SKIP` or `REVISE: <notes>` alone on the first line, within 48 hours.
   - **CLI:** `uv run ia outreach send <id>`, then type the first 8 characters of the hash.
3. Approval only moves the email to APPROVED. `send.send_due` sends it later. It runs about every
   15 seconds inside `ia serve`, and in each `ia approvals poll`.

### Sending safeguards (`outreach/send.py`)

- Waits for the undo period (60 seconds) and the send window (09:00–21:00 IST). Inside the window it
  also waits for the recipient's morning when the company's place is known, for a day at most
  ([decision 039](docs/decisions/039-india-first-and-better-targets.md)). The CLI skips the undo period
  and that last wait, because the owner has just typed the hash.
- Daily cap: 5 by default, shared by all kinds, set by `outreach.daily_cap`.
- Re-reads the Gmail draft. Any edit after approval voids it and the email returns to DRAFTED.
- Rechecks contact status, cool-down, validator errors and claim status.
- Writes `SENDING` to disk before calling Gmail, and claims the row atomically so that two
  processes cannot send the same email.
- A timeout or server error is never retried. The app looks in Gmail Sent, and if it finds no proof
  it stops at `NEEDS_MANUAL_CHECK`. The owner then runs `ia outreach resolve <id> --sent` or
  `--not-sent`.

`uv run ia sync` records replies, automatic replies and bounces, and queues one follow-up 7 days
after an unanswered email. Follow-ups need approval like any other email.

## Running the application

Start both parts in the background, or stop them:

```powershell
uv run ia up
```
```powershell
uv run ia down
```

Or run them in two terminals for development:

```powershell
uv run ia serve
```
```powershell
npm run dev
```

(`npm run dev` runs from `frontend/`.) The dashboard is at http://localhost:3000, and the API
reference is at http://127.0.0.1:8000/docs. The API has no login. It accepts only local hosts, and
owner actions need a JSON request from an allowed origin.

`ia serve` is more than an API: once Gmail is connected it also polls for approvals and sends
approved emails. Restart it after changing backend code, because it keeps running the old code.

**Scheduling.** `uv run ia schedule show` prints the Windows tasks without changing anything.
`ia schedule install` registers them: the daily run at 08:30, the approvals poll every 10 minutes
in the send window, and `ia up` at logon.

### Safety before you run anything

These commands act on the real database and Gmail account. To explore safely, point the app at an
empty data folder with no secrets, in every shell you use:

```powershell
$env:IA_DATA_DIR = "$env:TEMP\ia-scratch"; $env:IA_ENV_FILE = "$env:TEMP\no.env"
```
```powershell
uv run alembic upgrade head
```

`config/` is still the real one in this mode. [AGENTS.md](AGENTS.md#commands-that-act-on-the-real-world)
lists the commands that send, write or change the owner's decisions.

## Running tests

From `backend/`:

```powershell
uv run pytest
```
```powershell
uv run pytest tests/test_email_validator.py tests/test_style.py
```
```powershell
uv run ruff check src tests
```

Tests use a temporary migrated database, a fake Gmail and mocked HTTP. They never touch
`data/ia.db`. The `live` tests are excluded by default: `uv run pytest -m live` calls real APIs and
creates a Gmail draft.

From `frontend/` (the only automated tests are for two files in `lib/`):

```powershell
npm test
```
```powershell
npm run lint
```
```powershell
npx tsc --noEmit
```
```powershell
npm run build
```

After changing an API model, run `npm run gen:api` in `frontend/` to regenerate
`lib/openapi.json` and `lib/api-types.ts`.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Anything unclear | `uv run ia doctor` prints each check with a fix |
| "DB migrations FAIL" | the schema is behind. Back up, then `uv run alembic upgrade head` |
| Gmail token expired | Testing-mode tokens last about 7 days: `uv run ia gmail auth` |
| Drafts stay READY | no signature, no `IA_OWNER_ADDRESS`, or Gmail not connected: `uv run ia outreach setup` |
| An approved email is not sent | outside the send window, cap reached, or neither `ia serve` nor the poll task is running |
| "the Gmail draft was edited after it was shown" | reset or edit it in the dashboard, then review it again |
| Email stuck in SENDING | the process stopped during a send. After 5 minutes the sender checks Gmail and marks it SENT or NEEDS_MANUAL_CHECK. It is never sent again. To check now: `uv run ia outreach reconcile` |
| "daily run ... already done (running)" | an earlier run crashed. Check no run is active, then `uv run ia daily --force` |
| "another approvals poll is running" | normal overlap. A lock left by a crash is ignored after 15 minutes |
| Code change has no effect | `ia serve` still runs the old code: `uv run ia down`, then `uv run ia up` |
| AI model "not offered" or HTTP 404 | model names go stale, and a listed model can still return 404. Pick one from the provider's `/models` list, set it in `config/settings.toml`, rerun `ia doctor` |
| Jobs "deferred" in `ia scout` | free quota is used up. Run it again later |
| Scheduled run did nothing | read `data/logs/<command>-<date>.log` |

## Known limitations

- Windows only for `ia up`, `ia down` and scheduling. Single user, no login, local use only.
- The validator is lexical. It cannot detect every invented detail.
- Free-tier quotas and model names change without notice.
- The Gmail token must be renewed about weekly while the Google app is in Testing mode.
- Company text can be thin or marketing-heavy, which weakens domain fit and scores.
- Workday, SmartRecruiters, SAP and LinkedIn jobs cannot be read automatically: add them by hand. An
  alert email gives only a job's title, company and place, and the alert reader has not been checked on
  a real alert yet.
- Calendar events are not built.

[docs/PROJECT_STATE.md](docs/PROJECT_STATE.md) has the current list, with evidence.
