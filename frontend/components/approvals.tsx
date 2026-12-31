"use client";
// The approval queue (a list with a reading pane on wide
// screens, rows that expand on small ones; reading the whole email records it as opened, and only
// opened emails can be ticked for "Approve selected"), and the approved list with Undo.
import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { AlertTriangle, ChevronDown, ChevronRight, Clock, Keyboard, KeyRound, MailCheck, MailOpen, RefreshCw, RotateCcw } from "lucide-react";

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
import { ApprovalCard, useApprove, type CardMode } from "@/components/outreach";
import { Dot, Empty, Notice, Pill } from "@/components/ui";
import { SKIP_REASONS, approveBulk, cancelOutreach, reconnectGmail, type OutreachRow, type SkipReason } from "@/lib/api";
import { useWide } from "@/components/use-wide";
import { cn } from "@/lib/utils";

// Starts `ia gmail auth` on this PC: Google's consent page opens in your browser.
export function ReconnectGmail() {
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
    <Button size="sm" variant="outline" disabled={m.isPending} onClick={() => m.mutate()}>
      <RefreshCw /> Reconnect Gmail
    </Button>
  );
}

// Gmail access in Testing mode lasts 7 days; the sidebar warns at 3 days, with a banner at 2.
export const GMAIL_WARN_DAYS = 3;
export const GMAIL_BANNER_DAYS = 2;

