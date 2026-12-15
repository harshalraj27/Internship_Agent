# 026 — Manual outreach log, cross-channel duplicate warning, skip reasons, reply outcomes

## Context

The owner also contacts companies outside the tool: LinkedIn, X and their own email client. Without
a record of that, the tool can email someone at a company the owner messaged yesterday. Skips and
replies were not structured, so nothing could be learned from them. Owner plan, 2026-12-13.

## Choice

- **`manual_outreach` table** (migration 0009): company (matched to a known company when the name
  matches), person, channel (`linkedin` / `x` / `email`), date, note, outcome. It records what the
  owner says they did and never contacts anyone. A manual `email` counts toward the daily email cap
  on the day it happened (`queue.sent_today`); LinkedIn and X do not.
- **Duplicate warning** (`manual.recent_contacts`): any contact with the same company in the last
  7 days on any channel. That covers:
  - emails sent, approved or sending;
  - X DMs;
  - manual entries.

  It is computed on read for every unsent email (`OutreachRow.dup_warnings`), and the dashboard
  shows it before you approve or queue. It **warns, never blocks**: the owner decides.
- **Skip reasons**: `outreach.skip_reason`, one of `wrong_domain`, `weak_contact`, `too_big`,
  `contacted_elsewhere`, `other`. It is set when the owner cancels from the dashboard and kept for
  tuning the ranking later (not used yet).
- **Reply outcomes**: `outreach.reply_outcome` and `manual_outreach.outcome`, one of `interested`,
  `call`, `referred`, `not_now`, `rejected`, `no_reply`. Owner tags only.
- **Follow-ups due**: sent emails with no reply, with days since sending and a link to the Gmail
  thread. "Due" uses `outreach.followup_after_days`.
- **Edit preview** (`POST /outreach/{id}/preview`): runs the same validator and style checks as
  `owner_edit` and saves nothing, so the dashboard can show errors while you type.
- **Re-connect Gmail** (`POST /gmail/reconnect`): starts `ia gmail auth` in the background. Google's
  consent page opens in the owner's browser. The owner still clicks through consent themselves.

## Why

These are plain tables and functions with no new services. Every check is a warning or a record,
so the owner stays in control. Storing skip reasons and outcomes now makes ranking work possible
later without guessing.
