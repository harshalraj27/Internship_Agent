// Small shared pieces for the Phase 2 pages.
import Link from "next/link";
import { API_URL } from "@/lib/api";

const COLORS: Record<string, string> = {
  ELIGIBLE: "bg-success/15 text-success",
  UNCERTAIN: "bg-warning/15 text-warning",
  INELIGIBLE: "bg-destructive/15 text-destructive",
  NEW: "bg-info/15 text-info",
  SHORTLISTED: "bg-success/15 text-success",
  SKIPPED: "bg-muted text-muted-foreground",
  CLOSED: "bg-muted text-muted-foreground/70",
  posting_open: "bg-success/15 text-success",
  speculative: "bg-primary/15 text-primary",
  ignored: "bg-muted text-muted-foreground/70",
  proposed: "bg-info/15 text-info",
  approved: "bg-success/15 text-success",
  rejected: "bg-muted text-muted-foreground",
  research: "bg-warning/15 text-warning",
};

export function Badge({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="text-muted-foreground/70">—</span>;
  return (
    <span className={`rounded-md px-2 py-0.5 text-xs font-medium whitespace-nowrap ${COLORS[value] ?? "bg-muted"}`}>
      {value}
    </span>
  );
}

export function Section({
  title,
  children,
  action,
}: {
  title: React.ReactNode;
  children: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <section className="rounded-xl border bg-card p-5 shadow-xs space-y-3">
      <div className="flex items-center justify-between gap-3">
        <h2 className="font-medium tracking-tight">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

// Page title row used by every page.
export function PageHeader({ title, sub, children }: { title: string; sub?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {sub && <p className="mt-1 text-sm text-muted-foreground">{sub}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  );
}

// Shown in place of an empty list: what it means, and what to do next.
export function Empty({ icon, title, children }: { icon?: React.ReactNode; title: string; children?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-1.5 rounded-lg border border-dashed px-6 py-8 text-center">
      {icon && <div className="mb-1 text-muted-foreground/70">{icon}</div>}
      <div className="text-sm font-medium">{title}</div>
      {children && <div className="max-w-md text-sm text-muted-foreground">{children}</div>}
    </div>
  );
}

export function LoadError({ error }: { error: unknown }) {
  return (
    <main className="mx-auto w-full max-w-6xl p-4 sm:p-6">
      <p className="rounded-lg border border-destructive/40 bg-destructive/10 p-4 text-sm text-destructive">
        Cannot reach the API at {API_URL}: {(error as Error).message}. Start it with <code>uv run ia serve</code> in
        backend/.
      </p>
    </main>
  );
}

export function Bar({ value }: { value: number }) {
  return (
    <div className="h-1.5 w-24 rounded-full bg-muted">
      <div className="h-1.5 rounded-full bg-primary" style={{ width: `${Math.round(Math.max(0, Math.min(1, value)) * 100)}%` }} />
    </div>
  );
}

export const CompanyLink = ({ id, name }: { id: string | null; name: string }) =>
  id ? (
    <Link href={`/companies/${encodeURIComponent(id)}`} className="underline decoration-border hover:decoration-foreground">
      {name}
    </Link>
  ) : (
    <span>{name}</span>
  );

export const fmtDate = (s: string) => new Date(s).toLocaleDateString();
