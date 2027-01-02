// Thin typed client over the FastAPI backend. Types come from lib/api-types.ts,
// generated from the backend's OpenAPI schema with `npm run gen:api`.
import type { components } from "./api-types";

type S = components["schemas"];
export type Health = S["Health"];
export type DoctorCheck = S["DoctorCheck"];
export type Claim = S["ClaimOut"];
export type Conflict = S["ConflictOut"];
export type Variant = S["VariantOut"];
export type CoverageLine = S["CoverageLine"];
export type Project = S["ProjectOut"];
export type Evidence = S["EvidenceOut"];

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, { cache: "no-store", ...init });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new Error(`${path}: ${detail}`);
  }
  return (await res.json()) as T;
}

// Owner actions always send JSON: the API rejects anything else (CORS preflight protection).
const send = <T>(method: "POST" | "PATCH", path: string, body: unknown) =>
  request<T>(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const getHealth = () => request<Health>("/health");
export const getDoctor = () => request<DoctorCheck[]>("/doctor");

export const listClaims = () => request<Claim[]>("/profile/claims");
export const listConflicts = () => request<Conflict[]>("/profile/conflicts");
export const listVariants = () => request<Variant[]>("/profile/variants");
export const listProjects = () => request<Project[]>("/profile/projects");
export const getEvidence = (skill: string) =>
  request<Evidence[]>(`/profile/evidence?skill=${encodeURIComponent(skill)}`);

export const confirmClaim = (id: string, note?: string) =>
  send<Claim>("POST", `/profile/claims/${encodeURIComponent(id)}/confirm`, { note: note ?? null });
export const rejectClaim = (id: string, reason: string) =>
  send<Claim>("POST", `/profile/claims/${encodeURIComponent(id)}/reject`, { reason });
export const editClaim = (id: string, text: string) =>
  send<Claim>("PATCH", `/profile/claims/${encodeURIComponent(id)}`, { text });
export const confirmGroup = () =>
  send<string[]>("POST", "/profile/claims/confirm-group", { group: "self-attested" });

// ---- Phase 2: opportunities, companies (speculative targets), pages
export type OpportunityRow = S["OpportunityRow"];
export type OpportunityDetail = S["OpportunityDetail"];
export type Decision = S["Decision"];
export type Finding = S["Finding"];
export type CompanyRow = S["CompanyRow"];
export type CompanyDetail = S["CompanyDetail"];
export type AddJob = S["AddIn"];

export const listOpportunities = () => request<OpportunityRow[]>("/opportunities");
export const getOpportunity = (id: number) => request<OpportunityDetail>(`/opportunities/${id}`);
export const setOpportunityStatus = (id: number, status: "SHORTLISTED" | "SKIPPED" | "NEW") =>
  send<OpportunityRow>("POST", `/opportunities/${id}/status`, { status });
export type LabelIn = S["LabelIn"];
// Send only the part being set; null clears it.
export const labelOpportunity = (id: number, body: Partial<LabelIn>) =>
  send<OpportunityDetail>("POST", `/opportunities/${id}/label`, body);
export const addOpportunity = (body: AddJob) => send<OpportunityDetail>("POST", "/opportunities", body);
export const listCompanies = () => request<CompanyRow[]>("/companies");
export const getCompany = (id: string) => request<CompanyDetail>(`/companies/${encodeURIComponent(id)}`);
export const decideCompanyProfile = (id: string, status: "approved" | "rejected") =>
  send<string[]>("POST", `/companies/${encodeURIComponent(id)}/profile/decide`, { status });
export const decideCompanyPages =(id: string, status: "approved" | "rejected", url?: string) =>
  send<string[]>("POST", `/companies/${encodeURIComponent(id)}/pages/decide`, { status, url: url ?? null });

// ---- Phase 3: contacts, outreach, Gmail, Today / Pipeline
export type Contact = S["ContactOut"];
export type ContactIn = S["ContactIn"];
export type OutreachRow = S["OutreachRow"];
export type OutreachDetail = S["OutreachDetail"];
export type QueueIn = S["QueueIn"];
export type Today = S["Today"];
export type Pipeline = S["Pipeline"];
export type ActionOut = S["ActionOut"];
export type BatchOut = S["BatchOut"];
export type SentenceOut = S["SentenceOut"];

export const listContacts = (companyId?: string) =>
  request<Contact[]>(companyId ? `/contacts?company_id=${encodeURIComponent(companyId)}` : "/contacts");
export const addContact = (body: ContactIn) => send<Contact>("POST", "/contacts", body);
export const importContacts = (csv_text: string) =>
  send<{ added: string[]; skipped: string[]; failed: string[] }>("POST", "/contacts/import", { csv_text });
export const setContactStatus = (id: number, status: "active" | "blacklisted") =>
  send<Contact>("POST", `/contacts/${id}/status`, { status });

export const listOutreach = () => request<OutreachRow[]>("/outreach");
export const getOutreach = (id: number) => request<OutreachDetail>(`/outreach/${id}`);
export const queueOutreach = (body: QueueIn) => send<OutreachRow>("POST", "/outreach", body);
export const editOutreach = (
  id: number,
  body: { subject: string; sentences: Record<string, unknown>[]; override_reason?: string | null },
) => send<OutreachDetail>("POST", `/outreach/${id}/edit`, body);
export const resetOutreach = (id: number) => send<OutreachRow>("POST", `/outreach/${id}/reset`, {});
export const SKIP_REASONS = [
  ["wrong_domain", "Wrong domain"],
  ["weak_contact", "Weak contact"],
  ["too_big", "Too big"],
  ["contacted_elsewhere", "Contacted elsewhere"],
  ["other", "Other"],
] as const;
export type SkipReason = (typeof SKIP_REASONS)[number][0];
export const cancelOutreach = (id: number, reason: string, skip_reason?: SkipReason) =>
  send<OutreachRow>("POST", `/outreach/${id}/cancel`, { reason, skip_reason: skip_reason ?? null });

export const OUTCOMES = [
  ["interested", "Interested"],
  ["call", "Call"],
  ["referred", "Referred"],
  ["not_now", "Not now"],
  ["rejected", "Rejected"],
  ["no_reply", "No reply"],
] as const;
export type Outcome = (typeof OUTCOMES)[number][0];
export const setReplyOutcome = (id: number, outcome: Outcome | null) =>
  send<OutreachRow>("POST", `/outreach/${id}/outcome`, { outcome });
export type PreviewOut = S["PreviewOut"];
export const previewEdit = (id: number, subject: string, sentences: Record<string, unknown>[]) =>
  send<PreviewOut>("POST", `/outreach/${id}/preview`, { subject, sentences });
export type ManualOut = S["ManualOut"];
export type ManualIn = S["ManualIn"];
export const listManual = () => request<ManualOut[]>("/manual");
export const logManual = (body: ManualIn) => send<ManualOut>("POST", "/manual", body);
export const setManualOutcome = (id: number, outcome: Outcome | null) =>
  send<ManualOut>("POST", `/manual/${id}/outcome`, { outcome });
export type TimelineItem = S["TimelineItem"];
export const companyTimeline = (id: string) =>
  request<TimelineItem[]>(`/companies/${encodeURIComponent(id)}/timeline`);
export const reconnectGmail = () => send<ActionOut>("POST", "/gmail/reconnect", {});
export type FollowupDue = S["FollowupDue"];
export const exportOutreach = () => send<ActionOut>("POST", "/outreach/export", {});
export const pushDrafts = () => send<ActionOut>("POST", "/outreach/drafts", {});
// Approving never sends by itself (decision 025): the email becomes APPROVED for the exact hash
// you were shown and goes out after the undo period, inside the send window, under the cap.
export const approveOutreach = (id: number, content_hash: string) =>
  send<ActionOut>("POST", `/outreach/${id}/approve`, { content_hash });
export const undoApproval = (id: number) => send<ActionOut>("POST", `/outreach/${id}/undo`, {});
// Records that you opened this exact version: only opened emails can be bulk-approved.
export const markOpened = (id: number, content_hash: string) =>
  send<ActionOut>("POST", `/outreach/${id}/opened`, { content_hash });
export type BulkResult = S["BulkResult"];
export const approveBulk = (items: { id: number; content_hash: string }[]) =>
  send<BulkResult[]>("POST", "/outreach/approve-bulk", { items });
export const resolveOutreach = (id: number, sent: boolean, note: string) =>
  send<ActionOut>("POST", `/outreach/${id}/resolve`, { sent, note });
export const syncGmail = () => send<ActionOut>("POST", "/sync", {});
// Defaults keep the page working against an API started before decision 025 (restart `ia serve`).
export const getToday = () =>
  request<Today>("/today").then((t) => ({
    ...t,
    approved: t.approved ?? [],
    send_window: t.send_window ?? ["09:00", "21:00"],
    in_window: t.in_window ?? false,
    next_send: t.next_send ?? null,
    followups_due: t.followups_due ?? [],
    manual_recent: t.manual_recent ?? [],
  }));
export const getPipeline = () => request<Pipeline>("/pipeline");
export const listBatches = () => request<BatchOut[]>("/batches");

// ---- Phase 4: discovery, proposed contacts, X manual assist, Today extras
export type DiscoverRow = S["DiscoverRow"];
export type ProposedContact = S["ProposedContact"];
export type XIn = S["XIn"];
export type XOut = S["XOut"];
export type DmOut = S["DmOut"];
export type TodayExtra = S["TodayExtra"];

export const listDiscover = (bucket?: string, hidden = false) =>
  request<DiscoverRow[]>(`/discover?hidden=${hidden}${bucket ? `&bucket=${bucket}` : ""}`);
export const hideCompany = (id: string, hidden: boolean, reason: string) =>
  send<null>("POST", `/companies/${encodeURIComponent(id)}/hide`, { hidden, reason });
export const listProposedContacts = () => request<ProposedContact[]>("/contacts/proposed");
export const addFromX = (body: XIn) => send<XOut>("POST", "/x", body);
// The tool never sends DMs: copy, then tell it you sent it yourself in X.
export const dmCopy = (id: number) => send<DmOut>("POST", `/outreach/${id}/dm-copy`, {});
export const dmSent = (id: number) => send<DmOut>("POST", `/outreach/${id}/dm-sent`, {});
export const dmReply = (id: number, note: string) => send<DmOut>("POST", `/outreach/${id}/dm-reply`, { note });
export type XFounders = S["XFounders"];
export const getXFounders = () => request<XFounders>("/x-founders");
export const xFounderSent = (company: string, founder: string) =>
  send<DmOut>("POST", `/x-founders/${encodeURIComponent(company)}/sent`, { founder });
export const getTodayExtra = () => request<TodayExtra>("/today/extra");
export type PollerOut = S["PollerOut"];
export type Activity = S["Activity"];
export const getActivity = (weeks = 26) => request<Activity>(`/activity?weeks=${weeks}`);
// Results by channel (decision 027): reply rate, time to reply, contacts per week.
export type Results = S["ResultsOut"];
export type ChannelResult = S["ChannelResult"];
export const getResults = (weeks = 12) => request<Results>(`/results?weeks=${weeks}`);

// Ctrl+K search: companies, contacts, outreach #id.
export type SearchHit = S["SearchHit"];
export const search = (q: string) => request<SearchHit[]>(`/search?q=${encodeURIComponent(q)}`);

// Step 8 (decision 028): opportunity map, why a company fits, reachability, alumni tick.
export type OpportunityMap = S["MapOut"];
export type MapCompany = S["MapCompany"];
export type CompanyFit = S["FitOut"];
export type MapFilter = { domain?: string; location?: string };
const qs = (o: Record<string, string | number | undefined>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(o)) if (v !== undefined && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
};
export const getOpportunityMap = (f: MapFilter) => request<OpportunityMap>(`/map${qs(f)}`);
export const listMapCompanies = (
  f: MapFilter & { fit_min: number; fit_max: number; reach_min: number; reach_max: number },
) => request<MapCompany[]>(`/map/companies${qs(f)}`);
export const getCompanyFit = (id: string) => request<CompanyFit>(`/companies/${encodeURIComponent(id)}/fit`);
export const setCompanyAlumni = (id: string, alumni: boolean, note?: string) =>
  send<CompanyFit>("POST", `/companies/${encodeURIComponent(id)}/alumni`, { alumni, note });

// Step 9: one week of outreach, same rules as Results, rates behind a sample-size guard.
export type Wrapped = S["WrappedOut"];
export const getWrapped = (week?: string) => request<Wrapped>(`/wrapped${week ? `?week=${week}` : ""}`);

// Step 10: snooze (decision 028). `ia daily` skips the company until the date.
export const snoozeCompany = (id: string, until: string, reason: string, pause_followups: boolean) =>
  send<CompanyFit>("POST", `/companies/${encodeURIComponent(id)}/snooze`, { until, reason, pause_followups });
export const unsnoozeCompany = (id: string) =>
  send<CompanyFit>("POST", `/companies/${encodeURIComponent(id)}/unsnooze`, {});

// Cached favicon from the company's own site (`ia favicons`); the API never fetches on view.
export const faviconUrl = (id: string) => `${API_URL}/companies/${encodeURIComponent(id)}/favicon`;

// Step 10: what you changed from Claude's version, and "save as style example" (owner click only).
export type EditDiff = S["EditDiffOut"];
export const getOutreachDiff = (id: number) => request<EditDiff | null>(`/outreach/${id}/diff`);
export const saveStyleExample = (id: number) => send<S["ExampleOut"]>("POST", `/outreach/${id}/style-example`, {});

// ---- Applications (decision 032): digest, review, approval by resume hash, form filling, sources
export type Digest = S["Digest"];
export type JobLine = S["JobLine"];
export type ApplicationMail = S["MailLine"];
export type ApplicationRow = S["ApplicationRow"];
export type ApplicationDetail = S["ApplicationDetail"];
export type ApplicationAnswer = S["AnswerOut"];
export type FitReport = S["FitReport"];
export type JobSource = S["JobSourceOut"];
export type ApplicationStatusIn = S["ApplicationStatusIn"];

export const getDigest = () => request<Digest>("/digest");
export const listApplications = () => request<ApplicationRow[]>("/applications");
export const getApplication = (id: number) => request<ApplicationDetail>(`/applications/${id}`);
export const resumeUrl = (id: number, sha256: string) => `${API_URL}/applications/${id}/resume?sha256=${sha256}`;
export const getJobFit = (id: number) => request<FitReport>(`/opportunities/${id}/fit`);
export const startApplication = (jobId: number) => send<ApplicationRow>("POST", `/opportunities/${jobId}/apply`, {});
export const approveApplication = (id: number, sha256: string) =>
  send<ApplicationDetail>("POST", `/applications/${id}/approve`, { sha256 });
export const setApplicationStatus = (id: number, body: ApplicationStatusIn) =>
  send<ApplicationDetail>("POST", `/applications/${id}/status`, body);
export const setInterviewNote = (id: number, text: string) =>
  send<ApplicationDetail>("POST", `/applications/${id}/interview-note`, { text });
export const setApplicationAnswer = (answerId: number, answer: string | null) =>
  send<ApplicationAnswer>("PATCH", `/applications/answers/${answerId}`, { answer });
export const fillApplication = (id: number) => send<{ pid: number }>("POST", `/applications/${id}/fill`, {});
export const assignApplicationEmail = (eventId: number, opportunityId: number) =>
  send<ApplicationRow>("POST", `/application-emails/${eventId}/assign`, { opportunity_id: opportunityId });
export const listSources = () => request<JobSource[]>("/sources");
