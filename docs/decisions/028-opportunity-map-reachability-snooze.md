# 028: Opportunity map, reachability, and snooze

**Status: DECIDED (owner, 2026-12-14).** A for each of D1–D5, with three changes; see
"Decision" at the end.
Counts are from `data/ia.db` on 2026-12-14 (read-only), speculative companies only.

## Context

Dashboard step 8 adds an opportunity map (fit against reachability) and a reachability ladder on
the company page. Step 10 adds snooze. Four things in the data shape the choices:

1. **Fit is already a fixed rule with 5 values.** `discovery/fit.py` uses "domain is a target"
   (0/1) plus matched skills (0–3), so fit = 0–4. `ia daily` and "Needs a contact" already sort
   by it.

   | Fit | Companies | With a usable address |
   | --- | ---: | ---: |
   | 4 | 44 | 26 |
   | 3 | 87 | 41 |
   | 2 | 308 | 33 |
   | 1 | 1,061 | 11 |
   | 0 | 1,907 | 15 |

2. **Most companies have no contact at all:** 3,281 of 3,407 (96%).
   - 126 have an address: 10 you added, 116 found automatically. 22 of those found addresses
     are low priority (press@, off-topic inboxes).
   - 270 have founder names with LinkedIn links, and 214 of those also have X links (from YC
     pages; never fetched by the tool).
   - 56 have a company GitHub account. 12 have an approved careers page.

3. **28 companies have already been contacted.**

4. **Hiding already exists.** `ia company hide <id> --reason R` makes `ia daily` skip a
   company, with no end date.

## D1. What the map looks like

With only 5 fit values and 3,407 companies, a scatter plot puts hundreds of dots on top of each
other. The plan said scatter; the data argues against it.

- **A. Grid of counts (recommended).** Fit 0–4 across, reachability 0–4 up, so 25 cells. Each cell
  shows a count, shaded by count. Click a cell to list its companies below the grid, with a
  hover card and a link to each company. Filters: domain, and India / remote-friendly /
  abroad-onsite.
- **B. Scatter with jitter.** As originally planned, with dots spread a little inside each cell. It
  looks livelier, but you can't count anything by eye, and 1,907 dots sit at fit 0.
- **C. Scatter of fit 2+ only.** About 500 dots. Same overlap problem, just smaller.

Either way, already-contacted companies and hidden ones are left off, with a count saying so.

## D2. The reachability ladder (y axis)

What counts as "reachable", best first. "Usable" means what `ia daily` already requires: active,
not in cooldown, and not low priority.

- **A. Five levels (recommended).** Every level comes from data that already exists.

  | Level | Meaning | Count now |
  | ---: | --- | ---: |
  | 4 | An address you added yourself | 10 |
  | 3 | Found address to a person or a hiring inbox (named founder, founders@, careers@, jobs@, talent@; priority ≤ 30) | ~70 |
  | 2 | Found general inbox (hello@, team@, contact@, info@, other; priority 40–60) | ~25 |
  | 1 | No usable address, but a way in: a founder's X or LinkedIn link, a low-priority inbox, an approved careers page, or a company GitHub | ~290 |
  | 0 | Nothing | ~3,000 |

  The level 1–3 splits are approximate until the rule runs.
- **B. Three levels.** Has a usable address / has a person to look up / nothing. Simpler, but it
  hides the difference between a founder's address and info@.
- **C. Use the contact priority number directly** (10–95) as the axis. Continuous, but it puts
  "no contact" off the scale, and the numbers mean nothing to anyone reading the map.

**Alumni:** the tool has no alumni data, and finding it means reading LinkedIn, which this
project never automates. So it can only be a tick you set by hand on the company page.

- **A. Leave alumni out of the ladder (recommended).** Show the tick on the company page only.
- **B. A tick moves the company to at least level 1.**

Either way the tick needs one column, added in the same migration as snooze (D5).

## D3. Quadrant cut-offs and labels

The four quadrants are labelled email now / find a person / skip / ignore.

- **A. Fit ≥ 3, reachable ≥ 2 (recommended).** This matches "Needs a contact", which already shows
  the best-fit companies.

  | | Fit 3–4 | Fit 0–2 |
  | --- | --- | --- |
  | **Reach 2–4** | Email now (~60) | Skip: reachable, weak fit (~55) |
  | **Reach 0–1** | Find a person (~70) | Ignore (~3,200) |

- **B. Fit ≥ 2, reachable ≥ 2.** Email now grows to ~95 and Find a person to ~340. That's more
  to work through, with weaker fits mixed in.
- **C. Fit ≥ 3, reachable ≥ 3.** Email now is only person or hiring addresses (~55), and general
  inboxes count as "find a person".

**The map only shows things; it changes nothing.** It doesn't change what `ia daily` queues, which
keeps its own gates (`fit_threshold`, `auto_queue_min_skill_matches`). If you later want the
cut-offs to drive the daily run, that's a separate decision.

## D4. What snooze does

Snooze means "not this company until a date".

- **A. Snooze is a hide with an end date (recommended).**
  - `ia daily` skips the company until the date, exactly like `ia company hide`, then it comes
    back on its own.
  - It's one concept instead of two, and it reuses the code path that already skips hidden
    companies.
  - It changes which companies get picked, as agreed in the plan.
- **B. Display only.** Greys the company out on Today, the map and Shortlist, while `ia daily` can
  still queue it. Less surprising, but it doesn't do much.
- **C. Option A, plus pausing due follow-ups** for that company until the date.

**Snoozing a company you already emailed:**

- **A. Allowed, and it hides it from "Needs a contact" and the map only (recommended).** Follow-ups
  stay as they are unless you pick option C above.
- **B. Not allowed.** Snooze is only for companies you haven't contacted.

## D5. Where snooze is stored

- **A. One migration (0010) (recommended).** It adds a date column for snooze (and the alumni
  tick) to the company record. This covers companies from `companies.yaml` too, not only
  discovered ones.
- **B. Store it with the `discovered_companies` hide flag.** No change to `companies`, but
  companies from `companies.yaml` can't be snoozed.

## Recommendation in one line

D1 A, D2 A with alumni as a manual tick only, D3 A, D4 A, D5 A.

## Decision (owner, 2026-12-14)

A for each of D1–D5, with these changes:

- **D1.** Grid cells are shaded by count (one indigo ramp; 1–5, 6–30, 31–200, 200+). The
  "Email now" zone (fit ≥ 3, reach ≥ 2) has a solid outline and the "Find a person" zone
  (fit ≥ 3, reach < 2) a dashed one, each labelled.
- **D2.** The alumni tick is a separate badge next to the ladder. It never changes the level.
- **D4.** The snooze dialog has an "also pause follow-ups" checkbox, off by default. When ticked,
  due follow-ups for that company wait until the snooze ends. (Snooze itself is built in step 10.)

## How it was built (step 8)

- Storage: a separate `company_state` table (migration 0010), not columns on `companies`, because
  `companies` mirrors `companies.yaml` and is rewritten from it. Same effect as D5 A: every
  company, from the YAML or discovered, can have state. Columns: `alumni`, `alumni_note`,
  `snoozed_until`, `snooze_followups`, `snooze_reason`.
- Ladder (`ia.discovery.reach`): "usable" means what `ia daily` uses (`daily.good_contacts`:
  active, has an address, not in cool-down, not low priority). Person/hiring = priority ≤ 30.
- The map leaves out companies that were contacted, hidden or snoozed, and only shows
  speculative companies (companies with an open posting are on Opportunities).
- Skill chips: a skill links to a project only through a CONFIRMED claim tagged with that skill.
