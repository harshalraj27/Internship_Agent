# 032: From a new posting to an application the owner can approve

**Status.** Requested by the owner (2026-12). Implemented on branch `feature/autopilot`, not merged.

**Context.** Jobs were found on a hand-written list of boards, and each stage after that was started
by hand. Checked on 2026-12-23:

- Greenhouse, Lever, Ashby, Oracle and Amazon publish job data without a login.
- Workday answers with a bot check, SmartRecruiters' robots.txt disallows its API, and SAP
  SuccessFactors returned 403. iCIMS was not tested. LinkedIn is never read.
- Greenhouse publishes a job's form questions. The other systems do not.

**Choice.**

| Question | Choice | Why |
|---|---|---|
| Where companies come from | A public list of open internships names them; their own board is then read in full | One list gives hundreds of boards. The list itself is only a pointer |
| Systems that block programs | Shown as `manual`, `unsupported` or `unavailable` with the reason; never worked around | Site rules, and the owner's instruction |
| Storage | Three tables (`applications`, `application_answers`, `application_events`) in the existing database | One state machine, same audit log |
| Who starts an application | The owner, with **Prepare application**. `ia daily` and `ia apply prepare` start jobs by themselves only with `[apply] enabled = true`, off by default since 2026-12-24. With it off, applications already begun still move on, and `ia apply prepare --new` asks first. It does not switch off job discovery or reading application emails | It is new automation, so the owner opts in |
| When jobs are picked (only when enabled) | Fit score at or above `[apply] min_score`, 3 new per run, none while 9 wait. The owner's shortlist goes first | Review time is the scarce resource |
| Missing information | Listed as unknown in the fit report. It never counts as eligible | Owner's rule |
| Form answers | Facts are copied from the owner's resume and `data/candidate/application.toml`. Free text is a Claude Code batch checked like emails. A list option is used only if it says exactly the fact | No nearest match, no guess |
| Sensitive questions | Matched first by wording (visa, work permit, demographics, declarations, pay, relatives, accommodation). No answer is stored, not even one the owner types | Spec section 8 |
| Which resume | The tailored PDF if it passes every check of decision 031, else the fixed one with the reason | A failed tailoring must not block an application |
| Approval | One PDF by SHA-256, now also in the dashboard, which shows that exact file | Same rule as decision 031, less typing |
| Form filling | A visible installed Edge or Chrome. It types into empty text boxes and plain drop-downs and attaches the approved PDF. It clicks nothing, skips pages with a password box, and works only on the job's own site | The owner reviews, answers the red and orange fields, and submits |
| Status from Gmail | Fixed wording rules, and only from the employer or its application system. Newer emails win. An email that fits two jobs is left for the owner | A wrong status is worse than an unlinked email |

**Consequences and limits.**

- Attaching a file uploads it at once on some job sites. This happens only after approval, when the
  owner opens the form.
- **A page that sends itself.** What holds for every page: the tool never clicks, presses a key or
  submits, and it fills only an APPROVED application with the exact approved PDF. In addition, from its
  first typing until the owner's next click or Enter on the page (`fill.py:Guard`), two layers block a
  submit event, `form.submit()`, any navigation that posts, and any request that carries two or more of
  the typed answers, at once or later. Then filling stops. It also stops, without blocking, when the
  page only moves to another address. Each is tested in a real browser. **What can still get through:**
  - anything after the owner clicked or pressed Enter, until the tool types again: a later submission by
    the page looks the same as the owner's own;
  - a request with only one typed answer (address suggestions look like that), only the resume (that is
    how portals upload it), or answers in an encoded or encrypted form;
  - WebSocket and WebRTC, and a page written to defeat the guard.

  The other way round, a portal that saves the whole form while you type is stopped at its first save.
  Click on the page and finish by hand.
- Custom drop-downs and radio buttons get a suggestion, not a click.
- The wording rules are English only.
- Sensitive questions are found by wording. An unusual phrasing could be missed. It would then be
  "unknown" and left empty, unless it also looks like a known fact or a free-text question, so read
  every answer before you submit.
- The internship list has no licence file. It is read once a day and not redistributed.
