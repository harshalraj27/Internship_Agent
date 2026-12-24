"use client";
// How far one application got: six stops, warmer as it goes. A stop that does not apply (a speculative
// email has no posting) is left out of the line, never shown as missing.
import { fmtDate } from "@/components/ui";
import { STOPS, type Item } from "@/lib/stages";
import { cn } from "@/lib/utils";

const INK = ["bg-stage-1", "bg-stage-2", "bg-stage-3", "bg-stage-4", "bg-stage-5", "bg-stage-6"];

export function Track({ i, dates, className }: { i: Item; dates?: boolean; className?: string }) {
  const last = i.track.findLastIndex((s) => s?.done);
  const said = i.track.flatMap((s, k) => (s?.done ? [`${STOPS[k]}${s.at ? ` ${fmtDate(s.at)}` : ""}`] : []));
  return (
    <span role="img" aria-label={`Progress: ${said.join(", ")}`} title={said.join(", ")} className={cn("grid", className)} style={{ gridTemplateColumns: `repeat(${dates ? 6 : i.track.filter(Boolean).length}, minmax(0, 1fr))` }}>
      {i.track.map((s, k) => {
        if (!s && !dates) return null; // a card closes the gap; the table keeps its columns
        const closed = i.stage === "closed";
        const prev = i.track.slice(0, k).some(Boolean);
        return (
          <span key={k} className="relative flex h-3 items-center" style={{ height: dates ? 34 : undefined }}>
            {s && prev && <span className={cn("absolute right-[calc(100%-4px)] h-px w-full", dates && "top-2", s.done ? "bg-foreground/35" : "bg-foreground/12")} />}
            {s && <span className={cn("relative rounded-full transition-transform", dates && "absolute top-1", k === last ? "size-[9px]" : "size-[7px]", s.done ? (closed ? "bg-stage-7" : INK[k]) : "bg-solid shadow-[inset_0_0_0_1px_var(--input)]", k === last && !closed && "ring-3 ring-foreground/8")} />}
            {dates && s?.done && <span className="absolute bottom-0 text-[11px] whitespace-nowrap text-muted-foreground">{s.at ? fmtDate(s.at) : "Yes"}</span>}
          </span>
        );
      })}
    </span>
  );
}
