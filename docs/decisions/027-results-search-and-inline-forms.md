# 027: Results by channel, Ctrl+K search, and inline forms (dashboard step 3)

## Context

Step 3 of the dashboard plan. The goals: add contacts without the CLI, replace browser pop-ups
(`window.prompt` / `window.confirm`), gather everything about one company on one page,
compare channels (email, LinkedIn, X), and make it faster to find things.

## Choices

**Results counting** (`ia.outreach.results`, `GET /results`)
- One row per *first* contact. A follow-up is part of the same conversation. A reply to the
  follow-up counts as a reply to the first email, and the time to reply is measured from the
  first email.
- Bounced emails are shown but left out of the reply rate (replies ÷ people reached).
- Manual entries (LinkedIn, X, emails sent by hand) count as replied when their outcome is set
  and is not "no reply". There is no reply timestamp for them, so their time to reply runs to
  when the owner *tagged* the outcome. That is an upper bound, marked "≈" in the UI.
- With fewer than 20 contacts on a channel, the card says the sample is too small to compare.
  Today the data is 22 emails, 0 LinkedIn and 0 X, so no comparison is possible yet.
- The chart shows people contacted per week, stacked by channel. Replies per week are in the
  tooltip and the table view, not on a second axis. Colours are the reference palette's slots
  1–3, validated with the dataviz validator in light (on #fff) and dark (on the card colour).
  In light mode, orange and aqua are below 3:1 contrast with the surface. The legend, the
  labels on the cards and the table view mean identity never depends on colour alone.

**Local date for manual entries (bug fix)**
- Manual entries carry the owner's *local* date. `recent_contacts` compared them with the UTC
  date, so between 00:00 and 05:30 IST an entry logged "today" counted as future and was left
  out of the duplicate warning. Both `recent_contacts` and `results.compute` now take
  `today=queue.local_day_start(cfg).date()` from the API. A regression test covers it.

**Search** (`GET /search`)
- A small server search: company name/id, contact name/email, outreach `#id`, at most 20 rows
  per kind. The full `/companies` list is 1.6 MB, too heavy to load for a search box.
- The palette is built from the existing shadcn Dialog and a plain input. `cmdk` (what shadcn's
  Command component uses) would be a new dependency, so it was not added.
- One dialog for the whole app, mounted in the shell. The first version gave the sidebar and
  the mobile header a listener each, and Ctrl+K opened two dialogs.

**Inline forms**
- The add-contact form uses `POST /contacts` with the same rules as `ia contact add`: a source
  is required, and the email is checked for shape only, never guessed or completed.
- On Today, a company leaves "Needs a contact" once it has an address. So the "Queue email"
  action lives in the success toast and uses a plain function rather than a mutation hook,
  because the card is already gone when it is clicked. Queueing only creates a QUEUED email;
  nothing is sent.
- Discover's hide reason, the X DM reply note and the "Mark sent" confirmation are now inline
  fields and buttons.

**Smaller changes**
- The tab title shows the number of emails waiting for approval: "(3) Today · …".
- Copy buttons are on contact emails, with a toast that shows what was copied.
- `LogManualButton` reads the clock only when its dialog opens. Reading it during render
  (including a JSX `max={today()}` prop on a closed dialog) breaks Next's prerender.
