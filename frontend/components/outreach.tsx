"use client";
// The approval card: the exact email read back from Gmail, why this person, where the contact
// came from, the claims behind each sentence (hover), the attachment, and Approve.
// Approving never sends by itself (decision 025): the email waits as APPROVED, with Undo, and
// goes out after a minute, inside the send window, under the daily cap.
// Showing the card records that you opened this exact version: bulk approve needs that.
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Check, Paperclip, Pencil, RotateCcw, SkipForward } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { DupWarning, InlineEditor, SkipChips } from "@/components/review";
import {
  approveOutreach,
  getOutreach,
  markOpened,
  resetOutreach,
  undoApproval,
  type SentenceOut,
} from "@/lib/api";
import { cn } from "@/lib/utils";

const STATUS_STYLE: Record<string, string> = {
  QUEUED: "bg-muted text-muted-foreground",
  AWAITING_AI: "bg-info/15 text-info",
  READY: "bg-info/15 text-info",
  DRAFTED: "bg-warning/15 text-warning",
  APPROVED: "bg-primary/15 text-primary",
  NEEDS_HUMAN_EDIT: "bg-destructive/15 text-destructive",
  SENDING: "bg-warning/25 text-warning",
  NEEDS_MANUAL_CHECK: "bg-destructive/15 text-destructive",
  SENT: "bg-success/15 text-success",
  REPLIED: "bg-success/25 text-success",
  BOUNCED: "bg-destructive/25 text-destructive",
  CANCELLED: "bg-muted text-muted-foreground/70",
};

const STATUS_LABEL: Record<string, string> = {
  DRAFTED: "Waiting for you",
  AWAITING_AI: "In batch",
};

export function StatusBadge({ value }: { value: string }) {
  const label = STATUS_LABEL[value] ?? value.charAt(0) + value.slice(1).toLowerCase().replaceAll("_", " ");
  return (
    <span
      title={value}
      className={cn(
        "inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium whitespace-nowrap",
        STATUS_STYLE[value] ?? "bg-muted",
      )}
    >
      {label}
    </span>
  );
}

const KIND_STYLE: Record<string, string> = {
  candidate_fact: "border-success",
  opportunity_fact: "border-info",
  company_fact: "border-primary",
  connective: "border-border",
  link: "border-success/50",
};

function support(s: SentenceOut): string {
  if (s.kind === "candidate_fact" || s.kind === "link") return (s.claims ?? []).map((c) => `${c.id}: ${c.text}`).join("\n");
  if (s.kind === "opportunity_fact") return `JD quote: “${s.jd_quote}”`;
  if (s.kind === "company_fact") return `Page ${s.page_id} quote: “${s.page_quote}”`;
  return "connective (no facts allowed)";
}

export function Sentences({ sentences }: { sentences: SentenceOut[] }) {
  return (
    <ol className="space-y-1.5 text-sm">
      {sentences.map((s, i) => (
        <li key={i} className={cn("border-l-2 pl-3", KIND_STYLE[s.kind])}>
          <Tooltip>
            <TooltipTrigger asChild>
              <span className="cursor-help">{s.text}</span>
            </TooltipTrigger>
            <TooltipContent side="top" className="max-w-md whitespace-pre-wrap">
              {support(s)}
            </TooltipContent>
          </Tooltip>{" "}
          <span className="font-mono text-[11px] text-muted-foreground/70">
            {s.kind === "candidate_fact" || s.kind === "link"
              ? `${s.kind === "link" ? "link · " : ""}${(s.claim_ids ?? []).join(", ")}`
              : s.kind.replace("_", " ")}
          </span>
        </li>
      ))}
    </ol>
  );
}

// Approve with an Undo toast. Shared by the card and the queue.
export function useApprove() {
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries();
  const undo = useMutation({
    mutationFn: (id: number) => undoApproval(id),
    onSuccess: (r) => toast.success(r.message),
    onError: (e) => toast.error((e as Error).message),
    onSettled: refresh,
  });
  const approve = useMutation({
    mutationFn: ({ id, hash }: { id: number; hash: string; who: string }) => approveOutreach(id, hash),
    onSuccess: (r, v) =>
      toast.success(`${v.who}: ${r.message}`, {
        duration: 10000,
        action: { label: "Undo", onClick: () => undo.mutate(v.id) },
      }),
    onError: (e) => toast.error((e as Error).message),
    onSettled: refresh,
  });
  return { approve, undo };
}

export type CardMode = "view" | "edit" | "skip";

