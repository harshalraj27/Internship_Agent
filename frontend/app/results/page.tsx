"use client";
// Results: is email, LinkedIn or X working better? Reply rate and time to reply per channel,
// contacts per week. Counting rules are in decision 027 (first contacts only; bounced emails are
// left out of the rate; manual replies are timed to when you tagged them, so marked ≈).
import { useQuery } from "@tanstack/react-query";
import { AtSign, Briefcase, Mail, type LucideIcon } from "lucide-react";
import { Bar, BarChart, BarStack, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipContentProps, type TooltipValueType } from "recharts";
import { getResults, OUTCOMES, type ChannelResult, type Results } from "@/lib/api";
import { LoadError, PageHeader, Section } from "@/components/ui";
import { LogManualButton } from "@/components/inbox";
import { Skeleton } from "@/components/ui/skeleton";

type Ch = ChannelResult["channel"];
const META: Record<Ch, { label: string; icon: LucideIcon; color: string }> = {
  email: { label: "Email", icon: Mail, color: "var(--series-email)" },
  linkedin: { label: "LinkedIn", icon: Briefcase, color: "var(--series-linkedin)" },
  x: { label: "X", icon: AtSign, color: "var(--series-x)" },
};
const ORDER: Ch[] = ["email", "linkedin", "x"];
const FEW = 20; // below this, a rate says little
const outcomeLabel = Object.fromEntries(OUTCOMES) as Record<string, string>;

const pct = (r: number | null | undefined) => (r == null ? "—" : `${Math.round(r * 100)}%`);
const week = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });

function Swatch({ ch }: { ch: Ch }) {
  return <span aria-hidden className="inline-block size-2.5 rounded-sm" style={{ background: META[ch].color }} />;
}

function ChannelCard({ c }: { c: ChannelResult }) {
  const m = META[c.channel];
  const delivered = c.contacted - c.bounced;
  const outcomes = Object.entries(c.outcomes).sort((a, b) => b[1] - a[1]);
  return (
    <div className="space-y-3 rounded-xl border bg-card p-4">
      <p className="flex items-center gap-2 text-sm font-medium">
        <Swatch ch={c.channel} />
        <m.icon className="size-4 text-muted-foreground" /> {m.label}
      </p>
      <div className="flex items-end gap-6">
        <div>
          <p className="text-3xl font-semibold tabular-nums">{pct(c.rate)}</p>
          <p className="text-xs text-muted-foreground">reply rate</p>
        </div>
        <div>
          <p className="text-xl font-semibold tabular-nums">
            {c.median_days == null ? "—" : `${c.approx ? "≈" : ""}${c.median_days} d`}
          </p>
          <p className="text-xs text-muted-foreground">median time to reply</p>
        </div>
      </div>
      <p className="text-sm text-muted-foreground">
        {c.replied} replied of {delivered} reached
        {c.bounced > 0 && ` · ${c.bounced} bounced`}
        <br />
        {c.tool} by the tool · {c.manual} logged by hand
      </p>
      {outcomes.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {outcomes.map(([k, n]) => (
            <span key={k} className="rounded-full border px-2 py-0.5 text-xs">
              {outcomeLabel[k] ?? k} · {n}
            </span>
          ))}
        </div>
      )}
      {c.contacted > 0 && c.contacted < FEW && (
        <p className="text-xs text-muted-foreground">Only {c.contacted} so far: too few to compare channels yet.</p>
      )}
      {c.approx > 0 && <p className="text-xs text-muted-foreground">≈: {c.approx} logged by hand, timed to when you tagged the reply.</p>}
    </div>
  );
}

type Row = Results["weeks"][number];

function WeekTip({ active, payload }: TooltipContentProps<TooltipValueType, string | number>) {
  if (!active || !payload?.length) return null;
  const r = payload[0].payload as Row;
  const total = r.email + r.linkedin + r.x;
  return (
    <div className="min-w-40 rounded-md border bg-popover p-2 text-xs text-popover-foreground shadow-md">
      <p className="mb-1 font-medium">Week of {week(r.start)}</p>
      {ORDER.map((ch) => (
        <p key={ch} className="flex items-center justify-between gap-4">
          <span className="flex items-center gap-1.5">
            <Swatch ch={ch} /> {META[ch].label}
          </span>
          <span className="tabular-nums">{r[ch]}</span>
        </p>
      ))}
      <p className="mt-1 flex justify-between border-t pt-1 text-muted-foreground">
        <span>{total} contacted</span>
        <span>{r.replies} replies</span>
      </p>
    </div>
  );
}

