# 034: Thin evidence, stated conditions, and what is prepared automatically

**Status.** Implemented on branch `feature/autopilot` after the owner's pre-deployment review.

**Context.** Seven open jobs scored exactly 92. Three of them, and other jobs near the top, had
conditions the owner may not meet that were shown as "not stated".

## Fit score

92 was the ceiling for a job outside India (30 + 25 + 20 + 15 + 2). A job reached it when every
skill read from it matched, and all seven had only one or two skills to match. One matched skill
counted as much as eight.

A skill or project result above neutral (0.5) is now pulled towards neutral by one imaginary unit
(`evidence_prior: 1` in `scoring.yaml`): `(matched + 0.5) / (total + 1)`. A full match on 1 skill
counts 0.75, on 5 counts 0.92. Results at or below neutral stay as they were, so a missing skill
never gains points. This is additive smoothing, applied in one direction. The weights did not change.

| 144 open jobs, copy of the live data | Before | After |
|---|---|---|
| Score of 90 or more | 8 | 0 |
| Score of 60 or more | 55 | 48 |
| Different scores | 70 | 73 |

Rejected: rescaling scores to spread them (invents differences), lowering the constant dimensions
(changes the owner's weights), a cap on thin jobs (a cliff).

**Limit.** Jobs with equal evidence still tie. The rest of the clustering comes from how few skills
are read from each posting. Only 30 labelled jobs (`ia eval jds`) can show whether the order is right.

## Eligibility rules (version e2)

Read from the posting's own sentences, in addition to the extractor's fields:

| Condition | Result |
|---|---|
| Graduation window, by month ("before Summer 2028") | outside: INELIGIBLE. One month outside: UNCERTAIN, ask the employer. The two readings disagree: UNCERTAIN |
| Only postgraduate degrees named | INELIGIBLE |
| Student of a university in another country | INELIGIBLE, or UNCERTAIN when another route is named |
| Visa sponsorship offered | still UNCERTAIN, but recorded |

On the 144 jobs: 15 more are INELIGIBLE and 1 wrong rejection is gone. The deciding sentence of each changed job was read by hand.

## Eligibility rules (version e4): stated, inferred, or not said

**Context.** The pre-merge audit read every rejection among 103 stored jobs, and 1,032 sentences about
work permission from 179 public boards. Four rejections had no stated basis: MongoDB Dublin
("sponsorship may be available"), Scale AI Doha (it supports the visa application), Snowflake Warsaw (the
AI reader returned graduation year 2027, which no sentence says) and Datadog Paris (only a full-time start
date). Two of Rubrik's stated conditions, CGPA 8 and "Circuital branches only", were not reported.

The stored verdict keeps its three values, so there is no migration. `eligibility.status` derives five
answers from the stored reasons, and `decision.eligibility` returns them:

| Answer | When |
|---|---|
| eligible | every condition read is met, from the posting's words |
| ineligible | a stated condition fails: sponsorship ruled out, citizens or US persons only, "US based applicants only", degree level, a university elsewhere, graduation date |
| likely_ineligible | permission to work is asked for and sponsorship is not mentioned; or a date or branch rule that is only suggested |
| permission_unconfirmed | permission to work is the only open question |
| unknown | anything else is open, including a graduation date that is not stated |

- **Permission is read from the posting itself**, with or without the AI reader. In order: sponsorship ruled
  out, applicants' location, citizenship, sponsorship offered, sponsorship possible, permission asked for.
  A sentence that offers and one that refuses give "permission unconfirmed", with the refusal shown.
- "Must be authorized to work in the US", with nothing about sponsorship, is still INELIGIBLE (SPEC §6), so it
  is not prepared. It is shown as "Likely not eligible", with the question to ask.
- "Based in San Francisco" is where the job is, not a permit rule. For a remote job, "must be based in the
  US" is a rule about applicants.
- **A graduation year from the AI reader needs a sentence that says so**, whether it accepts or rejects.
- "Ph.D." no longer ends a sentence, so "a Ph.D. or bachelor's degree" is read whole.
- CGPA is always UNCERTAIN: yours is not in the settings. A posting for named branches only is held back.

Result against e3: 5 of 103 verdicts changed (two of them MongoDB Dublin), all from INELIGIBLE to
UNCERTAIN. No weight changed. None of the five is prepared automatically.

Against e1, the rules of the live app on 2026-12-24, 22 of the 103 change. All were read in the posting:

- 7 rejections are lifted: the five above, Ramp ("graduating December 2027 or later") and Gecko Robotics
  Pittsburgh (an "onsite" sentence read as a permit rule).
- 15 become INELIGIBLE on a stated requirement: ten ask for a master's or PhD (two of them a PhD only, one
  also a university in Canada), five for a university in Canada or Mexico. No bachelor's route is named in
  any of the degree cases. 11 of the 15 are shortlisted; the shortlist itself is not changed.

