"use client";
// Applications: every role and conversation by stage, as a board or a list. Stages are read from
// real statuses (lib/stages.ts); nothing is dragged, because the backend decides the transitions. The two it
// lets you make, shortlist and skip, are on the card, and the card travels to its new column.
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { LayoutGroup } from "motion/react";
import * as m from "motion/react-m";
import { Suspense, useMemo, useState } from "react";
import { Columns3, List, SearchX, Star } from "lucide-react";
import { CompanyIcon } from "@/components/company-icon";
import { CheckField, Empty, LoadError, Score, SearchField, Segmented, fmtDate, relDate } from "@/components/ui";
import { useMoveRole } from "@/components/job";
import { CountUp } from "@/components/motion";
import { Track } from "@/components/track";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { listApplications, listManual, listOpportunities, listOutreach } from "@/lib/api";
import { STAGES, STOPS, buildPipeline, ruledOut, type Item, type Stage } from "@/lib/stages";
import { cn } from "@/lib/utils";

const FIRST = 20;
const INK: Record<Stage, string> = { discovered: "var(--stage-1)", shortlisted: "var(--stage-2)", preparing: "var(--stage-3)", contacted: "var(--stage-4)", talking: "var(--stage-5)", interview: "var(--stage-6)", closed: "var(--stage-7)" };

function Card({ i, move }: { i: Item; move: ReturnType<typeof useMoveRole> }) {
  const role = i.role && !i.mail && !i.app ? i.role : null;
  return (
    <m.article layout="position" layoutId={`card-${i.key}`} className="group relative rounded-xl bg-solid p-3 shadow-lit transition-shadow duration-150 hover:shadow-float">
      <div className="flex items-start gap-2.5">
        <CompanyIcon id={i.companyId} name={i.company} size="sm" />
        <Link href={i.href} className="min-w-0 flex-1 text-sm leading-tight font-medium outline-none after:absolute after:inset-0 after:rounded-xl focus-visible:after:outline-2 focus-visible:after:outline-ring"><span className="line-clamp-1">{i.company}</span></Link>
        {role && <Score value={role.score} out={ruledOut(role)} className="text-[15px]" />}
      </div>
      <p className="mt-1.5 line-clamp-2 text-[13px] leading-snug text-muted-foreground">{role ? i.title : i.note}</p>
      <Track i={i} className="mt-3" />
      <div className="mt-1.5 flex h-6 items-center gap-1 text-xs text-muted-foreground">
        <time dateTime={i.at} title={fmtDate(i.at)}>{relDate(i.at)}</time>
        {role?.status === "NEW" && (
          <span className="relative ml-auto flex opacity-0 transition-opacity duration-100 group-focus-within:opacity-100 group-hover:opacity-100 [@media(hover:none)]:opacity-100">
            <Button size="xs" variant="ghost" className="text-signal" onClick={() => move.mutate({ id: role.id, status: "SHORTLISTED", title: role.title })}><Star /> Shortlist</Button>
            <Button size="xs" variant="ghost" onClick={() => move.mutate({ id: role.id, status: "SKIPPED", title: role.title })}>Skip</Button>
          </span>
        )}
      </div>
    </m.article>
  );
}

