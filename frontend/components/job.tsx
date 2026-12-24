"use client";
// One job, in full. The same component fills the reading pane of the explorer and the job's own
// page: it lays itself out by its container's width, not the screen's.
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, Check, Circle, CircleCheck, ClipboardCheck, Maximize2, Minus, Star, X } from "lucide-react";
import * as m from "motion/react-m";
import { toast } from "sonner";

import { CompanyIcon } from "@/components/company-icon";
import { CopyButton } from "@/components/contacts";
import { DecisionView } from "@/components/decision";
import { ZONE } from "@/components/fit";
import { StatusBadge } from "@/components/outreach";
import { Badge, Notice, Pill, Pips, Score, fmtDate, relDate } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  getCompanyFit, getOpportunity, labelOpportunity, listApplications, listContacts, listOutreach, listProjects, setOpportunityStatus, startApplication,
  type Decision, type LabelIn, type OpportunityDetail, type OpportunityRow,
} from "@/lib/api";
import { findDeadline } from "@/lib/deadlines";
import { places, variantLabel } from "@/lib/roles";
import { cn } from "@/lib/utils";

const DIMS: [string, string][] = [
  ["skill_overlap", "Skills"], ["project_relevance", "Projects"], ["role_alignment", "Role"], ["experience", "Experience"], ["preference", "Preference"],
];
const strings = (v: unknown): string[] => (Array.isArray(v) ? v.map((x) => (typeof x === "string" ? x : JSON.stringify(x))) : []);
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function useMoveRole() {
  const qc = useQueryClient();
  const move = useMutation({
    mutationFn: ({ id, status }: { id: number; status: "SHORTLISTED" | "SKIPPED"; title: string }) => setOpportunityStatus(id, status),
    // The row, the board card and the pane change at once; a refusal puts them back.
    onMutate: async (v) => {
      await qc.cancelQueries({ queryKey: ["opportunities"] });
      const before = qc.getQueryData<OpportunityRow[]>(["opportunities"]);
      qc.setQueryData<OpportunityRow[]>(["opportunities"], (r) => r?.map((o) => (o.id === v.id ? { ...o, status: v.status } : o)));
      const key = ["opportunity", String(v.id)];
      const one = qc.getQueryData<OpportunityDetail>(key);
      if (one) qc.setQueryData(key, { ...one, status: v.status });
      return { before, one };
    },
    onSuccess: (_, v, was) => {
      const from = was?.before?.find((o) => o.id === v.id)?.status ?? was?.one?.status;
      // The backend never takes a role back to NEW, so there is an undo only between these two.
      const undo = from === "SHORTLISTED" || from === "SKIPPED" ? { label: "Undo", onClick: () => move.mutate({ ...v, status: from }) } : undefined;
      toast.success(`${v.title}: ${v.status === "SHORTLISTED" ? "shortlisted" : "skipped"}`, { action: undo });
    },
    onError: (e, v, was) => {
      if (was?.before) qc.setQueryData(["opportunities"], was.before);
      if (was?.one) qc.setQueryData(["opportunity", String(v.id)], was.one);
      toast.error((e as Error).message);
    },
    onSettled: (_d, _e, v) => {
      qc.invalidateQueries({ queryKey: ["opportunities"] });
      qc.invalidateQueries({ queryKey: ["opportunity", String(v.id)] });
    },
  });
  return move;
}

// Short answers to "Can you take it?". The posting's requirement is under "Why this decision".
const TAKE: Record<Decision["eligibility"], [string, string | undefined]> = {
  eligible: ["Yes", "text-success"], ineligible: ["No", "text-destructive"], likely_ineligible: ["Probably not", "text-destructive"],
  permission_unconfirmed: ["If you get a work permit", undefined], unknown: ["Not certain", undefined],
};

// Starts an application (nothing is sent), or opens the one that exists.
function PrepareButton({ o }: { o: OpportunityDetail }) {
  const qc = useQueryClient();
  const router = useRouter();
  const app = useQuery({ queryKey: ["applications"], queryFn: listApplications }).data?.find((a) => a.opportunity_id === o.id);
  const start = useMutation({
    mutationFn: () => startApplication(o.id),
    onSuccess: (a) => {
      qc.invalidateQueries({ queryKey: ["applications"] });
      qc.invalidateQueries({ queryKey: ["digest"] });
      router.push(`/applications/${a.id}`);
    },
    onError: (e) => toast.error((e as Error).message),
  });
  if (app) return <Button asChild variant="outline"><Link href={`/applications/${app.id}`}><ClipboardCheck /> Open application</Link></Button>;
  return <Button variant="outline" disabled={o.status === "CLOSED" || start.isPending} onClick={() => start.mutate()}><ClipboardCheck /> Prepare application</Button>;
}

