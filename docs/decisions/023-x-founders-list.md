# 023 - X founders list (owner, 2026-12-11)

**Context.** The owner wants to DM founders in X by hand and needs a list of profiles.

**Choice.** `ia x-founders` and a Today panel list target-domain companies that were never
contacted and are not hidden, India/remote first, then by fit. Founder links come from
`discovered_companies.links_json`, stored when YC pages were read. Nothing is fetched. A company
needs at least one founder X link to be listed; the count without one is shown.

**Mark sent** records an `x_dm` outreach directly in SENT (no draft, so none of the draft
states apply). It removes the company from this list and the email queue. It counts toward the
daily cap but is never refused by it: the DM is already out, and an unrecorded DM could be
followed by an email to the same company.

**Also fixed.** `ia sync` queued an email follow-up for any SENT outreach, DMs included.
DMs now get no automatic follow-up.

**Filling the gap** (owner, 2026-12-11). Links existed only for companies that had had a contact
search (41 of 669, none in India). `ia x-founders --fetch` reads the YC page of each uncontacted
India/remote target company with no stored links, one a second, and stops on 403/429. First run:
205 pages, 202 stored, 152 with a founder X link. Companies without a YC page, and
abroad-onsite ones, are not read.
