# 001 — AI cache key excludes backend and model

**Context.** SPEC §5.4 defined the key as sha256(task_type, backend, model, prompt_version,
schema hash, input) but also promised "unchanged JDs are never re-extracted". With backend
in the key, a JD answered by Gemini after a Groq 429 would miss the cache on the next run
(lookup tries Groq first) and be sent out again.

**Options.** (a) Keep the spec key and look up every backend/model combination.
(b) Drop backend/model from the key, store them as columns.

**Choice.** (b): `key = sha256(task_type, prompt_version, output-schema hash, canonical input)`.
Backend, provider and model are columns on `ai_cache`.

**Why.** One lookup, one answer per (task, prompt, schema, input). Changing the prompt or
the output schema still invalidates the cache, which is what matters for correctness.
Rules-fallback results are stored with `provisional=1`: they are returned only when the
free API fails again, and a later real result overwrites them (never the reverse).
Inputs are normalized before hashing (LF line endings, sorted JSON keys) so Windows CRLF
does not create duplicates.
