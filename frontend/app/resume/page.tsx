"use client";
// Resume Studio: each variant as a page you can check line by line, what is verified, and which
// shortlisted jobs it is for. Tailoring runs from the command line; its status is not in the API.
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Check, CircleAlert, CircleDashed } from "lucide-react";
import { CompanyIcon } from "@/components/company-icon";
import { CopyButton } from "@/components/contacts";
import { CheckField, Empty, LoadError, Notice, Page, PageHeader, Section, Meter } from "@/components/ui";
import { Skeleton } from "@/components/ui/skeleton";
import { listOpportunities, listVariants, type Variant } from "@/lib/api";
import { familyLabel, variantLabel } from "@/lib/roles";
import { byMatch } from "@/lib/stages";
import { cn } from "@/lib/utils";

const pages = (n: number) => `${n} page${n === 1 ? "" : "s"}`;

function Checks({ v }: { v: Variant }) {
  const backed = v.coverage.filter((l) => l.status === "OK").length;
  const numbers = v.coverage.flatMap((l) => l.uncovered_numbers);
  const rows: { ok: boolean | null; text: string; detail?: string }[] = [
    { ok: backed === v.coverage.length, text: `${backed} of ${v.coverage.length} lines are backed by confirmed claims` },
    { ok: numbers.length === 0, text: numbers.length ? `${numbers.length} numbers have no claim behind them` : "Every number has a claim behind it", detail: numbers.join(", ") || undefined },
    { ok: v.page_count == null ? null : v.page_count === 1, text: v.page_count == null ? "Not compiled yet" : `Compiles to ${pages(v.page_count)}` },
    { ok: v.owner_text_similarity == null ? null : v.owner_text_similarity >= 0.99, text: v.owner_text_similarity == null ? "Your own PDF was not compared" : `Text is ${Math.round(v.owner_text_similarity * 100)}% the same as your own PDF`, detail: v.owner_page_count != null ? `Your PDF has ${pages(v.owner_page_count)}` : undefined },
  ];
  if (v.derived_from) rows.push({ ok: v.reorder_only ?? null, text: `${v.reorder_only ? "Only reorders" : "Changes more than the order of"} ${variantLabel(v.derived_from)}` });
  return (
    <ul className="space-y-2.5 text-[13px]">
      {rows.map((r) => {
        const Icon = r.ok == null ? CircleDashed : r.ok ? Check : CircleAlert;
        return (
          <li key={r.text} className="flex gap-2.5">
            <Icon aria-label={r.ok == null ? "Not known" : r.ok ? "Passes" : "Needs a look"} className={cn("mt-0.5 size-3.5 shrink-0", r.ok == null ? "text-faint" : r.ok ? "text-success" : "text-warning")} />
            <span>{r.text}{r.detail && <span className="block text-xs text-muted-foreground">{r.detail}</span>}</span>
          </li>
        );
      })}
    </ul>
  );
}