**Limits.** The wording is matched, not understood. What an unusual sentence leads to depends on its subject:

- Graduation date: not recognised, so the date counts as not stated and the answer is "unknown".
- Permission to work abroad, unclear or contradictory: "permission unconfirmed" when nothing else is open,
  "unknown" when something else is, such as the graduation date. The two are different answers: the first
  says that permission is the only open question.
- Degree level or enrolment: "unknown" when the sentence has a form the e5 check knows (next section). A
  form that neither knows is still not flagged, so the job can be "eligible".

A US-only paragraph in a posting for another country can still be read as a rule. Start dates outside the
summer are noticed only in the title.

## Education conditions no rule can decide (versions e5 to e8)

**Context.** "This one is for people deep into their dissertation." and "You study at TU Munich." came out
"eligible". The two education rules read a sentence only if it has a listed study word ("pursuing",
"enrolled", "graduat…"), and act only if it also names a listed degree or a listed country. Any other
sentence was dropped without a trace, and an accepted graduation date alone then made the job "eligible".
"M.Tech./M.S./Ph.D. in AI/ML" and "Currently pursuing a graduate degree" were dropped the same way.

**Choice.** When those rules find nothing, `unread_studies` looks for a condition put to the applicant: a
dissertation or thesis, a named university, a postgraduate degree, a degree already completed, a year of
study, another kind of student (high school, co-op programme), or "pursuing a …" with a word no rule knows.
It adds a reason, `education_unclear`, with the sentence.

- **It can only answer "unknown", never "ineligible".** "Not eligible" says that the posting states a
  condition and the owner fails it. "Unknown" says that the posting asks for something and no rule can tell
  whether the owner meets it. A pattern match is enough for the second and not for the first.
- A stated failure still decides: "ineligible" and "likely not eligible" are not softened. "Permission
  unconfirmed" becomes "unknown", because permission is no longer the only open question.
- **Mandatory or preferred.** A wish is not a condition: "preferred", "a plus", "ideally", "also encouraged
  to apply", or a line under a heading such as "Nice to have". The wish covers its own clause only, so "You
  study at TU Munich; German is a plus" is still flagged.
- Not a condition either: the education of founders or colleagues, universities as customers or partners,
  research as a task, pay by degree, "a PhD is not required", and "bachelor's or master's".
- "Bachelor's degree required" is met by a student of a bachelor's programme. "You hold a bachelor's degree"
  is unknown.
- A master's or PhD "or equivalent experience" is now UNCERTAIN; it was INELIGIBLE. The enrolment rule already
  treated another route this way.
- It counts as a condition the posting names, so the job is not prepared without the owner's click.

**Result of e5 against e4.** On the 103 stored jobs no verdict and none of the five answers changes, and no job
was "eligible" before or after. Seven jobs gain the reason. Two are shortlisted, Snowflake Berlin (year of
study) and Bitmovin (diploma thesis): they stay shortlisted, but now wait for "Prepare application".

