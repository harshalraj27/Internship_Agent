"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { use } from "react";
import {
  getOpportunity,
  labelOpportunity,
  setOpportunityStatus,
  startApplication,
  type LabelIn,
  type OpportunityDetail,
} from "@/lib/api";
import Link from "next/link";
import { Badge, Bar, CompanyLink, LoadError, Page, Section, fmtDate } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

const DIMS = ["skill_overlap", "project_relevance", "role_alignment", "experience", "preference"];

function List({ label, items }: { label: string; items: unknown }) {
  const arr = Array.isArray(items) ? items : [];
  if (arr.length === 0) return null;
  return (
    <div>
      <div className="text-xs font-medium text-muted-foreground">{label}</div>
      <ul className="list-disc pl-5 text-sm">
        {arr.map((x, i) => (
          <li key={i}>{typeof x === "string" ? x : JSON.stringify(x)}</li>
        ))}
      </ul>
    </div>
  );
}

const RELEVANCE = ["relevant", "maybe", "no"] as const;

// Owner labels for `ia eval jds`. Clicking the selected choice again clears it.
function LabelBar({ id, label, verdict }: { id: number; label: OpportunityDetail["label"]; verdict: string | null }) {
  const qc = useQueryClient();
  const set = useMutation({
    mutationFn: (body: Partial<LabelIn>) => labelOpportunity(id, body),
    onSuccess: (d) => qc.setQueryData(["opportunity", String(id)], d),
  });
  const stale = label?.eligibility_correct != null && label.verdict_at_label !== verdict;
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-2 rounded-lg border bg-card px-4 py-3 text-sm shadow-panel">
      <span className="text-muted-foreground">Would you apply?</span>
      {RELEVANCE.map((r) => (
        <Button
          key={r}
          size="xs"
          variant={label?.relevance === r ? "default" : "outline"}
          aria-pressed={label?.relevance === r}
          disabled={set.isPending}
          onClick={() => set.mutate({ relevance: label?.relevance === r ? null : r })}
        >
          {r}
        </Button>
      ))}
      <span className="text-muted-foreground sm:pl-4" title="UNCERTAIN is correct when the JD really leaves it open">
        Is “{verdict ?? "—"}” right?
      </span>
      {([true, false] as const).map((v) => (
        <Button
          key={String(v)}
          size="xs"
          variant={label?.eligibility_correct === v ? "default" : "outline"}
          aria-pressed={label?.eligibility_correct === v}
          disabled={set.isPending || !verdict}
          onClick={() => set.mutate({ eligibility_correct: label?.eligibility_correct === v ? null : v })}
        >
          {v ? "yes" : "no"}
        </Button>
      ))}
      <span className="w-full text-xs text-muted-foreground">Your labels feed <code>ia eval jds</code>. Click a choice again to clear it.</span>
      {stale && <span className="text-warning">judged on {label?.verdict_at_label}; verdict changed since</span>}
      {set.error && <span className="text-destructive">{(set.error as Error).message}</span>}
    </div>
  );
}

