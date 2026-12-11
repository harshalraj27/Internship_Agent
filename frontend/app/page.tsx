"use client";
// Today: the main screen. Up to `daily_cap` drafts waiting for your approval, the batch command
// to paste into Claude Code, new replies, follow-ups, and anything that needs you.
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { dmCopy, dmReply, dmSent, exportOutreach, getToday, getTodayExtra, getXFounders, pushDrafts, syncGmail, xFounderSent, type ActionOut, type DmOut, type OutreachRow, type TodayExtra, type XFounders } from "@/lib/api";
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

// An X DM the tool drafted. It never sends it: copy, paste in X yourself, then mark it sent.
function DmCard({ d }: { d: DmOut }) {
  const qc = useQueryClient();
  const done = () => qc.invalidateQueries();
  const copy = useMutation({
    mutationFn: async () => {
      const r = await dmCopy(d.id);
      if (r.text) await navigator.clipboard.writeText(r.text);
      return r;
    },
    onSettled: done,
  });
  const sent = useMutation({ mutationFn: () => dmSent(d.id), onSettled: done });
  const reply = useMutation({ mutationFn: () => dmReply(d.id, window.prompt("What did they say? (short)") ?? ""), onSettled: done });
  const err = copy.error ?? sent.error ?? reply.error;
  return (
    <div className="rounded border bg-white p-3 text-sm space-y-2">
      <div className="flex items-center gap-2"><StatusBadge value={d.status} /> <Link className="underline" href={`/outreach/${d.id}`}>#{d.id}</Link> <span className="text-zinc-500">{d.text?.length ?? 0}/280</span></div>
      <p className="whitespace-pre-wrap">{d.text}</p>
      {(d.warnings ?? []).length > 0 && <p className="text-amber-700">Style warnings: {(d.warnings ?? []).join("; ")}</p>}
      <div className="flex gap-2">
        <button className="rounded border px-2 py-1" onClick={() => copy.mutate()}>{copy.isSuccess ? "Copied ✓" : "Copy"}</button>
        <button className="rounded border px-2 py-1 disabled:opacity-40" disabled={d.status !== "DRAFTED"} onClick={() => sent.mutate()}>I sent it in X</button>
        <button className="rounded border px-2 py-1 text-zinc-500" onClick={() => reply.mutate()}>Log reply</button>
      </div>
      {err && <p className="text-red-700">{(err as Error).message}</p>}
    </div>
  );
}

// Links open in a new tab; the tool itself never fetches LinkedIn or X.
function Links({ links }: { links: { label: string; url: string }[] }) {
  return (
    <>
      {links.map((l) => (
        <a key={l.label + l.url} href={l.url} target="_blank" rel="noopener noreferrer" className="underline decoration-zinc-300">
          {l.label}
        </a>
      ))}
    </>
  );
}

function NeedsContactCard({ c }: { c: TodayExtra["needs_contact"][number] }) {
  return (
    <div className="rounded border bg-white p-3 text-sm space-y-1">
      <p className="flex flex-wrap gap-x-3"><b>{c.name}</b> <Links links={c.links} /></p>
      <p>{c.one_liner}</p>
      <p className="text-zinc-500">{c.domain ?? "domain not classified"} · {c.skills.join(", ") || "no skills matched"}{c.location ? ` · ${c.location}` : ""}</p>
      {c.founders.map((f) => (
        <p key={f.name} className="flex flex-wrap gap-x-3">{f.name}{f.title ? ` (${f.title})` : ""} <Links links={f.links} /></p>
      ))}
      {c.elsewhere.map((e) => <p key={e.email} className="text-zinc-500">Seen, not used (other domain): {e.email}</p>)}
      <code className="block overflow-x-auto rounded bg-zinc-100 px-1 text-xs">{c.command}</code>
    </div>
  );
}