function Block({ title, aside, children }: { title: string; aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="py-5 first:pt-0">
      <div className="mb-2.5 flex items-baseline justify-between gap-3">
        <h2 className="display text-[17px]">{title}</h2>
        {aside && <span className="text-xs text-muted-foreground">{aside}</span>}
      </div>
      {children}
    </section>
  );
}

// One question and its answer, in words. The four of them are the decision.
function Answer({ q, a, tone, children }: { q: string; a: React.ReactNode; tone?: string; children?: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted-foreground">{q}</dt>
      <dd className="mt-1.5"><span className={cn("display block text-[19px] leading-tight", tone)}>{a}</span>{children && <span className="mt-1 block text-xs text-muted-foreground">{children}</span>}</dd>
    </div>
  );
}

// Where the score came from: each part is as wide as its weight and filled as far as it was earned,
// so what is missing is as visible as what is there.
function Makeup({ o }: { o: OpportunityDetail }) {
  const parts = DIMS.filter(([k]) => o.dims[k]);
  if (!parts.length) return null;
  return (
    <div className="flex gap-1">
      {parts.map(([k, label], i) => {
        const d = o.dims[k];
        return (
          <div key={k} title={`${label}: ${Math.round(d.score * d.weight)} of ${d.weight}. ${d.note}`} style={{ flexGrow: d.weight }} className="min-w-0 basis-0">
            <span aria-hidden className="block h-2 overflow-hidden rounded-[3px] bg-foreground/10"><span className="grow-x block h-full rounded-[3px] bg-signal" style={{ width: `${d.score * 100}%`, "--i": i * 2 } as React.CSSProperties} /></span>
            <span className="mt-1.5 block truncate text-xs text-muted-foreground">{label}</span>
            <span className="block text-xs">{Math.round(d.score * d.weight)}<span className="text-faint">/{d.weight}</span></span>
          </div>
        );
      })}
    </div>
  );
}

