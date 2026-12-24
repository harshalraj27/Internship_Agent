"use client";
// Every role in the current list on one scale, 0 to 100, one dot each. Point at a dot to name it, click
// to read it. It shows at a glance how few strong matches there are and where the open one sits.
// The list below holds the same roles for keyboard and screen-reader users, so this is hidden from them.
import { useMemo, useState } from "react";
import * as m from "motion/react-m";
import type { OpportunityRow } from "@/lib/api";
import { ruledOut } from "@/lib/stages";
import { cn } from "@/lib/utils";

export function MatchField({ rows, sel, onPick, className }: { rows: OpportunityRow[]; sel: number | null; onPick: (id: number) => void; className?: string }) {
  const [over, setOver] = useState<number | null>(null);
  const { cols, min } = useMemo(() => {
    const scored = rows.filter((o) => o.score != null);
    const min = Math.min(40, Math.floor(Math.min(...scored.map((o) => o.score!), 100) / 10) * 10);
    const cols = new Map<number, OpportunityRow[]>();
    for (const o of scored) {
      const x = Math.min(Math.round(o.score! / 1.5) * 1.5, 100);
      cols.set(x, [...(cols.get(x) ?? []), o]);
    }
    return { cols: [...cols], min };
  }, [rows]);
  const named = rows.find((o) => o.id === (over ?? sel));
  const at = (v: number) => `${((v - min) / (100 - min)) * 100}%`;
  return (
    <div aria-hidden className={cn("select-none", className)}>
      <div className="mb-1 flex h-5 items-baseline justify-between gap-4 text-xs text-muted-foreground">
        <span className="truncate">{named ? <><span className="font-medium text-foreground">{Math.round(named.score ?? 0)}</span> {named.title}, {named.company_name}</> : "Point at a role"}</span>
        <span className="shrink-0 max-sm:hidden">Match, out of 100</span>
      </div>
      <div className="relative mx-2 h-[4.5rem] border-b border-foreground/25" onMouseLeave={() => setOver(null)}>
        {cols.map(([x, list]) => (
          <div key={x} className="absolute bottom-1 flex -translate-x-1/2 flex-col-reverse" style={{ left: at(x) }}>
            {list.slice(0, 12).map((o) => (
              <button key={o.id} type="button" tabIndex={-1} onMouseEnter={() => setOver(o.id)} onClick={() => onPick(o.id)} className="grid w-3 place-items-center" style={{ height: list.length > 8 ? 5.5 : 8 }}>
                <span className={cn("relative rounded-full transition-[width,height] duration-150", o.id === sel ? "size-2.5 bg-signal" : cn(over === o.id ? "size-2.5" : list.length > 8 ? "size-1" : "size-1.5", ruledOut(o) ? "bg-foreground/25" : o.status === "SHORTLISTED" ? "bg-stage-2" : "bg-stage-1"))}>
                  {o.id === sel && <m.span layoutId="field-sun" className="absolute -inset-2.5 rounded-full bg-[radial-gradient(closest-side,var(--sun),transparent)]" />}
                </span>
              </button>
            ))}
          </div>
        ))}
      </div>
      <div className="relative mx-2 h-5 text-[11px] text-faint">
        {[min, 55, 75, 100].filter((v, i, a) => a.indexOf(v) === i).map((v) => <span key={v} className="absolute top-1 -translate-x-1/2" style={{ left: at(v) }}>{v}</span>)}
      </div>
    </div>
  );
}
