# 004 — `config/projects.yaml` is the single project list; the DB mirrors it

**Context.** Projects change status (in progress → ended), get renamed, or drop off the resume.
Claims about a project must not silently outlive a change to the project itself.

**Options.** (a) Projects only in the DB, edited through the CLI/API. (b) A YAML file the owner
edits, mirrored into the DB with a hash per entry. (c) Derive projects from resume headings.

**Choice.** (b). `config/projects.yaml` (gitignored; `projects.example.yaml` committed) is read on
every `ia project ...` / `ia profile extract` and mirrored into `projects` with a hash of the entry.
A different hash means "changed": the project's PROPOSED/CONFIRMED claims become STALE and every
variant whose bullets cite them is flagged. A missing entry means "removed": same effect, and the
row stays with `removed_at`. Nothing is deleted. `notes` is excluded from the hash (free text for
the owner, never a fact source), so editing a note doesn't invalidate confirmed claims.
`ia project add` appends a text block instead of re-dumping the YAML, so the owner's comments
survive.

Two optional fields beyond the brief: `aliases` (names used for the project on resumes, to map
bullets to projects) and `historical_metrics` / `blocked_metrics` (numbers that may appear only
as `historical`, or never — e.g. the Debugger's exit-code-only 31/40 and 14/20).

**Why.** The owner can see and diff the whole list in one file, keep it private, and the
staleness rule is mechanical (hash compare), not a judgement call.
