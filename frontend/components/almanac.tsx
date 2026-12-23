"use client";
// The season on one line. Above the horizon is what comes to you (roles found, replies, deadlines);
// below it is what you do (emails sent, follow-ups due). Today is the sun. One dot is one real thing.
import Link from "next/link";
import { useMemo } from "react";
import type { ManualOut, OpportunityRow, OutreachRow, Today } from "@/lib/api";
import type { Deadline } from "@/lib/deadlines";
import { ruledOut } from "@/lib/stages";
import { parseTs } from "@/components/ui";
import { cn } from "@/lib/utils";

const BACK = 20; // days of history; phones show the last 6
const iso = (d: Date) => d.toLocaleDateString("en-CA");
type Day = { key: string; at: Date; off: number; found: number; sent: number; replies: OutreachRow[]; due: number; closing: OpportunityRow[] };

export function useAlmanac(roles: OpportunityRow[] | undefined, mails: OutreachRow[] | undefined, manual: ManualOut[] | undefined, today: Today, deadlines: Map<number, Deadline> | undefined, now: number): Day[] {
  return useMemo(() => {
    const t = new Date(now);
    const day = (off: number) => new Date(t.getFullYear(), t.getMonth(), t.getDate() + off);
    const open = (roles ?? []).filter((o) => !ruledOut(o) && o.status !== "CLOSED");
    const closing = open.flatMap((o) => (deadlines?.get(o.id)?.date ? [{ o, date: deadlines.get(o.id)!.date! }] : []));
    const ahead = Array.from({ length: 22 }, (_, i) => i).filter((i) => closing.some((c) => c.date === iso(day(i)))).at(-1) ?? 0;
    return Array.from({ length: BACK + Math.max(ahead + 2, 9) }, (_, i) => {
      const off = i - BACK, at = day(off), key = iso(at);
      const on = (s: string | null) => !!s && iso(parseTs(s)) === key;
      return {
        key, at, off,
        found: open.filter((o) => on(o.first_seen_at)).length,
        sent: (mails ?? []).filter((r) => on(r.sent_at)).length + (manual ?? []).filter((r) => on(r.happened_on)).length,
        replies: (mails ?? []).filter((r) => on(r.replied_at)),
        due: today.followups_due.filter((f) => !f.followup_id && Math.max(0, f.due_in) === off).length,
        closing: closing.filter((c) => c.date === key).map((c) => c.o),
      };
    });
  }, [roles, mails, manual, today, deadlines, now]);
}

function Dots({ n, className }: { n: number; className: string }) {
  return <>{Array.from({ length: n }, (_, i) => <span key={i} className={cn("size-[5px] rounded-full", className)} />)}</>;
}

export function Almanac({ days }: { days: Day[] }) {
  const sum = (f: (d: Day) => number) => days.reduce((a, d) => a + f(d), 0);
  const label = `Last ${BACK} days: ${sum((d) => d.found)} open roles found, ${sum((d) => d.sent)} messages sent, ${sum((d) => d.replies.length)} replies. Ahead: ${sum((d) => d.due)} follow-ups due, ${sum((d) => d.closing.length)} deadlines.`;
  return (
    <figure className="relative">
      <figcaption className="sr-only">{label}</figcaption>
      <ol className="relative flex">
        {days.map((d, i) => {
          const today = d.off === 0;
          const head = d.at.getDate() === 1 || i === 0 || d.off === -6;
          const said = [d.found && `${d.found} roles found`, d.replies.length && `${d.replies.length} replied`, d.sent && `${d.sent} sent`, d.due && `${d.due} follow-ups due`, ...d.closing.map((o) => `${o.company_name} closes`)].filter(Boolean).join(", ");
          return (
            <li key={d.key} title={`${d.at.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" })}${said ? `: ${said}` : ""}`} style={{ "--i": i / 3 } as React.CSSProperties} className={cn("group rise relative min-w-0 flex-1", d.off < -6 && "max-sm:hidden")}>
              <div className="flex h-24 flex-col items-center justify-end pb-2">
                {d.closing.map((o) => (
                  <Link key={o.id} href={`/opportunities/${o.id}`} className="relative mb-1 flex flex-col items-center text-xs whitespace-nowrap hover:underline">
                    <span className="font-medium text-foreground max-sm:[writing-mode:vertical-rl]">{o.company_name} closes</span><span aria-hidden className="mt-1 h-7 w-px bg-signal max-sm:h-2" />
                  </Link>
                ))}
                {d.replies.map((r) => <Link key={r.id} href={`/outreach/${r.id}`} aria-label={`${r.company_name} replied`} title={`${r.company_name} replied`} className="mb-1.5 size-3 rounded-full bg-success ring-4 ring-success/25 transition-transform hover:scale-125" />)}
                <span aria-hidden className="flex w-[26px] flex-wrap-reverse content-start justify-center gap-[2px]"><Dots n={d.found} className="bg-cool" /></span>
              </div>
              <div aria-hidden className={cn("relative h-px", d.off < 0 ? "bg-foreground/25" : "bg-signal/45")}>
                {today && <><span className="absolute top-1/2 left-1/2 size-24 -translate-1/2 rounded-full bg-[radial-gradient(closest-side,var(--sun),transparent)]" /><span className="absolute top-1/2 left-1/2 size-4 -translate-1/2 rounded-full bg-signal shadow-[0_0_18px_2px_var(--sun)]" /></>}
              </div>
              <div className="flex h-[4.5rem] flex-col items-center pt-2">
                <span aria-hidden className={cn("flex w-[26px] flex-wrap justify-center gap-[2px]", today && "pt-2")}><Dots n={d.sent} className="bg-stage-4" /><Dots n={d.due} className="shadow-[inset_0_0_0_1.25px_var(--signal)]" /></span>
                <span className={cn("mt-auto text-[11px] whitespace-nowrap transition-colors group-hover:text-foreground", today ? "font-medium text-signal" : "text-faint", !today && !head && i % 2 === 1 && "opacity-0 group-hover:opacity-100")}>
                  {today ? "Today" : d.at.toLocaleDateString("en-GB", head ? { day: "numeric", month: "short" } : { day: "numeric" })}
                </span>
              </div>
            </li>
          );
        })}
      </ol>
      <div aria-hidden className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground">
        {[["bg-cool", "Role found"], ["bg-stage-4", "Message sent"], ["bg-success", "Reply"], ["shadow-[inset_0_0_0_1.25px_var(--signal)]", "Follow-up due"]].map(([c, l]) => <span key={l} className="flex items-center gap-1.5"><span className={cn("size-[7px] rounded-full", c)} />{l}</span>)}
      </div>
    </figure>
  );
}
