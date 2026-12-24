// The application pipeline, computed in the browser from four real lists: jobs, applications,
// outreach and what you logged by hand. Nothing is stored: a stage is only a reading of statuses
// the backend keeps.
import type { ApplicationRow, ManualOut, OpportunityRow, OutreachRow } from "./api";

export const STAGES = [
  { key: "discovered", label: "Discovered", hint: "Roles found, not decided yet" },
  { key: "shortlisted", label: "Shortlisted", hint: "Roles you want to pursue" },
  { key: "preparing", label: "Preparing", hint: "An application or a message is being prepared, or waits for you" },
  { key: "contacted", label: "Sent", hint: "An application or a message is out, waiting for an answer" },
  { key: "talking", label: "In conversation", hint: "They replied and it is open" },
  { key: "interview", label: "Interview", hint: "Interviews, offers and replies you tagged “Call”" },
  { key: "closed", label: "Closed", hint: "Declined, bounced, skipped or no longer open" },
] as const;
export type Stage = (typeof STAGES)[number]["key"];

export type Item = {
  key: string;
  stage: Stage;
  companyId: string | null;
  company: string;
  title: string; // the role, or what kind of contact it is
  note: string; // why it is in this stage, in words
  at: string; // last change, for sorting and "3 d ago"
  href: string;
  role?: OpportunityRow;
  mail?: OutreachRow;
  app?: ApplicationRow;
  track: (Stop | null)[]; // one per STOPS entry; null means the step does not apply
};

const ANSWERED = ["INTERVIEW", "OFFER", "REJECTED"];
const SUBMITTED = ["SUBMITTED", "WITHDRAWN", ...ANSWERED];
export const STOPS = ["Found", "Shortlisted", "Written", "Sent", "Followed up", "Replied"] as const;
export type Stop = { done: boolean; at?: string | null };
// Dates only where the backend keeps one: it does not record when a role was shortlisted or an email written.
function trackOf(role?: OpportunityRow, msgs?: OutreachRow[], rootId?: number, app?: ApplicationRow): (Stop | null)[] {
  const root = msgs?.find((m) => m.id === rootId);
  const written = !!root && (!!root.sent_at || !["QUEUED", "AWAITING_AI", "CANCELLED"].includes(root.status));
  const followed = msgs?.filter((m) => m.id !== rootId && m.sent_at).map((m) => m.sent_at!).sort().at(-1);
  const replied = msgs?.map((m) => m.replied_at).find(Boolean);
  return [
    role ? { done: true, at: role.first_seen_at } : null,
    role ? { done: role.status === "SHORTLISTED" } : null,
    { done: written || (!!app && app.status !== "PREPARING") },
    { done: !!root?.sent_at || SUBMITTED.includes(app?.status ?? ""), at: root?.sent_at },
    app && !msgs ? null : { done: !!followed, at: followed },
    { done: !!replied || ANSWERED.includes(app?.status ?? ""), at: replied },
  ];
}

export const KIND: Record<OutreachRow["kind"], string> = {
  cold: "Cold email",
  referral: "Referral request",
  application: "Application email",
  speculative: "Speculative email",
  followup: "Follow-up",
  x_dm: "X message",
};
const CLOSED_OUTCOME: Record<string, string> = { rejected: "Rejected", not_now: "Not now", no_reply: "No reply" };
const PREPARING: Record<string, string> = {
  QUEUED: "Queued for the next batch",
  AWAITING_AI: "Being written in a batch",
  READY: "Written, no Gmail draft yet",
  DRAFTED: "Waiting for your approval",
  NEEDS_HUMAN_EDIT: "Needs your edit",
  APPROVED: "Approved, waiting to send",
};

