"use client";
// Today's bottom half (step 2): the replies inbox with outcome tags, follow-ups due with a link
// to the Gmail thread, and outreach you did by hand (log form + recent list).
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { AtSign, Briefcase, ExternalLink, Mail, MessageSquareReply, Plus } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Empty, fmtDate, relDate } from "@/components/ui";
import { StatusBadge } from "@/components/outreach";
import { OutcomeChips } from "@/components/review";
import {
  OUTCOMES,
  companyTimeline,
  logManual,
  setManualOutcome,
  setReplyOutcome,
  type FollowupDue,
  type ManualIn,
  type ManualOut,
  type Outcome,
  type OutreachRow,
} from "@/lib/api";
import { cn } from "@/lib/utils";

function ThreadLink({ url }: { url: string | null | undefined }) {
  if (!url) return null;
  return (
    <a href={url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-xs text-signal hover:underline">
      Gmail thread <ExternalLink className="size-3" />
    </a>
  );
}

export function RepliesInbox({ rows }: { rows: OutreachRow[] }) {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: ({ id, o }: { id: number; o: Outcome | null }) => setReplyOutcome(id, o),
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries({ queryKey: ["today"] }),
  });
  if (rows.length === 0)
    return (
      <Empty icon={<MessageSquareReply className="size-6" />} title="No replies in the last 14 days">
        Sync Gmail to check for new ones.
      </Empty>
    );
  return (
    <ul className="divide-y">
      {rows.map((r) => (
        <li key={r.id} className="space-y-1.5 py-3 first:pt-0 last:pb-0">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px]">
            <Link href={`/outreach/${r.id}`} className="font-medium hover:underline">
              {r.company_name}
            </Link>
            <span className="text-muted-foreground">{r.contact_name}</span>
            <span className="ml-auto text-xs text-muted-foreground">{r.replied_at ? fmtDate(r.replied_at) : ""}</span>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <OutcomeChips value={r.reply_outcome} pending={m.isPending} onChange={(o) => m.mutate({ id: r.id, o })} />
            <ThreadLink url={r.thread_url} />
          </div>
        </li>
      ))}
    </ul>
  );
}

