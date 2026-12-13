"use client";
// Pipeline: every email by status and kind, plus the full list.
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { getPipeline } from "@/lib/api";
import { LoadError, Section, fmtDate } from "@/components/ui";
import { StatusBadge } from "@/components/outreach";

const ORDER = ["QUEUED", "AWAITING_AI", "READY", "DRAFTED", "NEEDS_HUMAN_EDIT", "SENDING", "NEEDS_MANUAL_CHECK",
  "SENT", "REPLIED", "BOUNCED", "CANCELLED"];

export default function PipelinePage() {
  const q = useQuery({ queryKey: ["pipeline"], queryFn: getPipeline });
  if (q.error) return <LoadError error={q.error} />;
  if (!q.data) return <main className="p-6 text-sm text-muted-foreground">Loading…</main>;
  const p = q.data;
  const statuses = ORDER.filter((s) => p.counts[s]);
  const kinds = Object.keys(p.by_kind);
  return (
    <main className="mx-auto w-full max-w-6xl p-6 space-y-5">
      <h1 className="text-2xl font-semibold">Pipeline</h1>
      <div className="flex flex-wrap gap-3">
        {statuses.length === 0 && <p className="text-sm text-muted-foreground">No outreach yet.</p>}
        {statuses.map((s) => (
          <div key={s} className="rounded-lg border bg-card px-4 py-2 text-center">
            <div className="text-2xl font-semibold">{p.counts[s]}</div>
            <StatusBadge value={s} />
          </div>
        ))}
      </div>
      {kinds.length > 0 && (
        <Section title="By kind">
          <table className="text-sm">
            <thead>
              <tr className="text-left text-muted-foreground">
                <th className="pr-4">kind</th>
                {statuses.map((s) => (
                  <th key={s} className="pr-4 font-normal">{s}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {kinds.map((k) => (
                <tr key={k} className="border-t">
                  <td className="pr-4">{k}</td>
                  {statuses.map((s) => (
                    <td key={s} className="pr-4">{p.by_kind[k][s] ?? ""}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </Section>
      )}
      <Section title={`All emails (${p.rows.length})`}>
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-muted-foreground">
              <th>id</th><th>status</th><th>kind</th><th>to</th><th>company / role</th><th>sent</th><th>replied</th>
            </tr>
          </thead>
          <tbody>
            {p.rows.map((r) => (
              <tr key={r.id} className="border-t">
                <td className="py-1 pr-2">
                  <Link href={`/outreach/${r.id}`} className="underline decoration-border">{r.id}</Link>
                </td>
                <td className="pr-2"><StatusBadge value={r.status} /></td>
                <td className="pr-2">{r.kind}{r.parent_id ? ` (of ${r.parent_id})` : ""}</td>
                <td className="pr-2">{r.contact_name}</td>
                <td className="pr-2">{r.company_name}{r.role_title ? ` · ${r.role_title}` : ""}</td>
                <td className="pr-2">{r.sent_at ? fmtDate(r.sent_at) : ""}</td>
                <td>{r.replied_at ? fmtDate(r.replied_at) : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>
    </main>
  );
}