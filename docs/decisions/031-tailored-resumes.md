# 031: Evidence-constrained tailored resumes

**Status.** Owner approved the spec change on 2026-12-19. Implemented on branch `feature/resume-tailoring`.

**Context.** The spec ruled out per-job resume rewriting, because free rewriting invites invented
facts. The owner wants a resume that shows the relevant confirmed work for one job. Found on
2026-12-19:

- All 28 claim-bearing lines of each variant are already mapped to confirmed claims.
- `pdftotext` (4.00, default mode) separates the three education dates from their schools. `pypdf`
  does not. The contact icons extract as stray characters.
- Of 43 shortlisted jobs, 9 have no required skills extracted. `jd_extract` has no fields for
  responsibilities or experience.
- The ledger came mostly from the resume, so it cannot show skills the owner never wrote down.

**Choice.**

| Question | Choice | Why |
|---|---|---|
| What may change | Order, selection and wording of existing bullets | Headings, dates, roles and skills lines cannot be changed, so they cannot become wrong |
| Where requirements come from | The same batch reads the stored JD and quotes it | Changing `jd_extract` would invalidate its cache and re-extract every JD on the free API |
| Who writes | Claude Code batch (PERSONAL) | Free APIs never see owner data |
| Skills not in a claim | Reported as a gap | Only the owner can add a claim |
| Storage | The batch tables and files under `data/` | No migration |
| Layout fixes | Dates inline (`School \| July 2024 – June 2028`) and no icons, in the tailored copy only | Tested on a scratch copy: both extractors keep dates with their headings, one page. Replacing the tables with `\hfill` was not enough: the wide gap is what separates them |
| Approval | One CLI command for one exact PDF, by SHA-256. Builds and approvals are rows in the append-only audit log, so no file next to the PDF can vouch for it | Same idea as the content hash for emails, without new states or a migration. A changed PDF has another hash, so it is not approved |
| Failures | Every check runs again at approval and for `status`. The newest batch result is the only one used | A failed or outdated result stops; it never falls back to an older or unchecked resume |
| New wording | Flag strong words ("scalable", "led") and words only the JD has; list the rest as phrasing | Flagging every new word would be ignored |
| Score | None | A score would invite optimising for the score |

**Rejected.**
- Entirely new bullets: the owner asked for selection and refinement first. A confirmed claim that
  is not on the resume can still be used when rewording a bullet of the same project.
- Hidden text, invisible keywords, or prompts aimed at screening software: deceptive to the reader
  and against the truth rule. The PDF check fails if it finds hidden text.
- Dashboard page and automatic attachment: not needed now (owner).

**Limits.** The validator checks numbers, known skill names, quotes, claims and status. It cannot
prove that other wording is true (same limit as decision 029). The report flags wording that may
be unsupported, but the owner has to read every change. Coverage (full, partial, none) is the batch's
judgement, not a measurement. The PDF checks use `pypdf`, and `pdftotext` when it is on PATH, not a
real ATS. They do not detect text covered by a shape. Editing a resume, a mapped claim or the JD
means running `tailor` again. Someone who can write to the database could forge an approval; the hash
protects against mistakes and file edits, not against that.
