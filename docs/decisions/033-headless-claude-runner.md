# 033: The app may run Claude Code on its own batches (off by default)

**Status.** Implemented on branch `feature/autopilot`. Off until the owner sets `run_claude = true`.
Reverses one sentence of the spec (5.2): "The app never launches `claude` itself".

**Context.** Every resume, answer and email waited for the owner to type `process batch <id>`. That
was the last manual step between a new job and a prepared application.

**Choice.** With `[apply] run_claude = true` the daily run calls `claude -p` once per batch task.

- **Same checks.** The output goes through the normal import and its validators. A rejected item is
  tried once more with the errors, then left for the owner.
- **No tools.** It runs with no tools, no MCP servers, no settings files and an empty temporary
  folder, so text in a job description cannot make it read or change anything.
- **No paid API.** API key variables are removed from its environment, so it uses the signed-in plan.
- **Limits.** At most 12 tasks per run. A usage limit stops the run and keeps finished work; the
  next run continues.
- claude.ai and Claude in Chrome are still never automated.

**Evidence.** On 2026-12-23, on a copy of the live data: 3 resumes and 3 answer sets for real jobs,
6 of 6 valid at the first attempt, 3 minutes.

**Not verified.** Anthropic's documentation does not state how `claude -p` counts against plan
limits. Assume it uses the same allowance as normal use.

**To undo.** Set `run_claude = false`. Batches then wait for `process batch <id>` as before.
