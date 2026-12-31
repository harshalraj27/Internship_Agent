"use client";
// Review mode: every draft waiting for approval, one at a time, full screen, with "3 of 6".
// The list is fixed when review starts, so approving or skipping one does not reshuffle it.
// Keys: a approve · s then 1–5 skip with a reason · e edit · → / j next · ← / k back · Esc close.
// Approving is the same as on the card: the exact version shown, then Undo, the send window and
// the daily cap (decision 025). Nothing here sends by itself.
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { ArrowLeft, ArrowRight, CheckCircle2, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { ApprovalCard, useApprove, type CardMode } from "@/components/outreach";
import { SKIP_REASONS, cancelOutreach, type OutreachDetail, type OutreachRow } from "@/lib/api";
import { cn } from "@/lib/utils";

type Done = "approved" | "skipped";

function typing(t: EventTarget | null) {
  const el = t as HTMLElement | null;
  return !!el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));
}

function Kbd({ children }: { children: React.ReactNode }) {
  return <kbd className="rounded border bg-subtle px-1.5 py-px font-mono text-[11px] text-foreground">{children}</kbd>;
}

export function ReviewMode({ rows, open, onOpenChange }: { rows: OutreachRow[]; open: boolean; onOpenChange: (v: boolean) => void }) {
  const qc = useQueryClient();
  const { approve } = useApprove();
  // The ids are taken when review opens; later refreshes of the queue do not change them.
  const [ids, setIds] = useState<{ id: number; who: string }[]>([]);
  const [i, setI] = useState(0);
  const [mode, setMode] = useState<CardMode>("view");
  const [done, setDone] = useState<Record<number, Done>>({});
  const wasOpen = useRef(false);
  useEffect(() => {
    if (open && !wasOpen.current) {
      setIds(rows.map((r) => ({ id: r.id, who: r.company_name })));
      setI(0);
      setMode("view");
      setDone({});
    }
    wasOpen.current = open;
  }, [open, rows]);

  const total = ids.length;
  const finished = total > 0 && i >= total;
  const cur = finished ? null : ids[Math.min(i, total - 1)];
  const counts = { approved: 0, skipped: 0 };
  Object.values(done).forEach((d) => counts[d]++);

  const mark = useCallback((id: number, what: Done) => {
    setDone((x) => ({ ...x, [id]: what }));
    setMode("view");
    setI((k) => k + 1);
  }, []);

  // Keyboard. Ignored while typing in a field or with a modifier held.
  const state = useRef({ cur, mode, i, total });
  useEffect(() => {
    state.current = { cur, mode, i, total };
  });
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (typing(e.target) || e.ctrlKey || e.metaKey || e.altKey) return;
      const { cur: c, mode: m, i: k, total: n } = state.current;
      if (e.key === "ArrowRight" || e.key === "j") {
        e.preventDefault();
        setMode("view");
        setI(Math.min(n, k + 1));
        return;
      }
      if (e.key === "ArrowLeft" || e.key === "k") {
        e.preventDefault();
        setMode("view");
        setI(Math.max(0, k - 1));
        return;
      }
      if (!c) return;
      if (m === "skip" && /^[1-5]$/.test(e.key)) {
        e.preventDefault();
        const reason = SKIP_REASONS[Number(e.key) - 1][0];
        cancelOutreach(c.id, "skipped on the dashboard", reason)
          .then(() => {
            toast(`${c.who}: skipped (${SKIP_REASONS[Number(e.key) - 1][1]}). Its Gmail draft is left for you.`);
            mark(c.id, "skipped");
          })
          .catch((err) => toast.error((err as Error).message))
          .finally(() => qc.invalidateQueries());
        return;
      }
      if (e.key === "a") {
        const d = qc.getQueryData<OutreachDetail>(["outreach", c.id]);
        const r = d?.review;
        if (!d || d.status !== "DRAFTED" || !r) return toast.warning(`${c.who} is not waiting for approval any more.`);
        if (!r.matches_validated) return toast.warning("The Gmail draft differs from the validated version. Reset or edit it first.");
        approve.mutate({ id: c.id, hash: r.live_hash, who: c.who }, { onSuccess: () => mark(c.id, "approved") });
      } else if (e.key === "s") setMode(m === "skip" ? "view" : "skip");
      else if (e.key === "e") {
        e.preventDefault();
        setMode(m === "edit" ? "view" : "edit");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, approve, qc, mark]);

  const pct = total ? Math.round((Math.min(i, total) / total) * 100) : 0;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        showCloseButton={false}
        // Esc first leaves edit / skip; a second Esc closes review.
        onEscapeKeyDown={(e) => {
          if (mode !== "view" && !typing(e.target)) {
            e.preventDefault();
            setMode("view");
          }
        }}
        className="top-0 left-0 flex h-dvh max-h-dvh w-screen max-w-none translate-x-0 translate-y-0 flex-col gap-0 rounded-none bg-background p-0 ring-0 sm:max-w-none"
      >
        <header className="border-b bg-card">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 sm:px-6">
            <DialogTitle className="text-base font-semibold tracking-tight">
              Review{" "}
              <span className="font-normal text-muted-foreground">
                {finished ? `· ${total} of ${total}` : total ? `· ${i + 1} of ${total}` : ""}
              </span>
            </DialogTitle>
            <DialogDescription className="sr-only">
              One draft at a time. Approve with a, skip with s then a number, edit with e, move with the arrow keys.
            </DialogDescription>
            <div className="hidden items-center gap-3 text-xs text-muted-foreground md:flex">
              <span><Kbd>a</Kbd> approve</span>
              <span><Kbd>s</Kbd>+<Kbd>1–5</Kbd> skip</span>
              <span><Kbd>e</Kbd> edit</span>
              <span><Kbd>←</Kbd> <Kbd>→</Kbd> move</span>
              <span><Kbd>Esc</Kbd> close</span>
            </div>
            <div className="ml-auto flex items-center gap-1">
              <Button variant="ghost" size="icon-sm" aria-label="Previous draft" disabled={i === 0} onClick={() => (setMode("view"), setI(i - 1))}>
                <ArrowLeft />
              </Button>
              <Button variant="ghost" size="icon-sm" aria-label="Next draft" disabled={finished} onClick={() => (setMode("view"), setI(i + 1))}>
                <ArrowRight />
              </Button>
              <Button variant="ghost" size="icon-sm" aria-label="Close review" onClick={() => onOpenChange(false)}>
                <X />
              </Button>
            </div>
          </div>
          <div
            className="h-0.5 bg-muted"
            role="progressbar"
            aria-label="Review progress"
            aria-valuemin={0}
            aria-valuemax={total}
            aria-valuenow={Math.min(i, total)}
          >
            <div className="h-0.5 bg-signal transition-[width] duration-300" style={{ width: `${pct}%` }} />
          </div>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto max-w-6xl px-4 py-6 sm:px-6">
            {cur && (
              <>
                <ol className="mb-5 flex flex-wrap gap-1" aria-label="Drafts in this review">
                  {ids.map((x, k) => (
                    <li key={x.id}>
                      <button
                        type="button"
                        onClick={() => (setMode("view"), setI(k))}
                        aria-current={k === i ? "step" : undefined}
                        aria-label={`${k + 1}: ${x.who}${done[x.id] ? `, ${done[x.id]}` : ""}`}
                        title={x.who}
                        className={cn(
                          "block h-1.5 w-6 rounded-full transition-colors",
                          done[x.id] === "approved" ? "bg-success" : done[x.id] === "skipped" ? "bg-muted-foreground/40" : "bg-muted",
                          k === i && "ring-2 ring-signal ring-offset-2 ring-offset-background",
                        )}
                      />
                    </li>
                  ))}
                </ol>
                <ApprovalCard
                  key={cur.id}
                  id={cur.id}
                  bare
                  side
                  mode={mode}
                  onMode={setMode}
                  onActed={(what) => mark(cur.id, what)}
                />
              </>
            )}
            {finished && (
              <div className="grid min-h-[50dvh] place-items-center text-center">
                <div className="space-y-3">
                  <CheckCircle2 aria-hidden className="mx-auto size-8 text-success" />
                  <h2 className="text-lg font-semibold tracking-tight">All {total} reviewed</h2>
                  <p className="text-sm text-muted-foreground">
                    {counts.approved} approved · {counts.skipped} skipped · {total - counts.approved - counts.skipped} left as they were.
                    {counts.approved > 0 && " Approved emails go out inside the send window, in the recipient's morning if we know it. Undo is in the Approved list."}
                  </p>
                  <div className="flex justify-center gap-2 pt-1">
                    <Button variant="outline" onClick={() => setI(0)}>Back to the first</Button>
                    <Button onClick={() => onOpenChange(false)}>Close review</Button>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
