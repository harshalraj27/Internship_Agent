# Phase 0 — Skeleton

Branch `phase-0`, local commits only (not pushed). Date: 2026-12-06.

## What was built

| Area | Files |
|---|---|
| Repo hygiene | `.gitignore`, `.gitattributes` (LF everywhere), `.env.example`, `README.md`, `.claude/launch.json` |
| Config | `config/settings.example.toml` (providers, API, batch size), `config/skills.yaml` (starter taxonomy); `backend/src/ia/core/config.py` (TOML + `.env` via `SecretStr`) |
| DB | `core/db.py` (SQLite WAL, foreign keys, busy timeout), `core/models.py`, Alembic `migrations/versions/0001_core.py`: `ai_calls`, `ai_cache`, `batches`, `batch_items`, `audit_log` |
| Core helpers | `core/audit.py`, `core/states.py` (transition tables), `core/hashing.py` |
| AI layer | `core/ai/base.py` (task registry, data classes, guard), `schemas.py`, `router.py`, `free_api.py` (httpx), `rules.py`, `claude_batch.py`, `cache.py` |
| Interfaces | `cli.py` (`ia doctor/serve/jd extract/batch export|import|list/usage/openapi`), `api/app.py` (`/health`, `/doctor`), `core/doctor.py` |
| Frontend | Next.js 16 + TS + Tailwind, one page (`frontend/app/page.tsx`) showing `/health` and doctor checks; types generated from OpenAPI (`npm run gen:api` → `lib/api-types.ts`) |
| Tests | 43 offline tests + 1 live test; real fixtures `backend/tests/fixtures/jd_public_00{1,2}.txt` (MongoDB 8209134, Cloudflare 8245197, owner-approved) |

Free-API provider order (all probed OK 2026-12-06): `gemini-3.5-flash` → `gemini-3.5-flash-lite` → Groq `openai/gpt-oss-120b` → rules.

## Checklist with evidence

### 1. `ia doctor` on Windows — each FAIL has a one-line fix ✅
`cd backend; uv run ia doctor` (online, after key rotation):
```
Python                OK    3.12.6 (...\backend\.venv\Scripts\python.exe)
uv                    OK    uv 0.13.13 (f213d1e48 2026-12-04 x86_64-pc-windows-msvc)
Node                  OK    v26.14.0 (LTS Lithium)
npm                   OK    11.1.0
git                   OK    git version 2.49.0.windows.1
Tectonic              FAIL  not found on PATH | Download tectonic.exe (GitHub tectonic-typesetting/tectonic releases) and add its folder to PATH; needed from Phase 1
data/ writable        OK    C:\Users\Harshal Raj\Desktop\Internship_Agent\data
DB migrations         OK    at head (0001) ...\data\ia.db
.env                  OK    ...\Internship_Agent\.env
gemini key/model      OK    key valid, model gemini-3.5-flash answered a probe request
gemini-lite key/model OK    key valid, model gemini-3.5-flash-lite answered a probe request
groq key/model        OK    key valid, model openai/gpt-oss-120b answered a probe request
Gmail token           SKIP  not needed until Phase 3
```
Exit code 1 (Tectonic only). Keys SKIP when absent (tested). The online check lists `/models`
**and** sends a fixed one-line probe ("Return the JSON object {}"), because Gemini kept
`gemini-2.5-flash` in `/models` while calls returned 404 — the first doctor run reported a
false OK, which is why the probe exists (`test_doctor_listed_model_must_also_answer_probe`).

### 2. Real `jd_extract` through a free API; second run from cache ✅
`uv run ia jd extract tests/fixtures/jd_public_001.txt` twice:
```
RUN A  status=ok backend=free_api provider=gemini model=gemini-3.5-flash cache_hit=False
RUN B  status=ok backend=free_api provider=gemini model=gemini-3.5-flash cache_hit=True
ai_calls: (7) groq http_error 404 (old model) → (8) gemini ok 200, 8594 ms → (9) gemini cache_hit
ai_cache: 1 row, provisional=0, hits=2
```
Before the model fix, both providers 404'd and the run fell back to rules (`status=provisional`);
run A replaced that provisional row, as designed. Gemini's output had graduation years
[2027, 2028, 2029] and verbatim quotes that passed the exact-substring check.

