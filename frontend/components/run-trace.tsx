"use client";
// The last daily run as one line, a segment per step in the order it ran. Point at a segment, or
// tab to it, to read what that step did. Starts on the first step that failed.
import { useState } from "react";
import { stepLines } from "@/lib/automation";
import type { TodayExtra } from "@/lib/api";
import { cn } from "@/lib/utils";

export function RunTrace({ run }: { run: TodayExtra["daily"] }) {
  const steps = stepLines(run);
  const [pick, setPick] = useState<string | null>(null);
  const cur = steps.find((s) => s.key === pick) ?? steps.find((s) => s.errors) ?? steps.at(-1);
  if (!cur) return null;
  return (
    <div>
      <div role="group" aria-label="Steps of the last daily run" className="flex h-9 items-center gap-[3px]">
        {steps.map((s, i) => (
          <button key={s.key} type="button" aria-label={`${s.label}: ${s.errors ? `${s.errors} failed` : s.skipped ? "skipped" : "done"}. ${s.text}`} onMouseEnter={() => setPick(s.key)} onFocus={() => setPick(s.key)} onClick={() => setPick(s.key)} style={{ "--i": i } as React.CSSProperties} className="group flex h-full min-w-0 flex-1 items-center">
            <span className={cn("grow-x w-full rounded-full transition-[height,opacity] duration-150", s === cur ? "h-4" : "h-1.5 opacity-65 group-hover:opacity-100", s.errors ? "bg-destructive" : s.skipped ? "bg-muted-foreground/50" : "bg-success")} />
          </button>
        ))}
      </div>
      <p className="mt-1.5 min-h-10 text-[13px]" aria-live="polite"><span className="font-medium">{cur.label}.</span> <span className="text-muted-foreground">{cur.text}{cur.errors > 0 && <span className="text-destructive">{cur.text ? ". " : ""}{cur.errors} failed</span>}</span></p>
    </div>
  );
}