function Column({ s, items, move }: { s: (typeof STAGES)[number]; items: Item[]; move: ReturnType<typeof useMoveRole> }) {
  const [all, setAll] = useState(false);
  const [open, setOpen] = useState(s.key !== "closed");
  const ink = { "--ink": INK[s.key] } as React.CSSProperties;
  // An empty stage, and the closed pile, keep their place in the order but give their width away.
  if (!items.length || !open)
    return (
      <section aria-label={`${s.label}: ${items.length}`} title={s.hint} style={ink} className="flex w-12 shrink-0">
        <button type="button" disabled={!items.length} aria-expanded={items.length ? false : undefined} onClick={() => setOpen(true)} className="flex w-full flex-col items-center gap-3 rounded-2xl bg-[linear-gradient(180deg,color-mix(in_oklch,var(--ink)_13%,transparent),transparent_60%)] pt-3 text-[13px] text-muted-foreground transition-colors enabled:hover:text-foreground">
          <span className="figure text-lg leading-none">{items.length}</span><span className="[writing-mode:vertical-rl]">{s.label}</span>
        </button>
      </section>
    );
  return (
    <section aria-label={s.label} style={ink} className="flex min-h-0 w-60 min-w-52 flex-1 flex-col rounded-2xl bg-[linear-gradient(180deg,color-mix(in_oklch,var(--ink)_17%,transparent),color-mix(in_oklch,var(--ink)_4%,transparent)_9rem)]">
      <header title={s.hint} className="flex items-end gap-2.5 px-4 pt-3.5 pb-3">
        <span className="figure text-[2rem] leading-none text-[color:var(--ink)]"><CountUp n={items.length} /></span>
        <h2 className="display text-[17px] leading-tight">{s.label}</h2>
        {s.key === "closed" && <Button size="xs" variant="ghost" className="ml-auto" onClick={() => setOpen(false)}>Fold</Button>}
      </header>
      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto px-2 pb-2">
        {(all ? items : items.slice(0, FIRST)).map((i) => <Card key={i.key} i={i} move={move} />)}
        {!all && items.length > FIRST && <Button variant="ghost" size="sm" className="w-full text-muted-foreground" onClick={() => setAll(true)}>Show {items.length - FIRST} more</Button>}
      </div>
    </section>
  );
}

// Where everything is, as one line: each stage is as long as what it holds. A segment filters the list.
function Spread({ items, stage, go }: { items: Item[]; stage: Stage | null; go: (v: string) => void }) {
  const live = STAGES.filter((s) => s.key !== "closed").map((s) => ({ ...s, n: items.filter((i) => i.stage === s.key).length })).filter((s) => s.n);
  return (
    <div role="group" aria-label="Filter by stage" className="flex h-3 gap-[3px]">
      {live.map((s) => (
        <m.button layout key={s.key} type="button" title={`${s.label}: ${s.n}`} aria-label={`${s.label}: ${s.n}`} aria-pressed={stage === s.key} onClick={() => go(stage === s.key ? "board" : s.key)} style={{ flexGrow: s.n, background: INK[s.key], borderRadius: 4 }} className={cn("min-w-2 basis-0 transition-opacity duration-150 hover:opacity-100", stage && stage !== s.key ? "opacity-30" : "opacity-90")} />
      ))}
    </div>
  );
}

