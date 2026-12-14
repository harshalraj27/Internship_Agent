"use client";
// Outreach (pipeline): filter tabs (Waiting for you · Approved · Sent · Replied · All), search over
// company / person / email / subject, and the full list. Clicking a row opens the email in a side
// panel; the # link opens its full page. Counts by kind sit below.
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ExternalLink, Inbox, Search } from "lucide-react";

import { getPipeline, type OutreachRow } from "@/lib/api";
import { Count, Empty, LoadError, Page, PageHeader, Section, relDate } from "@/components/ui";
import { ApprovalCard, StatusBadge } from "@/components/outreach";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

const ORDER = ["QUEUED", "AWAITING_AI", "READY", "DRAFTED", "APPROVED", "NEEDS_HUMAN_EDIT", "SENDING",
  "NEEDS_MANUAL_CHECK", "SENT", "REPLIED", "BOUNCED", "CANCELLED"];

const FILTERS: { key: string; label: string; match: (s: string) => boolean }[] = [
  { key: "waiting", label: "Waiting for you", match: (s) => s === "DRAFTED" || s === "NEEDS_HUMAN_EDIT" || s === "NEEDS_MANUAL_CHECK" },
  { key: "approved", label: "Approved", match: (s) => s === "APPROVED" || s === "SENDING" },
  { key: "sent", label: "Sent", match: (s) => s === "SENT" },
  { key: "replied", label: "Replied", match: (s) => s === "REPLIED" },
  { key: "bounced", label: "Bounced", match: (s) => s === "BOUNCED" }, // shown only when there is one
  { key: "all", label: "All", match: () => true },
];

const hay = (r: OutreachRow) =>
  [r.company_name, r.contact_name, r.contact_email, r.role_title, r.subject, r.kind, String(r.id)]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();

function When({ iso }: { iso: string | null | undefined }) {
  if (!iso) return <span className="text-muted-foreground/50">—</span>;
  return (
    <time dateTime={iso} title={new Date(iso).toLocaleString()}>
      {relDate(iso)}
    </time>
  );
}

// Opens the row in the side panel by mouse or keyboard (Enter / Space); the # link still navigates.
function rowProps(r: OutreachRow, open: (id: number) => void) {
  return {
    tabIndex: 0,
    "aria-label": `Open #${r.id}, ${r.company_name}`,
    onClick: (e: React.MouseEvent) => {
      if ((e.target as HTMLElement).closest("a")) return;
      open(r.id);
    },
    onKeyDown: (e: React.KeyboardEvent) => {
      if (e.target !== e.currentTarget) return;
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        open(r.id);
      }
    },
  };
}

