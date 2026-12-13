"use client";
// Outreach (pipeline): filter chips (Waiting for you · Approved · Sent · Replied · All), search
// over company / person / email / subject, and the full list. Counts by kind sit below.
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Inbox, Search } from "lucide-react";

import { getPipeline, type OutreachRow } from "@/lib/api";
import { Empty, LoadError, PageHeader, Section, fmtDate } from "@/components/ui";
import { StatusBadge } from "@/components/outreach";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

const ORDER = ["QUEUED", "AWAITING_AI", "READY", "DRAFTED", "APPROVED", "NEEDS_HUMAN_EDIT", "SENDING",
  "NEEDS_MANUAL_CHECK", "SENT", "REPLIED", "BOUNCED", "CANCELLED"];

const FILTERS: { key: string; label: string; match: (s: string) => boolean }[] = [
  { key: "waiting", label: "Waiting for you", match: (s) => s === "DRAFTED" || s === "NEEDS_HUMAN_EDIT" || s === "NEEDS_MANUAL_CHECK" },
  { key: "approved", label: "Approved", match: (s) => s === "APPROVED" || s === "SENDING" },
  { key: "sent", label: "Sent", match: (s) => s === "SENT" },
  { key: "replied", label: "Replied", match: (s) => s === "REPLIED" },
  { key: "all", label: "All", match: () => true },
];

const hay = (r: OutreachRow) =>
  [r.company_name, r.contact_name, r.contact_email, r.role_title, r.subject, r.kind, String(r.id)]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();

export default function PipelinePage() {
  const q = useQuery({ queryKey: ["pipeline"], queryFn: getPipeline });
  const [filter, setFilter] = useState("all");
  const [text, setText] = useState("");
  if (q.error) return <LoadError error={q.error} />;
  if (!q.data)
    return (
      <main className="mx-auto w-full max-w-6xl space-y-6 p-4 sm:p-6 lg:p-8">
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-10 w-full rounded-lg" />
        <Skeleton className="h-96 w-full rounded-xl" />
      </main>
    );
  const p = q.data;
  const statuses = ORDER.filter((s) => p.counts[s]);
  const kinds = Object.keys(p.by_kind);
  const f = FILTERS.find((x) => x.key === filter)!;
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = p.rows.filter((r) => f.match(r.status) && words.every((w) => hay(r).includes(w)));
  return (
    <main className="mx-auto w-full max-w-6xl space-y-6 p-4 sm:p-6 lg:p-8">
      <PageHeader title="Outreach" sub={`${p.rows.length} emails and DMs`} />

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Filter by status">
          {FILTERS.map((x) => {
            const n = p.rows.filter((r) => x.match(r.status)).length;
            const on = filter === x.key;
            return (
              <button
                key={x.key}
                role="tab"
                aria-selected={on}
                onClick={() => setFilter(x.key)}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-sm transition-colors",
                  on ? "border-primary bg-primary text-primary-foreground" : "bg-card text-muted-foreground hover:text-foreground",
                )}
              >
                {x.label}
                <span className={cn("rounded-full px-1.5 text-xs tabular-nums", on ? "bg-primary-foreground/20" : "bg-muted")}>{n}</span>
              </button>
            );
          })}
        </div>
        <div className="relative sm:ml-auto sm:w-72">
          <Search className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Search company, person, email…"
            className="pl-8"
            aria-label="Search outreach"
          />
        </div>
      </div>

      <Section title={`${f.label} (${rows.length})`}>
        {rows.length === 0 ? (
          <Empty icon={<Inbox className="size-6" />} title={words.length ? "No match" : "Nothing here"}>
            {words.length ? "Try fewer words, or another filter." : "Emails show up here as they move through the pipeline."}
          </Empty>
        ) : (
          <div className="-mx-2 overflow-x-auto">
            <table className="w-full min-w-[640px] text-sm">
              <thead>
                <tr className="text-left text-xs text-muted-foreground">
                  <th className="px-2 py-2 font-medium">#</th>
                  <th className="px-2 py-2 font-medium">Status</th>
                  <th className="px-2 py-2 font-medium">Company / role</th>
                  <th className="px-2 py-2 font-medium">To</th>
                  <th className="px-2 py-2 font-medium">Kind</th>
                  <th className="px-2 py-2 font-medium">Sent</th>
                  <th className="px-2 py-2 font-medium">Replied</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className="border-t hover:bg-muted/40">
                    <td className="px-2 py-2 font-mono text-xs text-muted-foreground">
                      <Link href={`/outreach/${r.id}`} className="hover:text-foreground hover:underline">{r.id}</Link>
                    </td>
                    <td className="px-2 py-2"><StatusBadge value={r.status} /></td>
                    <td className="px-2 py-2">
                      <Link href={`/outreach/${r.id}`} className="font-medium hover:underline">{r.company_name}</Link>
                      {r.role_title && <span className="text-muted-foreground"> · {r.role_title}</span>}
                    </td>
                    <td className="px-2 py-2 text-muted-foreground">{r.contact_name}</td>
                    <td className="px-2 py-2 text-xs text-muted-foreground">{r.kind}{r.parent_id ? ` (of ${r.parent_id})` : ""}</td>
                    <td className="px-2 py-2 tabular-nums text-muted-foreground">{r.sent_at ? fmtDate(r.sent_at) : ""}</td>
                    <td className="px-2 py-2 tabular-nums text-muted-foreground">{r.replied_at ? fmtDate(r.replied_at) : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      {kinds.length > 0 && (
        <Section title="By kind">
          <div className="-mx-2 overflow-x-auto">
            <table className="text-sm">
              <thead>
                <tr className="text-left text-xs text-muted-foreground">
                  <th className="px-2 py-1 font-medium">kind</th>
                  {statuses.map((s) => (
                    <th key={s} className="px-2 py-1"><StatusBadge value={s} /></th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {kinds.map((k) => (
                  <tr key={k} className="border-t">
                    <td className="px-2 py-1.5">{k}</td>
                    {statuses.map((s) => (
                      <td key={s} className="px-2 py-1.5 text-center tabular-nums">{p.by_kind[k][s] ?? ""}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>
      )}
    </main>
  );
}
