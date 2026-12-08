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
