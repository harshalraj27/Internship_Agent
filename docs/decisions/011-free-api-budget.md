# 011 — Free-API budget: 429 cool-down, daily cap, deferred JDs

**Context.** In the first real scout (2026-12-06) the `gemini` provider answered HTTP 429
"You exceeded your current quota" 53 times. Each JD tried gemini first, got a 429, then
succeeded on `gemini-lite`. Nothing was lost (all 78 extractions ended non-provisional), but
every JD spent a request on a provider that was known to be out. The owner asked (2026-12-08)
for spacing per provider and, when a run would exceed the free quota, to process the rest next
run instead of burning fallbacks. Spacing already existed (`requests_per_minute`, an evenly
spaced per-process limiter).

**Options.**
1. Only spacing (status quo). Doesn't help with a daily quota.
2. Read the provider's quota headers or error details. They differ per provider, and the stored
   error is cut at 300 characters, so the per-day vs per-minute detail isn't even kept.
3. Provider-agnostic budget: a cool-down after any 429, plus an optional owner-set daily cap
   counted from our own `ai_calls` log. When no keyed provider has budget, defer.

**Choice.** Option 3.
- **`cooldown_s`** (default 900): after a 429, no request goes to that provider for this long.
  It lives in memory per process, like the spacing.
- **`requests_per_day`** (optional): counted per UTC day from `ai_calls` rows that were real
  requests (not cache hits, not missing keys). At the cap, the router skips that provider. No
  default value is set: free limits differ per account and change, so the owner copies the
  number from the provider's rate-limit page.
- **Scout defers:** if the free API is set up (some key present) but every keyed provider is
  out of budget, the JD is marked `deferred`. No request is sent and there is no rules
  fallback; the next run extracts it. With no keys at all, rules still apply as before.

**Why.** It works the same for Groq and Gemini, uses data we already log, and never sends a
request we expect to fail.

**Known limits.**
- The UTC day differs from Gemini's reset at midnight Pacific, so set the cap a little under
  the published limit.
- A JD that hits the last 429 of a run still gets a provisional rules result. That result is
  upgraded on a later run.
- Cool-downs reset when the process restarts.
