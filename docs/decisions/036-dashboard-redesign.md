# 036: Dashboard redesign

**Status.** Owner asked for it on 2026-12-23. Built on branch `feature/ui-redesign`, as
decision 032. Renumbered and changed when it was joined with the applications work (2026-12-24).

**Context.** The dashboard had grown one page per feature. Roles, emails and companies were hard to
follow across pages, and lists of 1,400 contacts or 3,400 companies had no search. The API, the
database and the approval rules had to stay as they were.

**Choice.**

| Question | Choice | Why |
|---|---|---|
| Structure | Eight sections: Command Centre, Opportunities, Applications, Company Intelligence, Outreach, Resume Studio, Automation Centre, Settings | Each answers one question; older pages became tabs inside them |
| Application stages | Derived in `lib/stages.ts` from job status, email status and reply tag | No migration. "Contacted" means a message was sent; the tool does not know about submitted forms. "Interview" means a reply tagged Call |
| Missing data | Shown as "Not stated" or left out | Run history and tailoring progress are not in the API, and nothing is invented |
| Deadlines | Quoted from the posting (`lib/deadlines.ts`), with a date only when day, month and year are all written | The API has no deadline field. Of 44 open roles on 2026-12-23, one gave a date and three said "rolling" |
| Identity | "Solstice": it is winter and the goal is a summer internship, so colour goes from cool (found) to warm (interview). Ink-blue surfaces, one low sun as the accent | The first pass (graphite, one teal accent, the same tick gauge on every page) worked but looked like any dashboard. A second direction, a departures board with heavy rows, was mocked with real data and dropped: it was monotonous and its core idea needs deadlines most postings do not give |
| Drawing numbers | A different form for each question: a wide figure for a match, one dot per role on a shared scale, a bar split by weight for what makes up a score, pips for small counts, a track for progress | One gauge everywhere made unlike things look alike |
| Font | Mona Sans (OFL, served locally) replaces Geist | Its width axis gives three voices from one family: narrow for statements, normal for reading, wide for numbers. Its tabular digits are not used: they have slashed zeros |
| Motion | Motion (MIT), loaded after the page is usable, for things that travel: selection, cards between stages, tabs. Entrances are CSS. Rules are in `components/motion.tsx` | One curve, 140 to 240ms, no action waits for it, off with `prefers-reduced-motion` |
| Old addresses | `/shortlist` goes to `/applications`, `/health` to `/settings` | Bookmarks keep working |

**Consequences.**

- Dependencies: `geist` was replaced by `@fontsource-variable/mona-sans`, and `motion` was added. Run `npm install` after merging.
- Coverage tables moved from Claims to Resume Studio, health checks to Settings, and the speculative
  target list to Company Intelligence, Hiring signals.
- When Gmail is not connected, a draft cannot be read back, so it cannot be approved in the
  dashboard. The page now says so instead of leaving the space blank.
- Command Centre and Opportunities read every open posting once per hour of use to look for a deadline
  (44 small local requests, four at a time). A `deadline` field from the backend would replace this.
- Shortlist and skip show at once and roll back if refused. Undo is offered between shortlisted and
  skipped only, because the backend never returns a role to NEW.

**Changed when joined with decisions 032 to 035.** The backend now keeps real applications, so:

- The board reads them too. "Contacted" became "Sent": a submitted form or a sent message. "Interview"
  is an application in an interview or with an offer, or a reply tagged Call.
- A role with an email and an application shows once. A closed application outranks an email nobody
  answered, an open one outranks a closed email, and otherwise the one that got further is shown.
- The list where you approve resumes and answer form questions is the second Applications tab,
  `/applications/queue`.
- A job shows the full explanation of decision 035 in place of the shorter list of rules.
