"use client";
// Today's top half: the status strip, the approval queue (compact rows; expand to read the whole
// email, which records it as opened; only opened emails can be ticked for "Approve selected"),
// and the approved list with Undo until the send starts.
import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { ChevronDown, Clock, Inbox, KeyRound, MailCheck, RotateCcw, Send } from "lucide-react";

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ApprovalCard, StatusBadge, useApprove } from "@/components/outreach";
import { Empty } from "@/components/ui";
import { approveBulk, type OutreachRow, type Today } from "@/lib/api";
import { cn } from "@/lib/utils";

function Stat({
  icon: Icon,
  label,
  value,
  sub,
  tone,
  children,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: React.ReactNode;
  sub?: React.ReactNode;
  tone?: "danger" | "warn";
  children?: React.ReactNode;
}) {
  return (
    <div
      className={cn(
        "rounded-xl border bg-card p-4",
        tone === "danger" && "border-destructive/50 bg-destructive/10",
        tone === "warn" && "border-warning/40",
      )}
    >
      <div className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
        <Icon className={cn("size-4", tone === "danger" ? "text-destructive" : "text-primary")} />
        {label}
      </div>
      <div className={cn("mt-2 text-2xl font-semibold tabular-nums", tone === "danger" && "text-destructive")}>{value}</div>
      {sub && <div className="mt-0.5 text-xs text-muted-foreground">{sub}</div>}
      {children}
    </div>
  );
}

export function StatusStrip({ t, gmailDays }: { t: Today; gmailDays: number | null | undefined }) {
  const pct = Math.min(100, Math.round((t.sent_today / Math.max(1, t.daily_cap)) * 100));
  const [w0, w1] = t.send_window;
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <Stat icon={Send} label="Sent today" value={<>{t.sent_today}<span className="text-base text-muted-foreground"> / {t.daily_cap}</span></>}>
        <div className="mt-3 h-1.5 rounded-full bg-muted">
          <div className="h-1.5 rounded-full bg-primary" style={{ width: `${pct}%` }} />
        </div>
      </Stat>
      <Stat icon={Inbox} label="Waiting for you" value={t.awaiting_approval.length} sub="drafts to review" />
      <Stat
        icon={Clock}
        label="Approved, not sent"
        value={t.approved.length}
        sub={t.approved.length ? `next: ${t.next_send}` : t.in_window ? `window open ${w0}–${w1}` : `window ${w0}–${w1} IST (closed now)`}
      />
      <Stat
        icon={KeyRound}
        label="Gmail token"
        tone={gmailDays != null && gmailDays <= 7 ? "danger" : undefined}
        value={gmailDays == null ? "—" : `${gmailDays} d`}
        sub={gmailDays != null && gmailDays <= 7 ? "re-connect soon: uv run ia gmail auth" : "left before re-consent"}
      />
    </div>
  );
}

function QueueRow({
  r,
  open,
  onToggle,
  checked,
  onCheck,
}: {
  r: OutreachRow;
  open: boolean;
  onToggle: () => void;
  checked: boolean;
  onCheck: (v: boolean) => void;
}) {
  return (
    <li className={cn("rounded-lg border bg-card transition-colors", open && "border-primary/40")}>
      <div className="flex items-start gap-3 p-3">
        <Tooltip>
          <TooltipTrigger asChild>
            <span className="pt-0.5">
              <Checkbox
                checked={checked}
                disabled={!r.opened}
                onCheckedChange={(v) => onCheck(v === true)}
                aria-label={`Select ${r.company_name}`}
              />
            </span>
          </TooltipTrigger>
          <TooltipContent>{r.opened ? "Select for Approve selected" : "Open the email first to select it"}</TooltipContent>
        </Tooltip>
        <button type="button" onClick={onToggle} className="flex min-w-0 flex-1 items-start gap-3 text-left" aria-expanded={open}>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="font-medium">{r.company_name}</span>
              <span className="text-sm text-muted-foreground">{r.contact_name}</span>
              <span className="text-[11px] uppercase tracking-wide text-muted-foreground/70">{r.kind}</span>
              {r.opened && <span className="rounded bg-success/15 px-1.5 text-[11px] text-success">opened</span>}
            </div>
            <div className="mt-0.5 truncate text-sm text-foreground/80">{r.subject}</div>
            {!open && <div className="truncate text-sm text-muted-foreground">{r.preview}</div>}
            {r.last_error && <div className="mt-1 text-xs text-destructive">Last send attempt: {r.last_error}</div>}
          </div>
          <ChevronDown className={cn("mt-1 size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")} />
        </button>
      </div>
      {open && (
        <div className="border-t p-4">
          <ApprovalCard id={r.id} bare />
        </div>
      )}
    </li>
  );
}

