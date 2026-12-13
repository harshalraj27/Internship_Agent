"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useState } from "react";
import { toast } from "sonner";
import { Building2, ExternalLink, Mail, MessageSquareReply, Users } from "lucide-react";
import {
  companyTimeline,
  decideCompanyPages,
  decideCompanyProfile,
  getCompany,
  listContacts,
} from "@/lib/api";
import { Badge, Bar, LoadError, Section, fmtDate } from "@/components/ui";
import { CompanyTimeline, LogManualButton } from "@/components/inbox";
import { CompanyContacts } from "@/components/contacts";
import { Skeleton } from "@/components/ui/skeleton";

const SENT = ["SENT", "REPLIED", "BOUNCED", "NEEDS_MANUAL_CHECK"];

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
  if (tl.isLoading || ct.isLoading)
    return (
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {stats.map((s) => (
          <Skeleton key={s.label} className="h-20 rounded-xl" />
        ))}
      </div>
    );
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {stats.map((s) => (
        <div key={s.label} className="rounded-xl border bg-card p-3">
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <s.icon className="size-3.5" /> {s.label}
          </p>
          <p className="mt-1 text-2xl font-semibold tabular-nums">{s.value}</p>
          <p className="text-xs text-muted-foreground">{s.sub}</p>
        </div>
      ))}
    </div>
  );
}

const SIGNALS = [
  "ft_roles_india",
  "india_presence",
  "intern_history",
  "skill_overlap",
];

