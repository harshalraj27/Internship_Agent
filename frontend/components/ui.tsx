"use client";
// Shared building blocks for every page: frame, header, sections, status labels, empty states.
import Link from "next/link";
import { useId } from "react";
import * as m from "motion/react-m";
import { ChevronDown, Search } from "lucide-react";
import { API_URL } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";

// Tone of a status: the colour of its dot. The label itself stays in text colours, so it
// reads the same for everyone and colour is never the only cue.
export type Tone = "neutral" | "accent" | "info" | "success" | "warning" | "danger" | "faint";

const DOT: Record<Tone, string> = {
  neutral: "bg-muted-foreground/60",
  faint: "bg-muted-foreground/30",
  accent: "bg-signal",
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

// A small status label: a coloured dot and the word. No box: a table of boxes is noise.
export function Pill({ tone, children, title }: { tone: Tone; children: React.ReactNode; title?: string }) {
  return (
    <span title={title} className="inline-flex items-center gap-1.5 text-xs whitespace-nowrap text-foreground/85">
      <Dot tone={tone} />
      {children}
    </span>
  );
}

export const sentence = (v: string) => {
  const t = v.replaceAll("_", " ").toLowerCase();
  return t.charAt(0).toUpperCase() + t.slice(1);
};

export function Badge({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="text-faint">—</span>;
  return <Pill tone={TONES[value] ?? "neutral"}>{sentence(value)}</Pill>;
}

// Steps out of a small whole number (fit 3 of 4, sent 2 of 5): discrete things are drawn as pips.
// Always next to the number it draws, so it is hidden from screen readers.
export function Pips({ value, max, tone = "signal", className }: { value: number; max: number; tone?: "signal" | "muted"; className?: string }) {
  return (
    <span aria-hidden className={cn("inline-flex items-center gap-1", className)}>
      {Array.from({ length: max }, (_, i) => <span key={i} className={cn("size-1.5 rounded-full", i < value ? (tone === "muted" ? "bg-muted-foreground/70" : "bg-signal") : "shadow-[inset_0_0_0_1px_var(--input)]")} />)}
    </span>
  );
}

// A share of a whole (0 to 1): one lit line.
export function Meter({ value, tone = "signal", className }: { value: number; tone?: "signal" | "muted" | "warning"; className?: string }) {
  return (
    <span aria-hidden className={cn("inline-block h-1 w-16 overflow-hidden rounded-full bg-muted align-middle", className)}>
      <span className={cn("grow-x block h-full rounded-full", tone === "muted" ? "bg-muted-foreground/60" : tone === "warning" ? "bg-warning" : "bg-signal")} style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%` }} />
    </span>
  );
}

// A match score is a number first: wide figures that get warmer as the match gets better.
export function Score({ value, out, className }: { value: number | null | undefined; out?: boolean; className?: string }) {
  const ink = value == null || out ? "text-faint" : value >= 75 ? "text-signal" : value >= 55 ? "text-foreground" : "text-muted-foreground";
  return <span className={cn("figure", ink, className, "leading-none")}>{value == null ? "–" : Math.round(value)}</span>;
}

// A one-of-many switch with counts: status filters and view toggles.
export function Segmented<T extends string>({ label, value, onChange, items, className }: {
  label: string; value: T; onChange: (v: T) => void; className?: string;
  items: { key: T; label: React.ReactNode; count?: number; title?: string }[];
}) {
  const pill = useId();
  return (
    <div role="group" aria-label={label} className={cn("inline-flex max-w-full gap-0.5 overflow-x-auto rounded-lg bg-muted p-[3px] [scrollbar-width:none]", className)}>
      {items.map((x) => (
        <button
          key={x.key}
          type="button"
          title={x.title}
          aria-pressed={value === x.key}
          onClick={() => onChange(x.key)}
          className={cn(
            "relative inline-flex h-7 shrink-0 items-center rounded-md px-2.5 text-[13px] transition-colors duration-100",
            value === x.key ? "font-medium text-foreground" : "text-muted-foreground hover:text-foreground",
          )}
        >
          {value === x.key && <m.span aria-hidden layoutId={pill} initial={false} className="absolute inset-0 rounded-md bg-popover shadow-[0_0_0_1px_var(--border),0_1px_3px_oklch(0.2_0.03_255/12%)]" />}
          <span className="relative inline-flex items-center gap-1.5 [&_svg]:size-3.5">
            {x.label}
            {x.count != null && <span className="text-xs text-muted-foreground">{x.count}</span>}
          </span>
        </button>
      ))}
    </div>
  );
}

export function SearchField({ value, onChange, placeholder, className, inputRef }: {
  value: string; onChange: (v: string) => void; placeholder: string; className?: string; inputRef?: React.Ref<HTMLInputElement>;
}) {
  return (
    <div className={cn("relative w-full sm:w-64", className)}>
      <Search aria-hidden className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
      <Input ref={inputRef} type="search" aria-label={placeholder} placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value)} className="pl-8" />
    </div>
  );
}

// A coloured line across the page for something that blocks or limits the tool.
export function Notice({ tone = "warning", icon, title, children, action }: {
  tone?: "warning" | "danger" | "info"; icon?: React.ReactNode; title: React.ReactNode; children?: React.ReactNode; action?: React.ReactNode;
}) {
  const bar = { warning: "bg-warning/10", danger: "bg-destructive/10", info: "bg-cool/10" }[tone];
  const ink = { warning: "text-warning", danger: "text-destructive", info: "text-signal" }[tone];
  return (
    <div role="status" className={cn("flex flex-wrap items-start gap-x-3 gap-y-2 rounded-xl px-4 py-3 text-[13px]", bar)}>
      {icon && <span className={cn("mt-0.5 [&_svg]:size-4", ink)}>{icon}</span>}
      <div className="min-w-0 flex-1 basis-60">
        <p className="font-medium">{title}</p>
        {children && <div className="mt-0.5 max-w-[90ch] text-muted-foreground">{children}</div>}
      </div>
      {action}
    </div>
  );
}

// A titled panel. The title is the panel's own first row, so a page reads as one sheet of
// panels, not as headings floating above boxes. `flush` is for lists and tables that draw their own rows.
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
    <section id={id} className={cn("min-w-0 scroll-mt-20 overflow-hidden rounded-[14px] bg-card shadow-lit", className)}>
      <div className={cn("flex min-h-13 flex-wrap items-center justify-between gap-x-3 gap-y-2 px-4 py-2", flush && "border-b")}>
        <h2 className="display text-[17px]">{title}</h2>
        {action}
      </div>
      <div className={flush ? undefined : "space-y-3 px-4 pt-1 pb-4"}>{children}</div>
    </section>
  );
}

// The page frame: one width and one padding rule for every page.
export function Page({
  children,
  width,
  className,
}: {
  children: React.ReactNode;
  width?: "narrow";
  className?: string;
}) {
  const max = width === "narrow" ? "max-w-4xl" : "max-w-[100rem]";
  return <main className={cn("w-full space-y-7 px-4 py-7 sm:px-6 lg:px-10 lg:py-9", max, className)}>{children}</main>;
}

// Page title row used by every page: title and one line of context, actions on the right.
export function PageHeader({ title, sub, children }: { title: string; sub?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
      <div className="min-w-0">
        <h1 className="display text-4xl leading-none sm:text-[2.75rem]">{title}</h1>
        {sub && <p className="mt-3 max-w-[80ch] text-[13px] text-muted-foreground">{sub}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </header>
  );
}

// Shown in place of an empty list: one compact line saying what it means and what to do next.
export function Empty({ icon, title, children }: { icon?: React.ReactNode; title: string; children?: React.ReactNode }) {
  return (
    <div className="flex items-center gap-4 py-3">
      {icon && <div className="grid size-11 shrink-0 place-items-center rounded-full bg-[image:var(--sky)] text-foreground/75 shadow-lit [&_svg]:size-[18px]">{icon}</div>}
      <div className="min-w-0">
        <div className="display text-[17px]">{title}</div>
        {children && <div className="mt-0.5 text-[13px] text-muted-foreground">{children}</div>}
      </div>
    </div>
  );
}

export function LoadError({ error }: { error: unknown }) {
  return (
    <main className="w-full max-w-[100rem] px-4 py-6 sm:px-6 lg:px-8">
      <Notice tone="danger" title="This page could not load its data">
        <p className="break-words">{(error as Error).message}</p>
        <p className="mt-1">
          The API should be at {API_URL}. If it is not running, start it with <code>uv run ia serve</code> in backend/, then reload.
        </p>
      </Notice>
    </main>
  );
}

// A 0..1 value as a gauge.
export function Bar({ value }: { value: number }) {
  return <Meter value={value} />;
}

export const CompanyLink = ({ id, name }: { id: string | null; name: string }) =>
  id ? (
    <Link href={`/companies/${encodeURIComponent(id)}`} className="underline-offset-4 hover:underline">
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

// "23 Dec", with the year only when it is not this year.
export function fmtDate(s: string): string {
  const d = parseTs(s);
  const y = d.getFullYear() === new Date().getFullYear() ? undefined : "numeric";
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: y });
}
export const fmtTime = (s: string) => parseTs(s).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });

// "just now", "3 h ago", "4 d ago", then a date after 30 days. Exact time goes in a title.
export function relDate(iso: string, now = Date.now()): string {
  const s = Math.round((now - parseTs(iso).getTime()) / 1000);
  if (s < 0) return fmtDate(iso);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 30 * 86400) return `${Math.floor(s / 86400)} d ago`;
  return fmtDate(iso);
}

// A count after a section title: "Contacts 3".
export const Count = ({ n }: { n: number | string }) => (
  <span className="ml-1 font-normal text-muted-foreground">{n}</span>
);

// Native <select> dressed like the inputs: keyboard and screen-reader behaviour come for free.
export function Select({ className, ...p }: React.ComponentProps<"select">) {
  return (
    <span className="relative inline-flex max-w-full">
      <select
        className={cn(
          "h-8 appearance-none rounded-md border border-input bg-transparent pr-7 pl-2.5 text-[13px] outline-none hover:bg-muted focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/25 [&>option]:bg-popover",
          className,
        )}
        {...p}
      />
      <ChevronDown aria-hidden className="pointer-events-none absolute top-1/2 right-2 size-3.5 -translate-y-1/2 text-muted-foreground" />
    </span>
  );
}

// A checkbox with its label, for filter rows.
export function CheckField({ checked, onChange, children }: { checked: boolean; onChange: (v: boolean) => void; children: React.ReactNode }) {
  return (
    <label className="inline-flex h-8 cursor-pointer items-center gap-2 text-[13px] text-muted-foreground hover:text-foreground">
      <Checkbox checked={checked} onCheckedChange={(v) => onChange(v === true)} />
      {children}
    </label>
  );
}

// The row of filters above a list: controls left, a short note may follow.
export function Toolbar({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cn("flex flex-wrap items-center gap-x-3 gap-y-2", className)}>{children}</div>;
}
