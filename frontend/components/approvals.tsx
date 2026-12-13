"use client";
// Today's top half: the status strip, the approval queue (compact rows; expand to read the whole
// email, which records it as opened; only opened emails can be ticked for "Approve selected"),
// and the approved list with Undo until the send starts.
import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { AlertTriangle, ChevronDown, Clock, Inbox, Keyboard, KeyRound, MailCheck, RefreshCw, RotateCcw, Send } from "lucide-react";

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
import { ApprovalCard, StatusBadge, useApprove, type CardMode } from "@/components/outreach";
import { Empty } from "@/components/ui";
import { SKIP_REASONS, approveBulk, cancelOutreach, reconnectGmail, type OutreachRow, type SkipReason, type Today } from "@/lib/api";
import { cn } from "@/lib/utils";

function Stat({
  icon: Icon,
  label,
  value,
  sub,
  tone,
  children,
  action,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: React.ReactNode;
  sub?: React.ReactNode;
  tone?: "danger" | "warn";
  children?: React.ReactNode;
  action?: React.ReactNode;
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
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

// Starts `ia gmail auth` on this PC: Google's consent page opens in your browser.
function ReconnectGmail() {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: reconnectGmail,
    onSuccess: (r) => {
      toast.info(r.message, { duration: 15000 });
      setTimeout(() => qc.invalidateQueries({ queryKey: ["today"] }), 60000);
    },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <Button size="sm" variant="outline" className="h-7 text-xs" disabled={m.isPending} onClick={() => m.mutate()}>
      <RefreshCw className="size-3.5" /> Re-connect Gmail
    </Button>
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
        action={<ReconnectGmail />}
        label="Gmail token"
        tone={gmailDays != null && gmailDays <= 7 ? "danger" : undefined}
        value={gmailDays == null ? "—" : `${gmailDays} d`}
        sub={gmailDays != null && gmailDays <= 7 ? "re-connect before it runs out" : "left before re-consent"}
      />
    </div>
  );
}

function QueueRow({
  r,
  open,
  focused,
  mode,
  onMode,
  onToggle,
  checked,
  onCheck,
}: {
  r: OutreachRow;
  open: boolean;
  focused: boolean;
  mode: CardMode;
  onMode: (m: CardMode) => void;
  onToggle: () => void;
  checked: boolean;
  onCheck: (v: boolean) => void;
}) {
  const ref = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (focused) ref.current?.scrollIntoView({ block: "nearest" });
  }, [focused]);
  const dups = r.dup_warnings ?? [];
  return (
    <li
      ref={ref}
      data-focused={focused || undefined}
      className={cn(
        "rounded-lg border bg-card transition-colors",
        open && "border-primary/40",
        focused && "ring-2 ring-ring/60",
      )}
    >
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
          <TooltipContent>{r.opened ? "Select for Approve selected (x)" : "Open the email first to select it"}</TooltipContent>
        </Tooltip>
        <button type="button" onClick={onToggle} className="flex min-w-0 flex-1 items-start gap-3 text-left" aria-expanded={open}>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="font-medium">{r.company_name}</span>
              <span className="text-sm text-muted-foreground">{r.contact_name}</span>
              <span className="text-[11px] uppercase tracking-wide text-muted-foreground/70">{r.kind}</span>
              {r.opened && <span className="rounded bg-success/15 px-1.5 text-[11px] text-success">opened</span>}
              {dups.length > 0 && (
                <span title={dups.join("\n")} className="inline-flex items-center gap-1 rounded bg-warning/15 px-1.5 text-[11px] text-warning">
                  <AlertTriangle className="size-3" /> contacted recently
                </span>
              )}
            </div>
            <div className="mt-0.5 truncate text-sm text-foreground/80">{r.subject}</div>
            {!open && <div className="truncate text-sm text-muted-foreground">{r.preview}</div>}
            {r.last_error && <div className="mt-1 text-xs text-destructive">Last send attempt: {r.last_error}</div>}
          </div>
          <ChevronDown className={cn("mt-1 size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")} />
        </button>
      </div>
      {open && (
        <div className="border-t p-3 sm:p-4">
          <ApprovalCard id={r.id} bare mode={mode} onMode={onMode} />
        </div>
      )}
    </li>
  );
}

const KEYS: [string, string][] = [
  ["j / k", "next / previous email"],
  ["o or Enter", "open or close it"],
  ["a", "approve it (opened emails only)"],
  ["x", "tick it for Approve selected"],
  ["e", "edit the wording"],
  ["s, then 1–5", "skip with a reason"],
  ["Esc", "close edit / skip"],
];

function typing(t: EventTarget | null) {
  const el = t as HTMLElement | null;
  return !!el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));
}

