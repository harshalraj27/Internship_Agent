"use client";
// Today: the main screen. Up to `daily_cap` drafts waiting for your approval, the batch command
// to paste into Claude Code, new replies, follow-ups, and anything that needs you.
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { exportOutreach, getToday, pushDrafts, syncGmail, type ActionOut, type OutreachRow } from "@/lib/api";
import { LoadError, Section, fmtDate } from "@/components/ui";
import { ApprovalCard, StatusBadge } from "@/components/outreach";

function Rows({ rows, empty }: { rows: OutreachRow[]; empty: string }) {
  if (rows.length === 0) return <p className="text-sm text-zinc-500">{empty}</p>;
  return (
    <table className="w-full text-sm">
      <tbody>
        {rows.map((r) => (
          <tr key={r.id} className="border-t">
            <td className="py-1 pr-2">
              <StatusBadge value={r.status} />
            </td>
            <td className="py-1 pr-2 text-xs uppercase text-zinc-500">{r.kind}</td>
            <td className="py-1 pr-2">
              <Link href={`/outreach/${r.id}`} className="underline decoration-zinc-300">
                {r.contact_name} · {r.company_name}
              </Link>
            </td>
            <td className="py-1 text-zinc-500">{r.replied_at ? `replied ${fmtDate(r.replied_at)}` : r.sent_at ? `sent ${fmtDate(r.sent_at)}` : ""}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Action({ label, fn }: { label: string; fn: () => Promise<ActionOut> }) {
  const qc = useQueryClient();
  const m = useMutation({ mutationFn: fn, onSettled: () => qc.invalidateQueries() });
  return (
    <span className="inline-flex items-center gap-2">
      <button className="rounded border px-3 py-1 text-sm disabled:opacity-40" disabled={m.isPending} onClick={() => m.mutate()}>
        {m.isPending ? "…" : label}
      </button>
      {m.data && <span className={`text-sm ${m.data.ok ? "text-green-800" : "text-amber-700"}`}>{m.data.message}</span>}
      {m.error && <span className="text-sm text-red-700">{(m.error as Error).message}</span>}
    </span>
  );
}

export default function TodayPage() {
  const q = useQuery({ queryKey: ["today"], queryFn: getToday });
  if (q.error) return <LoadError error={q.error} />;
  if (!q.data) return <main className="p-6 text-sm text-zinc-500">Loading…</main>;
  const t = q.data;
  const s = t.setup;
  const missing = [
    !s.owner_address && "IA_OWNER_ADDRESS in .env",
    !s.signature && "your signature in data/candidate/outreach.toml",
    !s.gmail_client && "the Desktop OAuth client JSON in data/secrets/gmail_client.json",
    s.gmail_client && !s.gmail_connected && "run `uv run ia gmail auth`",
  ].filter(Boolean);
  return (
    <main className="mx-auto w-full max-w-5xl p-6 space-y-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-2xl font-semibold">Today</h1>
        <span className="text-sm text-zinc-600">
          Sent today <b>{t.sent_today}</b> / {t.daily_cap}
          {s.gmail_account ? ` · Gmail: ${s.gmail_account}` : ""}
        </span>
      </div>
      {missing.length > 0 && (
        <p className="rounded border border-amber-300 bg-amber-50 p-3 text-sm">
          Before Gmail drafts can be made: {missing.join("; ")}. (`uv run ia outreach setup` shows the details.)
        </p>
      )}
      <div className="flex flex-wrap gap-3">
        <Action label="Sync Gmail (replies, bounces, follow-ups)" fn={syncGmail} />
        <Action label={`Export batch (${t.queued} queued)`} fn={exportOutreach} />
        <Action label="Make Gmail drafts" fn={pushDrafts} />
      </div>

      <Section title={`Awaiting your approval (${t.awaiting_approval.length})`}>
        {t.awaiting_approval.length === 0 && <p className="text-sm text-zinc-500">Nothing to approve.</p>}
        <div className="space-y-4">
          {t.awaiting_approval.map((r) => (
            <ApprovalCard key={r.id} id={r.id} />
          ))}
        </div>
      </Section>

      <Section title="Claude Code batches to run">
        {t.pending_batches.length === 0 ? (
          <p className="text-sm text-zinc-500">No pending batch.</p>
        ) : (
          <ul className="space-y-1 text-sm">
            {t.pending_batches.map((b) => (
              <li key={b.id}>
                Paste into Claude Code: <code className="rounded bg-zinc-100 px-1">{b.command}</code>{" "}
                <span className="text-zinc-500">
                  ({b.task_type}, {b.items} tasks, {b.valid} valid, {b.status})
                </span>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title={`Needs you (${t.needs_attention.length})`}>
        <Rows rows={t.needs_attention} empty="Nothing stuck." />
      </Section>
      <Section title="Replies (last 14 days)">
        <Rows rows={t.replies} empty="No new replies." />
      </Section>
      <Section title="Follow-ups in progress">
        <Rows rows={t.followups_open} empty="No follow-ups due." />
      </Section>
    </main>
  );
}