function WeeklyChart({ weeks }: { weeks: Row[] }) {
  const any = weeks.some((w) => w.email + w.linkedin + w.x > 0);
  if (!any) return <p className="text-sm text-muted-foreground">Nothing sent or logged in these weeks.</p>;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-4 text-xs text-muted-foreground" aria-label="Legend">
        {ORDER.map((ch) => (
          <span key={ch} className="flex items-center gap-1.5">
            <Swatch ch={ch} /> {META[ch].label}
          </span>
        ))}
      </div>
      <div className="h-64 w-full" role="img" aria-label="People contacted per week, by channel">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={weeks} margin={{ top: 4, right: 4, left: -20, bottom: 0 }} barCategoryGap="28%">
            <CartesianGrid vertical={false} stroke="var(--border)" />
            <XAxis dataKey="start" tickFormatter={week} tick={{ fill: "var(--muted-foreground)", fontSize: 11 }} tickLine={false} axisLine={{ stroke: "var(--border)" }} minTickGap={12} />
            <YAxis allowDecimals={false} tick={{ fill: "var(--muted-foreground)", fontSize: 11 }} tickLine={false} axisLine={false} width={44} />
            <Tooltip content={WeekTip} cursor={{ fill: "var(--muted)", opacity: 0.5 }} />
            <BarStack radius={[4, 4, 0, 0]}>
              {ORDER.map((ch) => (
                <Bar key={ch} dataKey={ch} name={META[ch].label} fill={META[ch].color} stroke="var(--card)" strokeWidth={1} isAnimationActive={false} />
              ))}
            </BarStack>
          </BarChart>
        </ResponsiveContainer>
      </div>
      <details className="text-sm">
        <summary className="cursor-pointer text-muted-foreground">Table view</summary>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full min-w-[420px] text-sm tabular-nums">
            <thead>
              <tr className="text-left text-muted-foreground">
                <th className="py-1 pr-3 font-normal">Week of</th>
                {ORDER.map((ch) => (
                  <th key={ch} className="py-1 pr-3 text-right font-normal">
                    {META[ch].label}
                  </th>
                ))}
                <th className="py-1 text-right font-normal">Replies</th>
              </tr>
            </thead>
            <tbody>
              {weeks.map((w) => (
                <tr key={w.start} className="border-t">
                  <td className="py-1 pr-3">{week(w.start)}</td>
                  {ORDER.map((ch) => (
                    <td key={ch} className="py-1 pr-3 text-right">
                      {w[ch]}
                    </td>
                  ))}
                  <td className="py-1 text-right">{w.replies}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}

export default function ResultsPage() {
  const q = useQuery({ queryKey: ["results"], queryFn: () => getResults(12) });
  if (q.error) return <LoadError error={q.error} />;
  const r = q.data;
  return (
    <main className="mx-auto w-full max-w-5xl space-y-6 p-4 sm:p-6 lg:p-8">
      <PageHeader title="Results" sub="Which channel gets replies. First contacts only: a follow-up belongs to the same conversation.">
        <LogManualButton />
      </PageHeader>
      {!r ? (
        <>
          <div className="grid gap-3 md:grid-cols-3">
            {ORDER.map((ch) => (
              <Skeleton key={ch} className="h-48 rounded-xl" />
            ))}
          </div>
          <Skeleton className="h-72 rounded-xl" />
        </>
      ) : (
        <>
          <div className="grid gap-3 md:grid-cols-3">
            {ORDER.map((ch) => {
              const c = r.channels.find((x) => x.channel === ch);
              return c ? <ChannelCard key={ch} c={c} /> : null;
            })}
          </div>
          <Section title="People contacted per week · last 12 weeks">
            <WeeklyChart weeks={r.weeks} />
          </Section>
          <p className="text-xs text-muted-foreground">
            Replies come from Gmail sync for emails and from the outcome you tag for LinkedIn, X and emails you sent yourself. A reply rate is
            replies ÷ people reached (bounced emails left out).
          </p>
        </>
      )}
    </main>
  );
}