As a wider test, 875 intern-like postings from 179 public boards were run as if each were in India and
accepted a 2028 graduation: 86 of 596 "eligible" became "unknown". Most name a year of study ("rising
senior"). The settings hold a graduation date and no year of study, so this is not guessed.

**What e6 changes.** An audit of e5 read all 86 flags and searched the other 510 postings for misses.

- **A preference hides only what it describes.** "Currently enrolled in a full-time graduate program, ideally
  in Business" was dropped whole. "Ideally" now takes away the words after it; "preferred" and "a plus" take
  away the words before them, back to the last thing asked for. The rest of the sentence is still read. When
  a sentence states a preference, the degree and enrolment rules answer "unknown" at most.
- **Every condition is kept, the strictest first**: a named university, a postgraduate degree, another kind
  of student, a degree already completed, a thesis, a year of study, unknown studies. ISO New England showed
  "completed at least the first year of college" and hid "Minimum Education Level: PhD". Conditions are also
  listed beside a stated failure, so a contradiction is visible; the failure still decides. At most ten are
  kept, the strictest.
- **Preferences and other routes are shown** under "Also checked" (`education_note`). They are read from the
  posting when the page is opened, are not stored, and never touch the verdict.
- **New wordings**: rising undergraduate or college senior, semesters completed, junior or senior years, law
  students (1L, 2L, J.D.), "Graduate Student", "Minimum Education Level: Masters".
- **A thesis is a condition only when it is asked for.** "Support them in writing their diploma thesis"
  (Bitmovin) is an offer. "You will write your thesis with us" is a condition.

**Result of e6 against e5.** No verdict and none of the five answers changes on the 103 stored jobs. One
flag goes: Bitmovin is no longer held back by it, and stays "unknown" for its location and graduation year.
On the public postings, 13 more are "unknown" (the 13 misses the audit had found) and Bitmovin is no longer
flagged; the other 497 are unchanged. The wordings were written against these same postings, so this is not
a measure of how many conditions are missed elsewhere.

**What e7 fixes.** Two defects that a browser audit of e6 found.

- **A preference reaches no further than its own phrase.** "Must be a rising senior, final-year students
  preferred" lost its condition: e6 would not split a sentence when the preferred part held a word such as
  "students" or "candidates", so all of it became the wish. Now the wish is the last phrase before the word
  of preference, or the whole list that phrase ends ("statistics, or a related field"). It never reaches
  over words that put a condition ("must", "pursuing", "enrolled", "you are"). Both parts are shown, the
  preference by its own words.
- **"Or you have equivalent experience" is another route**, also as a sentence of its own after the
  condition. It is quoted under "Also checked" and the condition stays. "Or equivalent degree", equivalent
  experience in a skill, and "only applicants with a permit will be considered" are not routes. An
  equivalent-experience route turns "ineligible" for a postgraduate-only posting into "unknown", as before.

**Result of e7 against e6.** No verdict and none of the five answers changes on the 103 stored jobs, the 875
public postings or 2,100 other public job ads. One posting gains a condition (ISO New England, already
"unknown"), one gains a route (Forward Networks), and three no longer call an equivalent degree a route.

**What e8 fixes.** "If you're pursuing a PhD, that's a plus" was "ineligible". Two definitions of a preference
existed: the postgraduate-only rule used an old list of five phrases and never asked the parser described
above. Even "pursuing a PhD" under "Nice to have:" was a rejection. That rule now reads only what the parser
leaves as asked for.

- "That", "it" and "this" point back to the "if" clause, or to the sentence before when "That's a plus." stands
  alone. A sentence with "must", "required" or "only" stays a condition.
- "Not required" takes away the phrase before it. "Not a plus" and "not optional" are not preferences.
- A posting that both asks for a PhD and calls something else a plus is still "ineligible".

**Result of e8 against e7.** Nothing changes on the 103 stored jobs. Four public postings change, all because
the sentence stands in a list of extras: Hermeus goes from "ineligible" to "unknown", and three Basis Research
jobs, which are not internships, from "unknown" to "eligible".

**Limits.** These are patterns, so a condition in yet another form can still be missed, and a mention can be
flagged by mistake; the second costs the owner one sentence to read. A minimum number of completed years ("at
least 1 year of university") is not flagged.

## What is prepared without asking

Geography stays 10 points of the score, as the owner set. It is a preference, not proof of
eligibility. Work permission decides whether the tool spends effort by itself:

- India, remote with no country named, or a posting that offers visa sponsorship: prepared.
- Any other job abroad: listed, not prepared, until the owner shortlists it. `[apply] abroad = true`
  turns this off.
- Research internships, and jobs where no skill of the owner was found: not prepared unless shortlisted.
- A posting that names a condition the owner may not meet (graduation window, enrolment, studies): not
  prepared even when shortlisted. The Prepare button still works.