export default function JobDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["opportunity", id], queryFn: () => getOpportunity(Number(id)) });
  const move = useMutation({
    mutationFn: (status: "SHORTLISTED" | "SKIPPED" | "NEW") => setOpportunityStatus(Number(id), status),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["opportunity", id] });
      qc.invalidateQueries({ queryKey: ["opportunities"] });
    },
  });
  const router = useRouter();
  const apply = useMutation({
    mutationFn: () => startApplication(Number(id)),
    onSuccess: (a) => router.push(`/applications/${a.id}`),
  });
  if (q.error) return <LoadError error={q.error} />;
  const o = q.data;
  if (!o)
    return (
      <Page>
        <Skeleton className="h-11 w-96" />
        <Skeleton className="h-64 rounded-lg" />
      </Page>
    );
  const ex = (o.extraction?.output ?? {}) as Record<string, unknown>;
  const groups = Array.isArray(ex.skill_groups_one_of) ? (ex.skill_groups_one_of as { quote: string; options: string[] }[]) : [];

  return (
    <Page>
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 space-y-1.5">
          <p className="text-xs text-muted-foreground">
            <Link href="/opportunities" className="hover:text-foreground hover:underline">
              Opportunities
            </Link>{" "}
            / #{o.id}
          </p>
          <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{o.title}</h1>
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-sm text-muted-foreground">
            <span className="font-medium text-foreground">
              <CompanyLink id={o.company_id} name={o.company_name} />
            </span>
            <span>· {o.location}</span>
            <Badge value={o.status} />
            <Badge value={o.verdict} />
            {o.is_research && <Badge value="research" />}
            <span>
              · score <span className="font-medium text-foreground tabular-nums">{o.score ?? "—"}</span>
            </span>
            {o.variant_id && <span>· resume {o.variant_id}</span>}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" disabled={o.status === "CLOSED" || apply.isPending} onClick={() => apply.mutate()}>
            Prepare application
          </Button>
          {(["SHORTLISTED", "SKIPPED"] as const).map((s) => (
            <Button
              key={s}
              variant={s === "SHORTLISTED" ? "default" : "outline"}
              disabled={o.status === s || o.status === "CLOSED" || move.isPending}
              onClick={() => move.mutate(s)}
            >
              {s === "SHORTLISTED" ? "Shortlist" : "Skip"}
            </Button>
          ))}
        </div>
        {apply.error && <p className="w-full text-sm text-destructive">{(apply.error as Error).message}</p>}
        {move.error && <p className="w-full text-sm text-destructive">{(move.error as Error).message}</p>}
      </header>
      <LabelBar id={Number(id)} label={o.label} verdict={o.verdict} />

      <div className="grid gap-8 lg:grid-cols-2">
        <Section
          flush
          title={<>Eligibility <span className="font-normal text-muted-foreground">· {o.verdict ?? "not checked"}</span></>}
          action={<span className="text-xs text-muted-foreground">rules {o.rules_version ?? "—"}</span>}
        >
          <ul className="divide-y text-sm">
            {o.reasons.map((r, i) => (
              <li key={i} className="space-y-1 px-4 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge value={r.verdict} />
                  <span className="font-medium">{r.rule}</span>
                </div>
                <p className="text-muted-foreground">{r.reason}</p>
                {r.quote && <blockquote className="border-l-2 pl-3 text-xs text-muted-foreground">“{r.quote}”</blockquote>}
              </li>
            ))}
          </ul>
        </Section>

        <Section
          title={<>Score <span className="font-normal text-muted-foreground">· {o.score ?? "—"}</span></>}
          action={<span className="text-xs text-muted-foreground">weights {o.weights_version ?? "—"}</span>}
        >
          <div className="-mx-4 -mt-4 overflow-x-auto border-b">
            <table className="data-table min-w-[420px]">
              <tbody>
                {DIMS.filter((d) => o.dims[d]).map((d) => (
                  <tr key={d}>
                    <td className="capitalize">{d.replace("_", " ")}</td>
                    <td>
                      <Bar value={o.dims[d].score} />
                    </td>
                    <td className="text-right whitespace-nowrap">
                      {o.dims[d].score.toFixed(2)} × {o.dims[d].weight}
                    </td>
                    <td className="text-xs text-muted-foreground">{o.dims[d].note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-sm">{o.explanation}</p>
          <List label="Matched" items={o.matched} />
          <List label="Missing" items={o.missing} />
          {o.top_claims.length > 0 && (
            <div>
              <div className="text-xs font-medium text-muted-foreground">Confirmed claims that back this match</div>
              <ul className="text-sm">
                {o.top_claims.map((c) => (
                  <li key={c.claim_id}>
                    <span className="font-mono text-xs">{c.claim_id}</span> ({c.project ?? "profile"}): {c.skills.join(", ")}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Section>
      </div>

      <Section
        title="Extracted requirements"
        action={
          o.extraction && (
            <span className="text-xs text-muted-foreground">
              {o.extraction.backend}
              {o.extraction.provisional ? " (provisional)" : ""} · {o.extraction.prompt_version}
            </span>
          )
        }
      >
        {!o.extraction && <p className="text-sm text-muted-foreground">Not extracted yet.</p>}
        {o.extraction && (
          <div className="grid gap-x-8 gap-y-4 md:grid-cols-2">
            <List label="Required" items={ex.skills_required} />
            {groups.length > 0 && (
              <div>
                <div className="text-xs font-medium text-muted-foreground">Any one of</div>
                <ul className="list-disc pl-5 text-sm">
                  {groups.map((g, i) => (
                    <li key={i}>
                      {g.options.join(" / ")} <span className="text-muted-foreground">— “{g.quote}”</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <List label="Preferred" items={ex.skills_preferred} />
            <List label="Mentioned (never counted as missing)" items={ex.skills_mentioned} />
            <List label="Graduation years" items={(ex.graduation_years as number[] | undefined)?.map(String)} />
            <List label="Degree requirements" items={ex.degree_requirements} />
            <List label="Work authorization" items={ex.work_authorization} />
            <List label="Export control" items={ex.export_control} />
            <List label="Locations" items={ex.locations} />
            <div className="text-sm">
              Work mode: {String(ex.work_mode ?? "—")} · Duration: {String(ex.duration_text ?? "—")}
            </div>
          </div>
        )}
      </Section>

      <Section
        flush
        title="Provenance"
        action={
          <span className="text-xs text-muted-foreground">
            first seen {fmtDate(o.first_seen_at)} · last seen {fmtDate(o.last_seen_at)}
          </span>
        }
      >
        <div className="overflow-x-auto">
          <table className="data-table min-w-[560px]">
            <thead>
              <tr>
                <th>Source</th>
                <th>ID</th>
                <th>URL</th>
                <th className="text-right">Fetched</th>
              </tr>
            </thead>
            <tbody>
              {o.source_rows.map((s) => (
                <tr key={`${s.source}-${s.external_id}`}>
                  <td>{s.source}</td>
                  <td className="font-mono text-xs">{s.external_id}</td>
                  <td className="max-w-96 truncate">
                    {s.url && (
                      <a href={s.url} target="_blank" rel="noreferrer" className="underline decoration-border underline-offset-2 hover:decoration-foreground">
                        {s.url}
                      </a>
                    )}
                  </td>
                  <td className="text-right text-xs whitespace-nowrap text-muted-foreground">{fmtDate(s.fetched_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      <Section title="Job description" action={<span className="text-xs text-muted-foreground">as fetched</span>}>
        <pre className="max-h-[32rem] max-w-[80ch] overflow-auto font-sans text-sm leading-relaxed whitespace-pre-wrap text-foreground/85">{o.jd_text}</pre>
      </Section>
    </Page>
  );
}
