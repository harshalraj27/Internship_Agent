# 042: Speculative emails say something real about the company again

**Context.** Decision 038 made every speculative email one fixed template, so that nothing about
the company could be wrong. The owner found the result generic, sent 16 emails with their own
wording through overrides, and on 2027-01-02 approved five samples to copy.

**Choice.**
- A company with at least one stored page gets an email written from its pages: one concrete detail
  (with its exact quote), one project, an honest limit, and the question. Home and careers pages
  (`generic`) count too, after the approved ones.
- A company with no usable page still gets the fixed shape of decision 038.
- Each email is written in its own call and cannot see the others. In a first trial 8 of 10 said
  "That made me think of my ...", so the instructions ban those lines and pick one of three orders
  from the task id. In the second trial all 10 passed the checks the first time.
- The last two lines (`closing`) stay fixed. All other checks are unchanged: only confirmed claims,
  exact quotes, 80 words, banned phrases, and the owner approves every email.
- The samples name real companies, so they live in `config/style_examples/` (not in git).
- `approvals.request_emails: false`: no "[Approve?]" email per draft. 107 were sent and 7 were
  answered by reply. The daily email lists the drafts and links to the dashboard. Replies to
  requests already sent still work. Set it to true to approve by reply again.

**Limits.** The checks cannot tell whether a connection between a project and a company is a good
one, or catch every invented feeling. The owner's approval is the check for that.