// The resume's own words in order. A mark in the margin shows a line without a confirmed claim.
function Paper({ v, sources }: { v: Variant; sources: boolean }) {
  return (
    <div className="mx-auto w-full max-w-[50rem] rounded-[3px] bg-[oklch(0.985_0.003_95)] px-5 py-8 text-[13px] leading-relaxed text-[oklch(0.24_0.01_250)] shadow-float sm:px-12 sm:py-11">
      {v.coverage.map((l, i) => {
        const [head, ...rest] = l.text.split(" | ");
        const flagged = l.status !== "OK";
        return (
          <div key={l.line}>
            {l.section !== v.coverage[i - 1]?.section && <h3 className={cn("display mb-2 border-b border-black/25 pb-1 text-[13px]", i > 0 && "mt-6")}>{l.section}</h3>}
            <div title={`Line ${l.line}. ${l.claims.length ? `Backed by ${l.claims.join(", ")}` : "No claim behind it"}`} className={cn("relative rounded-[2px] py-0.5 hover:bg-black/5", l.kind === "bullet" && "pl-4 before:absolute before:top-[0.7em] before:left-1 before:size-1 before:rounded-full before:bg-current", flagged && "bg-amber-200/60")}>
              {l.kind === "subheading" || (l.kind !== "bullet" && rest.length > 0) ? <p className="mt-1.5"><span className="font-semibold">{head}</span>{rest.length > 0 && <span className="text-black/65"> {rest.join(" | ")}</span>}</p> : <p>{l.text}</p>}
              {flagged && <p className="text-xs font-medium text-amber-900">{l.status.replaceAll("_", " ").toLowerCase()}{l.uncovered_numbers.length > 0 && `: ${l.uncovered_numbers.join(", ")}`}</p>}
              {sources && <p className="font-mono text-[10px] text-black/55">line {l.line}: {l.claims.join(" ") || "no claim"}</p>}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export default function ResumePage() {
  const q = useQuery({ queryKey: ["variants"], queryFn: listVariants });
  const roles = useQuery({ queryKey: ["opportunities"], queryFn: listOpportunities });
  const [id, setId] = useState<string | null>(null);
  const [sources, setSources] = useState(false);
  if (q.error) return <LoadError error={q.error} />;
  const v = q.data?.find((x) => x.id === id) ?? q.data?.[0];
  const jobs = (roles.data ?? []).filter((o) => o.status === "SHORTLISTED").sort(byMatch);
  const mine = jobs.filter((o) => o.variant_id === v?.id);
  return (
    <Page>
      <PageHeader title="Resume Studio" sub={<>Your resume variants, checked line by line against the <Link href="/profile" className="text-foreground underline underline-offset-2">claims you confirmed</Link>.</>} />
      {!q.data ? <Skeleton className="h-96" /> : !v ? <Empty title="No variant yet">Add them to <code>config/variants.yaml</code>, then run <code>uv run ia resume ingest</code>.</Empty> : (
        <>
          <div role="group" aria-label="Resume variants" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {q.data.map((x) => {
              const ok = x.coverage.filter((l) => l.status === "OK").length;
              const on = x.id === v.id;
              return (
                <button key={x.id} type="button" aria-pressed={on} onClick={() => setId(x.id)} className={cn("rounded-[10px] border px-4 py-3 text-left transition-colors duration-100", on ? "border-signal bg-card" : "hover:border-foreground/25")}>
                  <span className="flex items-baseline justify-between gap-3"><span className="display truncate text-[15px]">{variantLabel(x.id)}</span><span className="text-xs whitespace-nowrap text-muted-foreground">{jobs.filter((o) => o.variant_id === x.id).length} shortlisted jobs</span></span>
                  <span className="mt-0.5 block truncate text-xs text-muted-foreground">{x.role_families.map(familyLabel).join(", ")}</span>
                  <span className="mt-3 flex items-center gap-2 text-xs text-muted-foreground"><Meter value={ok / (x.coverage.length || 1)} /> {ok} of {x.coverage.length} lines backed</span>
                </button>
              );
            })}
          </div>
          {v.flagged && <Notice title={`${variantLabel(v.id)} is flagged`}>{v.flag_reason}</Notice>}
          <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
            <Section title={v.file} action={<CheckField checked={sources} onChange={setSources}>Show claim ids</CheckField>} className="bg-ground">
              <Paper v={v} sources={sources} />
              <p className="text-center text-xs text-muted-foreground">The text of the resume, not its print layout. Point at a line to see the claims behind it.</p>
            </Section>
            <div className="min-w-0 space-y-6">
              <Section title="Validation"><Checks v={v} /></Section>
              <Section title="Tailor it to a job">
                <p className="text-xs text-muted-foreground">Optional. A tailored copy only reorders and rewords confirmed claims. It is built from the command line, so this page cannot show its progress; <code>uv run ia resume status &lt;job&gt;</code> does.</p>
                <ol className="list-decimal space-y-1 pl-4 text-xs text-muted-foreground marker:text-faint">
                  <li>Run the command below for the job.</li><li>In Claude Code, say <code>process batch &lt;id&gt;</code>.</li><li><code>uv run ia resume build &lt;job&gt;</code> makes the PDF.</li><li>Read it, then <code>uv run ia resume approve &lt;job&gt;</code>.</li>
                </ol>
                {mine.length === 0 ? <p className="border-t pt-3 text-[13px] text-muted-foreground">No shortlisted job uses this variant.</p> : (
                  <ul className="max-h-[30rem] divide-y overflow-y-auto border-t">
                    {mine.map((o) => (
                      <li key={o.id} className="flex items-start gap-2.5 py-2.5">
                        <CompanyIcon id={o.company_id} name={o.company_name} size="sm" />
                        <div className="min-w-0 flex-1"><Link href={`/opportunities/${o.id}`} className="block truncate text-[13px] font-medium hover:underline">{o.title}</Link><p className="truncate text-xs text-muted-foreground">{o.company_name}</p><code className="text-[11px] text-muted-foreground">uv run ia resume tailor {o.id}</code></div>
                        <CopyButton text={`uv run ia resume tailor ${o.id}`} />
                      </li>
                    ))}
                  </ul>
                )}
              </Section>
            </div>
          </div>
        </>
      )}
    </Page>
  );
}