function Extra() {
  const q = useQuery({ queryKey: ["today", "extra"], queryFn: getTodayExtra });
  if (!q.data) return null;
  const x = q.data;
  const run = x.daily;
  const steps = (run?.summary?.steps ?? {}) as Record<string, Record<string, unknown>>;
  const queued = (steps.queue?.queued as string[] | undefined) ?? [];
  return (
    <>
      {x.gmail_warning && <p className="rounded border border-amber-300 bg-amber-50 p-3 text-sm">{x.gmail_warning}</p>}
      <Section title="Last daily run">
        {!run ? <p className="text-sm text-zinc-500">No `ia daily` run yet.</p> : (
          <div className="text-sm space-y-1">
            <p>
              {run.run_date}: <b>{run.status}</b>{run.batch_id ? <> · batch <code className="rounded bg-zinc-100 px-1">{run.batch_id}</code></> : null}
              {x.gmail_days_left != null ? <span className="text-zinc-500"> · Gmail token: {x.gmail_days_left} days left (Testing mode)</span> : null}
            </p>
            <p className="text-zinc-600">
              Discovered: {Object.entries(x.discovered).map(([k, v]) => `${v} ${k}`).join(", ")} ·{" "}
              <Link href="/discover" className="underline">Discover</Link> · founder names without an address: {x.proposed_names}
            </p>
            {queued.length > 0 && <ul className="list-disc pl-5">{queued.map((s) => <li key={s}>{s}</li>)}</ul>}
            {(run.summary?.errors as string[] | undefined)?.map((e) => <p key={e} className="text-red-700">{e}</p>)}
          </div>
        )}
      </Section>
      {x.needs_contact.length > 0 && (
        <Section title={`Needs a contact (${x.needs_contact.length})`}>
          <p className="text-sm text-zinc-500">Best-fit companies with no usable address. Find one yourself, then run the command.</p>
          <div className="mt-2 space-y-3">{x.needs_contact.map((c) => <NeedsContactCard key={c.company} c={c} />)}</div>
        </Section>
      )}
      {x.dms_to_send.length > 0 && (
        <Section title={`X DMs to send yourself (${x.dms_to_send.length})`}>
          <div className="space-y-3">{x.dms_to_send.map((d) => <DmCard key={d.id} d={d} />)}</div>
        </Section>
      )}
    </>
  );
}

// Founders' X profiles at companies not contacted yet. You check and send the DM in X yourself.
function XFounderCard({ c }: { c: XFounders["items"][number] }) {
  const qc = useQueryClient();
  const sent = useMutation({ mutationFn: (founder: string) => xFounderSent(c.company, founder), onSuccess: () => qc.invalidateQueries() });
  return (
    <div className="rounded border bg-white p-3 text-sm space-y-1">
      <p><b>{c.name}</b> <span className="text-zinc-600">{c.one_liner}</span></p>
      <p className="text-zinc-500">
        {c.location ?? "location unknown"} · {c.domain} · {c.skills.join(", ") || "no skills matched"} · lead with: {c.lead_project ?? "—"}
      </p>
      {c.founders.map((f) => (
        <p key={f.name} className="flex flex-wrap items-center gap-x-3">
          {f.name}{f.role ? ` (${f.role})` : ""}
          {f.x ? (
            <>
              <a href={f.x} target="_blank" rel="noopener noreferrer" className="underline decoration-zinc-300">{f.x.replace("https://x.com/", "@")}</a>
              {f.company_account && <span className="text-zinc-500">company account</span>}
              <button
                className="rounded border px-2 text-xs disabled:opacity-40"
                disabled={sent.isPending}
                onClick={() => window.confirm(`Record that you sent ${f.name} (${c.name}) a DM in X? This can't be undone here.`) && sent.mutate(f.name)}
              >
                Mark sent
              </button>
            </>
          ) : <span className="text-zinc-400">no X link stored</span>}
        </p>
      ))}
      {sent.error && <p className="text-red-700">{(sent.error as Error).message}</p>}
    </div>
  );
}

function XFoundersSection() {
  const q = useQuery({ queryKey: ["x-founders"], queryFn: getXFounders });
  if (q.error) return <LoadError error={q.error} />;
  if (!q.data) return null;
  const x = q.data;
  return (
    <Section title={`X founders (${x.items.length})`}>
      <p className="text-sm text-zinc-500">
        Best-fit companies you have not contacted, India/remote first. {x.available} have a founder X link; {x.no_x_link} more have none stored.
      </p>
      <div className="space-y-3">{x.items.map((c) => <XFounderCard key={c.company} c={c} />)}</div>
    </Section>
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

      <Extra />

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
      <XFoundersSection />
    </main>
  );
}
