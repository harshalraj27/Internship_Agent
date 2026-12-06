// Thin typed client over the FastAPI backend. Types come from lib/api-types.ts,
// generated from the backend's OpenAPI schema with `npm run gen:api`.
import type { components } from "./api-types";

export type Health = components["schemas"]["Health"];
export type DoctorCheck = components["schemas"]["DoctorCheck"];

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}`);
  return (await res.json()) as T;
}

export const getHealth = () => getJson<Health>("/health");
export const getDoctor = () => getJson<DoctorCheck[]>("/doctor");
