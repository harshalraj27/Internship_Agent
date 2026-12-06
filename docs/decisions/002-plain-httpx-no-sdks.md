# 002 — Free APIs via plain httpx, no vendor SDKs

**Context.** Groq and Gemini both expose an OpenAI-compatible `/chat/completions`. The obvious
client is the `openai` package, but SPEC §6 requires "no paid-provider SDK in the lockfile".

**Options.** (a) `openai` SDK pointed at other base URLs. (b) Vendor SDKs (`groq`,
`google-genai`). (c) Plain `httpx` POSTs.

**Choice.** (c). `core/ai/free_api.py` is ~150 lines: build messages, POST, parse JSON,
validate with Pydantic, fall through on any failure.

**Why.** Keeps the zero-cost rule mechanically checkable (`tests/test_lockfile.py` fails if
`openai`, `anthropic`, `groq`, `google-genai`, `langchain*`, etc. appear in `uv.lock`), and the
whole request is visible and reviewable. We ask for `response_format: json_object` (widely
supported) rather than strict JSON-schema mode, and always validate with Pydantic + the
JD-quote check, because structured-output support varies by free model.
