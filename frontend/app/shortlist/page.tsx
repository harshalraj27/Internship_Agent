"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { listCompanies, listOpportunities, setOpportunityStatus, type CompanyRow } from "@/lib/api";
import { Badge, Bar, CheckField, CompanyLink, Count, LoadError, Page, PageHeader, Section } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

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
    <Section
      flush
      title={<>Open roles <Count n={rows.length} /></>}
      action={
        <CheckField checked={showAll} onChange={setShowAll}>
          Include ineligible and research
        </CheckField>
      }
    >
      {move.error && <p className="border-b px-4 py-2.5 text-sm text-destructive">{(move.error as Error).message}</p>}
      {rows.length === 0 ? (
        <p className="px-4 py-3 text-sm text-muted-foreground">No open roles right now.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="data-table min-w-[760px]">
            <thead>
              <tr>
                <th className="text-right">Score</th>
                <th>Role</th>
                <th>Company</th>
                <th>Eligibility</th>
                <th>Resume</th>
                <th>Status</th>
                <th>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((o) => (
                <tr key={o.id}>
                  <td className="text-right font-medium">{o.score ?? "—"}</td>
                  <td className="max-w-96">
                    <Link href={`/opportunities/${o.id}`} className="font-medium hover:underline">
                      {o.title}
                    </Link>
                    <div className="mt-0.5 text-xs text-muted-foreground">{o.location}</div>
                  </td>
                  <td>
                    <CompanyLink id={o.company_id} name={o.company_name} />
                  </td>
                  <td>
                    <Badge value={o.verdict} />
                  </td>
                  <td className="text-xs">{o.variant_id ?? "—"}</td>
                  <td>
                    <Badge value={o.status} />
                  </td>
                  <td className="text-right whitespace-nowrap">
                    {o.status !== "SHORTLISTED" && (
                      <Button size="xs" variant="outline" onClick={() => move.mutate({ id: o.id, status: "SHORTLISTED" })}>
                        Shortlist
                      </Button>
                    )}{" "}
                    <Button size="xs" variant="ghost" onClick={() => move.mutate({ id: o.id, status: "SKIPPED" })}>
                      Skip
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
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
    <div className="space-y-3">
      <p className="max-w-[90ch] text-xs text-muted-foreground">
        Companies with no open relevant intern posting (or set to speculative only), ranked by hiring signal. Eligibility is UNCERTAIN:
        there is no posting to check. n/a = no data for that signal; the weights are renormalized over the rest (the % is each
        signal&apos;s share). Size / stage points are then added: a bonus for startups, a mild penalty for very large companies (approved
        values only). Hover a cell for its source.
      </p>
      <Section flush title={<>Speculative targets <Count n={rows.length} /></>}>
        <div className="overflow-x-auto">
          <table className="data-table min-w-[860px]">
            <thead>
              <tr>
                <th className="text-right">Score</th>
                <th>Company</th>
                {SIGNALS.map((k) => (
                  <th key={k}>{LABEL[k]}</th>
                ))}
                <th className="text-right">Size / stage</th>
                <th>Mode</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.id}>
                  <td className="text-right font-medium">{c.score ?? "—"}</td>
                  <td className="font-medium">
                    <CompanyLink id={c.id} name={c.name} />
                  </td>
                  {SIGNALS.map((k) => (
                    <td key={k}>
                      <SignalCell c={c} k={k} />
                    </td>
                  ))}
                  <td className="text-right text-xs" title={c.size_stage?.note}>
                    {c.size_stage ? `${c.size_stage.value > 0 ? "+" : ""}${c.size_stage.value}` : <span className="text-muted-foreground/70">n/a</span>}
                  </td>
                  <td className="text-xs text-muted-foreground">{c.mode}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>
    </div>
  );
}

export default function ShortlistPage() {
  return (
    <Page width="wide">
      <PageHeader title="Shortlist" sub="Open roles to act on, and companies worth a speculative email." />
      <Tabs defaultValue="open" className="gap-6">
        <TabsList variant="line" className="w-full justify-start gap-4 border-b px-0 pb-px">
          <TabsTrigger value="open" className="flex-none px-0.5 after:bg-primary">
            Open roles
          </TabsTrigger>
          <TabsTrigger value="spec" className="flex-none px-0.5 after:bg-primary">
            Speculative targets
          </TabsTrigger>
        </TabsList>
        <TabsContent value="open" className="min-w-0">
          <OpenRoles />
        </TabsContent>
        <TabsContent value="spec" className="min-w-0">
          <Speculative />
        </TabsContent>
      </Tabs>
    </Page>
  );
}
