"use client";
// Weekly Wrapped: one week of outreach at a glance, Monday to Sunday. Counts follow the Results
// rules (decision 027). Reply rates sit behind a sample-size guard: none until there are enough
// replies in total, and a channel's rate only once it has enough delivered contacts.
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ArrowDown, ArrowUp, AtSign, Briefcase, ChevronLeft, ChevronRight, Flame, Mail, Minus, type LucideIcon } from "lucide-react";
import { getWrapped, type Wrapped } from "@/lib/api";
import { Empty, LoadError, Page, PageHeader, Section } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

type Ch = "email" | "linkedin" | "x";
const META: Record<Ch, { label: string; icon: LucideIcon; color: string }> = {
  email: { label: "Email", icon: Mail, color: "var(--series-email)" },
  linkedin: { label: "LinkedIn", icon: Briefcase, color: "var(--series-linkedin)" },
  x: { label: "X", icon: AtSign, color: "var(--series-x)" },
};
const ORDER: Ch[] = ["email", "linkedin", "x"];

const day = (d: string, o: Intl.DateTimeFormatOptions) => new Date(`${d}T00:00:00`).toLocaleDateString(undefined, o);
const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const shift = (d: string, days: number) => {
  const x = new Date(`${d}T00:00:00`);
  x.setDate(x.getDate() + days);
  return iso(x);
};
const sum = (o: Record<string, number>) => Object.values(o).reduce((a, b) => a + b, 0);

// "+3 vs last week", with an arrow, so the change is never colour-only.
// During the current week the count is partial, so it is not compared: "last week: 13".
function Delta({ now, prev, partial }: { now: number; prev: number; partial: boolean }) {
  if (partial) return <span className="text-xs text-muted-foreground">last week: {prev}</span>;
  const d = now - prev;
  const Icon = d > 0 ? ArrowUp : d < 0 ? ArrowDown : Minus;
  return (
    <span className={cn("inline-flex items-center gap-1 text-xs", d > 0 ? "text-success" : "text-muted-foreground")}>
      <Icon aria-hidden className="size-3" />
      {d === 0 ? "same as last week" : `${d > 0 ? "+" : ""}${d} vs last week`}
    </span>
  );
}

function Tiles({ w }: { w: Wrapped }) {
  const tiles = [
    { label: "People contacted", value: sum(w.contacted), delta: <Delta now={sum(w.contacted)} prev={sum(w.prev_contacted)} partial={w.is_current} /> },
    { label: "Replies arrived", value: w.replies, delta: <Delta now={w.replies} prev={w.prev_replies} partial={w.is_current} /> },
    { label: "Emails approved", value: w.approved, delta: <span className="text-xs text-muted-foreground">from the review queue</span> },
    { label: "Follow-ups sent", value: w.followups, delta: <span className="text-xs text-muted-foreground">same conversation</span> },
  ];
  return (
    <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border bg-border shadow-panel lg:grid-cols-4">
      {tiles.map((t) => (
        <div key={t.label} className="min-w-0 bg-card px-4 py-3.5">
          <p className="text-xs text-muted-foreground">{t.label}</p>
          <p className="mt-1.5 text-3xl font-semibold tracking-tight tabular-nums">{t.value}</p>
          {t.delta}
        </div>
      ))}
    </div>
  );
}

