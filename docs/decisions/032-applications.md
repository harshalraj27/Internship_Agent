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
| Sensitive questions | Matched first by wording (visa, work permit, demographics, declarations, pay, relatives, accommodation). No answer is stored, not even one the owner types. One exception: [043](043-work-authorization-abroad.md) | Spec section 8 |
| Which resume | The tailored PDF if it passes every check of decision 031, else the fixed one with the reason | A failed tailoring must not block an application |
| Approval | One PDF by SHA-256, now also in the dashboard, which shows that exact file | Same rule as decision 031, less typing |
| Form filling | A visible installed Edge or Chrome. It types into empty text boxes and plain drop-downs and attaches the approved PDF. It clicks nothing, skips pages with a password box, and works only on the job's own site | The owner reviews, answers the red and orange fields, allows sending in the tool's own tab, and submits |
| Status from Gmail | Fixed wording rules, and only from the employer or its application system. Newer emails win. An email that fits two jobs is left for the owner | A wrong status is worse than an unlinked email |

**Consequences and limits.**

- Attaching a file uploads it at once on some job sites. This happens only after approval, when the
  owner opens the form.
- **A page that sends itself.** What holds for every page: the tool never clicks, presses a key or
  submits, it fills only an APPROVED application with the exact approved PDF, and after a stop it types
  nothing more in that run.

  In addition (`fill.py:Guard`), from the first thing it types two layers block a submit event,
  `form.submit()`, any navigation that posts, and any request that carries two or more of the answers it
  filled in, also after the owner corrected them. Then filling stops. It also stops, without blocking,
  when a page only moves to another address or opens one.

  **Only the owner ends this**, with the button in the tool's own browser tab (`fill.py:Control`). Until
  2026-12-25 any click on the page ended it, even one to correct a field, and a delayed submission then
  got out. A click cannot be told apart by its meaning, so clicks and keys on the page no longer count,
  the site's own Submit button included. The website cannot reach another tab's page, and a scripted
  click there does not count. The choice is applied between two passes, so never while the tool types,
  and to every frame and the network together. While sending is allowed, nothing is typed.

  Each of these is tested in a real browser on local test pages. **What can still get through:**
  - after the owner allowed sending: anything, at any moment, until they protect the page again;
  - the resume by itself or with one answer. That is how portals upload it, so opening the form is the
    consent to that;
  - a request with only one answer (address suggestions look like that), so also all answers in separate
    requests; answers shorter than four characters; what the owner typed into fields the tool had not
    filled; and a correction in the first second after it is typed;
  - answers in base64, compressed or encrypted form;
  - WebSocket, WebRTC and shared workers;
  - in the instant the tab closes, when the network layer loses requests: what the page's own check does
    not see, such as an image address with the answers in it (sent in a test) or a file-like body. That
    check reads fetch, XHR and beacon requests with a text or form body;
  - a page written to defeat the guard. The part of it inside the page is best effort: it guards against
    calls from the page, not against every way to tamper with the browser's own functions.

  The other way round, it can block too much. A portal that saves the whole form while you type, or
  uploads the resume with a form post, is stopped at its first attempt, and so is one whose request holds
  a full name when the first name was filled in too. Finish such a form by hand.
- Custom drop-downs and radio buttons get a suggestion, not a click.
- The wording rules are English only.
- Sensitive questions are found by wording. An unusual phrasing could be missed. It would then be
  "unknown" and left empty, unless it also looks like a known fact or a free-text question, so read
  every answer before you submit.
- The internship list has no licence file. It is read once a day and not redistributed.