export default function PipelinePage() {
  const q = useQuery({ queryKey: ["pipeline"], queryFn: getPipeline });
  const [filter, setFilter] = useState("all");
  const [text, setText] = useState("");
  const [peek, setPeek] = useState<number | null>(null);
  if (q.error) return <LoadError error={q.error} />;
  if (!q.data)
    return (
      <Page>
        <Skeleton className="h-8 w-40" />
        <Skeleton className="h-9 w-full rounded-lg" />
        <Skeleton className="h-96 w-full rounded-lg" />
      </Page>
    );
  const p = q.data;
  const statuses = ORDER.filter((s) => p.counts[s]);
  const kinds = Object.keys(p.by_kind);
  const f = FILTERS.find((x) => x.key === filter)!;
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = p.rows.filter((r) => f.match(r.status) && words.every((w) => hay(r).includes(w)));
  const peekRow = p.rows.find((r) => r.id === peek);
  return (
    <Page>
      <PageHeader title="Outreach" sub={`${p.rows.length} emails and DMs, newest first`} />

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="flex flex-wrap gap-0.5 rounded-lg border bg-card p-0.5 shadow-panel" role="tablist" aria-label="Filter by status">
          {FILTERS.map((x) => {
            const n = p.rows.filter((r) => x.match(r.status)).length;
            const on = filter === x.key;
            if (x.key === "bounced" && n === 0 && !on) return null;
            return (
              <button
                key={x.key}
                role="tab"
                aria-selected={on}
                onClick={() => setFilter(x.key)}
                className={cn(
                  "inline-flex h-7 items-center gap-1.5 rounded-md px-2.5 text-[13px] transition-colors",
                  on ? "bg-accent font-medium text-foreground" : "text-muted-foreground hover:text-foreground",
                )}
              >
                {x.label}
                <span className={cn("text-xs tabular-nums", on ? "text-primary" : "text-muted-foreground/80")}>{n}</span>
              </button>
            );
          })}
        </div>
        <div className="relative sm:ml-auto sm:w-72">
          <Search aria-hidden className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Search company, person, email…"
            className="h-8 pl-8"
            aria-label="Search outreach"
          />
        </div>
      </div>

      <Section flush title={<>{f.label} <Count n={rows.length} /></>}>
        {rows.length === 0 ? (
          <div className="p-4">
            <Empty icon={<Inbox />} title={words.length ? "No match" : "Nothing here"}>
              {words.length ? "Try fewer words, or another filter." : "Emails show up here as they move through the pipeline."}
            </Empty>
          </div>
        ) : (
          <>
            {/* Wide screens: a table whose header stays put while the rows scroll. */}
            <div className="hidden max-h-[calc(100dvh-15rem)] overflow-auto sm:block">
              <table className="w-full text-sm">
                <thead className="sticky top-0 z-10 bg-card">
                  <tr className="text-left text-xs text-muted-foreground shadow-[inset_0_-1px_0_var(--border)]">
                    <th className="py-2.5 pr-3 pl-4 font-medium">Status</th>
                    <th className="px-3 py-2.5 font-medium">Company</th>
                    <th className="px-3 py-2.5 font-medium">To</th>
                    <th className="px-3 py-2.5 font-medium">Kind</th>
                    <th className="px-3 py-2.5 text-right font-medium">Sent</th>
                    <th className="px-3 py-2.5 text-right font-medium">Replied</th>
                    <th className="py-2.5 pr-4 pl-3 text-right font-medium">#</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {rows.map((r) => (
                    <tr
                      key={r.id}
                      {...rowProps(r, setPeek)}
                      className={cn("cursor-pointer transition-colors hover:bg-subtle focus-visible:bg-accent/60", peek === r.id && "bg-accent/60")}
                    >
                      <td className="py-2.5 pr-3 pl-4">
                        <StatusBadge value={r.status} />
                      </td>
                      <td className="max-w-64 px-3 py-2.5">
                        <div className="truncate font-medium">{r.company_name}</div>
                        {r.role_title && <div className="truncate text-xs text-muted-foreground">{r.role_title}</div>}
                      </td>
                      <td className="max-w-56 truncate px-3 py-2.5 text-muted-foreground">{r.contact_name}</td>
                      <td className="px-3 py-2.5 text-xs whitespace-nowrap text-muted-foreground">
                        {r.kind}
                        {r.parent_id ? ` · of #${r.parent_id}` : ""}
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap text-muted-foreground">
                        <When iso={r.sent_at} />
                      </td>
                      <td className="px-3 py-2.5 text-right whitespace-nowrap">
                        {r.replied_at ? <When iso={r.replied_at} /> : <span className="text-muted-foreground/50">—</span>}
                      </td>
                      <td className="py-2.5 pr-4 pl-3 text-right font-mono text-xs text-muted-foreground">
                        <Link href={`/outreach/${r.id}`} className="hover:text-foreground hover:underline">
                          {r.id}
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {/* Phones: one row per email, no sideways scrolling. */}
            <ul className="divide-y sm:hidden">
              {rows.map((r) => (
                <li key={r.id} {...rowProps(r, setPeek)} className="cursor-pointer space-y-1 px-4 py-3 text-sm hover:bg-subtle">
                  <div className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate font-medium">{r.company_name}</span>
                    <StatusBadge value={r.status} />
                  </div>
                  <div className="flex gap-2 text-xs text-muted-foreground">
                    <span className="min-w-0 truncate">{r.contact_name}</span>
                    <span className="ml-auto shrink-0 tabular-nums">
                      {r.replied_at ? <>replied <When iso={r.replied_at} /></> : r.sent_at ? <>sent <When iso={r.sent_at} /></> : `#${r.id}`}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
      </Section>

      {kinds.length > 0 && (
        <Section flush title="By kind">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-left text-xs text-muted-foreground">
                  <th className="py-2.5 pr-3 pl-4 font-medium">Kind</th>
                  {statuses.map((s) => (
                    <th key={s} className="px-3 py-2.5 text-right font-medium whitespace-nowrap">
                      <StatusBadge value={s} />
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y">
                {kinds.map((k) => (
                  <tr key={k}>
                    <td className="py-2 pr-3 pl-4">{k}</td>
                    {statuses.map((s) => (
                      <td key={s} className="px-3 py-2 text-right">
                        {p.by_kind[k][s] ?? <span className="text-muted-foreground/40">·</span>}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>
      )}

      <Sheet open={peek !== null} onOpenChange={(o) => !o && setPeek(null)}>
        <SheetContent side="right" className="w-full gap-0 overflow-y-auto data-[side=right]:w-full data-[side=right]:sm:max-w-2xl">
          <SheetHeader className="border-b px-5 py-4 pr-12">
            <SheetTitle className="flex items-center gap-2">
              {peekRow?.company_name ?? "Email"}
              {peekRow && (
                <Link href={`/outreach/${peekRow.id}`} className="inline-flex items-center gap-1 text-xs font-normal text-muted-foreground hover:text-foreground">
                  #{peekRow.id} <ExternalLink aria-hidden className="size-3" />
                </Link>
              )}
            </SheetTitle>
            <SheetDescription>
              {peekRow ? `${peekRow.contact_name} · ${peekRow.kind}` : ""}
            </SheetDescription>
          </SheetHeader>
          <div className="px-5 py-5">{peek !== null && <ApprovalCard key={peek} id={peek} bare />}</div>
        </SheetContent>
      </Sheet>
    </Page>
  );
}
