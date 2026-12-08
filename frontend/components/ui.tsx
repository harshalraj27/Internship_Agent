// Small shared pieces for the Phase 2 pages.
import Link from "next/link";
import { API_URL } from "@/lib/api";

const COLORS: Record<string, string> = {
  ELIGIBLE: "bg-green-100 text-green-800",
  UNCERTAIN: "bg-yellow-100 text-yellow-800",
  INELIGIBLE: "bg-red-100 text-red-800",
  NEW: "bg-blue-100 text-blue-800",
  SHORTLISTED: "bg-green-100 text-green-800",
  SKIPPED: "bg-zinc-200 text-zinc-600",
  CLOSED: "bg-zinc-200 text-zinc-500",
  posting_open: "bg-green-100 text-green-800",
  speculative: "bg-purple-100 text-purple-800",
  ignored: "bg-zinc-200 text-zinc-500",
  proposed: "bg-blue-100 text-blue-800",
  approved: "bg-green-100 text-green-800",
  rejected: "bg-zinc-200 text-zinc-600",
  research: "bg-orange-100 text-orange-800",
};

export function Badge({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="text-zinc-400">—</span>;
  return (
    <span className={`rounded px-2 py-0.5 text-xs font-medium whitespace-nowrap ${COLORS[value] ?? "bg-zinc-100"}`}>
      {value}
    </span>
  );
}

export function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border bg-white p-4 space-y-3">
      <h2 className="font-medium">{title}</h2>
      {children}
    </section>
  );
}

export function LoadError({ error }: { error: unknown }) {
  return (
    <main className="mx-auto w-full max-w-6xl p-6">
      <p className="text-red-700">
        Cannot reach the API at {API_URL}: {(error as Error).message}. Start it with <code>uv run ia serve</code> in
        backend/.
      </p>
    </main>
  );
}

export function Bar({ value }: { value: number }) {
  return (
    <div className="h-2 w-24 rounded bg-zinc-100">
      <div className="h-2 rounded bg-zinc-700" style={{ width: `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%` }} />
    </div>
  );
}

export const CompanyLink = ({ id, name }: { id: string | null; name: string }) =>
  id ? (
    <Link href={`/companies/${encodeURIComponent(id)}`} className="underline decoration-zinc-300 hover:decoration-zinc-700">
      {name}
    </Link>
  ) : (
    <span>{name}</span>
  );

export const fmtDate = (s: string) => new Date(s).toLocaleDateString();