export function ApprovalQueue({ rows }: { rows: OutreachRow[] }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState<number | null>(null);
  const [sel, setSel] = useState<Record<number, boolean>>({});
  const [confirm, setConfirm] = useState(false);
  const opened = rows.filter((r) => r.opened);
  const chosen = rows.filter((r) => sel[r.id] && r.opened && r.content_hash);
  const bulk = useMutation({
    mutationFn: () => approveBulk(chosen.map((r) => ({ id: r.id, content_hash: r.content_hash! }))),
    onSuccess: (res) => {
      const ok = res.filter((x) => x.ok).length;
      if (ok) toast.success(`${ok} approved. They go out after a minute, inside the send window. Undo is in the Approved list.`);
      res.filter((x) => !x.ok).forEach((x) => toast.error(`#${x.id}: ${x.message}`));
      setSel({});
    },
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries(),
  });

  if (rows.length === 0)
    return (
      <Empty icon={<MailCheck className="size-6" />} title="Nothing waiting for approval">
        New drafts appear here after a batch is processed and Gmail drafts are made.
      </Empty>
    );
  const allOpenedChosen = opened.length > 0 && opened.every((r) => sel[r.id]);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <label className={cn("flex items-center gap-2 text-sm", opened.length === 0 && "text-muted-foreground")}>
          <Checkbox
            checked={allOpenedChosen}
            disabled={opened.length === 0}
            onCheckedChange={(v) => setSel(v === true ? Object.fromEntries(opened.map((r) => [r.id, true])) : {})}
          />
          Select all opened ({opened.length})
        </label>
        <span className="text-xs text-muted-foreground">Only emails you have opened can be selected.</span>
        <Button className="ml-auto" disabled={chosen.length === 0 || bulk.isPending} onClick={() => setConfirm(true)}>
          Approve selected ({chosen.length})
        </Button>
      </div>
      <ul className="space-y-2">
        {rows.map((r) => (
          <QueueRow
            key={r.id}
            r={r}
            open={open === r.id}
            onToggle={() => setOpen(open === r.id ? null : r.id)}
            checked={!!sel[r.id]}
            onCheck={(v) => setSel({ ...sel, [r.id]: v })}
          />
        ))}
      </ul>
      <AlertDialog open={confirm} onOpenChange={setConfirm}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Approve {chosen.length} email(s)?</AlertDialogTitle>
            <AlertDialogDescription>
              Each exact version you opened is approved. They go out after a minute, only inside the send window and under
              the daily cap. You can undo each one until it is sent.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <ul className="max-h-64 space-y-1 overflow-y-auto rounded-lg border bg-muted/40 p-3 text-sm">
            {chosen.map((r) => (
              <li key={r.id} className="flex justify-between gap-3">
                <span className="truncate">
                  {r.contact_name} · {r.company_name}
                </span>
                <span className="shrink-0 font-mono text-xs text-muted-foreground">{r.contact_email}</span>
              </li>
            ))}
          </ul>
          <AlertDialogFooter>
            <AlertDialogCancel>Back</AlertDialogCancel>
            <AlertDialogAction onClick={() => bulk.mutate()}>Approve {chosen.length}</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}

export function ApprovedList({ rows }: { rows: OutreachRow[] }) {
  const { undo } = useApprove();
  if (rows.length === 0) return null;
  return (
    <ul className="divide-y rounded-lg border bg-card">
      {rows.map((r) => (
        <li key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 p-3 text-sm">
          <StatusBadge value={r.status} />
          <Link href={`/outreach/${r.id}`} className="font-medium hover:underline">
            {r.company_name}
          </Link>
          <span className="text-muted-foreground">{r.contact_name}</span>
          <span className="ml-auto flex items-center gap-1.5 text-muted-foreground">
            <Clock className="size-3.5" /> Approved · {r.send_label}
          </span>
          <Button size="sm" variant="outline" disabled={undo.isPending} onClick={() => undo.mutate(r.id)}>
            <RotateCcw /> Undo
          </Button>
        </li>
      ))}
    </ul>
  );
}