export function outreachStage(status: string, outcome: string | null | undefined): { stage: Stage; note: string } {
  if (outcome && CLOSED_OUTCOME[outcome]) return { stage: "closed", note: CLOSED_OUTCOME[outcome] };
  if (outcome === "call") return { stage: "interview", note: "Call" };
  if (outcome === "interested" || outcome === "referred")
    return { stage: "talking", note: outcome === "referred" ? "Referred you" : "Interested" };
  if (status === "REPLIED") return { stage: "talking", note: "Replied, not tagged yet" };
  if (status in PREPARING) return { stage: "preparing", note: PREPARING[status] };
  if (status === "BOUNCED") return { stage: "closed", note: "Bounced" };
  if (status === "CANCELLED") return { stage: "closed", note: "Cancelled" };
  if (status === "NEEDS_MANUAL_CHECK") return { stage: "contacted", note: "Check in Gmail whether it was sent" };
  return { stage: "contacted", note: "No reply yet" };
}

const APPLICATION: Record<string, { stage: Stage; note: string }> = {
  PREPARING: { stage: "preparing", note: "Application being prepared" },
  READY: { stage: "preparing", note: "Application ready for your approval" },
  APPROVED: { stage: "preparing", note: "Approved: open the form and submit" },
  SUBMITTED: { stage: "contacted", note: "Application submitted" },
  INTERVIEW: { stage: "interview", note: "Interview" },
  OFFER: { stage: "interview", note: "Offer" },
  REJECTED: { stage: "closed", note: "Application rejected" },
  WITHDRAWN: { stage: "closed", note: "You withdrew" },
  SKIPPED: { stage: "closed", note: "Application skipped" },
  EXPIRED: { stage: "closed", note: "Posting closed before you applied" },
};
export const applicationStage = (status: string) => APPLICATION[status] ?? { stage: "preparing" as Stage, note: status };

// Which of the two speaks for a role that has both. A closed application outranks an email nobody
// answered; an open one outranks a closed email; otherwise the one that got further.
function appLeads(app: Stage, mail: Stage): boolean {
  const at = (k: Stage) => STAGES.findIndex((s) => s.key === k);
  if (app === "closed") return at(mail) < at("talking");
  return mail === "closed" || at(app) >= at(mail);
}

function roleStage(o: OpportunityRow): { stage: Stage; note: string } {
  if (o.status === "SHORTLISTED") return { stage: "shortlisted", note: "Shortlisted" };
  if (o.status === "SKIPPED") return { stage: "closed", note: "Skipped" };
  if (o.status === "CLOSED") return { stage: "closed", note: "Posting closed" };
  return { stage: "discovered", note: "New" };
}

