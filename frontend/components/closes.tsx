// When a posting says it closes. Shown only when it says so: silence is not a deadline.
import { fmtDate } from "@/components/ui";
import { daysTo, type Deadline } from "@/lib/deadlines";
import { cn } from "@/lib/utils";

export function Closes({ d, now, className }: { d: Deadline | undefined; now: number; className?: string }) {
  if (!d) return null;
  const left = d.date ? daysTo(d.date, now) : null;
  const text = left == null ? (/rolling/i.test(d.quote) ? "Rolling" : "States a deadline") : left < 0 ? `Closed ${fmtDate(d.date!)}` : left === 0 ? "Closes today" : left <= 21 ? `Closes in ${left} d` : `Closes ${fmtDate(d.date!)}`;
  return <span title={`“${d.quote}”`} className={cn("shrink-0 text-xs whitespace-nowrap", left != null && left >= 0 && left <= 14 ? "font-medium text-signal" : "text-muted-foreground", className)}>{text}</span>;
}