export function GmailBanner({ days }: { days: number | null | undefined }) {
  if (days == null || days > GMAIL_BANNER_DAYS) return null;
  return (
    <Notice icon={<KeyRound />} title={days <= 0 ? "Gmail access has expired" : `Gmail access runs out in ${days} day${days === 1 ? "" : "s"}`} action={<ReconnectGmail />}>
      Sending and syncing stop without it.
    </Notice>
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
  split,
}: {
  split: boolean;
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
  const was = useRef(focused);
  useEffect(() => {
    // Only when the selection moves: opening the page must not scroll past the briefing.
    if (focused && !was.current) ref.current?.scrollIntoView({ block: "nearest" });
    was.current = focused;
  }, [focused]);
  const dups = r.dup_warnings ?? [];
  return (
    <li
      ref={ref}
      data-focused={focused || undefined}
      className={cn(
        "relative transition-colors",
        open ? "bg-accent/60" : focused ? "bg-subtle" : "hover:bg-subtle",
      )}
    >
      {focused && <span aria-hidden className="absolute inset-y-0 left-0 w-0.5 bg-signal" />}
      <div className="flex items-start gap-3 px-4 py-3">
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
              <span className="text-[13px] font-medium">{r.company_name}</span>
              <span className="text-[13px] text-muted-foreground">{r.contact_name}</span>
              {r.opened && <Pill tone="success">opened</Pill>}
              {dups.length > 0 && (
                <span title={dups.join("\n")}>
                  <Pill tone="warning">contacted recently</Pill>
                </span>
              )}
            </div>
            <div className="mt-0.5 truncate text-[13px] text-foreground/85">{r.subject}</div>
            {!(open || split) && <div className="truncate text-[13px] text-muted-foreground">{r.preview}</div>}
            {r.last_error && <div className="mt-1 text-xs text-destructive">Last send attempt: {r.last_error}</div>}
          </div>
          {split ? (
            <ChevronRight aria-hidden className={cn("mt-1 size-4 shrink-0 text-muted-foreground", open && "text-signal")} />
          ) : (
            <ChevronDown aria-hidden className={cn("mt-1 size-4 shrink-0 text-muted-foreground transition-transform", open && "rotate-180")} />
          )}
        </button>
      </div>
      {open && !split && (
        <div className="border-t bg-card px-4 py-4">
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
  const wide = useWide();
  const opened = rows.filter((r) => r.opened);
  const chosen = rows.filter((r) => sel[r.id] && r.opened && r.content_hash);
  const bulk = useMutation({
    mutationFn: () => approveBulk(chosen.map((r) => ({ id: r.id, content_hash: r.content_hash! }))),
    onSuccess: (res) => {
      const ok = res.filter((x) => x.ok).length;
      if (ok) toast.success(`${ok} approved. They go out inside the send window, in the recipient's morning if we know it. Undo is in the Approved list.`);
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
  const state = useRef({ rows, focus, open, mode, sel, wide });
  useEffect(() => {
    state.current = { rows, focus, open, mode, sel, wide };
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
          setOpen(o === r.id && !state.current.wide ? null : r.id);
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
      <div className="p-4">
        <Empty icon={<MailCheck />} title="Nothing waiting for approval">
          New drafts appear here after a batch is processed and Gmail drafts are made.
        </Empty>
      </div>
    );
  const allOpenedChosen = opened.length > 0 && opened.every((r) => sel[r.id]);
  const focusIdx = Math.min(focus, rows.length - 1);
  const list = (
    <ul className="divide-y">
      {rows.map((r, i) => (
        <QueueRow
          key={r.id}
          r={r}
          split={wide}
          open={open === r.id}
          focused={i === focusIdx}
          mode={open === r.id ? mode : "view"}
          onMode={setMode}
          onToggle={() => {
            setFocus(i);
            setMode("view");
            setOpen(wide ? r.id : open === r.id ? null : r.id);
          }}
          checked={!!sel[r.id]}
          onCheck={(v) => setSel({ ...sel, [r.id]: v })}
        />
      ))}
    </ul>
  );
  return (
    <div>
      <div className="flex flex-wrap items-center gap-3 border-b px-4 py-2.5">
        <label className={cn("flex items-center gap-2 text-[13px]", opened.length === 0 && "text-muted-foreground")}>
          <Checkbox
            checked={allOpenedChosen}
            disabled={opened.length === 0}
            onCheckedChange={(v) => setSel(v === true ? Object.fromEntries(opened.map((r) => [r.id, true])) : {})}
          />
          Select all opened ({opened.length})
        </label>
        <button className="hidden items-center gap-1 text-xs text-muted-foreground hover:text-foreground sm:inline-flex" onClick={() => setHelp(!help)}>
          <Keyboard className="size-3.5" /> Keys <kbd className="rounded border bg-subtle px-1 font-mono">?</kbd>
        </button>
        <Button size="sm" className="ml-auto" disabled={chosen.length === 0 || bulk.isPending} onClick={() => setConfirm(true)}>
          Approve selected ({chosen.length})
        </Button>
      </div>
      {help && (
        <div className="grid gap-x-6 gap-y-1 border-b bg-subtle px-4 py-3 text-[13px] sm:grid-cols-2">
          {KEYS.map(([k, v]) => (
            <div key={k} className="flex gap-2">
              <kbd className="w-24 shrink-0 font-mono text-xs text-foreground">{k}</kbd>
              <span className="text-muted-foreground">{v}</span>
            </div>
          ))}
        </div>
      )}
      {wide ? (
        <div className="grid grid-cols-[minmax(0,24rem)_minmax(0,1fr)]">
          <div className="max-h-[calc(100dvh-10rem)] overflow-y-auto border-r">{list}</div>
          <div className="max-h-[calc(100dvh-10rem)] min-w-0 overflow-y-auto px-6 py-5">
            {open !== null && rows.some((r) => r.id === open) ? (
              <ApprovalCard key={open} id={open} bare mode={mode} onMode={setMode} />
            ) : (
              <div className="grid h-full min-h-64 place-items-center text-center text-[13px] text-muted-foreground">
                <div>
                  <MailOpen aria-hidden className="mx-auto mb-2 size-5 text-muted-foreground/70" />
                  Pick an email on the left to read it.
                  <div className="mt-1 text-xs">
                    <kbd className="rounded border bg-subtle px-1 font-mono">j</kbd> /{" "}
                    <kbd className="rounded border bg-subtle px-1 font-mono">k</kbd> to move,{" "}
                    <kbd className="rounded border bg-subtle px-1 font-mono">Enter</kbd> to open
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      ) : (
        list
      )}
      <AlertDialog open={confirm} onOpenChange={setConfirm}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Approve {chosen.length} email(s)?</AlertDialogTitle>
            <AlertDialogDescription>
              Each exact version you opened is approved. They go out only inside the send window and under the daily cap,
              in the recipient&apos;s morning if we know it. You can undo each one until it is sent.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <ul className="max-h-64 space-y-2 overflow-y-auto rounded-lg border bg-muted/40 p-3 text-[13px]">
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
    <ul className="divide-y">
      {rows.map((r) => (
        <li key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 text-[13px]">
          <Dot tone="accent" />
          <Link href={`/outreach/${r.id}`} className="font-medium hover:underline">
            {r.company_name}
          </Link>
          <span className="min-w-0 truncate text-muted-foreground">{r.contact_name}</span>
          <span className="ml-auto flex items-center gap-1.5 text-xs text-muted-foreground">
            <Clock aria-hidden className="size-3.5" /> {r.send_label}
          </span>
          <Button size="sm" variant="ghost" disabled={undo.isPending} onClick={() => undo.mutate(r.id)}>
            <RotateCcw /> Undo
          </Button>
        </li>
      ))}
    </ul>
  );
}
