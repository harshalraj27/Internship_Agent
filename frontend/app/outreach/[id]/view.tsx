"use client";
// One email: the approval card (when drafted), a sentence editor that re-runs the validator,
// the manual-check resolution, and the event log.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useState } from "react";
import { editOutreach, getOutreach, resolveOutreach, type OutreachDetail } from "@/lib/api";
import { LoadError, Section } from "@/components/ui";
import { ApprovalCard, Sentences, StatusBadge } from "@/components/outreach";

const EDITABLE = new Set(["READY", "DRAFTED", "NEEDS_HUMAN_EDIT"]);

function Editor({ d }: { d: OutreachDetail }) {
  const qc = useQueryClient();
  const draft = d.draft!;
  const [subject, setSubject] = useState(draft.subject);
  const [texts, setTexts] = useState(draft.sentences.map((s) => s.text));
  const [reason, setReason] = useState("");
  const m = useMutation({
    mutationFn: () =>
      editOutreach(d.id, {
        subject,
        // Only the wording changes; each sentence keeps its kind and its citations.
        sentences: draft.sentences.map((s, i) => {
          const { claims: _claims, ...rest } = s;
          void _claims;
          return { ...rest, text: texts[i] };
        }),
        override_reason: reason.trim() || null,
      }),
    onSuccess: (x) => {
      qc.setQueryData(["outreach", d.id], x);
      qc.invalidateQueries({ queryKey: ["today"] });
    },
  });
  return (
    <Section title="Edit wording (validated again on save)">
      <label className="block text-sm">
        Subject
        <input className="mt-1 w-full rounded border px-2 py-1" value={subject} onChange={(e) => setSubject(e.target.value)} />
      </label>
      {draft.sentences.map((s, i) => (
        <label key={i} className="block text-sm">
          <span className="text-xs text-muted-foreground">
            {i + 1}. {s.kind}
            {s.claim_ids?.length ? ` · ${s.claim_ids.join(", ")}` : ""}
          </span>
          <textarea
            className="mt-1 w-full rounded border px-2 py-1"
            rows={2}
            value={texts[i]}
            onChange={(e) => setTexts(texts.map((t, j) => (j === i ? e.target.value : t)))}
          />
        </label>
      ))}
      <label className="block text-sm">
        Override reason (only if you want to keep a version the validator rejects)
        <input className="mt-1 w-full rounded border px-2 py-1" value={reason} onChange={(e) => setReason(e.target.value)} />
      </label>
      <button className="rounded bg-primary px-3 py-1 text-sm text-primary-foreground disabled:opacity-40" disabled={m.isPending} onClick={() => m.mutate()}>
        Save and re-validate
      </button>
      {m.error && <p className="text-sm text-destructive">{(m.error as Error).message}</p>}
      {m.data && <p className="text-sm text-success">Saved: {m.data.status}</p>}
    </Section>
  );
}

function Resolve({ id }: { id: number }) {
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const m = useMutation({
    mutationFn: (sent: boolean) => resolveOutreach(id, sent, note),
    onSettled: () => qc.invalidateQueries(),
  });
  return (
    <Section title="Needs a manual check">
      <p className="text-sm">
        The send may or may not have gone out. Look in Gmail → Sent, then record what you saw. This never resends.
      </p>
      <input className="w-full rounded border px-2 py-1 text-sm" placeholder="note" value={note} onChange={(e) => setNote(e.target.value)} />
      <div className="flex gap-2">
        <button className="rounded border px-3 py-1 text-sm" onClick={() => m.mutate(true)}>It is in Sent</button>
        <button className="rounded border px-3 py-1 text-sm" onClick={() => m.mutate(false)}>It is not in Sent</button>
      </div>
      {m.data && <p className="text-sm">{m.data.message}</p>}
      {m.error && <p className="text-sm text-destructive">{(m.error as Error).message}</p>}
    </Section>
  );
}

export default function View({ params }: { params: Promise<{ id: string }> }) {
  const id = Number(use(params).id);
  const q = useQuery({ queryKey: ["outreach", id], queryFn: () => getOutreach(id) });
  if (q.error) return <LoadError error={q.error} />;
  if (!q.data) return <main className="p-6 text-sm text-muted-foreground">Loading…</main>;
  const d = q.data;
  return (
    <main className="mx-auto w-full max-w-5xl p-6 space-y-5">
      <h1 className="flex flex-wrap items-baseline gap-2 text-xl font-semibold">
        <StatusBadge value={d.status} /> {d.kind} · {d.contact_name} · {d.company_name}
        {d.role_title ? ` · ${d.role_title}` : ""}
      </h1>
      {d.status === "DRAFTED" ? (
        <ApprovalCard id={id} />
      ) : (
        d.draft && (
          <Section title={`Draft v${d.draft.version} (${d.draft.origin})`}>
            <p className="text-sm">Subject: {d.draft.subject}</p>
            <Sentences sentences={d.draft.sentences} />
            {d.draft.errors.length > 0 && (
              <ul className="list-disc pl-5 text-sm text-destructive">
                {d.draft.errors.map((e, i) => (
                  <li key={i}>{e}</li>
                ))}
              </ul>
            )}
          </Section>
        )
      )}
      {d.last_errors.length > 0 && !d.draft && (
        <Section title="Last validator errors">
          <ul className="list-disc pl-5 text-sm text-destructive">
            {d.last_errors.map((e, i) => (
              <li key={i}>{e}</li>
            ))}
          </ul>
        </Section>
      )}
      {d.draft && EDITABLE.has(d.status) && <Editor key={`${d.draft.version}`} d={d} />}
      {d.status === "NEEDS_MANUAL_CHECK" && <Resolve id={id} />}
      <Section title="Events">
        {d.events.length === 0 ? (
          <p className="text-sm text-muted-foreground">None yet.</p>
        ) : (
          <ul className="space-y-1 text-sm">
            {d.events.map((e, i) => (
              <li key={i}>
                <span className="text-muted-foreground">{new Date(e.at).toLocaleString()}</span> {e.kind}{" "}
                <span className="text-xs text-muted-foreground/70">{JSON.stringify(e.details)}</span>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </main>
  );
}