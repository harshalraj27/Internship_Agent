# 022 - Batched domain classification and location tie-break (owner, 2026-12-11)

**Context.** About 2,700 companies had public text but no domain; one request per company meant
about 60 a day.

**Choice.** Up to 15 companies (12,000 characters of text) per request, 600 companies per run.
The same stripped public text is sent. The free providers take turns; a 429 still rests that
provider, and Groq requests are spaced by estimated tokens. Each answer is checked on its own
(known domain, quote verbatim in that company's own text) and cached under the single-company
key, so one bad answer costs one company. Failures get one retry at the end of the run.

**Risk.** Companies share a prompt, so one text could influence another's answer. The quote check
limits that, and the classification only opens the queue gate: the owner approves every email.

**Ranking.** At equal fit, India/remote-friendly come before abroad-onsite, ahead of contact
quality. **Greeting.** A personal address greets its owner when the source names them.
**Locations.** More Indian city names; "NCR" is Delhi unless the location is in the Philippines.