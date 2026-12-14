"use client";
// One company: a header with the key facts, a line of numbers, then three tabs.
// Overview = what you act on (contact history, contacts, open roles); Hiring signal = why it
// scored as it did (signals, size and stage); Sources = the pages and job boards behind it.
// The tab is kept in the URL hash (#signal, #sources) so a link can open it directly.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useEffect, useState } from "react";
import { toast } from "sonner";
import { Building2, Check, ExternalLink, Mail, MessageSquareReply, Users, X } from "lucide-react";
import {
  companyTimeline,
  decideCompanyPages,
  decideCompanyProfile,
  getCompany,
  getCompanyFit,
  listContacts,
} from "@/lib/api";
import { Badge, Bar, Count, Empty, LoadError, Page, Pill, Section, fmtDate, fmtTime } from "@/components/ui";
import { CompanyTimeline, LogManualButton } from "@/components/inbox";
import { FitAndReach } from "@/components/fit";
import { SnoozeButton } from "@/components/snooze";
import { CompanyIcon } from "@/components/company-icon";
import { CompanyContacts } from "@/components/contacts";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

const SENT = ["SENT", "REPLIED", "BOUNCED", "NEEDS_MANUAL_CHECK"];
const TABS = ["overview", "signal", "sources"] as const;
type Tab = (typeof TABS)[number];

// One line of numbers across everything we know about the company: who, what went out, replies.
function Summary({ id, openInterns }: { id: string; openInterns: number }) {
  const tl = useQuery({ queryKey: ["timeline", id], queryFn: () => companyTimeline(id) });
  const ct = useQuery({ queryKey: ["contacts", "company", id], queryFn: () => listContacts(id) });
  const items = tl.data ?? [];
  const people = ct.data ?? [];
  const sent = items.filter((i) => (i.source === "manual" ? true : SENT.includes(i.status ?? ""))).length;
  const replies = items.filter((i) => i.status === "REPLIED" || (i.outcome && i.outcome !== "no_reply")).length;
  const last = items[0]?.at;
  const stats = [
    { icon: Users, label: "Contacts", value: people.length, sub: `${people.filter((c) => c.sendable).length} with an address` },
    { icon: Mail, label: "Contacted", value: sent, sub: "emails, DMs and logged" },
    { icon: MessageSquareReply, label: "Replies", value: replies, sub: last ? `last contact ${fmtDate(String(last))}` : "no contact yet" },
    { icon: Building2, label: "Open intern roles", value: openInterns, sub: "relevant postings" },
  ];
  if (tl.isLoading || ct.isLoading) return <Skeleton className="h-[86px] rounded-lg" />;
  return (
    <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border bg-border shadow-panel lg:grid-cols-4">
      {stats.map((s) => (
        <div key={s.label} className="min-w-0 bg-card px-4 py-3.5">
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <s.icon aria-hidden className="size-3.5" /> {s.label}
          </p>
          <p className="mt-1.5 text-2xl font-semibold tracking-tight tabular-nums">{s.value}</p>
          <p className="truncate text-xs text-muted-foreground">{s.sub}</p>
        </div>
      ))}
    </div>
  );
}

const SIGNALS = ["ft_roles_india", "india_presence", "intern_history", "skill_overlap"];

function Initial({ id, name }: { id: string; name: string }) {
  const f = useQuery({ queryKey: ["fit", id], queryFn: () => getCompanyFit(id) });
  return <CompanyIcon id={id} name={name} icon={f.data?.icon} />;
}