// The table reads along the same six steps for every line, so progress can be compared down the page.
function Rows({ items }: { items: Item[] }) {
  return (
    <div>
      <div aria-hidden className="mb-1 grid grid-cols-[minmax(0,1fr)_minmax(0,32rem)] gap-6 px-3 text-xs text-muted-foreground max-lg:hidden"><span>Company and role</span><span className="grid grid-cols-6">{STOPS.map((s) => <span key={s} className="whitespace-nowrap">{s}</span>)}</span></div>
      <ul>
        {items.map((i) => (
          <li key={i.key} className="row-lazy border-t">
            <Link href={i.href} className="grid items-center gap-x-6 gap-y-2 rounded-lg px-3 py-3 transition-colors duration-100 hover:bg-subtle lg:grid-cols-[minmax(0,1fr)_minmax(0,32rem)]">
              <span className="flex min-w-0 items-center gap-3">
                <CompanyIcon id={i.companyId} name={i.company} size="row" />
                <span className="min-w-0 flex-1"><span className="block truncate text-sm font-medium">{i.company}</span><span className="block truncate text-[13px] text-muted-foreground">{i.title}{(i.mail || i.app) && `. ${i.note}`}</span></span>
                <span className="shrink-0 text-xs text-muted-foreground lg:hidden">{relDate(i.at)}</span>
              </span>
              <Track i={i} dates className="max-lg:hidden" /><Track i={i} className="ml-11 max-w-48 lg:hidden" />
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Applications() {
  const roles = useQuery({ queryKey: ["opportunities"], queryFn: listOpportunities });
  const mails = useQuery({ queryKey: ["outreach"], queryFn: listOutreach });
  const manual = useQuery({ queryKey: ["manual"], queryFn: listManual });
  const apps = useQuery({ queryKey: ["applications"], queryFn: listApplications });
  const params = useSearchParams();
  const move = useMoveRole();
  const router = useRouter();
  // The filter lives in the address, so a stage can be linked to and Back works.
  const stage = STAGES.find((s) => s.key === params.get("stage"))?.key ?? null;
  const list = stage !== null || params.get("view") === "list";
  const go = (v: string) => router.replace(v === "board" ? "/applications" : v === "all" ? "/applications?view=list" : `/applications?stage=${v}`, { scroll: false });
  const [text, setText] = useState("");
  const [out, setOut] = useState(false);
  const items = useMemo(() => {
    if (!roles.data || !mails.data || !manual.data || !apps.data) return null;
    const words = text.toLowerCase().split(/\s+/).filter(Boolean);
    return buildPipeline(roles.data.filter((o) => out || o.status !== "NEW" || !ruledOut(o)), mails.data, manual.data, apps.data)
      .filter((i) => words.every((w) => `${i.company} ${i.title} ${i.note}`.toLowerCase().includes(w)))
      .sort((a, b) => (a.role && b.role && !a.mail && !b.mail && !a.app && !b.app ? (b.role.score ?? 0) - (a.role.score ?? 0) : b.at.localeCompare(a.at)));
  }, [roles.data, mails.data, manual.data, apps.data, text, out]);
  const err = roles.error ?? mails.error ?? manual.error ?? apps.error;
  if (err) return <LoadError error={err} />;
  const count = (k: Stage) => items?.filter((i) => i.stage === k).length;
  const rows = items?.filter((i) => !stage || i.stage === stage) ?? [];
  const none = <Empty icon={<SearchX />} title="Nothing here">{text ? "Try fewer words." : (STAGES.find((s) => s.key === stage)?.hint ?? "Shortlist a role to start.")}</Empty>;
  const tabs = <Segmented label="Stage" value={stage ?? "all"} onChange={go} items={[{ key: "all", label: "All", count: items?.length }, ...STAGES.map((s) => ({ key: s.key as string, label: s.label, count: count(s.key), title: s.hint }))]} />;
  const live = items?.filter((i) => i.stage !== "closed").length;
  return (
    <main className="flex w-full min-w-0 flex-1 flex-col gap-5 px-4 py-7 sm:px-6 lg:px-10">
      <div className="flex flex-wrap items-end gap-x-3 gap-y-4">
        <h1 className="display mr-auto text-4xl leading-none sm:text-[2.75rem]">{live != null ? <><CountUp n={live} /> in play</> : "Applications"}</h1>
        <CheckField checked={out} onChange={setOut}>Include ruled-out roles</CheckField>
        <SearchField value={text} onChange={setText} placeholder="Search company or role" />
        <Segmented className="max-md:hidden" label="View" value={list ? "list" : "board"} onChange={(v) => go(v === "list" ? "all" : "board")} items={[{ key: "board", label: <><Columns3 aria-hidden /> Board</> }, { key: "list", label: <><List aria-hidden /> Table</> }]} />
      </div>
      {!items ? <><Skeleton className="h-3" /><Skeleton className="h-96" /></> : (
        <>
          <Spread items={items} stage={stage} go={go} />
          {!list && (
            <LayoutGroup>
              <m.div layoutScroll className="hidden h-[calc(100dvh-17rem)] min-h-96 gap-3 overflow-x-auto pb-2 md:flex">
                {STAGES.map((s) => <Column key={s.key} s={s} items={items.filter((i) => i.stage === s.key)} move={move} />)}
              </m.div>
            </LayoutGroup>
          )}
          <div className={cn("space-y-5", !list && "md:hidden")}>{tabs}{rows.length ? <Rows items={rows} /> : none}</div>
        </>
      )}
      <p className="max-w-[90ch] text-xs text-muted-foreground">
        Warmer is closer to an internship. “Sent” means an application was submitted or a message went out. Tag a reply as “Call” to move it to Interview. Resumes and form answers wait for you under <Link href="/applications/queue" className="underline underline-offset-2 hover:text-foreground">Approve and submit</Link>.
      </p>
    </main>
  );
}

export default function ApplicationsPage() {
  return <Suspense><Applications /></Suspense>;
}
