"use client";
// Why a job was rejected, held back, not prepared or scored lower: the requirement, the posting's
// own words, whether it is met, the rule that decided, and what would settle it.
import Link from "next/link";
import { useEffect, useRef } from "react";
import { useQuery } from "@tanstack/react-query";

import { Dot, LoadError, Pill, type Tone } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { getOpportunity, type Decision, type Finding } from "@/lib/api";

const OUTCOME: Record<Decision["outcome"], Tone> = {
  not_checked: "neutral", rejected: "danger", held_back: "warning", not_prepared: "warning", uncertain: "warning", clear: "success", started: "info",
};
// What the posting says about who may apply. Your own preferences never change it.
const ELIGIBILITY: Record<Decision["eligibility"], [Tone, string]> = {
  eligible: ["success", "Eligible"], ineligible: ["danger", "Not eligible"], likely_ineligible: ["danger", "Likely not eligible"],
  permission_unconfirmed: ["warning", "Eligible if you can get permission to work there"], unknown: ["warning", "Eligibility unknown"],
};
const STATE: Record<Finding["state"], [Tone, string]> = {
  confirmed: ["success", "Confirmed"], failed: ["danger", "Failed"], unknown: ["warning", "Unknown"], not_a_requirement: ["neutral", "Not a requirement"],
};
const EFFECT: Record<Finding["effect"], string | null> = {
  rejected: "rejected the job", held_back: "holds it back", not_prepared: "stops automatic preparation",
  uncertain: "leaves it uncertain", downgraded: "lowers the score", none: null,
};

function Item({ f }: { f: Finding }) {
  const effect = f.points ? `cost ${f.points} of 100 points` : EFFECT[f.effect];
  return (
    <li className="space-y-1 px-4 py-3">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <Pill tone={STATE[f.state][0]}>{STATE[f.state][1]}</Pill>
        <span className="font-medium">{f.requirement}</span>
      </div>
      <p>{f.reason.charAt(0).toUpperCase() + f.reason.slice(1)}</p>
      {f.evidence.map((q) => (
        <blockquote key={q} className="border-l-2 pl-3 text-xs text-muted-foreground [overflow-wrap:anywhere]">“{q}”</blockquote>
      ))}
      {f.evidence_note && <p className="text-xs text-muted-foreground">{f.evidence_note}</p>}
      {f.action && <p className="text-xs"><span className="font-medium">To settle it:</span> {f.action}</p>}
      <p className="text-xs text-muted-foreground">Rule <code>{f.rule}</code>{effect && ` ${effect}`}</p>
    </li>
  );
}

export function DecisionView({ decision: d }: { decision: Decision }) {
  const decided = d.findings.filter((f) => f.effect !== "none" && f.effect !== "downgraded");
  const rest = d.findings.filter((f) => !decided.includes(f));
  const group = (title: string, items: Finding[], open: boolean) =>
    items.length > 0 && (
      <details open={open} className="border-t">
        <summary className="cursor-pointer px-4 py-2.5 text-xs font-medium text-muted-foreground hover:text-foreground">{title} ({items.length})</summary>
        <ul className="divide-y border-t">{items.map((f) => <Item key={`${f.rule}-${f.reason}-${f.evidence[0]}`} f={f} />)}</ul>
      </details>
    );
  return (
    <div className="text-sm">
      <p className="px-4 py-3 font-medium"><Dot tone={OUTCOME[d.outcome]} className="mr-2 inline-block" />{d.summary}</p>
      {d.outcome !== "not_checked" && <p className="px-4 pb-3"><Pill tone={ELIGIBILITY[d.eligibility][0]}>{ELIGIBILITY[d.eligibility][1]}</Pill></p>}
      {group("What decided it", decided, true)}
      {group("What lowered the score", rest.filter((f) => f.effect === "downgraded"), false)}
      {group("Also checked", rest.filter((f) => f.effect === "none"), false)}
    </div>
  );
}

// The reading pane beside the Opportunities list.
export function DecisionPane({ id, onClose }: { id: number; onClose: () => void }) {
  const q = useQuery({ queryKey: ["opportunity", String(id)], queryFn: () => getOpportunity(id) });
  const pane = useRef<HTMLElement>(null);
  // On a narrow screen the pane opens below the list.
  useEffect(() => {
    pane.current?.scrollIntoView({ block: "nearest" });
  }, [id, q.data]);
  return (
    <aside ref={pane} aria-label="Selected job" className="min-w-0 overflow-y-auto rounded-lg border bg-card shadow-panel lg:sticky lg:top-4 lg:max-h-[calc(100dvh-2rem)]">
      {q.error ? <LoadError error={q.error} /> : !q.data ? <Skeleton className="m-4 h-48" /> : (
        <>
          <div className="flex items-start justify-between gap-3 px-4 pt-3">
            <div className="min-w-0">
              <h2 className="font-semibold">{q.data.title}</h2>
              <p className="text-xs text-muted-foreground">{q.data.company_name}, {q.data.location}</p>
              <Link href={`/opportunities/${id}`} className="text-xs underline underline-offset-2">Open the whole job</Link>
            </div>
            <Button size="xs" variant="outline" onClick={onClose}>Close</Button>
          </div>
          <DecisionView decision={q.data.decision} />
        </>
      )}
    </aside>
  );
}
