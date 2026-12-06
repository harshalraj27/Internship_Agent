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
