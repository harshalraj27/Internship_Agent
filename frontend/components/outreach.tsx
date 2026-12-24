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
import { Notice, Pill, type Tone } from "@/components/ui";
import { KIND } from "@/lib/stages";

const STATUS_TONE: Record<string, Tone> = {
  QUEUED: "neutral",
  AWAITING_AI: "info",
  READY: "info",
  DRAFTED: "warning",
  APPROVED: "accent",
  NEEDS_HUMAN_EDIT: "danger",
  SENDING: "warning",
  NEEDS_MANUAL_CHECK: "danger",
  SENT: "success",
  REPLIED: "success",
  BOUNCED: "danger",
  CANCELLED: "faint",
};

const STATUS_LABEL: Record<string, string> = {
  DRAFTED: "Waiting for you",
  AWAITING_AI: "In batch",
};

export function StatusBadge({ value }: { value: string }) {
  const label = STATUS_LABEL[value] ?? value.charAt(0) + value.slice(1).toLowerCase().replaceAll("_", " ");
  return (
    <Pill tone={STATUS_TONE[value] ?? "neutral"} title={value}>
      {label}
    </Pill>
  );
}

const KIND_STYLE: Record<string, string> = {
  candidate_fact: "border-success",
  opportunity_fact: "border-info",
  company_fact: "border-signal",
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
// `side` puts "Why this email" in a column beside the email on wide screens (review mode).
// `onActed` is told when this email was approved or skipped from the card.
export function ApprovalCard({
  id,
  bare = false,
  side = false,
  mode: modeProp,
  onMode,
  onActed,
}: {
  id: number;
  bare?: boolean;
  side?: boolean;
  mode?: CardMode;
  onMode?: (m: CardMode) => void;
  onActed?: (what: "approved" | "skipped") => void;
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

  const shell = bare ? "space-y-5" : "rounded-[14px] bg-card shadow-lit p-5 space-y-5";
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
  const main = (
    <>
      {!bare && (
        <header className="flex flex-wrap items-center gap-2">
          <StatusBadge value={d.status} />
          <span className="text-xs text-muted-foreground">{KIND[d.kind]}</span>
          <Link href={`/outreach/${d.id}`} className="font-medium hover:underline">
            {d.contact_name} · {d.company_name}
            {d.role_title ? ` · ${d.role_title}` : ""}
          </Link>
        </header>
      )}
      {bare && (
        <header className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
          <div className="min-w-0">
            <Link href={`/outreach/${d.id}`} className="text-base font-semibold tracking-tight hover:underline">
              {d.company_name}
            </Link>
            <span className="ml-2 text-sm text-muted-foreground">{KIND[d.kind]}</span>
          </div>
          <StatusBadge value={d.status} />
        </header>
      )}

      {/* The email as it will be sent: what the owner reads first. */}
      {r && (
        <div className="overflow-hidden rounded-[14px] bg-card shadow-lit">
          <dl className="grid grid-cols-[4.5rem_1fr] gap-x-3 gap-y-1 border-b bg-subtle px-4 py-3 text-sm">
            <dt className="text-muted-foreground">To</dt>
            <dd className="min-w-0 break-words">
              {d.contact.name} <span className="text-muted-foreground">&lt;{d.contact.email}&gt;</span>
            </dd>
            <dt className="text-muted-foreground">Subject</dt>
            <dd className="font-medium">{r.subject}</dd>
            {d.draft?.attachment_name && (
              <>
                <dt className="text-muted-foreground">Attached</dt>
                <dd className="flex items-center gap-1.5">
                  <Paperclip aria-hidden className="size-3.5 text-muted-foreground" />
                  {d.draft.attachment_name}
                </dd>
              </>
            )}
          </dl>
          <pre className="max-w-[68ch] px-4 py-4 font-sans text-sm leading-relaxed whitespace-pre-wrap">{r.body}</pre>
        </div>
      )}

      {!r && d.review_error && (
        <Notice tone="warning" title="The Gmail draft cannot be read, so this email cannot be approved here">
          {d.review_error}
        </Notice>
      )}
      <DupWarning warnings={d.dup_warnings} />
      {r && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            {d.status === "DRAFTED" && (
              <Button
                disabled={!r.matches_validated || approve.isPending}
                onClick={() =>
                  approve.mutate({ id, hash: r.live_hash, who: d.company_name }, { onSuccess: () => onActed?.("approved") })
                }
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
          <p className="text-xs text-muted-foreground">{r.what_happens}</p>
          {!r.matches_validated && (
            <p className="text-sm text-destructive">
              The Gmail draft differs from the validated version (edited in Gmail?). Reset it, or edit here.
            </p>
          )}
          {mode === "skip" && (
            <SkipChips
              id={id}
              who={d.company_name}
              onDone={() => {
                setMode("view");
                onActed?.("skipped");
              }}
            />
          )}
        </div>
      )}
      {mode === "edit" && d.draft && (d.status === "DRAFTED" || d.status === "NEEDS_HUMAN_EDIT" || d.status === "READY") && (
        <InlineEditor key={d.draft.version} d={d} onClose={() => setMode("view")} />
      )}
    </>
  );
  const why = (
    <>
      {/* Why this email: who the person is, where the address came from, what backs each sentence. */}
      <section className={cn("space-y-3", side ? "border-t pt-4 lg:border-t-0 lg:pt-0" : "border-t pt-4")}>
        <h3 className="text-xs font-medium text-muted-foreground">Why this email</h3>
        <dl className={cn("grid grid-cols-1 gap-x-4 gap-y-1 text-sm", !side && "sm:grid-cols-[9rem_1fr]", side && "[&_dd]:mb-2")}>
          {!r && (
            <>
              <dt className="text-muted-foreground">Recipient</dt>
              <dd className="break-words">
                {d.contact.name} &lt;{d.contact.email}&gt;
              </dd>
            </>
          )}
          <dt className="text-muted-foreground">Their role</dt>
          <dd>{d.contact.role ?? <span className="text-muted-foreground/70">not recorded</span>}</dd>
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
              Each sentence and what backs it (hover for the claim or quote). Green = about you, blue = job post, orange = company page.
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
              <div className="rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm">
                Style warnings (you can still approve):
                <ul className="list-disc pl-5 text-muted-foreground">
                  {d.draft.warnings.map((w, i) => (
                    <li key={i}>{w}</li>
                  ))}
                </ul>
              </div>
            )}
            {d.draft.override_reason && <p className="text-sm text-warning">Override: {d.draft.override_reason}</p>}
          </div>
        )}
      </section>
    </>
  );
  if (side)
    return (
      <article className={cn(shell, "space-y-0 grid gap-x-8 gap-y-5 lg:grid-cols-[minmax(0,1fr)_minmax(16rem,22rem)]")}>
        <div className="min-w-0 space-y-5">{main}</div>
        <aside className="min-w-0 space-y-3 lg:border-l lg:pl-8">{why}</aside>
      </article>
    );
  return (
    <article className={shell}>
      {main}
      {why}
    </article>
  );
}
