// Shared building blocks for every page: frame, header, sections, status labels, empty states.
import Link from "next/link";
import { API_URL } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Checkbox } from "@/components/ui/checkbox";

// Tone of a status: the colour of its dot. The label itself stays in text colours, so it
// reads the same for everyone and colour is never the only cue.
export type Tone = "neutral" | "accent" | "info" | "success" | "warning" | "danger" | "faint";

const DOT: Record<Tone, string> = {
  neutral: "bg-muted-foreground/60",
  faint: "bg-muted-foreground/30",
  accent: "bg-primary",
  info: "bg-info",
  success: "bg-success",
  warning: "bg-warning",
  danger: "bg-destructive",
};

const TONES: Record<string, Tone> = {
  ELIGIBLE: "success",
  UNCERTAIN: "warning",
  INELIGIBLE: "danger",
  NEW: "info",
  SHORTLISTED: "success",
  SKIPPED: "neutral",
  CLOSED: "faint",
  posting_open: "success",
  speculative: "accent",
  ignored: "faint",
  proposed: "info",
  approved: "success",
  rejected: "neutral",
  research: "warning",
  // applications
  PREPARING: "neutral",
  READY: "accent",
  APPROVED: "info",
  SUBMITTED: "info",
  INTERVIEW: "success",
  OFFER: "success",
  WITHDRAWN: "faint",
  EXPIRED: "faint",
  interview: "success",
  offer: "success",
  // claim ledger, resume coverage and conflicts (Profile)
  PROPOSED: "info",
  CONFIRMED: "success",
  REJECTED: "neutral",
  STALE: "warning",
  OK: "success",
  UNMAPPED: "danger",
  NUMBERS_UNBACKED: "warning",
  open: "danger",
  resolved: "success",
  withdrawn: "faint",
};

export function Dot({ tone, className }: { tone: Tone; className?: string }) {
  return <span aria-hidden className={cn("inline-block size-1.5 shrink-0 rounded-full", DOT[tone], className)} />;
}

// A small status label: a coloured dot and the word.
export function Pill({ tone, children, title }: { tone: Tone; children: React.ReactNode; title?: string }) {
  return (
    <span
      title={title}
      className="inline-flex h-5 items-center gap-1.5 rounded-full border bg-card px-2 text-xs font-medium whitespace-nowrap text-foreground/85"
    >
      <Dot tone={tone} />
      {children}
    </span>
  );
}

export function Badge({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="text-muted-foreground/70">—</span>;
  return <Pill tone={TONES[value] ?? "neutral"}>{value.replaceAll("_", " ")}</Pill>;
}

// A titled block: the title sits above a single panel, so panels are never nested in panels.
// `flush` drops the panel padding for lists and tables that draw their own rows.
export function Section({
  title,
  children,
  action,
  flush,
  className,
  id,
}: {
  id?: string;
  title: React.ReactNode;
  children: React.ReactNode;
  action?: React.ReactNode;
  flush?: boolean;
  className?: string;
}) {
  return (
    <section id={id} className={cn("min-w-0 space-y-2.5", className)}>
      <div className="flex min-h-8 flex-wrap items-center justify-between gap-x-3 gap-y-2">
        <h2 className="text-sm font-semibold tracking-tight">{title}</h2>
        {action}
      </div>
      <div className={cn("rounded-lg border bg-card shadow-panel", flush ? "overflow-hidden" : "space-y-3 p-4")}>
        {children}
      </div>
    </section>
  );
}

// The page frame: one width and one padding rule for every page.
export function Page({
  children,
  width = "default",
  className,
}: {
  children: React.ReactNode;
  width?: "narrow" | "default" | "wide";
  className?: string;
}) {
  const max = width === "narrow" ? "max-w-4xl" : width === "wide" ? "max-w-7xl" : "max-w-6xl";
  return <main className={cn("mx-auto w-full space-y-8 px-4 py-6 sm:px-6 lg:px-10 lg:py-8", max, className)}>{children}</main>;
}

// Page title row used by every page: title and one line of context, actions on the right.
export function PageHeader({ title, sub, children }: { title: string; sub?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{title}</h1>
        {sub && <p className="mt-1 text-sm text-muted-foreground">{sub}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </header>
  );
}

// Shown in place of an empty list: one compact line saying what it means and what to do next.
export function Empty({ icon, title, children }: { icon?: React.ReactNode; title: string; children?: React.ReactNode }) {
  return (
    <div className="flex items-start gap-3 rounded-md bg-subtle px-4 py-3">
      {icon && <div className="mt-0.5 text-muted-foreground/70 [&_svg]:size-4">{icon}</div>}
      <div className="min-w-0 text-sm">
        <div className="font-medium">{title}</div>
        {children && <div className="mt-0.5 text-muted-foreground">{children}</div>}
      </div>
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
    <div className="h-1.5 w-24 overflow-hidden rounded-full bg-muted">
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

// The API's timestamps are UTC, but SQLite drops the zone, so they arrive as
// "2026-12-14T06:28:50" with no "Z". `new Date()` reads that as local time (5.5 h off in IST).
// parseTs reads a zone-less date-time as UTC and a bare date ("2026-12-14") as local midnight.
export function parseTs(s: string): Date {
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return new Date(`${s}T00:00:00`);
  const zoned = /(Z|[+-]\d{2}:?\d{2})$/i.test(s);
  return new Date(zoned ? s : `${s.replace(" ", "T")}Z`);
}

export const fmtDate = (s: string) => parseTs(s).toLocaleDateString();
export const fmtTime = (s: string) => parseTs(s).toLocaleString();

// "just now", "3 h ago", "4 d ago", then a date after 30 days. Exact time goes in a title.
export function relDate(iso: string, now = Date.now()): string {
  const s = Math.round((now - parseTs(iso).getTime()) / 1000);
  if (s < 0) return parseTs(iso).toLocaleDateString();
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 30 * 86400) return `${Math.floor(s / 86400)} d ago`;
  return parseTs(iso).toLocaleDateString();
}

// A count after a section title: "Contacts 3".
export const Count = ({ n }: { n: number | string }) => (
  <span className="ml-1 font-normal text-muted-foreground tabular-nums">{n}</span>
);

// Native <select> dressed like the inputs: keyboard and screen-reader behaviour come for free.
export function Select({ className, ...p }: React.ComponentProps<"select">) {
  return (
    <select
      className={cn(
        "h-8 rounded-md border border-input bg-card px-2.5 text-sm shadow-panel outline-none focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50",
        className,
      )}
      {...p}
    />
  );
}

// A checkbox with its label, for filter rows.
export function CheckField({ checked, onChange, children }: { checked: boolean; onChange: (v: boolean) => void; children: React.ReactNode }) {
  return (
    <label className="inline-flex h-8 cursor-pointer items-center gap-2 text-sm text-muted-foreground hover:text-foreground">
      <Checkbox checked={checked} onCheckedChange={(v) => onChange(v === true)} />
      {children}
    </label>
  );
}

// The row of filters above a list: controls left, a short note may follow.
export function Toolbar({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cn("flex flex-wrap items-center gap-x-3 gap-y-2", className)}>{children}</div>;
}