export function FollowupsDue({ items }: { items: FollowupDue[] }) {
  const [all, setAll] = useState(false);
  if (items.length === 0)
    return <p className="text-[13px] text-muted-foreground">No sent emails waiting for a reply.</p>;
  const shown = all ? items : items.slice(0, 8);
  return (
    <div>
      <ul className="divide-y text-[13px]">
        {shown.map((f) => (
          <li key={f.row.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 first:pt-0">
            <div className="min-w-0 flex-1 basis-56">
              <Link href={`/outreach/${f.row.id}`} className="font-medium hover:underline">
                {f.row.company_name}
              </Link>
              <span className="block truncate text-xs text-muted-foreground">{f.row.contact_name}</span>
            </div>
            <span
              className={cn("w-16 whitespace-nowrap text-xs text-muted-foreground", f.due && !f.followup_id && "font-medium text-warning")}
              title="days since sent"
            >
              {f.days} d ago
            </span>
            <span className="w-40 text-xs">
              {f.followup_status ? (
                <Link href={`/outreach/${f.followup_id}`}>
                  <span className="mr-1.5 text-muted-foreground">Follow-up</span><StatusBadge value={f.followup_status} />
                </Link>
              ) : f.due ? (
                <span className="text-warning">Due, queued on the next sync</span>
              ) : (
                <span className="text-muted-foreground">Follow-up in {f.due_in} d</span>
              )}
            </span>
            <ThreadLink url={f.row.thread_url} />
          </li>
        ))}
      </ul>
      {items.length > 8 && (
        <Button variant="ghost" size="sm" className="mt-1 ml-1 text-muted-foreground" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${items.length}`}
        </Button>
      )}
    </div>
  );
}

const CHANNELS: { k: ManualIn["channel"]; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { k: "linkedin", label: "LinkedIn", icon: Briefcase },
  { k: "x", label: "X", icon: AtSign },
  { k: "email", label: "Email (own client)", icon: Mail },
];
const today = () => new Date().toLocaleDateString("en-CA"); // YYYY-MM-DD, local

export function LogManualButton({ company }: { company?: string }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  // The date is filled when the dialog opens: reading the clock during render breaks prerendering.
  const [f, setF] = useState<ManualIn>({ company: company ?? "", person: "", channel: "linkedin", happened_on: "", note: "" });
  const m = useMutation({
    mutationFn: () => logManual({ ...f, note: f.note?.trim() || null }),
    onSuccess: (x) => {
      toast.success(`Logged: ${x.channel} to ${x.person} at ${x.company_name}`);
      if (x.dup_warnings?.length) toast.warning(`Also contacted ${x.company_name} recently: ${x.dup_warnings.join("; ")}`);
      setOpen(false);
      setF({ company: company ?? "", person: "", channel: f.channel, happened_on: "", note: "" });
    },
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries(),
  });
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (o) setF((x) => ({ ...x, happened_on: x.happened_on || today() }));
        setOpen(o);
      }}
    >
      <DialogTrigger asChild>
        <Button variant="outline" size="sm">
          <Plus /> Log outreach
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Log outreach you did yourself</DialogTitle>
          <DialogDescription>
            For the record only: nothing is sent. It shows in the company timeline and the stats. An email you sent
            yourself counts toward today&apos;s cap if it was today.
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            m.mutate();
          }}
        >
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <Label htmlFor="m-company">Company</Label>
              <Input id="m-company" required value={f.company} onChange={(e) => setF({ ...f, company: e.target.value })} />
            </div>
            <div className="space-y-1">
              <Label htmlFor="m-person">Person</Label>
              <Input id="m-person" required value={f.person} onChange={(e) => setF({ ...f, person: e.target.value })} />
            </div>
          </div>
          <div className="space-y-1">
            <Label>Channel</Label>
            <div className="flex flex-wrap gap-1.5" role="radiogroup">
              {CHANNELS.map((c) => (
                <button
                  type="button"
                  key={c.k}
                  role="radio"
                  aria-checked={f.channel === c.k}
                  onClick={() => setF({ ...f, channel: c.k })}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-md border px-3 py-1 text-[13px]",
                    f.channel === c.k ? "border-signal bg-signal text-primary-foreground" : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  <c.icon className="size-3.5" /> {c.label}
                </button>
              ))}
            </div>
          </div>
          <div className="space-y-1">
            <Label htmlFor="m-date">Date</Label>
            <Input id="m-date" type="date" required max={open ? today() : undefined} value={f.happened_on} onChange={(e) => setF({ ...f, happened_on: e.target.value })} className="w-44" />
          </div>
          <div className="space-y-1">
            <Label htmlFor="m-note">Note</Label>
            <Textarea id="m-note" rows={2} value={f.note ?? ""} onChange={(e) => setF({ ...f, note: e.target.value })} placeholder="optional" />
          </div>
          <DialogFooter>
            <Button type="submit" disabled={m.isPending}>
              Save
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

const ICON: Record<string, React.ComponentType<{ className?: string }>> = { linkedin: Briefcase, x: AtSign, email: Mail };

export function ManualList({ items }: { items: ManualOut[] }) {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: ({ id, o }: { id: number; o: Outcome | null }) => setManualOutcome(id, o),
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries({ queryKey: ["today"] }),
  });
  if (items.length === 0)
    return <p className="text-[13px] text-muted-foreground">Nothing logged in the last 14 days.</p>;
  return (
    <ul className="divide-y">
      {items.map((x) => {
        const Icon = ICON[x.channel] ?? Mail;
        return (
          <li key={x.id} className="space-y-1.5 py-3 first:pt-0 last:pb-0">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px]">
              <Icon className="size-4 text-muted-foreground" />
              {x.company_id ? (
                <Link href={`/companies/${encodeURIComponent(x.company_id)}`} className="font-medium hover:underline">
                  {x.company_name}
                </Link>
              ) : (
                <span className="font-medium">{x.company_name}</span>
              )}
              <span className="text-muted-foreground">{x.person}</span>
              <span className="ml-auto text-xs text-muted-foreground">{x.happened_on}</span>
            </div>
            {x.note && <p className="text-[13px] text-muted-foreground">{x.note}</p>}
            <OutcomeChips value={x.outcome} pending={m.isPending} onChange={(o) => m.mutate({ id: x.id, o })} />
          </li>
        );
      })}
    </ul>
  );
}

// Every contact with one company as a thread, oldest first: tool emails and DMs, plus what you
// logged by hand. The icon colour is the channel (the same colours as Results), and the channel
// is also written out, so colour is never the only cue.
const CHANNEL: Record<string, { label: string; color: string }> = {
  email: { label: "Email", color: "var(--series-email)" },
  linkedin: { label: "LinkedIn", color: "var(--series-linkedin)" },
  x: { label: "X", color: "var(--series-x)" },
};

export function CompanyTimeline({ id, name }: { id: string; name: string }) {
  const q = useQuery({ queryKey: ["timeline", id], queryFn: () => companyTimeline(id) });
  if (q.error) return <p className="text-[13px] text-destructive">{(q.error as Error).message}</p>;
  if (q.isLoading) return <p className="text-[13px] text-muted-foreground">Loading…</p>;
  const items = [...(q.data ?? [])].reverse();
  if (items.length === 0) return <p className="text-[13px] text-muted-foreground">No contact with {name} yet.</p>;
  return (
    <ol className="space-y-0" aria-label={`Contact with ${name}, oldest first`}>
      {items.map((i, n) => {
        const Icon = ICON[i.channel] ?? Mail;
        const ch = CHANNEL[i.channel] ?? { label: i.channel, color: "var(--muted-foreground)" };
        const at = String(i.at);
        const replied = i.status === "REPLIED" || (i.outcome && i.outcome !== "no_reply");
        const last = n === items.length - 1;
        return (
          <li key={`${i.source}-${i.outreach_id ?? i.manual_id}`} className="relative grid grid-cols-[1.75rem_minmax(0,1fr)] gap-x-3 pb-4 last:pb-0">
            {!last && <span aria-hidden className="absolute top-8 bottom-0 left-[13px] w-px bg-border" />}
            <span
              aria-hidden
              className="grid size-7 place-items-center rounded-full border-2 bg-solid"
              style={{ borderColor: ch.color, color: ch.color }}
            >
              <Icon className="size-3.5" />
            </span>
            <div className="min-w-0 text-[13px]">
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
                <span className="font-medium text-foreground/85">{ch.label}</span>
                <span aria-hidden>·</span>
                <time dateTime={at} title={fmtDate(at)}>
                  {relDate(at)}
                </time>
                {i.source === "manual" && <span>· logged by hand</span>}
                {i.status && <StatusBadge value={i.status} />}
              </div>
              <div className="mt-1 rounded-lg rounded-tl-sm border bg-subtle/60 px-3 py-2">
                {i.outreach_id ? (
                  <Link href={`/outreach/${i.outreach_id}`} className="hover:underline">
                    {i.what}
                  </Link>
                ) : (
                  <span className="[overflow-wrap:anywhere]">{i.what}</span>
                )}
              </div>
              {replied && (
                <div className="mt-1.5 flex items-center gap-1.5 pl-3 text-xs">
                  <MessageSquareReply aria-hidden className="size-3.5 text-success" />
                  <span className="font-medium">They replied</span>
                  {i.outcome && (
                    <span className="rounded-full border border-success/40 px-2 text-[11px] text-success">
                      {OUTCOMES.find((o) => o[0] === i.outcome)?.[1] ?? i.outcome}
                    </span>
                  )}
                </div>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