// One item per conversation: a follow-up belongs to the email it follows, and a job with outreach or
// an application moves along with it instead of appearing twice.
export function buildPipeline(roles: OpportunityRow[], outreach: OutreachRow[], manual: ManualOut[], apps: ApplicationRow[]): Item[] {
  // Like a cancelled email, a skipped application says nothing about the job: the job keeps its stage.
  const appOf = new Map(apps.filter((a) => a.status !== "SKIPPED").map((a) => [a.opportunity_id, a]));
  const byId = new Map(outreach.map((r) => [r.id, r]));
  const rootOf = (r: OutreachRow): OutreachRow => {
    let cur = r;
    for (let i = 0; i < 10 && cur.parent_id != null && byId.has(cur.parent_id); i++) cur = byId.get(cur.parent_id)!;
    return cur;
  };
  const threads = new Map<number, OutreachRow[]>();
  for (const r of outreach) {
    const root = rootOf(r).id;
    threads.set(root, [...(threads.get(root) ?? []), r]);
  }
  const roleById = new Map(roles.map((o) => [o.id, o]));
  const usedRoles = new Set<number>();
  const items: Item[] = [];
  for (const [rootId, msgs] of threads) {
    const root = byId.get(rootId)!;
    const answered = msgs.find((m) => m.reply_outcome) ?? msgs.find((m) => m.status === "REPLIED");
    const lead = answered ?? root;
    const s = outreachStage(lead.status, lead.reply_outcome);
    const nextUp = s.stage === "contacted" ? msgs.find((m) => m.id !== rootId && m.status in PREPARING) : undefined;
    const followed = msgs.filter((m) => m.id !== rootId && m.sent_at).length;
    const role = root.opportunity_id != null ? roleById.get(root.opportunity_id) : undefined;
    // A cancelled message says nothing about the job itself, so the job keeps its own stage.
    if (role && root.status !== "CANCELLED") usedRoles.add(role.id);
    // With two conversations about one role, the application goes with the first.
    const app = root.status !== "CANCELLED" && root.opportunity_id != null ? appOf.get(root.opportunity_id) : undefined;
    if (app) appOf.delete(app.opportunity_id);
    const ahead = app && appLeads(applicationStage(app.status).stage, s.stage) ? app : undefined;
    items.push({
      key: `m${rootId}`,
      ...s,
      note: nextUp
        ? `Follow-up ${nextUp.status === "AWAITING_AI" ? "being written" : PREPARING[nextUp.status].toLowerCase()}`
        : s.stage === "contacted" && followed && s.note === "No reply yet"
          ? `No reply after ${followed} follow-up${followed === 1 ? "" : "s"}`
          : s.note,
      companyId: root.company_id,
      company: root.company_name,
      title: root.role_title ?? KIND[root.kind],
      at: [...msgs.map((m) => m.replied_at ?? m.sent_at ?? m.updated_at), ...(app ? [app.updated_at] : [])].sort().at(-1)!,
      href: `/outreach/${rootId}`,
      role,
      mail: root,
      app,
      track: trackOf(role, msgs, rootId, app),
      ...(ahead && { ...applicationStage(ahead.status), title: ahead.title, href: `/applications/${ahead.id}` }),
    });
  }
  for (const a of appOf.values()) {
    const role = roleById.get(a.opportunity_id);
    usedRoles.add(a.opportunity_id);
    items.push({
      key: `a${a.id}`,
      ...applicationStage(a.status),
      companyId: role?.company_id ?? null,
      company: a.company,
      title: a.title,
      at: a.updated_at,
      href: `/applications/${a.id}`,
      role,
      app: a,
      track: trackOf(role, undefined, undefined, a),
    });
  }
  for (const o of roles) {
    if (usedRoles.has(o.id)) continue;
    items.push({
      key: `r${o.id}`,
      ...roleStage(o),
      companyId: o.company_id,
      company: o.company_name,
      title: o.title,
      at: o.first_seen_at,
      href: `/opportunities/${o.id}`,
      role: o,
      track: trackOf(o),
    });
  }
  for (const m of manual)
    items.push({
      key: `h${m.id}`,
      ...outreachStage("SENT", m.outcome),
      companyId: m.company_id,
      company: m.company_name,
      title: `${m.channel === "linkedin" ? "LinkedIn" : m.channel === "x" ? "X" : "Email"} to ${m.person}`,
      at: m.happened_on,
      href: m.company_id ? `/companies/${encodeURIComponent(m.company_id)}` : "/pipeline",
      track: [null, null, null, { done: true, at: m.happened_on }, null, { done: !!m.outcome && m.outcome !== "no_reply" }],
    });
  return items;
}

// Roles that cannot be acted on: ruled out by eligibility, or research posts outside the target.
export const ruledOut = (o: OpportunityRow) => o.verdict === "INELIGIBLE" || o.is_research;

// Best match first: roles you can actually take, then by score.
const RANK: Record<string, number> = { ELIGIBLE: 0, UNCERTAIN: 1, INELIGIBLE: 2 };
export const byMatch = (a: OpportunityRow, b: OpportunityRow) =>
  (RANK[a.verdict ?? ""] ?? 1) - (RANK[b.verdict ?? ""] ?? 1) || (b.score ?? -1) - (a.score ?? -1);