export default function CompanyDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["company", id], queryFn: () => getCompany(id) });
  const [open, setOpen] = useState<number | null>(null);
  const [tab, setTab] = useState<Tab>("overview");
  // Read the tab from the URL hash after mount (the server render always starts on Overview).
  useEffect(() => {
    const h = window.location.hash.slice(1) as Tab;
    if (TABS.includes(h)) setTab(h); // eslint-disable-line react-hooks/set-state-in-effect
  }, []);
  const choose = (v: string) => {
    setTab(v as Tab);
    history.replaceState(null, "", v === "overview" ? window.location.pathname : `#${v}`);
  };
  const decide = useMutation({
    mutationFn: ({ status, url }: { status: "approved" | "rejected"; url?: string }) => decideCompanyPages(id, status, url),
    onSuccess: (r, v) => {
      toast.success(`${r.length} page(s) ${v.status}`);
      qc.invalidateQueries({ queryKey: ["company", id] });
      qc.invalidateQueries({ queryKey: ["companies"] });
    },
  });
  const decideProfile = useMutation({
    mutationFn: (status: "approved" | "rejected") => decideCompanyProfile(id, status),
    onSuccess: (_, status) => {
      toast.success(`Size and stage ${status}`);
      qc.invalidateQueries({ queryKey: ["company", id] });
      qc.invalidateQueries({ queryKey: ["companies"] });
    },
  });
  if (q.error) return <LoadError error={q.error} />;
  const c = q.data;
  if (!c)
    return (
      <Page>
        <Skeleton className="h-11 w-72" />
        <Skeleton className="h-[86px] rounded-lg" />
        <Skeleton className="h-64 rounded-lg" />
      </Page>
    );
  const proposedPages = c.pages.filter((p) => p.status === "proposed").length;

  return (
    <Page>
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="flex min-w-0 items-start gap-3.5">
          <Initial id={id} name={c.name} />
          <div className="min-w-0">
            <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{c.name}</h1>
            <div className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-1 text-sm text-muted-foreground">
              <Badge value={c.flag} />
              <span>mode {c.mode}</span>
              {c.ats && <span>· board {c.ats}</span>}
              {c.careers_url && (
                <a
                  href={c.careers_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 underline decoration-border underline-offset-2 hover:text-foreground"
                >
                  careers page <ExternalLink aria-hidden className="size-3" />
                </a>
              )}
              {c.computed_at && <span>· scored {fmtDate(c.computed_at)}</span>}
            </div>
            {c.notes && <p className="mt-1.5 max-w-[70ch] text-sm text-muted-foreground">{c.notes}</p>}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <SnoozeButton id={id} name={c.name} />
          <LogManualButton company={c.name} />
        </div>
      </header>

      <Summary id={id} openInterns={c.open_relevant_interns} />

      <Tabs value={tab} onValueChange={choose} className="gap-6">
        <TabsList variant="line" className="w-full justify-start gap-4 border-b px-0 pb-px">
          <TabsTrigger value="overview" className="flex-none px-0.5 after:bg-primary">
            Overview
          </TabsTrigger>
          <TabsTrigger value="signal" className="flex-none px-0.5 after:bg-primary">
            Hiring signal
            {c.score != null && <span className="text-xs font-normal text-muted-foreground tabular-nums">{c.score}</span>}
          </TabsTrigger>
          <TabsTrigger value="sources" className="flex-none px-0.5 after:bg-primary">
            Sources
            {proposedPages > 0 && <Pill tone="info">{proposedPages} to review</Pill>}
          </TabsTrigger>
        </TabsList>

        <TabsContent value="overview" className="space-y-8">
          <FitAndReach id={id} />
          <div className="grid gap-8 lg:grid-cols-2">
            <Section title="Contact history">
              <CompanyTimeline id={id} name={c.name} />
            </Section>
            <Section title="Contacts">
              <CompanyContacts id={id} name={c.name} />
            </Section>
          </div>
          <Section flush title={<>Open roles <Count n={c.opportunities.length} /></>}>
            {c.opportunities.length === 0 ? (
              <p className="px-4 py-3 text-sm text-muted-foreground">No postings found on its board.</p>
            ) : (
              <ul className="divide-y text-sm">
                {c.opportunities.map((o) => (
                  <li key={o.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5">
                    <Link href={`/opportunities/${o.id}`} className="min-w-0 font-medium hover:underline">
                      {o.title}
                    </Link>
                    <span className="text-muted-foreground">{o.location}</span>
                    <span className="ml-auto flex gap-1.5">
                      <Badge value={o.verdict} /> <Badge value={o.status} />
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Section>
        </TabsContent>

        <TabsContent value="signal" className="space-y-8">
          <Section
            flush
            title="Hiring signal"
            action={
              <span className="text-xs text-muted-foreground">
                score {c.score ?? "—"} · eligibility {c.eligibility ?? "—"} · {c.open_relevant_interns} open intern posting(s)
              </span>
            }
          >
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] text-sm">
                <thead>
                  <tr className="border-b text-left text-xs text-muted-foreground">
                    <th className="py-2.5 pr-3 pl-4 font-medium">Signal</th>
                    <th className="px-3 py-2.5 font-medium">Strength</th>
                    <th className="px-3 py-2.5 text-right font-medium">Value</th>
                    <th className="px-3 py-2.5 text-right font-medium">Share</th>
                    <th className="py-2.5 pr-4 pl-3 font-medium">Note</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {SIGNALS.map((k) => {
                    const s = c.signals[k];
                    return (
                      <tr key={k}>
                        <td className="py-2.5 pr-3 pl-4 capitalize">{k.replaceAll("_", " ")}</td>
                        <td className="px-3 py-2.5">
                          {s ? <Bar value={s.value} /> : <span className="text-xs text-muted-foreground/70">no data</span>}
                        </td>
                        <td className="px-3 py-2.5 text-right">{s ? s.value.toFixed(2) : ""}</td>
                        <td className="px-3 py-2.5 text-right">{s?.share != null ? `${Math.round(s.share * 100)}%` : ""}</td>
                        <td className="py-2.5 pr-4 pl-3 text-muted-foreground">{s?.note}</td>
                      </tr>
                    );
                  })}
                  <tr>
                    <td className="py-2.5 pr-3 pl-4">Size / stage points</td>
                    <td className="px-3 py-2.5" colSpan={3}>
                      {c.size_stage ? (
                        <span className="tabular-nums">{`${c.size_stage.value > 0 ? "+" : ""}${c.size_stage.value}`}</span>
                      ) : (
                        <span className="text-xs text-muted-foreground/70">no approved data</span>
                      )}
                    </td>
                    <td className="py-2.5 pr-4 pl-3 text-muted-foreground">{c.size_stage?.note ?? "added after the weighted score"}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            {c.signals.skill_overlap?.found && (
              <p className="border-t px-4 py-2.5 text-xs text-muted-foreground">
                Skills seen in its India FT JDs and approved pages: {c.signals.skill_overlap.found.join(", ")}
              </p>
            )}
          </Section>

          <Section title="Size and stage">
            {(c.size || c.stage) && (
              <p className="text-sm">
                Your values (companies.yaml, these win): size {c.size ?? "—"} · stage {c.stage ?? "—"}
              </p>
            )}
            {!c.profile && <p className="text-sm text-muted-foreground">No proposal.</p>}
            {c.profile && (
              <div className="space-y-2 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge value={c.profile.status} />
                  <span>
                    employees {c.profile.employees?.toLocaleString() ?? "—"} · stage {c.profile.stage ?? "—"}
                  </span>
                  {c.profile.status === "proposed" && (
                    <span className="ml-auto flex gap-1.5">
                      <Button size="xs" variant="outline" onClick={() => decideProfile.mutate("approved")}>
                        <Check /> Approve
                      </Button>
                      <Button size="xs" variant="ghost" onClick={() => decideProfile.mutate("rejected")}>
                        <X /> Reject
                      </Button>
                    </span>
                  )}
                  {decideProfile.error && <span className="text-destructive">{(decideProfile.error as Error).message}</span>}
                </div>
                {[
                  [c.profile.employees_url, c.profile.employees_quote],
                  [c.profile.stage_url, c.profile.stage_quote],
                ]
                  .filter(([u]) => u)
                  .map(([u, quote]) => (
                    <blockquote key={u} className="border-l-2 pl-3 text-muted-foreground">
                      “{quote}” —{" "}
                      <a href={u ?? undefined} target="_blank" rel="noreferrer" className="break-all underline underline-offset-2">
                        {u}
                      </a>
                    </blockquote>
                  ))}
              </div>
            )}
          </Section>
        </TabsContent>

        <TabsContent value="sources" className="space-y-8">
          <Section
            flush
            title={<>Public pages <Count n={c.pages.length} /></>}
            action={
              proposedPages > 0 && (
                <Button size="sm" variant="outline" onClick={() => decide.mutate({ status: "approved" })}>
                  <Check /> Approve all proposed ({proposedPages})
                </Button>
              )
            }
          >
            <p className="border-b px-4 py-2.5 text-xs text-muted-foreground">
              Pages are stored verbatim so emails can quote them exactly. Only approved pages are used.
            </p>
            {decide.error && <p className="px-4 pt-3 text-sm text-destructive">{(decide.error as Error).message}</p>}
            {c.pages.length === 0 ? (
              <p className="px-4 py-3 text-sm text-muted-foreground">No pages stored.</p>
            ) : (
              <ul className="divide-y text-sm">
                {c.pages.map((p) => (
                  <li key={p.id} className="px-4 py-3">
                    <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1.5">
                      <Badge value={p.status} />
                      <span className="text-xs text-muted-foreground">{p.kind}</span>
                      <a href={p.url} target="_blank" rel="noreferrer" className="min-w-0 break-all font-medium hover:underline">
                        {p.title || p.url}
                      </a>
                      <span className="text-xs text-muted-foreground">
                        HTTP {p.http_status} · {p.text.length.toLocaleString()} chars · {fmtDate(p.fetched_at)}
                      </span>
                      <span className="ml-auto flex gap-1.5">
                        <Button size="xs" variant="ghost" aria-expanded={open === p.id} onClick={() => setOpen(open === p.id ? null : p.id)}>
                          {open === p.id ? "Hide text" : "Show text"}
                        </Button>
                        {p.status !== "approved" && (
                          <Button size="xs" variant="outline" onClick={() => decide.mutate({ status: "approved", url: p.url })}>
                            <Check /> Approve
                          </Button>
                        )}
                        {p.status !== "rejected" && (
                          <Button size="xs" variant="ghost" onClick={() => decide.mutate({ status: "rejected", url: p.url })}>
                            <X /> Reject
                          </Button>
                        )}
                      </span>
                    </div>
                    {open === p.id && (
                      <pre className="mt-3 max-h-80 overflow-auto rounded-md bg-subtle p-3 text-xs whitespace-pre-wrap text-foreground/80">
                        {p.text}
                      </pre>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </Section>

          <Section flush title={<>Job board checks <Count n={c.board_fetches.length} /></>}>
            {c.board_fetches.length === 0 ? (
              <div className="p-4">
                <Empty title="No job board">This company is contacted speculatively only.</Empty>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[640px] text-sm">
                  <thead>
                    <tr className="border-b text-left text-xs text-muted-foreground">
                      <th className="py-2.5 pr-3 pl-4 font-medium">Fetched</th>
                      <th className="px-3 py-2.5 font-medium">Status</th>
                      <th className="px-3 py-2.5 text-right font-medium">Jobs</th>
                      <th className="px-3 py-2.5 text-right font-medium">In India</th>
                      <th className="px-3 py-2.5 text-right font-medium">Relevant FT India</th>
                      <th className="py-2.5 pr-4 pl-3 font-medium">Intern postings (any location)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {c.board_fetches.map((f, i) => (
                      <tr key={i} className="align-top">
                        <td className="py-2.5 pr-3 pl-4 whitespace-nowrap">{fmtTime(f.fetched_at)}</td>
                        <td className="px-3 py-2.5">
                          {f.status}
                          {f.error && <span className="text-destructive"> ({f.error})</span>}
                        </td>
                        <td className="px-3 py-2.5 text-right">{f.job_count}</td>
                        <td className="px-3 py-2.5 text-right">{f.india ?? "—"}</td>
                        <td className="px-3 py-2.5 text-right">{f.relevant_ft_india ?? "—"}</td>
                        <td className="py-2.5 pr-4 pl-3 text-xs text-muted-foreground">
                          {f.interns.map((x) => `${x.title} — ${x.location} [${x.family}]`).join("; ") || "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Section>
        </TabsContent>
      </Tabs>
    </Page>
  );
}
