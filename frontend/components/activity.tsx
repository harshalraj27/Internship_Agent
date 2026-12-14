"use client";
// Today: outreach actions per day for the last 26 weeks (approved, sent, X DMs, logged by hand)
// and the streak of days with any. Plain SVG: one hue, light to dark (sequential), a legend,
// a native tooltip per cell, and a table view with the same numbers.
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Flame } from "lucide-react";

import { Button } from "@/components/ui/button";
import { LoadError, Section } from "@/components/ui";
import { getActivity, type Activity } from "@/lib/api";

type Day = Activity["days"][number];

const CELL = 11;
const GAP = 3;
const STEP = CELL + GAP;
const LEFT = 26; // weekday labels
const TOP = 16; // month labels
const LEVELS = ["var(--muted)", "var(--heat-1)", "var(--heat-2)", "var(--heat-3)", "var(--heat-4)"];
const WEEKDAYS = ["Mon", "", "Wed", "", "Fri", "", ""];

function level(n: number): number {
  if (n <= 0) return 0;
  if (n === 1) return 1;
  if (n <= 3) return 2;
  if (n <= 6) return 3;
  return 4;
}

function parts(d: Day): string {
  const p = [
    d.approved && `${d.approved} approved`,
    d.sent && `${d.sent} sent`,
    d.dms && `${d.dms} X DM${d.dms === 1 ? "" : "s"}`,
    d.manual && `${d.manual} logged by hand`,
  ].filter(Boolean);
  return p.length ? p.join(", ") : "nothing";
}

const date = (iso: string) => new Date(`${iso}T00:00:00`);
const nice = (iso: string) => date(iso).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });

function Heatmap({ days }: { days: Day[] }) {
  // Columns are weeks starting Monday; the first column may start part-way through.
  const offset = (date(days[0].day).getDay() + 6) % 7;
  const weeks = Math.ceil((offset + days.length) / 7);
  const width = LEFT + weeks * STEP;
  const height = TOP + 7 * STEP;
  const months: { x: number; label: string }[] = [];
  days.forEach((d, i) => {
    const t = date(d.day);
    if (t.getDate() === 1 || i === 0) {
      const col = Math.floor((offset + i) / 7);
      if (!months.length || col - months[months.length - 1].x >= 3)
        months.push({ x: col, label: t.toLocaleDateString(undefined, { month: "short" }) });
    }
  });
  const total = days.reduce((a, d) => a + d.total, 0);
  const active = days.filter((d) => d.total > 0).length;
  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      className="h-auto w-full max-w-[36rem]"
      role="img"
      aria-label={`Outreach actions per day, last ${weeks} weeks: ${total} on ${active} days.`}
    >
      {months.map((m) => (
        <text key={m.x} x={LEFT + m.x * STEP} y={10} className="fill-muted-foreground text-[9px]">
          {m.label}
        </text>
      ))}
      {WEEKDAYS.map((w, r) =>
        w ? (
          <text key={w} x={0} y={TOP + r * STEP + CELL - 2} className="fill-muted-foreground text-[9px]">
            {w}
          </text>
        ) : null,
      )}
      {days.map((d, i) => {
        const k = offset + i;
        const today = i === days.length - 1;
        return (
          <rect
            key={d.day}
            x={LEFT + Math.floor(k / 7) * STEP}
            y={TOP + (k % 7) * STEP}
            width={CELL}
            height={CELL}
            rx={2}
            fill={LEVELS[level(d.total)]}
            stroke={today ? "var(--foreground)" : "none"}
            strokeOpacity={today ? 0.5 : 0}
          >
            <title>{`${nice(d.day)}${today ? " (today)" : ""}: ${parts(d)}`}</title>
          </rect>
        );
      })}
    </svg>
  );
}

function Legend() {
  return (
    <div className="flex items-center gap-1.5 text-xs text-muted-foreground" aria-hidden>
      Less
      {LEVELS.map((c) => (
        <span key={c} className="inline-block size-[11px] rounded-[2px]" style={{ background: c }} />
      ))}
      More
    </div>
  );
}

function Table({ days }: { days: Day[] }) {
  const rows = days.filter((d) => d.total > 0).reverse();
  if (!rows.length) return <p className="text-sm text-muted-foreground">No outreach actions in this period.</p>;
  return (
    <div className="max-h-72 overflow-auto rounded-md border">
      <table className="data-table">
        <thead className="sticky top-0 bg-card">
          <tr>
            <th>Day</th>
            <th className="text-right">Approved</th>
            <th className="text-right">Sent</th>
            <th className="text-right">X DMs</th>
            <th className="text-right">By hand</th>
            <th className="text-right">Total</th>
          </tr>
        </thead>
        <tbody className="tabular-nums">
          {rows.map((d) => (
            <tr key={d.day}>
              <td className="whitespace-nowrap">{nice(d.day)}</td>
              <td className="text-right">{d.approved}</td>
              <td className="text-right">{d.sent}</td>
              <td className="text-right">{d.dms}</td>
              <td className="text-right">{d.manual}</td>
              <td className="text-right font-medium">{d.total}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function streakLine(a: Activity): string {
  const days = (n: number) => `${n} day${n === 1 ? "" : "s"}`;
  if (a.current === 0) return a.longest ? `No streak right now · longest ${days(a.longest)}` : "No streak yet";
  const tail = a.active_today ? "" : " · nothing yet today";
  return `${days(a.current)} in a row${tail} · longest ${days(a.longest)}`;
}

export function ActivitySection() {
  const q = useQuery({ queryKey: ["activity"], queryFn: () => getActivity(26) });
  const [table, setTable] = useState(false);
  if (q.error) return <LoadError error={q.error} />;
  if (!q.data) return null;
  const a = q.data;
  return (
    <Section
      title="Activity"
      action={
        <Button variant="ghost" size="xs" aria-pressed={table} onClick={() => setTable(!table)}>
          {table ? "Show heatmap" : "Show as table"}
        </Button>
      }
    >
      <div className="space-y-4">
        <p className="flex items-center gap-2 text-sm">
          <Flame aria-hidden className={a.current ? "size-4 text-warning" : "size-4 text-muted-foreground"} />
          <span className="font-medium">{streakLine(a)}</span>
        </p>
        {table ? <Table days={a.days} /> : <Heatmap days={a.days} />}
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
          <p className="text-xs text-muted-foreground">
            Counts emails approved and sent, X DMs, and outreach logged by hand, by day ({a.timezone}).
          </p>
          {!table && <Legend />}
        </div>
      </div>
    </Section>
  );
}