function Skills({ label, items, have }: { label: string; items: string[]; have?: boolean }) {
  if (!items.length) return null;
  const Icon = have ? Check : Minus;
  return (
    <div>
      <p className="mb-1.5 text-xs text-muted-foreground">{label}</p>
      <ul className="space-y-1 text-[13px]">
        {items.map((x) => (
          <li key={x} className="flex items-start gap-2">
            {have !== undefined && <Icon aria-hidden className={cn("mt-0.5 size-3.5 shrink-0", have ? "text-success" : "text-warning")} />}
            <span>{x}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

// The posting as fetched. Only its layout is added: "- " lines become a list and short lines
// without a full stop become sub-headings. No word is changed.
function Posting({ text }: { text: string }) {
  const out: React.ReactNode[] = [];
  let list: string[] = [];
  const flush = () => {
    if (list.length) out.push(<ul key={out.length} className="list-disc space-y-1 pl-4 marker:text-faint">{list.map((x, i) => <li key={i} className="pl-1">{x}</li>)}</ul>);
    list = [];
  };
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) continue;
    const bullet = /^[-•*]\s+(.*)/.exec(line);
    if (bullet) {
      list.push(bullet[1]);
      continue;
    }
    flush();
    const heading = line.length <= 60 && !/[.,;]$/.test(line);
    out.push(heading ? <h3 key={out.length} className="pt-2 font-semibold text-foreground">{line}</h3> : <p key={out.length}>{line}</p>);
  }
  flush();
  return <div className="max-w-[72ch] space-y-3 text-sm leading-relaxed text-foreground/85 [overflow-wrap:anywhere]">{out}</div>;
}

// Owner labels for `ia eval jds`. Clicking the selected choice again clears it.
function LabelBar({ o }: { o: OpportunityDetail }) {
  const qc = useQueryClient();
  const set = useMutation({
    mutationFn: (body: Partial<LabelIn>) => labelOpportunity(o.id, body),
    onSuccess: (d) => qc.setQueryData(["opportunity", String(o.id)], d),
  });
  const label = o.label;
  const stale = label?.eligibility_correct != null && label.verdict_at_label !== o.verdict;
  const choice = (on: boolean, text: string, body: Partial<LabelIn>, disabled = false) => (
    <Button key={text} size="xs" variant={on ? "default" : "outline"} aria-pressed={on} disabled={set.isPending || disabled} onClick={() => set.mutate(body)}>
      {text}
    </Button>
  );
  return (
    <div className="space-y-2.5 text-[13px]">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="mr-1 text-muted-foreground">Would you apply?</span>
        {(["relevant", "maybe", "no"] as const).map((r) => choice(label?.relevance === r, cap(r), { relevance: label?.relevance === r ? null : r }))}
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="mr-1 text-muted-foreground" title="“Uncertain” is correct when the posting really leaves it open">Is the eligibility right?</span>
        {([true, false] as const).map((v) => choice(label?.eligibility_correct === v, v ? "Right" : "Wrong", { eligibility_correct: label?.eligibility_correct === v ? null : v }, !o.verdict))}
      </div>
      <p className="text-xs text-muted-foreground">Used by <code>ia eval jds</code> to measure the ranking. Click a choice again to clear it.</p>
      {stale && <p className="text-xs text-warning">You judged “{label?.verdict_at_label?.toLowerCase()}”. The verdict has changed since.</p>}
      {set.error && <p className="text-xs text-destructive">{(set.error as Error).message}</p>}
    </div>
  );
}

function Step({ done, title, children }: { done: boolean; title: string; children?: React.ReactNode }) {
  const Icon = done ? CircleCheck : Circle;
  return (
    <li className="grid grid-cols-[1rem_minmax(0,1fr)] gap-x-2.5">
      <Icon aria-label={done ? "Done" : "Not done"} className={cn("mt-0.5 size-4", done ? "text-success" : "text-faint")} />
      <div className="min-w-0 text-[13px]">
        <p>{title}</p>
        {children && <div className="mt-0.5 text-xs text-muted-foreground">{children}</div>}
      </div>
    </li>
  );
}

// Where the application stands. Every line is read from the ledger, contacts or outreach; the
// tailored resume is built from the command line, so its state is not known here and it says so.
function Preparation({ o }: { o: OpportunityDetail }) {
  const mails = useQuery({ queryKey: ["outreach"], queryFn: listOutreach });
  const people = useQuery({ queryKey: ["contacts", "company", o.company_id], queryFn: () => listContacts(o.company_id!), enabled: !!o.company_id });
  const app = useQuery({ queryKey: ["applications"], queryFn: listApplications }).data?.find((a) => a.opportunity_id === o.id);
  const mine = (mails.data ?? []).filter((m) => m.opportunity_id === o.id);
  const reachable = (people.data ?? []).filter((c) => c.sendable).length;
  const cmd = `uv run ia resume tailor ${o.id}`;
  return (
    <ul className="space-y-3">
      <Step done={o.status === "SHORTLISTED"} title={o.status === "SHORTLISTED" ? "Shortlisted" : o.status === "SKIPPED" ? "You skipped this role" : "Not shortlisted yet"} />
      <Step done={!!o.variant_id} title={o.variant_id ? `Send the ${variantLabel(o.variant_id)} resume` : "No resume recommended"}>
        <span className="flex items-center gap-1">
          <code className="truncate">{cmd}</code> <CopyButton text={cmd} className="size-6" />
        </span>
        makes an optional copy tailored to this job.
      </Step>
      <Step done={["SUBMITTED", "INTERVIEW", "OFFER", "REJECTED", "WITHDRAWN"].includes(app?.status ?? "")} title={app ? "Application" : "No application started"}>
        {app && <Link href={`/applications/${app.id}`} className="flex items-center gap-2 hover:text-foreground">Resume and form answers <Badge value={app.status} /></Link>}
      </Step>
      <Step done={reachable > 0} title={people.data || !o.company_id ? (reachable ? `${reachable} ${reachable === 1 ? "person" : "people"} you can email` : "Nobody to email yet") : "Checking contacts…"}>
        {o.company_id && <Link href={`/companies/${encodeURIComponent(o.company_id)}`} className="underline underline-offset-2 hover:text-foreground">Contacts at {o.company_name}</Link>}
      </Step>
      <Step done={mine.some((m) => m.sent_at)} title={mine.length ? "Outreach for this role" : "No outreach for this role yet"}>
        {mine.map((m) => (
          <Link key={m.id} href={`/outreach/${m.id}`} className="flex items-center gap-2 hover:text-foreground">
            {m.contact_name} <StatusBadge value={m.status} />
          </Link>
        ))}
      </Step>
    </ul>
  );
}

function CompanyBrief({ id }: { id: string }) {
  const q = useQuery({ queryKey: ["fit", id], queryFn: () => getCompanyFit(id) });
  if (q.error) return <p className="text-xs text-muted-foreground">No company data stored.</p>;
  if (!q.data) return <Skeleton className="h-16" />;
  const f = q.data;
  return (
    <div className="space-y-2.5 text-[13px]">
      <div className="flex items-center justify-between"><span className="text-muted-foreground">Company fit</span><span className="flex items-center gap-2"><Pips value={f.fit} max={4} /> {f.fit} of 4</span></div>
      <div className="flex items-center justify-between"><span className="text-muted-foreground">Reach</span><span className="flex items-center gap-2" title={f.reach_label}><Pips value={f.reach} max={4} /> {f.reach} of 4</span></div>
      <div className="flex items-center justify-between"><span className="text-muted-foreground">Next move</span><Pill tone={ZONE[f.zone]?.tone ?? "neutral"} title={ZONE[f.zone]?.hint}>{ZONE[f.zone]?.label ?? f.zone}</Pill></div>
      {f.signals.filter((s) => s.note && s.key !== "skill_overlap").map((s) => <p key={s.key} className="text-xs text-muted-foreground">{cap(s.note!)}</p>)}
      <Link href={`/companies/${encodeURIComponent(id)}`} className="inline-flex items-center gap-1 text-xs text-signal hover:underline">Company page <ArrowUpRight aria-hidden className="size-3" /></Link>
    </div>
  );
}

export function JobView({ id, pane, onClose }: { id: number; pane?: boolean; onClose?: () => void }) {
  const q = useQuery({ queryKey: ["opportunity", String(id)], queryFn: () => getOpportunity(id) });
  const projects = useQuery({ queryKey: ["projects"], queryFn: listProjects, staleTime: 300_000 });
  const move = useMoveRole();
  if (q.error) return <div className="p-5"><Notice tone="danger" title="This job could not be loaded">{(q.error as Error).message}</Notice></div>;
  const o = q.data;
  if (!o)
    return (
      <div className="space-y-5 p-5" aria-busy>
        <div className="flex gap-3"><Skeleton className="size-11" /><div className="flex-1 space-y-2"><Skeleton className="h-5 w-2/3" /><Skeleton className="h-4 w-1/3" /></div></div>
        <Skeleton className="h-16" />
        <Skeleton className="h-48" />
      </div>
    );
  const ex = (o.extraction?.output ?? {}) as Record<string, unknown>;
  const groups = Array.isArray(ex.skill_groups_one_of) ? (ex.skill_groups_one_of as { quote: string; options: string[] }[]) : [];
  const where = places(o.location);
  const byProject = new Map<string, { skills: Set<string>; claims: string[] }>();
  for (const c of o.top_claims) {
    const k = c.project ?? "";
    const e = byProject.get(k) ?? { skills: new Set<string>(), claims: [] };
    c.skills.forEach((s) => e.skills.add(s));
    e.claims.push(c.claim_id);
    byProject.set(k, e);
  }
  const Title = pane ? "h2" : "h1";
  const deadline = findDeadline(o.jd_text);
  const extra: [string, string[]][] = [
    ["Preferred", strings(ex.skills_preferred)], ["Mentioned, never counted as missing", strings(ex.skills_mentioned)],
    ["Graduation years", strings((ex.graduation_years as number[] | undefined)?.map(String))], ["Degree", strings(ex.degree_requirements)],
    ["Work authorisation", strings(ex.work_authorization)], ["Export control", strings(ex.export_control)], ["Locations", strings(ex.locations)],
  ];
  return (
    <article className="@container">
      <header className={cn("relative overflow-hidden bg-[image:var(--sky)] px-6 pt-6 pb-6", !pane && "@3xl:rounded-[20px] @3xl:px-8 @3xl:pt-8")}>
        <div className="flex items-start gap-3">
          <CompanyIcon key={o.company_id} id={o.company_id} name={o.company_name} size="row" />
          <p className="min-w-0 flex-1 text-[13px] leading-snug text-muted-foreground">
            {o.company_id ? <Link href={`/companies/${encodeURIComponent(o.company_id)}`} className="font-medium text-foreground underline-offset-4 hover:underline">{o.company_name}</Link> : <span className="font-medium text-foreground">{o.company_name}</span>}
            <span className="block" title={o.location}>{where.slice(0, 2).join("; ")}{where.length > 2 && ` and ${where.length - 2} more`}</span>
          </p>
          {pane && (
            <div className="-mt-1 -mr-2 flex">
              <Button asChild variant="ghost" size="icon-sm" className="text-muted-foreground"><Link href={`/opportunities/${o.id}`} aria-label="Open as a page" title="Open as a page"><Maximize2 /></Link></Button>
              {onClose && <Button variant="ghost" size="icon-sm" className="text-muted-foreground" aria-label="Close" title="Close (Esc)" onClick={onClose}><X /></Button>}
            </div>
          )}
        </div>
        <Title className="display mt-5 max-w-[24ch] text-[2rem] leading-[1.04] text-balance @2xl:text-[2.5rem]">{o.title}</Title>
        <div className="mt-6 flex flex-wrap items-center gap-2">
          {o.status === "SHORTLISTED" ? (
            <span className="inline-flex h-8 items-center gap-1.5 rounded-md bg-accent px-3 text-[13px] font-medium"><m.span initial={{ scale: 0.5, rotate: -25 }} animate={{ scale: 1, rotate: 0 }} transition={{ duration: 0.32 }}><Star aria-hidden className="size-4 fill-signal text-signal" /></m.span> Shortlisted</span>
          ) : (
            <Button disabled={o.status === "CLOSED" || move.isPending} onClick={() => move.mutate({ id: o.id, status: "SHORTLISTED", title: o.title })}><Star /> Shortlist</Button>
          )}
          {o.status !== "SKIPPED" && o.status !== "CLOSED" && <Button variant="outline" disabled={move.isPending} onClick={() => move.mutate({ id: o.id, status: "SKIPPED", title: o.title })}>Skip</Button>}
          <PrepareButton o={o} />
          {(o.status === "SKIPPED" || o.status === "CLOSED") && <Badge value={o.status} />}
          {o.url && <Button asChild variant="ghost" className="ml-auto"><a href={o.url} target="_blank" rel="noreferrer">Open posting <ArrowUpRight /></a></Button>}
        </div>
      </header>

      <div className={cn("px-6 py-6", !pane && "@3xl:px-8")}>
        <div className="mb-7 grid gap-x-8 gap-y-6 @2xl:grid-cols-[auto_minmax(0,1fr)]">
          <div><p className="text-xs text-muted-foreground">Match</p><Score value={o.score} className="mt-1 block text-[4.25rem]" /></div>
          <div className="self-end"><Makeup o={o} /></div>
        </div>
        <dl className="mb-8 grid grid-cols-2 gap-x-6 gap-y-5 @2xl:grid-cols-4">
          <Answer q="Can you take it?" a={o.verdict ? TAKE[o.decision.eligibility][0] : "Not checked"} tone={o.verdict ? TAKE[o.decision.eligibility][1] : undefined}>
            {o.reasons.length > 0 && (() => { const left = o.reasons.filter((r) => r.verdict !== "ELIGIBLE").length; return left ? `${left} of ${o.reasons.length} rules failed or unclear` : `All ${o.reasons.length} rules pass`; })()}
          </Answer>
          <Answer q="When does it close?" a={!deadline ? "Not stated" : deadline.date ? fmtDate(deadline.date) : /rolling/i.test(deadline.quote) ? "Rolling" : "See posting"} tone={deadline?.date ? "text-signal" : !deadline ? "text-faint" : undefined}>
            {deadline ? `“${deadline.quote}”` : "No deadline found in the text"}
          </Answer>
          <Answer q="Remote or office?" a={typeof ex.work_mode === "string" && ex.work_mode && ex.work_mode !== "unknown" ? cap(ex.work_mode) : "Not stated"} tone={!ex.work_mode || ex.work_mode === "unknown" ? "text-faint" : undefined}>{ex.duration_text ? String(ex.duration_text) : "No duration given"}</Answer>
          <Answer q="How old is it?" a={<time dateTime={o.first_seen_at} title={fmtDate(o.first_seen_at)}>{relDate(o.first_seen_at).replace(" d ago", " days")}</time>}>Last checked {relDate(o.last_seen_at)}</Answer>
        </dl>

        <div className="grid gap-x-10 @4xl:grid-cols-[minmax(0,1fr)_18rem]">
          <div className="min-w-0">
            <Block title="Why this decision" aside={o.rules_version ? `rules ${o.rules_version}` : undefined}>
              <div className="rounded-xl border"><DecisionView decision={o.decision} /></div>
            </Block>
            <Block title="What they ask for">
              {!o.extraction ? (
                <p className="text-[13px] text-muted-foreground">The posting has not been read yet. The next daily run extracts its requirements.</p>
              ) : (
                <div className="space-y-4">
                  <div className="grid gap-4 @md:grid-cols-2">
                    <Skills label="You match" items={o.matched} have />
                    <Skills label="Not in your confirmed claims" items={o.missing} have={false} />
                  </div>
                  {!o.matched.length && !o.missing.length && <p className="text-[13px] text-muted-foreground">It names no required skills.</p>}
                  {(groups.length > 0 || extra.some(([, v]) => v.length)) && (
                    <details className="group text-[13px]">
                      <summary className="cursor-pointer text-xs text-muted-foreground hover:text-foreground">Everything extracted from the posting</summary>
                      <div className="mt-3 grid gap-4 @md:grid-cols-2">
                        <Skills label="Required" items={strings(ex.skills_required)} />
                        {groups.length > 0 && <Skills label="Any one of" items={groups.map((g) => `${g.options.join(" / ")} (“${g.quote}”)`)} />}
                        {extra.map(([label, v]) => <Skills key={label} label={label} items={v} />)}
                      </div>
                      <p className="mt-3 text-xs text-faint">Read by {o.extraction.backend}{o.extraction.provisional ? ", provisional" : ""}, {o.extraction.prompt_version}</p>
                    </details>
                  )}
                </div>
              )}
            </Block>
            <div className="@4xl:hidden"><Aside o={o} byProject={byProject} names={projects.data} /></div>
            <Block title="Job description" aside="as published"><Posting text={o.jd_text} /></Block>
            <Block title="Where it came from">
              <ul className="space-y-2 text-[13px]">
                {o.source_rows.map((s) => (
                  <li key={`${s.source}-${s.external_id}`} className="flex flex-wrap items-baseline gap-x-3">
                    <span>{cap(s.source)}</span><span className="font-mono text-xs break-all text-muted-foreground">{s.external_id}</span>
                    <span className="ml-auto text-xs text-muted-foreground">checked {relDate(s.fetched_at)}</span>
                    {s.url && <a href={s.url} target="_blank" rel="noreferrer" className="w-full truncate text-xs text-muted-foreground underline decoration-border underline-offset-2 hover:text-foreground">{s.url}</a>}
                  </li>
                ))}
              </ul>
            </Block>
          </div>
          <aside className="hidden min-w-0 @4xl:block"><Aside o={o} byProject={byProject} names={projects.data} /></aside>
        </div>
      </div>
    </article>
  );
}

function Aside({ o, byProject, names }: {
  o: OpportunityDetail; byProject: Map<string, { skills: Set<string>; claims: string[] }>; names?: { id: string; name: string }[];
}) {
  return (
    <>
      <Block title="Application"><Preparation o={o} /></Block>
      {byProject.size > 0 && (
        <Block title="Work that backs it">
          {o.explanation && <p className="mb-3 text-xs text-muted-foreground">{o.explanation}</p>}
          <ul className="space-y-3">
            {[...byProject].map(([pid, e]) => (
              <li key={pid} className="text-[13px]">
                <Link href={pid ? `/profile#project-${encodeURIComponent(pid)}` : "/profile"} className="font-medium underline-offset-4 hover:underline">{pid ? (names?.find((p) => p.id === pid)?.name ?? pid) : "Profile"}</Link>
                <p className="text-xs text-muted-foreground" title={e.claims.join(", ")}>{[...e.skills].join(", ")}. {e.claims.length} confirmed claim{e.claims.length === 1 ? "" : "s"}.</p>
              </li>
            ))}
          </ul>
        </Block>
      )}
      {o.company_id && <Block title="The company"><CompanyBrief id={o.company_id} /></Block>}
      <Block title="Your judgement"><LabelBar o={o} /></Block>
    </>
  );
}