// `mode`/`onMode` may be controlled by the queue (keyboard e / s); otherwise the card keeps it.
export function ApprovalCard({
  id,
  bare = false,
  mode: modeProp,
  onMode,
}: {
  id: number;
  bare?: boolean;
  mode?: CardMode;
  onMode?: (m: CardMode) => void;
}) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["outreach", id], queryFn: () => getOutreach(id) });
  const refresh = () => qc.invalidateQueries();
  const { approve, undo } = useApprove();
  const reset = useMutation({ mutationFn: () => resetOutreach(id), onSettled: refresh });
  const [ownMode, setOwnMode] = useState<CardMode>("view");
  const mode = modeProp ?? ownMode;
  const setMode = onMode ?? setOwnMode;

  // You opened this exact version: record it once (bulk approve needs it).
  const marked = useRef<string | null>(null);
  const r = q.data?.review;
  const openHash = q.data?.status === "DRAFTED" && r?.matches_validated ? r.live_hash : null;
  useEffect(() => {
    if (!openHash || marked.current === openHash) return;
    marked.current = openHash;
    markOpened(id, openHash)
      .then(() => qc.invalidateQueries({ queryKey: ["today"] }))
      .catch(() => (marked.current = null));
  }, [id, openHash, qc]);

  const shell = bare ? "space-y-4" : "rounded-xl border bg-card p-5 space-y-4";
  if (q.isLoading)
    return (
      <div className={shell}>
        <Skeleton className="h-5 w-64" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-5/6" />
        <Skeleton className="h-32 w-full" />
      </div>
    );
  if (q.error || !q.data) return <div className={cn(shell, "text-sm text-destructive")}>{(q.error as Error)?.message}</div>;
  const d = q.data;
  return (
    <article className={shell}>
      {!bare && (
        <header className="flex flex-wrap items-center gap-2">
          <StatusBadge value={d.status} />
          <span className="text-xs uppercase tracking-wide text-muted-foreground">{d.kind}</span>
          <Link href={`/outreach/${d.id}`} className="font-medium hover:underline">
            {d.contact_name} · {d.company_name}
            {d.role_title ? ` · ${d.role_title}` : ""}
          </Link>
        </header>
      )}
      <dl className="grid grid-cols-1 gap-x-4 gap-y-1 text-sm sm:grid-cols-[9rem_1fr]">
        <dt className="text-muted-foreground">Recipient</dt>
        <dd className="break-words">
          {d.contact.name} &lt;{d.contact.email}&gt; {d.contact.role ? `· ${d.contact.role}` : ""}
        </dd>
        <dt className="text-muted-foreground">Why this person</dt>
        <dd>{d.contact.relevance_note ?? <span className="text-muted-foreground/70">no note</span>}</dd>
        <dt className="text-muted-foreground">Contact source</dt>
        <dd className="break-all">
          {d.contact.source}
          {d.contact.found_on ? ` (${d.contact.found_on})` : ""}
          {d.contact.source_url ? ` · ${d.contact.source_url}` : ""}
        </dd>
        {d.draft && (
          <>
            <dt className="text-muted-foreground">Attachment</dt>
            <dd className="flex items-center gap-1.5">
              <Paperclip className="size-3.5 text-muted-foreground" />
              {d.draft.attachment_name ?? "none"}
              {d.draft.attachment_sha256 && (
                <span className="font-mono text-xs text-muted-foreground">
                  · {d.draft.attachment_sha256.slice(0, 10)} · {d.variant_id ?? "?"}
                </span>
              )}
            </dd>
          </>
        )}
      </dl>
      {d.draft && (
        <div className="space-y-2">
          <div className="text-xs text-muted-foreground">
            Hover a sentence for the claim or quote behind it. Green = about you, blue = job post, violet = company page.
          </div>
          <Sentences sentences={d.draft.sentences} />
          {d.draft.errors.length > 0 && (
            <ul className="list-disc rounded-lg bg-destructive/10 py-2 pr-3 pl-7 text-sm text-destructive">
              {d.draft.errors.map((e, i) => (
                <li key={i}>{e}</li>
              ))}
            </ul>
          )}
          {d.draft.warnings.length > 0 && (
            <div className="rounded-lg bg-warning/10 p-3 text-sm text-warning">
              Style warnings (you can still approve):
              <ul className="list-disc pl-5">
                {d.draft.warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </div>
          )}
          {d.draft.override_reason && <p className="text-sm text-warning">Override: {d.draft.override_reason}</p>}
        </div>
      )}
      <DupWarning warnings={d.dup_warnings} />
      {mode === "edit" && d.draft && (d.status === "DRAFTED" || d.status === "NEEDS_HUMAN_EDIT" || d.status === "READY") && (
        <InlineEditor key={d.draft.version} d={d} onClose={() => setMode("view")} />
      )}
      {r && (
        <div className="space-y-3">
          <div className="rounded-lg border bg-muted/40 p-4 text-sm">
            <div className="text-muted-foreground">
              Subject: <span className="font-medium text-foreground">{r.subject}</span>
            </div>
            <pre className="mt-3 font-sans leading-relaxed whitespace-pre-wrap">{r.body}</pre>
          </div>
          <p className="text-sm text-muted-foreground">{r.what_happens}</p>
          {!r.matches_validated && (
            <p className="text-sm text-destructive">
              The Gmail draft differs from the validated version (edited in Gmail?). Reset it, or edit here.
            </p>
          )}
          <div className="flex flex-wrap items-center gap-2">
            {d.status === "DRAFTED" && (
              <Button
                disabled={!r.matches_validated || approve.isPending}
                onClick={() => approve.mutate({ id, hash: r.live_hash, who: d.company_name })}
              >
                <Check /> Approve
              </Button>
            )}
            {d.status === "APPROVED" && (
              <Button variant="outline" disabled={undo.isPending} onClick={() => undo.mutate(id)}>
                <RotateCcw /> Undo approval
              </Button>
            )}
            {!r.matches_validated && (
              <Button variant="outline" onClick={() => reset.mutate()}>
                Reset Gmail draft
              </Button>
            )}
            {d.status === "DRAFTED" && d.draft && (
              <Button variant="outline" onClick={() => setMode(mode === "edit" ? "view" : "edit")}>
                <Pencil /> Edit
              </Button>
            )}
            {(d.status === "DRAFTED" || d.status === "APPROVED") && (
              <Button
                variant="ghost"
                className="text-muted-foreground"
                onClick={() => setMode(mode === "skip" ? "view" : "skip")}
              >
                <SkipForward /> Skip
              </Button>
            )}
            <span className="ml-auto font-mono text-xs text-muted-foreground/70" title={r.live_hash}>
              {r.live_hash.slice(0, 8)}
            </span>
          </div>
          {mode === "skip" && <SkipChips id={id} who={d.company_name} onDone={() => setMode("view")} />}
        </div>
      )}
      {d.review_error && <p className="text-sm text-destructive">Gmail: {d.review_error}</p>}
    </article>
  );
}
