"use client";
// Today: the main screen. One line saying what needs you, the status strip, the approval queue
// (list + reading pane on wide screens; bulk-approve what you opened), approved emails with Undo,
// then replies, anything stuck, batches, follow-ups, and companies that still need a contact.
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { dmCopy, dmReply, dmSent, exportOutreach, getDigest, getToday, getTodayExtra, getXFounders, pushDrafts, syncGmail, xFounderSent, type ActionOut, type DmOut, type OutreachRow, type Today, type TodayExtra, type XFounders } from "@/lib/api";
import { toast } from "sonner";
import { ChevronDown, FilePen, PackageOpen, Play, RefreshCw, type LucideIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { AddContactForm, CopyButton } from "@/components/contacts";
import { Input } from "@/components/ui/input";
import { Count, LoadError, Page, PageHeader, Section, fmtDate } from "@/components/ui";
import { ActivitySection } from "@/components/activity";
import { ReplyMoment } from "@/components/reply-moment";
import { ReviewMode } from "@/components/review-mode";
import { StatusBadge } from "@/components/outreach";
import { ApprovalQueue, ApprovedList, GmailBanner, StatusStrip } from "@/components/approvals";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { FollowupsDue, LogManualButton, ManualList, RepliesInbox } from "@/components/inbox";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

function Rows({ rows, empty }: { rows: OutreachRow[]; empty: string }) {
  if (rows.length === 0) return <p className="px-4 py-3 text-sm text-muted-foreground">{empty}</p>;
  return (
    <ul className="divide-y text-sm">
      {rows.map((r) => (
        <li key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5">
          <StatusBadge value={r.status} />
          <Link href={`/outreach/${r.id}`} className="min-w-0 truncate hover:underline">
            {r.contact_name} · {r.company_name}
          </Link>
          <span className="text-xs text-muted-foreground">{r.kind}</span>
          <span className="ml-auto text-xs text-muted-foreground tabular-nums">
            {r.replied_at ? `replied ${fmtDate(r.replied_at)}` : r.sent_at ? `sent ${fmtDate(r.sent_at)}` : ""}
          </span>
        </li>
      ))}
    </ul>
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

function MenuAction({ icon: Icon, label, fn }: { icon: LucideIcon; label: string; fn: () => Promise<ActionOut> }) {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: fn,
    onSuccess: (r) => (r.ok ? toast.success(r.message) : toast.warning(r.message)),
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries(),
  });
  return (
    <DropdownMenuItem disabled={m.isPending} onSelect={() => m.mutate()}>
      <Icon /> {label}
    </DropdownMenuItem>
  );
}

// The briefing: one plain sentence from the numbers on this page (a fixed template, never
// generated text), with a rough time: 1 min per draft, 2 per follow-up due. It is labelled as
// an estimate. "Need a contact" are best-fit companies with no usable address yet.
function briefing(t: Today, x?: TodayExtra): { line: string; minutes: number } {
  const n = (k: number, one: string, many: string) => `${k} ${k === 1 ? one : many}`;
  const drafts = t.awaiting_approval.length;
  const fups = t.followups_due.filter((f) => f.due && !f.followup_id).length;
  const parts: string[] = [];
  if (drafts) parts.push(n(drafts, "draft to review", "drafts to review"));
  if (t.replies.length) parts.push(n(t.replies.length, "reply", "replies"));
  if (fups) parts.push(n(fups, "follow-up due", "follow-ups due"));
  if (t.needs_attention.length) parts.push(n(t.needs_attention.length, "email needs a check", "emails need a check"));
  if (x?.needs_contact.length) parts.push(n(x.needs_contact.length, "company needs a contact", "companies need a contact"));
  const minutes = drafts + 2 * fups;
  if (parts.length) return { line: parts.join(", ") + ".", minutes };
  if (t.approved.length)
    return { line: `Nothing to review. ${n(t.approved.length, "approved email is", "approved emails are")} waiting to send (${t.next_send}).`, minutes: 0 };
  return { line: "Nothing needs you right now.", minutes: 0 };
}

function Briefing({ t, x }: { t: Today; x?: TodayExtra }) {
  const b = briefing(t, x);
  return (
    <>
      <span className="text-foreground/90">{b.line}</span>
      {b.minutes > 0 && (
        <span className="text-muted-foreground/80" title="Estimate: about 1 minute per draft and 2 per follow-up.">
          {" "}About {b.minutes} min.
        </span>
      )}
    </>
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
    <li className="space-y-2 px-4 py-3.5 text-sm">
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
    </li>
  );
}

// Links open in a new tab; the tool itself never fetches LinkedIn or X.
function Links({ links }: { links: { label: string; url: string }[] }) {
  return (
    <>
      {links.map((l) => (
        <a key={l.label + l.url} href={l.url} target="_blank" rel="noopener noreferrer" className="text-muted-foreground underline decoration-border underline-offset-2 hover:text-foreground">
          {l.label}
        </a>
      ))}
    </>
  );
}

function NeedsContactCard({ c }: { c: TodayExtra["needs_contact"][number] }) {
  return (
    <li className="space-y-1.5 px-4 py-4 text-sm">
      <p className="flex flex-wrap items-baseline gap-x-3"><Link href={`/companies/${c.company}`} className="font-semibold hover:underline">{c.name}</Link> <Links links={c.links} /></p>
      <p className="text-foreground/85">{c.one_liner}</p>
      <p className="text-muted-foreground">{c.domain ?? "domain not classified"} · {c.skills.join(", ") || "no skills matched"}{c.location ? ` · ${c.location}` : ""}</p>
      {c.founders.map((f) => (
        <p key={f.name} className="flex flex-wrap gap-x-3">{f.name}{f.title ? ` (${f.title})` : ""} <Links links={f.links} /></p>
      ))}
      {c.elsewhere.map((e) => <p key={e.email} className="text-muted-foreground">Seen, not used (other domain): {e.email}</p>)}
      <div className="pt-1">
        <AddContactForm companyId={c.company} companyName={c.name} names={c.founders.map((f) => ({ name: f.name, title: f.title }))} />
      </div>
    </li>
  );
}

function Extra() {
  const q = useQuery({ queryKey: ["today", "extra"], queryFn: getTodayExtra });
  if (!q.data) return <Skeleton className="h-28 rounded-lg" />;
  const x = q.data;
  const run = x.daily;
  const steps = (run?.summary?.steps ?? {}) as Record<string, Record<string, unknown>>;
  const queued = (steps.queue?.queued as string[] | undefined) ?? [];
  return (
    <>
      {x.gmail_warning && <p className="rounded-lg border border-warning/40 bg-warning/10 px-4 py-2.5 text-sm">{x.gmail_warning}</p>}
      {x.needs_contact.length > 0 && (
        <Section
          flush
          title={<>Needs a contact <Count n={x.needs_contact.length} /></>}
          action={<span className="hidden text-xs text-muted-foreground sm:block">Best fits with no usable address. Links open in a new tab.</span>}
        >
          <ul className="divide-y">{x.needs_contact.map((c) => <NeedsContactCard key={c.company} c={c} />)}</ul>
        </Section>
      )}
      {x.dms_to_send.length > 0 && (
        <Section flush title={<>X DMs to send yourself <Count n={x.dms_to_send.length} /></>}>
          <ul className="divide-y">{x.dms_to_send.map((d) => <DmCard key={d.id} d={d} />)}</ul>
        </Section>
      )}
      <footer className="space-y-1 border-t pt-4 text-xs text-muted-foreground">
        {!run ? (
          <p>No `ia daily` run yet.</p>
        ) : (
          <>
            <p>
              Last daily run {run.run_date}: <span className="font-medium text-foreground">{run.status}</span>
              {run.batch_id ? <> · batch <code className="rounded bg-muted px-1">{run.batch_id}</code></> : null}
              {" · "}discovered {Object.entries(x.discovered).map(([k, v]) => `${v} ${k}`).join(", ")} ·{" "}
              <Link href="/discover" className="underline underline-offset-2 hover:text-foreground">Discover</Link> · founder names without an address: {x.proposed_names}
            </p>
            {queued.length > 0 && <ul className="list-disc pl-5">{queued.map((s) => <li key={s}>{s}</li>)}</ul>}
            {(run.summary?.errors as string[] | undefined)?.map((e) => <p key={e} className="text-destructive">{e}</p>)}
          </>
        )}
      </footer>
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
    <li className="space-y-1.5 px-4 py-3.5 text-sm">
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
    </li>
  );
}

// One line per thing the applications side needs; hidden when there is nothing.
function ApplicationsStrip() {
  const q = useQuery({ queryKey: ["digest"], queryFn: getDigest });
  const d = q.data;
  if (!d) return null;
  const bits = [
    [d.ready.length, "ready to approve"],
    [d.to_submit.length, "to submit"],
    [d.interviews.length, "in interviews"],
    [d.deadlines.length, "deadlines in 10 days"],
    [d.new_jobs.length, "new jobs that fit"],
    [d.unlinked.length, "emails to link"],
  ].filter(([n]) => n);
  if (bits.length === 0) return null;
  return (
    <p className="rounded-lg border bg-card px-4 py-2.5 text-sm shadow-panel">
      <Link href="/applications" className="font-medium underline underline-offset-2">Applications</Link>: {bits.map(([n, t]) => `${n} ${t}`).join(" · ")}
    </p>
  );
}

function XFoundersSection() {
  const q = useQuery({ queryKey: ["x-founders"], queryFn: getXFounders });
  if (q.error) return <LoadError error={q.error} />;
  if (!q.data) return null;
  const x = q.data;
  return (
    <Section
      flush
      title={<>X founders <Count n={x.items.length} /></>}
      action={<span className="hidden text-xs text-muted-foreground sm:block">{x.available} with a founder X link · {x.no_x_link} without</span>}
    >
      <p className="border-b px-4 py-2.5 text-xs text-muted-foreground">Best-fit companies you have not contacted, India/remote first. You send each DM in X yourself.</p>
      <ul className="divide-y">{x.items.map((c) => <XFounderCard key={c.company} c={c} />)}</ul>
    </Section>
  );
}

export default function TodayPage() {
  const q = useQuery({ queryKey: ["today"], queryFn: getToday, refetchInterval: 30_000 });
  const extra = useQuery({ queryKey: ["today", "extra"], queryFn: getTodayExtra });
  const waiting = q.data?.awaiting_approval.length ?? 0;
  const [reviewing, setReviewing] = useState(false);
  // `/#review` opens review mode once the drafts have loaded (a bookmark for "start review").
  useEffect(() => {
    const check = () => {
      if (waiting > 0 && window.location.hash === "#review") setReviewing(true);
    };
    check();
    window.addEventListener("hashchange", check);
    return () => window.removeEventListener("hashchange", check);
  }, [waiting]);
  const review = (v: boolean) => {
    setReviewing(v);
    if (!v && window.location.hash === "#review") history.replaceState(null, "", window.location.pathname);
  };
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
  const quiet = [
    t.replies.length === 0 && "no new replies",
    t.needs_attention.length === 0 && "nothing stuck",
    t.pending_batches.length === 0 && "no batch to run",
    t.manual_recent.length === 0 && "nothing logged by hand in 14 days",
  ].filter(Boolean) as string[];
  return (
    <Page width="wide">
      <PageHeader title="Today" sub={<Briefing t={t} x={extra.data} />}>
        {t.awaiting_approval.length > 0 && (
          <Button size="sm" onClick={() => setReviewing(true)}>
            <Play /> Start review
          </Button>
        )}
        {t.queued > 0 && <Action icon={PackageOpen} label={`Export batch (${t.queued})`} fn={exportOutreach} />}
        <Action icon={RefreshCw} label="Sync Gmail" title="Replies, bounces, follow-ups" fn={syncGmail} />
        <LogManualButton />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="sm" aria-label="More actions">
              More <ChevronDown />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <MenuAction icon={FilePen} label="Make Gmail drafts" fn={pushDrafts} />
            <MenuAction icon={PackageOpen} label={`Export batch (${t.queued})`} fn={exportOutreach} />
          </DropdownMenuContent>
        </DropdownMenu>
      </PageHeader>
      {missing.length > 0 && (
        <p className="rounded-lg border border-warning/40 bg-warning/10 px-4 py-2.5 text-sm">
          Before Gmail drafts can be made: {missing.join("; ")}. (`uv run ia outreach setup` shows the details.)
        </p>
      )}
      <ReplyMoment replies={t.replies} />
      <GmailBanner days={extra.data?.gmail_days_left} />
      <StatusStrip t={t} gmailDays={extra.data?.gmail_days_left} />

      <ApplicationsStrip />

      <Section flush title={<>Waiting for your approval <Count n={t.awaiting_approval.length} /></>}>
        <ApprovalQueue rows={t.awaiting_approval} />
      </Section>

      {t.approved.length > 0 && (
        <Section flush title={<>Approved, not sent yet <Count n={t.approved.length} /></>} action={<span className="text-xs text-muted-foreground">Undo works until the send starts</span>}>
          <ApprovedList rows={t.approved} />
        </Section>
      )}

      <div className="grid gap-8 lg:grid-cols-2">
        {t.replies.length > 0 && (
          <Section title={<>Replies · last 14 days <Count n={t.replies.length} /></>}>
            <RepliesInbox rows={t.replies} />
          </Section>
        )}
        {t.needs_attention.length > 0 && (
          <Section flush title={<>Needs you <Count n={t.needs_attention.length} /></>}>
            <Rows rows={t.needs_attention} empty="Nothing stuck." />
          </Section>
        )}
        {t.pending_batches.length > 0 && (
          <Section title="Claude Code batches to run">
            <ul className="space-y-2 text-sm">
              {t.pending_batches.map((b) => (
                <li key={b.id} className="flex flex-wrap items-center gap-2">
                  <code className="rounded-md bg-muted px-2 py-1 text-xs">{b.command}</code>
                  <CopyButton text={b.command} />
                  <span className="text-xs text-muted-foreground">
                    {b.task_type} · {b.items} tasks · {b.valid} valid · {b.status}
                  </span>
                </li>
              ))}
            </ul>
          </Section>
        )}
        {t.manual_recent.length > 0 && (
          <Section title={<>Logged by hand · last 14 days <Count n={t.manual_recent.length} /></>}>
            <ManualList items={t.manual_recent} />
          </Section>
        )}
      </div>
      {quiet.length > 0 && <p className="-mt-4 text-xs text-muted-foreground">All clear: {quiet.join(" · ")}.</p>}

      {t.followups_due.length > 0 && (
        <Section title={<>Waiting for a reply <Count n={t.followups_due.length} /></>}>
          <FollowupsDue items={t.followups_due} />
        </Section>
      )}

      <ActivitySection />
      <Extra />
      <XFoundersSection />
      <ReviewMode rows={t.awaiting_approval} open={reviewing} onOpenChange={review} />
    </Page>
  );
}

function TodaySkeleton() {
  return (
    <Page width="wide">
      <Skeleton className="h-8 w-40" />
      <Skeleton className="h-24 rounded-lg" />
      <Skeleton className="h-64 rounded-lg" />
    </Page>
  );
}
