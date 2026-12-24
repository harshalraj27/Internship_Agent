// Eligibility as an icon and a word, so the state never depends on colour. It takes the same five-way
// answer as the job page (`eligibility`), not the three-way verdict.
import { CircleCheck, CircleDashed, CircleSlash } from "lucide-react";
import type { Decision } from "@/lib/api";
import { cn } from "@/lib/utils";

const V = {
  eligible: { icon: CircleCheck, label: "Eligible", ink: "text-success" },
  permission_unconfirmed: { icon: CircleDashed, label: "If you get a work permit", ink: "text-muted-foreground" },
  unknown: { icon: CircleDashed, label: "Uncertain", ink: "text-muted-foreground" },
  likely_ineligible: { icon: CircleSlash, label: "Likely not eligible", ink: "text-faint" },
  ineligible: { icon: CircleSlash, label: "Not eligible", ink: "text-faint" },
} satisfies Record<Decision["eligibility"], unknown>;

export function Verdict({ value, iconOnly, className }: { value: Decision["eligibility"] | null | undefined; iconOnly?: boolean; className?: string }) {
  const v = value && V[value];
  if (!v) return <span className={cn("text-faint", className)}>Not checked</span>;
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap", className)} title={iconOnly ? v.label : undefined}>
      <v.icon aria-hidden={!iconOnly} aria-label={iconOnly ? v.label : undefined} className={cn("size-3.5 shrink-0", v.ink)} />
      {!iconOnly && v.label}
    </span>
  );
}