### 3. Batch round-trip; malformed row rejected ✅
Export: `uv run ia batch export tests/fixtures/jd_public_001.txt tests/fixtures/jd_public_002.txt`
→ `B20261206-001`. Owner: "process batch B20261206-001". Claude Code wrote `outputs.jsonl`:
```
uv run ia batch import B20261206-001
│ 1 │ T001 │ PASS │ VALID │
│ 2 │ T002 │ PASS │ VALID │
valid=2 invalid=0 missing=[] batch=IMPORTED
```
Next `ia jd extract tests/fixtures/jd_public_002.txt` → `backend=claude_code_batch ... cache hit`.

Labelled demo (separate batch `B20261206-002`, `DEMO_README.md` in its folder, hand-written bad rows):
```
uv run ia batch import B20261206-002          (exit 1)
│ 1 │ -    │ FAIL │ -       │ invalid JSON: Unterminated string starting at (col 69) │
│ 2 │ T001 │ FAIL │ INVALID │ work_authorization: quote not found verbatim in JD: 'Visa sponsorship is available for international students.' │
│ 3 │ -    │ FAIL │ -       │ duplicate row for T001 │
│ 4 │ T999 │ FAIL │ -       │ unknown task_id 'T999' │
valid=0 invalid=4 missing=[] batch=PARTIAL
cache rows after: 2 (unchanged)
```
Unit tests also cover: schema violations, extra keys, retry → `NEEDS_HUMAN_EDIT`, and a
tampered `tasks.jsonl` (import validates against the DB copy).

### 4. PERSONAL task to `free_api` raises; no paid-provider SDK in the lockfile ✅
`uv run pytest -v -k "router_guard or lockfile"` → `8 passed`:
`test_personal_task_to_free_api_raises_via_router` (0 HTTP calls made),
`test_guard_runs_before_cache_or_other_backends`, `test_free_api_module_rechecks_data_class`,
`test_lockfile_has_no_paid_provider_sdk` (denylist: openai, anthropic, groq, google-genai,
google-generativeai, cohere, mistralai, langchain*, llama-index*, litellm, …), and 4 more.
Full suite: `uv run pytest` → `43 passed, 1 deselected` (the live test).

### 5. `npm run dev` + `uv run ia serve` show the health page ✅
```
curl http://127.0.0.1:8000/health
{"status":"ok","version":"0.0.1","db_revision":"0001","db_head":"0001","time":"2026-12-06T17:11:45.115698Z"}
curl http://localhost:3000/ → HTTP 200
```
Checked in the in-app browser: the page shows the health line and the doctor table with
coloured status badges. Also tested: foreign `Host` header → 400; CORS only for `localhost:3000`.

### 6. `.env`, `data/`, tokens gitignored ✅
```
git check-ignore -v .env data/ data/ia.db data/secrets/gmail_token.json config/settings.toml
.gitignore:2:.env	.env
.gitignore:5:data/	data/
.gitignore:5:data/	data/ia.db
.gitignore:5:data/	data/secrets/gmail_token.json
.gitignore:6:config/settings.toml	config/settings.toml
```
`.env.example` is tracked and holds empty placeholders only. After real keys briefly appeared
in it (never committed), the file was restored and history was scanned: no key values or
key-shaped strings in any commit (`git log -p --all`); both keys were rotated by the owner.

## Patterns introduced

**Data-class guard.** Every AI task declares what kind of data its input is (`PUBLIC_JD` or
`PERSONAL`), and one table says which backends may see each class. `check_allowed()` runs for
every backend in the plan *before* any cache lookup or network call, and `free_api.run()`
re-checks it. Input models forbid extra fields, so owner data can't be smuggled into a JD task.

