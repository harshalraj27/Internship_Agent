# 040: More suitable roles, and applying first

**Context.** On 2026-12-29 there were 5 applications and 1 interview, against 42 first emails and 2
replies. The interview came from Wellfound, which the tool cannot read. Of 791 open roles, 38 were
shortlisted and 2 of those applied to. After removing roles that cannot be taken, almost none of the
suitable ones were in India or remote.

**Decided.**
- **Broader skills count for jobs** (`config/implied_skills.yaml`): confirmed NLI work now meets "asks
  for NLP". Only true definitions are listed. It is used to score jobs, to explain a job's fit, and to
  choose which confirmed claims an email about that job is offered. It adds no fact to the profile, and
  company targeting, email checks and tailoring go by the confirmed skills alone. Weights are unchanged.
- **`ia profile gaps`** lists the skills suitable open jobs ask for that no confirmed fact shows.
  `profile attest` now also takes `--kind achievement` and tags the skills the statement names. The claim
  is still PROPOSED until the owner confirms it.
- **Remote, but only for another country** (rules e9): "Remote (Europe)" and "can be based anywhere in
  the U.S." are now "ineligible". Left alone: a sentence that also names the world or Asia, one about the
  company's own team, offices or customers, a preference, time zones ("Remote (US time zones)"), and any
  posting that calls the job remote in India too. A wrong "no" hides a job, so doubt stays "check".
  It goes by the posting's own location field, because the extractor files "U.S." as a location, which had
  switched the check off.
- **Job-alert emails** (`opportunities/alerts.py`, `ia alerts`, and a step of `ia daily`): internships
  named in alerts from LinkedIn, Wellfound, Internshala and Unstop become open roles. Only those senders'
  mail is opened. The sites are never visited: a tracking link is decoded, not followed. The text goes to
  no AI. A job already found on the company's own board is not added twice. A job no alert has named for
  30 days closes, unless the owner shortlisted it or started an application.
- **Those sites are never automated**: Wellfound joined the blocked hosts, and the form filler now
  refuses all of them, also inside another site's page.
- **"Apply to these next"** on the dashboard and in the digest email: up to five roles, India and remote
  first, then the shortlist, close deadlines and score, with the number of applications submitted today
  against `[apply] daily_target` (2). Roles abroad appear only when shortlisted
  (replaced by decision 041). Research internships are
  labelled, and come after the others. It changes no shortlist decision and starts nothing.

**Why not.** "Solves problems" does not imply "algorithms", and "uses PyTorch" does not imply "deep
learning": those need the owner's own statement. Opening the alert links would mean automating sites
that forbid it (rule 8).

**Limits.**
- The alert reader was written without a real alert email, from the sites' public link shapes. It names
  each email it could read no job from. Check the first ones with `ia alerts`.
- An alert gives no description, so its role is scored without one and is never prepared automatically.
- If the same job later appears on the company's own board, both are listed until the alert's copy closes.
- The daily count only knows applications marked submitted, or confirmed by an email.
