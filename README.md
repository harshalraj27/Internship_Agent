# Internship Agent

Personal, local tool for a Summer 2027 internship search. Scope: `docs/SPEC.md`.
Working rules for Claude Code: `CLAUDE.md`. Phase notes: `docs/phases/`.

## Run

```powershell
cd backend; uv sync; uv run alembic upgrade head
uv run ia doctor          # environment check (online: probes the free-API models)
uv run ia serve           # API on 127.0.0.1:8000
cd ..\frontend; npm install; npm run dev   # dashboard on localhost:3000
```

Secrets: copy `.env.example` to `.env` and fill it in. Never put real values in `.env.example`.

## Profile (Phase 1)

Copy `config/projects.example.yaml` → `config/projects.yaml` and `config/variants.example.yaml` →
`config/variants.yaml` (both gitignored). Resumes live in `data/candidate/resumes/`.

```powershell
uv run ia project sync <id>          # fetch the repo at its latest commit (pinned) + queue claim extraction
uv run ia profile extract            # queue extraction for education / achievements / skills
uv run ia batch list                 # then tell Claude Code: process batch <id>
uv run ia profile review             # or the dashboard's Profile page
uv run ia profile confirm --group self-attested
uv run ia resume ingest; uv run ia resume compile; uv run ia resume check
uv run ia profile coverage; uv run ia profile conflicts
uv run ia profile retag              # after adding aliases to config/skills.yaml; add --apply to write
```

## Opportunities (Phase 2)

Copy `config/companies.example.yaml` → `config/companies.yaml` (gitignored). Scoring weights and
the eligibility facts are in `config/scoring.yaml`.

```powershell
uv run ia scout                      # fetch boards, dedupe, extract JDs (free API), eligibility, score, company flags
uv run ia opp list                   # ranked open roles (--all shows INELIGIBLE / research / CLOSED)
uv run ia opp show <id>              # eligibility reasons with JD quotes, score breakdown, sources
uv run ia opp shortlist <id>; uv run ia opp skip <id>
uv run ia add --company X --title T --location L --url <public page> | --file jd.txt
uv run ia targets                    # speculative targets ranked by hiring signal (--flag all)
uv run ia company list               # companies + last computed flag
uv run ia company pages <id>; uv run ia company pages-approve <id> [--url U]; uv run ia company pages-reject <id>
uv run ia company check-urls         # re-check careers_url / public_pages still load
```
Dashboard: Opportunities, Shortlist (Open roles | Speculative targets), Job and Company detail.

## Free-API model names go stale

Providers and models live in `config/settings.example.toml` (defaults) and
`config/settings.toml` (your overrides), tried in order, then the rules fallback.
A model can still be listed by a provider's `/models` endpoint and return 404 when called.
When `ia doctor` reports a model as "not offered" or "listed but a call returned HTTP 404":

1. pick a replacement from that provider's `/models` list,
2. set it in `config/settings.toml`,
3. rerun `uv run ia doctor`, which re-probes every model with a tiny fixed request
   ("Return the JSON object {}", no job or personal data).