**State machine.** Each entity has a dict `state → allowed next states`. Code never assigns
`.status` directly; it calls `transition()`, which rejects illegal moves and writes an audit
row with before/after/actor. Later phases (opportunity, outreach, approval) add tables here.

**Content hashing.** Hashes are taken over a normalized form (LF line endings, no BOM,
JSON with sorted keys), so the same JD from a CRLF file and an LF file hashes identically.
The AI cache key is a hash of (task, prompt version, output-schema hash, input); changing a
prompt or schema naturally invalidates old results.

**Structured AI output.** Every backend's output — free API JSON, batch row, rules result —
must validate against the same Pydantic model, then pass a deterministic semantic check
(quoted fields must be verbatim JD substrings). Anything that fails is treated as a provider
failure and falls through; nothing unvalidated is stored.

**Generated API types.** FastAPI produces an OpenAPI schema; `npm run gen:api` writes it to
`frontend/lib/openapi.json` and generates `lib/api-types.ts`. The frontend imports types
from there, so a backend field rename becomes a TypeScript error instead of a runtime bug.

## Limitations / known issues

- **Tectonic not installed** → doctor exits 1 until Phase 1 setup.
- **Rules extractor** (provisional fallback only): picks up AWS/GCP/Azure from MongoDB's
  company blurb; doesn't map bare "Go"; "preferred" detection is keyword-based.
- **Schema gaps found while processing the batch** (Phase 2 should change the schema and bump
  `prompt_version`):
  - MongoDB says "Fluent in *any one of*: Java, Python, Go, …" — the schema can't express
    "one-of", so all six appear as required.
  - Cloudflare lists team technologies ("Typescript/Javascript, Go, Rust, C/C++ and Python")
    but states no required skills; with no field for "technologies mentioned", the batch
    output left both skill lists empty rather than misstate them as required.
  - Cloudflare's U.S. export-control clause ("authorization to receive software or technology
    … without sponsorship for an export license") was **not** recorded as work authorization.
    It may still matter for a non-U.S. national; Phase 2 eligibility should surface it as UNCERTAIN.
- A batch import overwrites an existing non-provisional cache row for the same input
  (T001's Gemini result was replaced by the batch result). Harmless now; revisit if we want
  to keep both for comparison.
- Demo batch `B20261206-002` stays `PARTIAL`, so `ia usage` shows `pending_batches: 1`. There is
  no `ia batch cancel` yet (the state machine already allows `CANCELLED`).
- Rate limiter is per-process (CLI and API don't share it); 429 fallback is the real safety net.
- `ia doctor` online makes one tiny probe request per provider per run.
- `GET /doctor` defaults to offline (no probe on every page load).
- No frontend tests yet (deferred to Phase 3 by decision). Live pytest (`-m live`) not run.
- `frontend/AGENTS.md` is generated by `create-next-app` and re-created by `next dev`; committed as-is.

## Decisions

- `docs/decisions/001-cache-key.md` — cache key excludes backend/model; provisional rules results.
- `docs/decisions/002-plain-httpx-no-sdks.md` — no vendor SDKs; lockfile denylist test.
- `docs/decisions/003-batch-backend-for-public-data.md` — `jd_extract` may run as a batch; import trusts the DB copy.
- Recorded here (routine): `settings.toml` gitignored with committed example; provider names must
  be unique; stale model names are re-probed via `ia doctor` (README + settings comments);
  real fixtures replace the synthetic JD except where a case isn't covered (labelled SYNTHETIC).

## What the owner must provide for Phase 1

Resume variants (`.tex` + PDFs) in `data/candidate/resumes/`, evidence docs in
`data/candidate/evidence/`, the list of repos (local clone paths preferred), and Tectonic on PATH.
