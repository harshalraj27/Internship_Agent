"use client";
// Why a job fits: each requirement with the evidence behind it, and what nobody has confirmed.
import { type FitReport } from "@/lib/api";
import { Pill, Section, fmtDate, type Tone } from "@/components/ui";

const LEVEL: Record<string, Tone> = { confirmed: "success", partial: "warning", missing: "danger" };
const READ_BY = { ai: "read by AI", rules: "read by keyword rules, may miss some", nobody: "not read yet" } as const;

export function FitReportView({ fit }: { fit: FitReport }) {
  const checks = [
    ...fit.deal_breakers.map((c) => ({ ...c, tone: "danger" as Tone, label: "deal-breaker" })),
    ...fit.unknown.map((c) => ({ ...c, tone: "warning" as Tone, label: "unknown" })),
    ...fit.met.map((c) => ({ ...c, tone: "success" as Tone, label: "met" })),
  ];
  const c = fit.company;
  return (
    <div className="grid items-start gap-8 lg:grid-cols-2">
      <Section
        flush
        title="Requirements"
        action={<span className="text-xs text-muted-foreground">{READ_BY[fit.requirements_read_by]}</span>}
      >
        {fit.requirements.length === 0 && <p className="px-4 py-3 text-sm text-muted-foreground">No skills were found in the description.</p>}
        <ul className="divide-y text-sm">
          {fit.requirements.map((r) => (
            <li key={r.name} className="space-y-1 px-4 py-2.5">
              <div className="flex flex-wrap items-center gap-2">
                <Pill tone={LEVEL[r.level]}>{r.level}</Pill>
                <span className="font-medium">{r.name}</span>
                {r.preferred && <span className="text-xs text-muted-foreground">preferred</span>}
              </div>
              {r.evidence.map((e) => (
                <p key={e.claim_id} className="text-xs text-muted-foreground">
                  <span className="font-mono">{e.claim_id}</span> {e.text}
                </p>
              ))}
            </li>
          ))}
        </ul>
      </Section>
      <div className="space-y-8">
        <Section flush title="Eligibility">
          {checks.length === 0 && <p className="px-4 py-3 text-sm text-muted-foreground">Not checked yet.</p>}
          <ul className="divide-y text-sm">
            {checks.map((x, i) => (
              <li key={i} className="space-y-1 px-4 py-2.5">
                <div className="flex flex-wrap items-center gap-2">
                  <Pill tone={x.tone}>{x.label}</Pill>
                  <span className="font-medium">{x.rule.replaceAll("_", " ")}</span>
                </div>
                <p className="text-muted-foreground">{x.reason}</p>
                {x.quote && <blockquote className="border-l-2 pl-3 text-xs text-muted-foreground">“{x.quote}”</blockquote>}
              </li>
            ))}
          </ul>
        </Section>
        <Section title="Company">
          <div className="space-y-2 text-sm">
            <p>{c.description ?? <span className="text-muted-foreground">No description stored.</span>}</p>
            <p className="text-muted-foreground">
              {[c.size, c.technologies.length > 0 && `uses ${c.technologies.join(", ")}`, `${c.open_roles} open roles here`]
                .filter(Boolean)
                .join(" · ")}
            </p>
            {c.hiring_signals.map((s) => (
              <p key={s} className="text-muted-foreground">{s}</p>
            ))}
            {c.people.map((p) => (
              <p key={p.id}>
                {p.name}
                {p.role ? ` (${p.role})` : ""}{" "}
                <span className="text-muted-foreground">
                  {p.email ?? "no address"} · {p.source}
                </span>
              </p>
            ))}
            {c.pages.map((p) => (
              <p key={p.url} className="truncate">
                <a href={p.url} target="_blank" rel="noopener noreferrer" className="underline decoration-border hover:decoration-foreground">
                  {p.title ?? p.url}
                </a>{" "}
                <span className="text-xs text-muted-foreground">read {fmtDate(p.fetched_at)}</span>
              </p>
            ))}
            <p className="text-xs text-muted-foreground">{c.confidence}</p>
          </div>
        </Section>
      </div>
    </div>
  );
}