// Seven columns, Monday to Sunday: activity per day (approved + sent + DMs + logged by hand).
function Days({ w }: { w: Wrapped }) {
  const max = Math.max(1, ...w.days.map((d) => d.total));
  const today = iso(new Date());
  const best = w.days.reduce((a, b) => (b.total > a.total ? b : a), w.days[0]);
  const active = w.days.filter((d) => d.total > 0).length;
  return (
    <div className="space-y-3">
      <p className="text-sm">
        {active === 0 ? (
          <span className="text-muted-foreground">No activity this week{w.is_current ? " yet" : ""}.</span>
        ) : (
          <>
            Active on <span className="font-medium tabular-nums">{active}</span> of 7 days. Busiest:{" "}
            <span className="font-medium">{day(best.day, { weekday: "long" })}</span> ({best.total}).
          </>
        )}
      </p>
      <ol className="grid h-36 grid-cols-7 items-end gap-2" aria-label="Activity per day">
        {w.days.map((d) => {
          const future = d.day > today;
          return (
            <li
              key={d.day}
              className="flex h-full flex-col items-center justify-end gap-1"
              aria-label={`${day(d.day, { weekday: "long" })}: ${future ? "not yet" : `${d.total} actions`}`}
              title={`${d.approved} approved · ${d.sent} sent · ${d.dms} DMs · ${d.manual} logged`}
            >
              <span aria-hidden className="flex min-h-0 w-full flex-1 flex-col items-center justify-end gap-1">
                <span className="text-xs tabular-nums text-muted-foreground">{future ? "" : d.total}</span>
                <span
                  className={cn("w-full max-w-10 rounded-t-[4px]", future ? "border border-dashed" : d.total ? "bg-primary" : "bg-muted")}
                  style={{ height: future ? 6 : `${Math.max(4, (d.total / max) * 82)}%` }}
                />
              </span>
              <span aria-hidden className={cn("text-xs", d.day === today ? "font-semibold" : "text-muted-foreground")}>
                {day(d.day, { weekday: "short" })}
              </span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

function Channels({ w }: { w: Wrapped }) {
  const total = sum(w.contacted);
  return (
    <ul className="space-y-2.5">
      {ORDER.map((c) => {
        const n = w.contacted[c] ?? 0;
        const M = META[c];
        return (
          <li key={c} className="grid grid-cols-[6rem_minmax(0,1fr)_auto] items-center gap-3 text-sm">
            <span className="inline-flex items-center gap-1.5">
              <M.icon aria-hidden className="size-3.5" style={{ color: M.color }} /> {M.label}
            </span>
            <span className="h-2 overflow-hidden rounded-full bg-muted" aria-hidden>
              <span className="block h-full rounded-full" style={{ width: `${total ? (n / total) * 100 : 0}%`, background: M.color }} />
            </span>
            <span className="tabular-nums">
              {n}
              <span className="ml-1 text-xs text-muted-foreground">(last week {w.prev_contacted[c] ?? 0})</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function Rates({ w }: { w: Wrapped }) {
  if (!w.enough)
    return (
      <Empty title="Not enough data yet">
        Reply rates appear after {w.min_replies} replies in total; you have {w.total_replies}. A few replies make a rate
        swing wildly, so none is shown. Counts above are exact.
      </Empty>
    );
  return (
    <ul className="divide-y text-sm">
      {ORDER.map((c) => {
        const r = w.rates.find((x) => x.channel === c);
        if (!r) return null;
        return (
          <li key={c} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 py-2.5 first:pt-0 last:pb-0">
            <span className="w-20 font-medium">{META[c].label}</span>
            {r.rate != null ? (
              <span className="text-lg font-semibold tabular-nums">{Math.round(r.rate * 100)}%</span>
            ) : (
              <span className="text-muted-foreground">not enough data</span>
            )}
            <span className="text-xs text-muted-foreground">
              {r.replied} of {r.base} delivered{r.rate == null ? ` (needs ${w.min_base})` : ""}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

export default function WrappedPage() {
  const [week, setWeek] = useState<string | undefined>(undefined);
  const q = useQuery({ queryKey: ["wrapped", week ?? "current"], queryFn: () => getWrapped(week) });
  if (q.error) return <LoadError error={q.error} />;
  const w = q.data;
  const range = w
    ? `${day(w.start, { day: "numeric", month: "short" })} – ${day(w.end, { day: "numeric", month: "short", year: "numeric" })}`
    : "…";
  return (
    <Page>
      <PageHeader
        title={w?.is_current ? "This week" : `Week of ${w ? day(w.start, { day: "numeric", month: "long" }) : "…"}`}
        sub={
          <>
            {range}
            {w?.is_current && " · so far"} · counted like{" "}
            <Link href="/results" className="underline decoration-border underline-offset-2 hover:text-foreground">
              Results
            </Link>
          </>
        }
      >
        <Button variant="outline" size="sm" disabled={!w} onClick={() => w && setWeek(shift(w.start, -7))}>
          <ChevronLeft /> Previous week
        </Button>
        <Button variant="outline" size="sm" disabled={!w || w.is_current} onClick={() => w && setWeek(shift(w.start, 7))}>
          Next week <ChevronRight />
        </Button>
      </PageHeader>

      {!w ? (
        <Skeleton className="h-[104px] rounded-lg" />
      ) : (
        <>
          <Tiles w={w} />
          <div className="grid gap-8 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
            <Section
              title="Day by day"
              action={
                <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
                  <Flame aria-hidden className="size-3.5 text-warning" />
                  streak {w.streak} {w.streak === 1 ? "day" : "days"} · best {w.longest}
                </span>
              }
            >
              <Days w={w} />
            </Section>
            <Section title="By channel">
              <Channels w={w} />
            </Section>
          </div>
          <div className="grid gap-8 lg:grid-cols-2">
            <Section title="Companies contacted">
              {w.companies_total === 0 ? (
                <p className="text-sm text-muted-foreground">None this week{w.is_current ? " yet" : ""}.</p>
              ) : (
                <ul className="flex flex-wrap gap-1.5">
                  {w.companies.map((n) => (
                    <li key={n} className="rounded-full border px-2.5 py-0.5 text-xs">
                      {n}
                    </li>
                  ))}
                  {w.companies_total > w.companies.length && (
                    <li className="px-1 py-0.5 text-xs text-muted-foreground">+{w.companies_total - w.companies.length} more</li>
                  )}
                </ul>
              )}
            </Section>
            <Section title="Reply rate (all time)">
              <Rates w={w} />
            </Section>
          </div>
        </>
      )}
    </Page>
  );
}