export default function CompanyDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["company", id],
    queryFn: () => getCompany(id),
  });
  const [open, setOpen] = useState<number | null>(null);
  const decide = useMutation({
    mutationFn: ({
      status,
      url,
    }: {
      status: "approved" | "rejected";
      url?: string;
    }) => decideCompanyPages(id, status, url),
    onSuccess: (r, v) => {
      toast.success(`${r.length} page(s) ${v.status}`);
      qc.invalidateQueries({ queryKey: ["company", id] });
      qc.invalidateQueries({ queryKey: ["companies"] });
    },
  });
  const decideProfile = useMutation({
    mutationFn: (status: "approved" | "rejected") =>
      decideCompanyProfile(id, status),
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
      <main className="mx-auto w-full max-w-6xl space-y-4 p-4 sm:p-6">
        <Skeleton className="h-8 w-56" />
        <Skeleton className="h-20 rounded-xl" />
        <Skeleton className="h-64 rounded-xl" />
      </main>
    );

  return (
    <main className="mx-auto w-full max-w-6xl space-y-6 p-4 sm:p-6">
      <div className="space-y-1">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <h1 className="text-2xl font-semibold">{c.name}</h1>
          <LogManualButton company={c.name} />
        </div>
        <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          <Badge value={c.flag} /> <span>mode {c.mode}</span>
          {c.ats && <span>· board {c.ats}</span>}
          {c.careers_url && (
            <a
              href={c.careers_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 underline"
            >
              careers page <ExternalLink className="size-3" />
            </a>
          )}
          {c.computed_at && <span>· computed {fmtDate(c.computed_at)}</span>}
        </div>
        {c.notes && <p className="text-sm text-muted-foreground">{c.notes}</p>}
      </div>

      <Summary id={id} openInterns={c.open_relevant_interns} />

      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="Contact history">
          <CompanyTimeline id={id} name={c.name} />
        </Section>
        <Section title="Contacts">
          <CompanyContacts id={id} name={c.name} />
        </Section>
      </div>

      <Section title="Opportunities">
        <ul className="text-sm">
          {c.opportunities.map((o) => (
            <li key={o.id} className="flex flex-wrap items-center gap-2 border-t py-1">
              <Badge value={o.verdict} /> <Badge value={o.status} />
              <Link href={`/opportunities/${o.id}`} className="underline">
                {o.title}
              </Link>
              <span className="text-muted-foreground">{o.location}</span>
            </li>
          ))}
        </ul>
        {c.opportunities.length === 0 && (
          <p className="text-sm text-muted-foreground">None.</p>
        )}
      </Section>

      <Section
        title={`Hiring signal: ${c.score ?? "—"} · eligibility ${c.eligibility ?? "—"} · ${c.open_relevant_interns} open relevant intern posting(s)`}
      >
        <div className="overflow-x-auto">
          <table className="w-full min-w-[560px] text-sm">
            <tbody>
              {SIGNALS.map((k) => {
                const s = c.signals[k];
                return (
                  <tr key={k} className="border-t">
                    <td className="py-1 pr-3">{k.replaceAll("_", " ")}</td>
                    <td className="py-1 pr-3">
                      {s ? (
                        <Bar value={s.value} />
                      ) : (
                        <span className="text-xs text-muted-foreground/70">
                          no data
                        </span>
                      )}
                    </td>
                    <td className="py-1 pr-3 tabular-nums">
                      {s ? s.value.toFixed(2) : ""}
                    </td>
                    <td className="py-1 pr-3 tabular-nums">
                      {s?.share != null ? `${Math.round(s.share * 100)}%` : ""}
                    </td>
                    <td className="py-1 text-muted-foreground">{s?.note}</td>
                  </tr>
                );
              })}
              <tr className="border-t">
                <td className="py-1 pr-3">size / stage (points)</td>
                <td className="py-1 pr-3" colSpan={3}>
                  {c.size_stage ? (
                    <span className="tabular-nums">{`${c.size_stage.value > 0 ? "+" : ""}${c.size_stage.value}`}</span>
                  ) : (
                    <span className="text-xs text-muted-foreground/70">
                      no approved data
                    </span>
                  )}
                </td>
                <td className="py-1 text-muted-foreground">
                  {c.size_stage?.note ?? "added after the weighted score"}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        {c.signals.skill_overlap?.found && (
          <p className="text-xs text-muted-foreground">
            Skills seen in its India FT JDs and approved pages:{" "}
            {c.signals.skill_overlap.found.join(", ")}
          </p>
        )}
      </Section>

      <Section title="Size and stage">
        {(c.size || c.stage) && (
          <p className="text-sm">
            Owner values (companies.yaml, these win): size {c.size ?? "—"} ·
            stage {c.stage ?? "—"}
          </p>
        )}
        {!c.profile && (
          <p className="text-sm text-muted-foreground">No proposal.</p>
        )}
        {c.profile && (
          <div className="space-y-1 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <Badge value={c.profile.status} />
              <span>
                employees {c.profile.employees?.toLocaleString() ?? "—"} · stage{" "}
                {c.profile.stage ?? "—"}
              </span>
              {c.profile.status === "proposed" && (
                <>
                  <button
                    className="rounded border px-2 text-xs"
                    onClick={() => decideProfile.mutate("approved")}
                  >
                    approve
                  </button>
                  <button
                    className="rounded border px-2 text-xs"
                    onClick={() => decideProfile.mutate("rejected")}
                  >
                    reject
                  </button>
                </>
              )}
              {decideProfile.error && (
                <span className="text-destructive">
                  {(decideProfile.error as Error).message}
                </span>
              )}
            </div>
            {[
              [c.profile.employees_url, c.profile.employees_quote],
              [c.profile.stage_url, c.profile.stage_quote],
            ]
              .filter(([u]) => u)
              .map(([u, quote]) => (
                <blockquote
                  key={u}
                  className="border-l-2 pl-2 text-muted-foreground"
                >
                  “{quote}” —{" "}
                  <a
                    href={u ?? undefined}
                    target="_blank"
                    rel="noreferrer"
                    className="underline"
                  >
                    {u}
                  </a>
                </blockquote>
              ))}
          </div>
        )}
      </Section>

      <Section title="Public pages">
        <p className="text-sm text-muted-foreground">
          Pages are stored verbatim so Phase 3 can quote them exactly. Only
          approved pages are used.
        </p>
        {c.pages.some((p) => p.status === "proposed") && (
          <button
            className="rounded border px-2 py-0.5 text-sm"
            onClick={() => decide.mutate({ status: "approved" })}
          >
            Approve all proposed
          </button>
        )}
        {decide.error && (
          <p className="text-sm text-destructive">
            {(decide.error as Error).message}
          </p>
        )}
        <ul className="space-y-2 text-sm">
          {c.pages.map((p) => (
            <li key={p.id} className="border-t pt-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge value={p.status} />{" "}
                <span className="text-muted-foreground">{p.kind}</span>
                <a
                  href={p.url}
                  target="_blank"
                  rel="noreferrer"
                  className="underline"
                >
                  {p.title || p.url}
                </a>
                <span className="text-xs text-muted-foreground">
                  HTTP {p.http_status} · {p.text.length} chars ·{" "}
                  {fmtDate(p.fetched_at)}
                </span>
                <button
                  className="text-xs underline"
                  onClick={() => setOpen(open === p.id ? null : p.id)}
                >
                  {open === p.id ? "hide text" : "show text"}
                </button>
                {p.status !== "approved" && (
                  <button
                    className="rounded border px-2 text-xs"
                    onClick={() =>
                      decide.mutate({ status: "approved", url: p.url })
                    }
                  >
                    approve
                  </button>
                )}
                {p.status !== "rejected" && (
                  <button
                    className="rounded border px-2 text-xs"
                    onClick={() =>
                      decide.mutate({ status: "rejected", url: p.url })
                    }
                  >
                    reject
                  </button>
                )}
              </div>
              {open === p.id && (
                <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap text-xs text-foreground/80">
                  {p.text}
                </pre>
              )}
            </li>
          ))}
        </ul>
        {c.pages.length === 0 && (
          <p className="text-sm text-muted-foreground">No pages stored.</p>
        )}
      </Section>

      <Section title="Board history">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[560px] text-sm">
            <thead>
              <tr className="text-left text-muted-foreground">
                <th className="py-1 pr-3">Fetched</th>
                <th className="py-1 pr-3">Status</th>
                <th className="py-1 pr-3">Jobs</th>
                <th className="py-1 pr-3">In India</th>
                <th className="py-1 pr-3">Relevant FT India</th>
                <th className="py-1">Intern postings (any location)</th>
              </tr>
            </thead>
            <tbody>
              {c.board_fetches.map((f, i) => (
                <tr key={i} className="border-t align-top">
                  <td className="py-1 pr-3">
                    {new Date(f.fetched_at).toLocaleString()}
                  </td>
                  <td className="py-1 pr-3">
                    {f.status}
                    {f.error && ` (${f.error})`}
                  </td>
                  <td className="py-1 pr-3">{f.job_count}</td>
                  <td className="py-1 pr-3">{f.india ?? "—"}</td>
                  <td className="py-1 pr-3">{f.relevant_ft_india ?? "—"}</td>
                  <td className="py-1 text-xs">
                    {f.interns
                      .map((x) => `${x.title} — ${x.location} [${x.family}]`)
                      .join("; ") || "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {c.board_fetches.length === 0 && (
          <p className="text-sm text-muted-foreground">
            No board (speculative only).
          </p>
        )}
      </Section>
    </main>
  );
}
