"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { listCompanies, listOpportunities, setOpportunityStatus, type CompanyRow } from "@/lib/api";
import { Badge, Bar, CompanyLink, LoadError, Section } from "@/components/ui";

const SIGNALS = ["ft_roles_india", "india_presence", "intern_history", "skill_overlap"] as const;
const LABEL: Record<string, string> = {
  ft_roles_india: "FT roles in India",
  india_presence: "India presence",
  intern_history: "Intern history",
  skill_overlap: "Skill overlap",
};

function OpenRoles() {
  const qc = useQueryClient();
  const opps = useQuery({ queryKey: ["opportunities"], queryFn: listOpportunities });
  const [showAll, setShowAll] = useState(false);
  const move = useMutation({
    mutationFn: ({ id, status }: { id: number; status: "SHORTLISTED" | "SKIPPED" }) => setOpportunityStatus(id, status),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["opportunities"] }),
  });
  if (opps.error) return <LoadError error={opps.error} />;
  const rows = (opps.data ?? []).filter(
    (o) => o.status !== "CLOSED" && o.status !== "SKIPPED" && (showAll || (o.verdict !== "INELIGIBLE" && !o.is_research)),
  );
  return (
    <Section title={`Open roles (${rows.length})`}>
      <label className="flex items-center gap-1 text-sm">
        <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> include INELIGIBLE
        and research roles
      </label>
      {move.error && <p className="text-sm text-destructive">{(move.error as Error).message}</p>}
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-muted-foreground">
            <th className="py-1 pr-3">Score</th>
            <th className="py-1 pr-3">Eligibility</th>
            <th className="py-1 pr-3">Role</th>
            <th className="py-1 pr-3">Company</th>
            <th className="py-1 pr-3">Resume</th>
            <th className="py-1 pr-3">Status</th>
            <th className="py-1"></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((o) => (
            <tr key={o.id} className="border-t align-top">
              <td className="py-1 pr-3 tabular-nums">{o.score ?? "—"}</td>
              <td className="py-1 pr-3">
                <Badge value={o.verdict} />
              </td>
              <td className="py-1 pr-3">
                <Link href={`/opportunities/${o.id}`} className="underline decoration-border hover:decoration-foreground">
                  {o.title}
                </Link>
                <div className="text-xs text-muted-foreground">{o.location}</div>
              </td>
              <td className="py-1 pr-3">
                <CompanyLink id={o.company_id} name={o.company_name} />
              </td>
              <td className="py-1 pr-3">{o.variant_id ?? "—"}</td>
              <td className="py-1 pr-3">
                <Badge value={o.status} />
              </td>
              <td className="py-1 space-x-2 whitespace-nowrap">
                {o.status !== "SHORTLISTED" && (
                  <button className="rounded border px-2 text-xs" onClick={() => move.mutate({ id: o.id, status: "SHORTLISTED" })}>
                    shortlist
                  </button>
                )}
                <button className="rounded border px-2 text-xs" onClick={() => move.mutate({ id: o.id, status: "SKIPPED" })}>
                  skip
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 && <p className="text-sm text-muted-foreground">No open roles right now.</p>}
    </Section>
  );
}

function SignalCell({ c, k }: { c: CompanyRow; k: string }) {
  const s = c.signals[k];
  if (!s) return <span className="text-xs text-muted-foreground/70">n/a</span>;
  return (
    <div title={s.note} className="space-y-0.5">
      <Bar value={s.value} />
      <div className="text-xs text-muted-foreground">
        {s.value.toFixed(2)}
        {s.share != null && ` · ${Math.round(s.share * 100)}%`}
      </div>
    </div>
  );
}

function Speculative() {
  const comps = useQuery({ queryKey: ["companies"], queryFn: listCompanies });
  if (comps.error) return <LoadError error={comps.error} />;
  const rows = (comps.data ?? [])
    .filter((c) => c.flag === "speculative" && !c.removed)
    .sort((a, b) => (b.score ?? -1) - (a.score ?? -1));
  return (
    <Section title={`Speculative targets (${rows.length})`}>
      <p className="text-sm text-muted-foreground">
        Companies with no open relevant intern posting (or set to speculative only), ranked by hiring signal. Eligibility
        is UNCERTAIN: there is no posting to check. n/a = no data for that signal; the weights are renormalized over the
        rest (the % is each signal&apos;s share). Size / stage points are then added: a bonus for startups, a mild
        penalty for very large companies (approved values only). Hover for the source. No email is drafted in Phase 2.
      </p>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-muted-foreground">
            <th className="py-1 pr-3">Score</th>
            <th className="py-1 pr-3">Company</th>
            {SIGNALS.map((k) => (
              <th key={k} className="py-1 pr-3">
                {LABEL[k]}
              </th>
            ))}
            <th className="py-1 pr-3">Size / stage</th>
            <th className="py-1">Mode</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((c) => (
            <tr key={c.id} className="border-t align-top">
              <td className="py-1 pr-3 tabular-nums">{c.score ?? "—"}</td>
              <td className="py-1 pr-3">
                <CompanyLink id={c.id} name={c.name} />
              </td>
              {SIGNALS.map((k) => (
                <td key={k} className="py-1 pr-3">
                  <SignalCell c={c} k={k} />
                </td>
              ))}
              <td className="py-1 pr-3 text-xs tabular-nums" title={c.size_stage?.note}>
                {c.size_stage ? `${c.size_stage.value > 0 ? "+" : ""}${c.size_stage.value}` : <span className="text-muted-foreground/70">n/a</span>}
              </td>
              <td className="py-1 text-xs">{c.mode}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Section>
  );
}

export default function ShortlistPage() {
  const [tab, setTab] = useState<"open" | "spec">("open");
  const tabCls = (t: string) =>
    `rounded-t border-b-2 px-3 py-1 text-sm ${tab === t ? "border-primary font-medium" : "border-transparent text-muted-foreground"}`;
  return (
    <main className="mx-auto w-full max-w-6xl p-6 space-y-4">
      <h1 className="text-2xl font-semibold">Shortlist</h1>
      <div className="flex gap-2 border-b">
        <button className={tabCls("open")} onClick={() => setTab("open")}>
          Open roles
        </button>
        <button className={tabCls("spec")} onClick={() => setTab("spec")}>
          Speculative targets
        </button>
      </div>
      {tab === "open" ? <OpenRoles /> : <Speculative />}
    </main>
  );
}
