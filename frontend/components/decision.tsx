"use client";
// Why a job was rejected, held back, not prepared or scored lower: the requirement, the posting's
// own words, whether it is met, the rule that decided, and what would settle it.

import { Dot, Pill, type Tone } from "@/components/ui";
import { type Decision, type Finding } from "@/lib/api";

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
