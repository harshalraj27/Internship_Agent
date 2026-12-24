// Eligibility as an icon and a word, so the state never depends on colour.
import { CircleCheck, CircleDashed, CircleSlash } from "lucide-react";
import { cn } from "@/lib/utils";

const V = {
  ELIGIBLE: { icon: CircleCheck, label: "Eligible", ink: "text-success" },
  UNCERTAIN: { icon: CircleDashed, label: "Uncertain", ink: "text-muted-foreground" },
  INELIGIBLE: { icon: CircleSlash, label: "Not eligible", ink: "text-faint" },
} as const;

export function Verdict({ value, iconOnly, className }: { value: string | null | undefined; iconOnly?: boolean; className?: string }) {
  const v = V[value as keyof typeof V];
  if (!v) return <span className={cn("text-faint", className)}>Not checked</span>;
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap", className)} title={iconOnly ? v.label : undefined}>
      <v.icon aria-hidden={!iconOnly} aria-label={iconOnly ? v.label : undefined} className={cn("size-3.5 shrink-0", v.ink)} />
      {!iconOnly && v.label}
    </span>
  );
}