export function ApprovalQueue({ rows }: { rows: OutreachRow[] }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState<number | null>(null);
  const [focus, setFocus] = useState(0);
  const [mode, setMode] = useState<CardMode>("view");
  const [sel, setSel] = useState<Record<number, boolean>>({});
  const [confirm, setConfirm] = useState(false);
  const [help, setHelp] = useState(false);
  const { approve } = useApprove();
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
  const skip = useMutation({
    mutationFn: ({ id, reason }: { id: number; reason: SkipReason }) => cancelOutreach(id, "skipped on the dashboard", reason),
    onSuccess: (r) => toast(`${r.company_name}: skipped (${SKIP_REASONS.find((x) => x[0] === r.skip_reason)?.[1]}).`),
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries(),
  });

  // Keyboard review. Ignored while typing in a field or with a modifier held.
  const state = useRef({ rows, focus, open, mode, sel });
  useEffect(() => {
    state.current = { rows, focus, open, mode, sel };
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (typing(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
      if (document.querySelector('[role="alertdialog"], [role="dialog"]')) return;
      const { rows: rs, focus: f, open: o, mode: m, sel: sl } = state.current;
      if (rs.length === 0) return;
      const i = Math.min(f, rs.length - 1);
      const r = rs[i];
      const go = (n: number) => {
        const k = Math.max(0, Math.min(rs.length - 1, n));
        setFocus(k);
        setMode("view");
        if (o !== null) setOpen(rs[k].id);
      };
      if (m === "skip" && /^[1-5]$/.test(e.key)) {
        e.preventDefault();
        skip.mutate({ id: r.id, reason: SKIP_REASONS[Number(e.key) - 1][0] });
        setMode("view");
        return;
      }
      switch (e.key) {
        case "j":
        case "ArrowDown":
          e.preventDefault();
          go(i + 1);
          break;
        case "k":
        case "ArrowUp":
          e.preventDefault();
          go(i - 1);
          break;
        case "o":
        case "Enter":
          e.preventDefault();
          setOpen(o === r.id ? null : r.id);
          setMode("view");
          break;
        case "a":
          if (!r.opened || !r.content_hash) {
            toast.warning(`Open ${r.company_name} first (o), then approve.`);
            setOpen(r.id);
          } else approve.mutate({ id: r.id, hash: r.content_hash, who: r.company_name });
          break;
        case "x":
          if (r.opened) setSel({ ...sl, [r.id]: !sl[r.id] });
          else toast.warning(`Open ${r.company_name} first (o) to select it.`);
          break;
        case "e":
          e.preventDefault();
          setOpen(r.id);
          setMode("edit");
          break;
        case "s":
          setOpen(r.id);
          setMode("skip");
          break;
        case "Escape":
          setMode("view");
          break;
        case "?":
          setHelp((h) => !h);
          break;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [approve, skip]);

  if (rows.length === 0)
    return (
      <Empty icon={<MailCheck className="size-6" />} title="Nothing waiting for approval">
        New drafts appear here after a batch is processed and Gmail drafts are made.
      </Empty>
    );
  const allOpenedChosen = opened.length > 0 && opened.every((r) => sel[r.id]);
  const focusIdx = Math.min(focus, rows.length - 1);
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
        <button className="hidden items-center gap-1 text-xs text-muted-foreground hover:text-foreground sm:inline-flex" onClick={() => setHelp(!help)}>
          <Keyboard className="size-3.5" /> Keys <kbd className="rounded border px-1 font-mono">?</kbd>
        </button>
        <Button className="ml-auto" disabled={chosen.length === 0 || bulk.isPending} onClick={() => setConfirm(true)}>
          Approve selected ({chosen.length})
        </Button>
      </div>
      {help && (
        <div className="grid gap-x-6 gap-y-1 rounded-lg border bg-muted/40 p-3 text-sm sm:grid-cols-2">
          {KEYS.map(([k, v]) => (
            <div key={k} className="flex gap-2">
              <kbd className="w-24 shrink-0 font-mono text-xs text-foreground">{k}</kbd>
              <span className="text-muted-foreground">{v}</span>
            </div>
          ))}
        </div>
      )}
      <ul className="space-y-2">
        {rows.map((r, i) => (
          <QueueRow
            key={r.id}
            r={r}
            open={open === r.id}
            focused={i === focusIdx}
            mode={open === r.id ? mode : "view"}
            onMode={setMode}
            onToggle={() => {
              setFocus(i);
              setMode("view");
              setOpen(open === r.id ? null : r.id);
            }}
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
          <ul className="max-h-64 space-y-2 overflow-y-auto rounded-lg border bg-muted/40 p-3 text-sm">
            {chosen.map((r) => (
              <li key={r.id}>
                <div className="flex justify-between gap-3">
                  <span className="truncate">
                    {r.contact_name} · {r.company_name}
                  </span>
                  <span className="shrink-0 font-mono text-xs text-muted-foreground">{r.contact_email}</span>
                </div>
                {(r.dup_warnings ?? []).map((w) => (
                  <div key={w} className="flex items-center gap-1 text-xs text-warning">
                    <AlertTriangle className="size-3" /> {w}
                  </div>
                ))}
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
