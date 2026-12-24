"use client";
// Review aids (dashboard step 2, decision 026): the inline editor with live validation, skip
// chips with a reason, the cross-channel duplicate warning, and reply-outcome chips.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { AlertTriangle, Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  OUTCOMES,
  SKIP_REASONS,
  cancelOutreach,
  editOutreach,
  previewEdit,
  pushDrafts,
  type OutreachDetail,
  type Outcome,
  type PreviewOut,
  type SkipReason,
} from "@/lib/api";
import { cn } from "@/lib/utils";

export function DupWarning({ warnings, className }: { warnings: string[] | undefined; className?: string }) {
  if (!warnings?.length) return null;
  return (
    <div className={cn("rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm", className)}>
      <div className="flex items-center gap-1.5 font-medium">
        <AlertTriangle aria-hidden className="size-4 text-warning" /> Contacted this company in the last 7 days
      </div>
      <ul className="mt-1 list-disc pl-6 text-foreground/80">
        {warnings.map((w) => (
          <li key={w}>{w}</li>
        ))}
      </ul>
    </div>
  );
}

export function SkipChips({ id, who, onDone }: { id: number; who: string; onDone?: () => void }) {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (r: SkipReason) => cancelOutreach(id, "skipped on the dashboard", r),
    onSuccess: (_, r) => {
      toast(`${who}: skipped (${SKIP_REASONS.find((x) => x[0] === r)?.[1]}). Its Gmail draft is left for you.`);
      onDone?.();
    },
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries(),
  });
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Skip reason">
      <span className="text-sm text-muted-foreground">Skip because:</span>
      {SKIP_REASONS.map(([k, label], i) => (
        <button
          key={k}
          disabled={m.isPending}
          onClick={() => m.mutate(k)}
          className="rounded-full border px-2.5 py-0.5 text-xs text-muted-foreground hover:border-destructive/50 hover:text-destructive"
        >
          <kbd className="mr-1 font-mono text-[10px] opacity-60">{i + 1}</kbd>
          {label}
        </button>
      ))}
    </div>
  );
}

export function OutcomeChips({
  value,
  onChange,
  pending,
}: {
  value: string | null | undefined;
  onChange: (o: Outcome | null) => void;
  pending?: boolean;
}) {
  return (
    <div className="flex flex-wrap gap-1" role="group" aria-label="Reply outcome">
      {OUTCOMES.map(([k, label]) => {
        const on = value === k;
        return (
          <button
            key={k}
            disabled={pending}
            aria-pressed={on}
            onClick={() => onChange(on ? null : k)}
            className={cn(
              "rounded-full border px-2 py-0.5 text-xs transition-colors",
              on
                ? k === "rejected" || k === "no_reply"
                  ? "border-muted-foreground/40 bg-muted text-foreground"
                  : "border-success/50 bg-success/15 text-success"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {label}
          </button>
        );
      })}
    </div>
  );
}

type Sent = OutreachDetail["draft"] extends infer D ? (D extends { sentences: (infer S)[] } ? S : never) : never;

// Only the wording changes; each sentence keeps its kind and citations. Every change is checked
// by the same validator as a save (POST /preview, nothing stored) after a short pause.
export function InlineEditor({ d, onClose }: { d: OutreachDetail; onClose: () => void }) {
  const qc = useQueryClient();
  const draft = d.draft!;
  const [subject, setSubject] = useState(draft.subject);
  const [texts, setTexts] = useState(draft.sentences.map((s) => s.text));
  const [reason, setReason] = useState("");
  const [check, setCheck] = useState<PreviewOut | null>(null);
  const [checking, setChecking] = useState(false);
  const seq = useRef(0);

  const sentences = () =>
    draft.sentences.map((s: Sent, i: number) => {
      const { claims: _claims, ...rest } = s;
      void _claims;
      return { ...rest, text: texts[i] };
    });

  useEffect(() => {
    const n = ++seq.current;
    const t = setTimeout(() => {
      setChecking(true);
      previewEdit(d.id, subject, sentences())
        .then((r) => n === seq.current && setCheck(r))
        .catch((e) => n === seq.current && toast.error((e as Error).message))
        .finally(() => n === seq.current && setChecking(false));
    }, 450);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [subject, texts]);

  const save = useMutation({
    mutationFn: async () => {
      const x = await editOutreach(d.id, { subject, sentences: sentences(), override_reason: reason.trim() || null });
      if (x.status === "READY") await pushDrafts(); // the Gmail draft is updated in place
      return x;
    },
    onSuccess: (x) => {
      toast.success(
        x.status === "READY" ? "Saved and Gmail draft updated. Open it again to approve." : `Saved: ${x.status}`,
      );
      onClose();
    },
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries(),
  });

  const errors = check?.errors ?? [];
  return (
    <div className="-mx-1 space-y-3 rounded-lg border border-signal/30 bg-signal/5 p-3 sm:mx-0 sm:p-4">
      <div className="flex items-center justify-between gap-2">
        <div className="text-sm font-medium">Edit wording</div>
        <div className="flex items-center gap-2 text-xs text-muted-foreground">
          {checking ? (
            <>
              <Loader2 className="size-3.5 animate-spin" /> checking…
            </>
          ) : check ? (
            <span className={errors.length ? "text-destructive" : "text-success"}>
              {errors.length ? `${errors.length} problem(s)` : "valid"} · {check.words} words
            </span>
          ) : null}
        </div>
      </div>
      <label className="block space-y-1 text-sm">
        <span className="text-xs text-muted-foreground">Subject</span>
        <Input value={subject} onChange={(e) => setSubject(e.target.value)} />
      </label>
      {draft.sentences.map((s: Sent, i: number) => (
        <label key={i} className="block space-y-1 text-sm">
          <span className="font-mono text-[11px] text-muted-foreground">
            {i + 1}. {s.kind}
            {s.claim_ids?.length ? ` · ${s.claim_ids.join(", ")}` : ""}
          </span>
          <Textarea
            rows={2}
            value={texts[i]}
            autoFocus={i === 0}
            onChange={(e) => setTexts(texts.map((t, j) => (j === i ? e.target.value : t)))}
          />
        </label>
      ))}
      {errors.length > 0 && (
        <ul className="list-disc rounded-lg bg-destructive/10 py-2 pr-3 pl-7 text-sm text-destructive">
          {errors.map((e) => (
            <li key={e}>{e}</li>
          ))}
        </ul>
      )}
      {(check?.warnings.length ?? 0) > 0 && (
        <ul className="list-disc rounded-lg bg-warning/10 py-2 pr-3 pl-7 text-sm text-warning">
          {check!.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
      {errors.length > 0 && (
        <label className="block space-y-1 text-sm">
          <span className="text-xs text-muted-foreground">Override reason (only to keep a version the validator rejects)</span>
          <Input value={reason} onChange={(e) => setReason(e.target.value)} />
        </label>
      )}
      {check && (
        <details className="text-sm">
          <summary className="cursor-pointer text-muted-foreground">Preview the email</summary>
          <pre className="mt-2 rounded-[14px] bg-card shadow-lit p-3 font-sans whitespace-pre-wrap">{check.body}</pre>
        </details>
      )}
      <div className="flex gap-2">
        <Button size="sm" disabled={save.isPending || (errors.length > 0 && !reason.trim())} onClick={() => save.mutate()}>
          Save
        </Button>
        <Button size="sm" variant="ghost" onClick={onClose}>
          Discard
        </Button>
      </div>
    </div>
  );
}
