"use client";
// Today: the main screen. The status strip, every draft waiting for your approval (compact,
// expand to read, bulk-approve what you opened), approved emails with Undo, replies, anything
// that needs you, the batch command to paste into Claude Code, follow-ups.
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { dmCopy, dmReply, dmSent, exportOutreach, getToday, getTodayExtra, getXFounders, pushDrafts, syncGmail, xFounderSent, type ActionOut, type DmOut, type OutreachRow, type TodayExtra, type XFounders } from "@/lib/api";
import { toast } from "sonner";
import { FilePen, PackageOpen, RefreshCw, type LucideIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { AddContactForm, CopyButton } from "@/components/contacts";
import { Input } from "@/components/ui/input";
import { LoadError, PageHeader, Section, fmtDate } from "@/components/ui";
import { StatusBadge } from "@/components/outreach";
import { ApprovalQueue, ApprovedList, StatusStrip } from "@/components/approvals";
import { FollowupsDue, LogManualButton, ManualList, RepliesInbox } from "@/components/inbox";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

function Rows({ rows, empty }: { rows: OutreachRow[]; empty: string }) {
  if (rows.length === 0) return <p className="text-sm text-muted-foreground">{empty}</p>;
  return (
    <table className="w-full text-sm">
      <tbody>
        {rows.map((r) => (
          <tr key={r.id} className="border-t first:border-t-0">
            <td className="py-2 pr-2">
              <StatusBadge value={r.status} />
            </td>
            <td className="py-2 pr-2 text-[11px] uppercase tracking-wide text-muted-foreground">{r.kind}</td>
            <td className="py-2 pr-2">
              <Link href={`/outreach/${r.id}`} className="underline decoration-border">
                {r.contact_name} · {r.company_name}
              </Link>
            </td>
            <td className="py-2 text-right text-muted-foreground">{r.replied_at ? `replied ${fmtDate(r.replied_at)}` : r.sent_at ? `sent ${fmtDate(r.sent_at)}` : ""}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Action({ icon: Icon, label, title, fn }: { icon: LucideIcon; label: string; title?: string; fn: () => Promise<ActionOut> }) {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: fn,
    onSuccess: (r) => (r.ok ? toast.success(r.message) : toast.warning(r.message)),
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries(),
  });
  return (
    <Button variant="outline" size="sm" title={title} disabled={m.isPending} onClick={() => m.mutate()}>
      <Icon className={m.isPending ? "animate-spin" : ""} /> {label}
    </Button>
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
  const sent = useMutation({
    mutationFn: () => dmSent(d.id),
    onSuccess: () => toast.success(`#${d.id} marked as sent in X`),
    onSettled: done,
  });
  const [replying, setReplying] = useState(false);
  const [said, setSaid] = useState("");
  const reply = useMutation({
    mutationFn: () => dmReply(d.id, said.trim()),
    onSuccess: () => {
      toast.success(`Reply logged for #${d.id}`);
      setReplying(false);
      setSaid("");
    },
    onSettled: done,
  });
  const err = copy.error ?? sent.error ?? reply.error;
  return (
    <div className="rounded border bg-card p-3 text-sm space-y-2">
      <div className="flex items-center gap-2"><StatusBadge value={d.status} /> <Link className="underline" href={`/outreach/${d.id}`}>#{d.id}</Link> <span className="text-muted-foreground">{d.text?.length ?? 0}/280</span></div>
      <p className="whitespace-pre-wrap">{d.text}</p>
      {(d.warnings ?? []).length > 0 && <p className="text-warning">Style warnings: {(d.warnings ?? []).join("; ")}</p>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" onClick={() => copy.mutate()}>{copy.isSuccess ? "Copied ✓" : "Copy"}</Button>
        <Button size="sm" variant="outline" disabled={d.status !== "DRAFTED" || sent.isPending} onClick={() => sent.mutate()}>I sent it in X</Button>
        {!replying && <Button size="sm" variant="ghost" onClick={() => setReplying(true)}>Log reply</Button>}
      </div>
      {replying && (
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (said.trim()) reply.mutate();
          }}
        >
          <Input autoFocus className="h-8 min-w-0 flex-1" placeholder="What did they say? (short)" value={said} onChange={(e) => setSaid(e.target.value)} onKeyDown={(e) => e.key === "Escape" && setReplying(false)} />
          <Button size="sm" type="submit" disabled={!said.trim() || reply.isPending}>Save</Button>
          <Button size="sm" type="button" variant="ghost" onClick={() => setReplying(false)}>Cancel</Button>
        </form>
      )}
      {err && <p className="text-destructive">{(err as Error).message}</p>}
    </div>
  );
}

// Links open in a new tab; the tool itself never fetches LinkedIn or X.
function Links({ links }: { links: { label: string; url: string }[] }) {
  return (
    <>
      {links.map((l) => (
        <a key={l.label + l.url} href={l.url} target="_blank" rel="noopener noreferrer" className="underline decoration-border">
          {l.label}
        </a>
      ))}
    </>
  );
}

function NeedsContactCard({ c }: { c: TodayExtra["needs_contact"][number] }) {
  return (
    <div className="rounded border bg-card p-3 text-sm space-y-1">
      <p className="flex flex-wrap gap-x-3"><Link href={`/companies/${c.company}`} className="font-semibold hover:underline">{c.name}</Link> <Links links={c.links} /></p>
      <p>{c.one_liner}</p>
      <p className="text-muted-foreground">{c.domain ?? "domain not classified"} · {c.skills.join(", ") || "no skills matched"}{c.location ? ` · ${c.location}` : ""}</p>
      {c.founders.map((f) => (
        <p key={f.name} className="flex flex-wrap gap-x-3">{f.name}{f.title ? ` (${f.title})` : ""} <Links links={f.links} /></p>
      ))}
      {c.elsewhere.map((e) => <p key={e.email} className="text-muted-foreground">Seen, not used (other domain): {e.email}</p>)}
      <div className="pt-1">
        <AddContactForm companyId={c.company} companyName={c.name} names={c.founders.map((f) => ({ name: f.name, title: f.title }))} />
      </div>
    </div>
  );
}

function Extra() {
  const q = useQuery({ queryKey: ["today", "extra"], queryFn: getTodayExtra });
  if (!q.data) return <Skeleton className="h-28 rounded-xl" />;
  const x = q.data;
  const run = x.daily;
  const steps = (run?.summary?.steps ?? {}) as Record<string, Record<string, unknown>>;
  const queued = (steps.queue?.queued as string[] | undefined) ?? [];
  return (
    <>
      {x.gmail_warning && <p className="rounded border border-warning/40 bg-warning/10 p-3 text-sm">{x.gmail_warning}</p>}
      <Section title="Last daily run">
        {!run ? <p className="text-sm text-muted-foreground">No `ia daily` run yet.</p> : (
          <div className="text-sm space-y-1">
            <p>
              {run.run_date}: <b>{run.status}</b>{run.batch_id ? <> · batch <code className="rounded bg-muted px-1">{run.batch_id}</code></> : null}
              {x.gmail_days_left != null ? <span className="text-muted-foreground"> · Gmail token: {x.gmail_days_left} days left (Testing mode)</span> : null}
            </p>
            <p className="text-muted-foreground">
              Discovered: {Object.entries(x.discovered).map(([k, v]) => `${v} ${k}`).join(", ")} ·{" "}
              <Link href="/discover" className="underline">Discover</Link> · founder names without an address: {x.proposed_names}
            </p>
            {queued.length > 0 && <ul className="list-disc pl-5">{queued.map((s) => <li key={s}>{s}</li>)}</ul>}
            {(run.summary?.errors as string[] | undefined)?.map((e) => <p key={e} className="text-destructive">{e}</p>)}
          </div>
        )}
      </Section>
      {x.needs_contact.length > 0 && (
        <Section title={`Needs a contact (${x.needs_contact.length})`}>
          <p className="text-sm text-muted-foreground">Best-fit companies with no usable address. Find one yourself (the links open in a new tab), then add it here.</p>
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
  const [confirm, setConfirm] = useState<string | null>(null);
  const sent = useMutation({
    mutationFn: (founder: string) => xFounderSent(c.company, founder),
    onSuccess: (_, founder) => {
      toast.success(`Recorded: DM to ${founder} (${c.name})`);
      setConfirm(null);
    },
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries(),
  });
  return (
    <div className="rounded border bg-card p-3 text-sm space-y-1">
      <p><b>{c.name}</b> <span className="text-muted-foreground">{c.one_liner}</span></p>
      <p className="text-muted-foreground">
        {c.location ?? "location unknown"} · {c.domain} · {c.skills.join(", ") || "no skills matched"} · lead with: {c.lead_project ?? "—"}
      </p>
      {c.founders.map((f) => (
        <p key={f.name} className="flex flex-wrap items-center gap-x-3">
          {f.name}{f.role ? ` (${f.role})` : ""}
          {f.x ? (
            <>
              <a href={f.x} target="_blank" rel="noopener noreferrer" className="underline decoration-border">{f.x.replace("https://x.com/", "@")}</a>
              {f.company_account && <span className="text-muted-foreground">company account</span>}
              {confirm === f.name ? (
                <span className="inline-flex flex-wrap items-center gap-1.5 rounded-md border border-warning/40 bg-warning/10 px-2 py-0.5 text-xs">
                  Record a DM you sent {f.name}? It can&apos;t be undone here.
                  <Button size="sm" className="h-6 px-2 text-xs" disabled={sent.isPending} onClick={() => sent.mutate(f.name)}>Yes, record</Button>
                  <Button size="sm" variant="ghost" className="h-6 px-2 text-xs" onClick={() => setConfirm(null)}>No</Button>
                </span>
              ) : (
                <Button size="sm" variant="outline" className="h-6 px-2 text-xs" onClick={() => setConfirm(f.name)}>Mark sent</Button>
              )}
            </>
          ) : <span className="text-muted-foreground/70">no X link stored</span>}
        </p>
      ))}
      {sent.error && <p className="text-destructive">{(sent.error as Error).message}</p>}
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
      <p className="text-sm text-muted-foreground">
        Best-fit companies you have not contacted, India/remote first. {x.available} have a founder X link; {x.no_x_link} more have none stored.
      </p>
      <div className="space-y-3">{x.items.map((c) => <XFounderCard key={c.company} c={c} />)}</div>
    </Section>
  );
}

export default function TodayPage() {
  const q = useQuery({ queryKey: ["today"], queryFn: getToday, refetchInterval: 30_000 });
  const extra = useQuery({ queryKey: ["today", "extra"], queryFn: getTodayExtra });
  const waiting = q.data?.awaiting_approval.length ?? 0;
  useEffect(() => {
    document.title = waiting > 0 ? `(${waiting}) Today · Internship Agent` : "Today · Internship Agent";
    return () => {
      document.title = "Internship Agent";
    };
  }, [waiting]);
  if (q.error) return <LoadError error={q.error} />;
  if (!q.data) return <TodaySkeleton />;
  const t = q.data;
  const s = t.setup;
  const missing = [
    !s.owner_address && "IA_OWNER_ADDRESS in .env",
    !s.signature && "your signature in data/candidate/outreach.toml",
    !s.gmail_client && "the Desktop OAuth client JSON in data/secrets/gmail_client.json",
    s.gmail_client && !s.gmail_connected && "run `uv run ia gmail auth`",
  ].filter(Boolean);
  return (
    <main className="mx-auto w-full max-w-5xl space-y-6 p-4 sm:p-6 lg:p-8">
      <PageHeader title="Today" sub={s.gmail_account ? `Sending as ${s.gmail_account}` : undefined}>
        <Action icon={RefreshCw} label="Sync Gmail" title="Replies, bounces, follow-ups" fn={syncGmail} />
        <Action icon={PackageOpen} label={`Export batch (${t.queued})`} fn={exportOutreach} />
        <Action icon={FilePen} label="Make Gmail drafts" fn={pushDrafts} />
        <LogManualButton />
      </PageHeader>
      {missing.length > 0 && (
        <p className="rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm">
          Before Gmail drafts can be made: {missing.join("; ")}. (`uv run ia outreach setup` shows the details.)
        </p>
      )}
      <StatusStrip t={t} gmailDays={extra.data?.gmail_days_left} />

      <Section title={`Waiting for your approval (${t.awaiting_approval.length})`}>
        <ApprovalQueue rows={t.awaiting_approval} />
      </Section>

      {t.approved.length > 0 && (
        <Section title={`Approved, not sent yet (${t.approved.length})`}>
          <ApprovedList rows={t.approved} />
        </Section>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <Section title={`Replies · last 14 days (${t.replies.length})`}>
          <RepliesInbox rows={t.replies} />
        </Section>
        <Section title={`Needs you (${t.needs_attention.length})`}>
          <Rows rows={t.needs_attention} empty="Nothing stuck." />
        </Section>
      </div>

      <Section title="Claude Code batches to run">
        {t.pending_batches.length === 0 ? (
          <p className="text-sm text-muted-foreground">No pending batch.</p>
        ) : (
          <ul className="space-y-2 text-sm">
            {t.pending_batches.map((b) => (
              <li key={b.id} className="flex flex-wrap items-center gap-2">
                <code className="rounded-md bg-muted px-2 py-1 text-xs">{b.command}</code>
                <CopyButton text={b.command} />
                <span className="text-muted-foreground">
                  {b.task_type} · {b.items} tasks · {b.valid} valid · {b.status}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title={`Waiting for a reply (${t.followups_due.length})`}>
        <FollowupsDue items={t.followups_due} />
      </Section>

      <Section title={`Logged by hand · last 14 days (${t.manual_recent.length})`} action={<LogManualButton />}>
        <ManualList items={t.manual_recent} />
      </Section>

      <Extra />
      <XFoundersSection />
    </main>
  );
}

function TodaySkeleton() {
  return (
    <main className="mx-auto w-full max-w-5xl space-y-6 p-4 sm:p-6 lg:p-8">
      <Skeleton className="h-8 w-40" />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-24 rounded-xl" />
        ))}
      </div>
      <Skeleton className="h-64 rounded-xl" />
    </main>
  );
}
