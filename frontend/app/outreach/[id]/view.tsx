"use client";
// One email: the approval card (when drafted), a sentence editor that re-runs the validator,
// the manual-check resolution, and the event log.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useState } from "react";
import { editOutreach, getOutreach, resolveOutreach, type OutreachDetail } from "@/lib/api";
import Link from "next/link";
import { CompanyLink, LoadError, Page, Section, fmtTime } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { ApprovalCard, Sentences, StatusBadge } from "@/components/outreach";
import { EditDiffSection } from "@/components/edit-diff";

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
    <Section title="Edit wording" action={<span className="text-xs text-muted-foreground">checked again on save</span>}>
      <div className="space-y-1.5">
        <Label htmlFor="ed-subject">Subject</Label>
        <Input id="ed-subject" value={subject} onChange={(e) => setSubject(e.target.value)} />
      </div>
      {draft.sentences.map((s, i) => (
        <div key={i} className="space-y-1.5">
          <Label htmlFor={`ed-s${i}`} className="font-normal text-muted-foreground">
            {i + 1}. {s.kind}
            {s.claim_ids?.length ? <span className="font-mono text-xs"> · {s.claim_ids.join(", ")}</span> : null}
          </Label>
          <Textarea
            id={`ed-s${i}`}
            rows={2}
            value={texts[i]}
            onChange={(e) => setTexts(texts.map((t, j) => (j === i ? e.target.value : t)))}
          />
        </div>
      ))}
      <div className="space-y-1.5">
        <Label htmlFor="ed-override">Override reason</Label>
        <Input id="ed-override" value={reason} onChange={(e) => setReason(e.target.value)} />
        <p className="text-xs text-muted-foreground">Only if you want to keep a version the validator rejects.</p>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button disabled={m.isPending} onClick={() => m.mutate()}>
          {m.isPending ? "Saving…" : "Save and re-validate"}
        </Button>
        {m.data && <span role="status" className="text-sm text-success">Saved: {m.data.status}</span>}
      </div>
      {m.error && <p className="text-sm text-destructive">{(m.error as Error).message}</p>}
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
      <Input aria-label="Note" placeholder="Note (what you saw)" value={note} onChange={(e) => setNote(e.target.value)} />
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" disabled={m.isPending} onClick={() => m.mutate(true)}>It is in Sent</Button>
        <Button variant="outline" disabled={m.isPending} onClick={() => m.mutate(false)}>It is not in Sent</Button>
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
  if (!q.data)
    return (
      <Page width="narrow">
        <Skeleton className="h-11 w-72" />
        <Skeleton className="h-64 rounded-lg" />
      </Page>
    );
  const d = q.data;
  return (
    <Page width="narrow">
      <header className="space-y-1.5">
        <p className="text-xs text-muted-foreground">
          <Link href="/pipeline" className="hover:text-foreground hover:underline">
            Outreach
          </Link>{" "}
          / #{d.id}
        </p>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">
            {d.company_id ? <CompanyLink id={d.company_id} name={d.company_name} /> : d.company_name}
          </h1>
          <StatusBadge value={d.status} />
        </div>
        <p className="text-sm text-muted-foreground">
          {d.kind} to {d.contact_name}
          {d.role_title ? ` · ${d.role_title}` : ""}
        </p>
      </header>
      {d.status === "DRAFTED" ? (
        <ApprovalCard id={id} />
      ) : (
        d.draft && (
          <Section title={<>Draft v{d.draft.version} <span className="font-normal text-muted-foreground">· {d.draft.origin}</span></>}>
            <p className="text-sm">
              <span className="text-muted-foreground">Subject</span> {d.draft.subject}
            </p>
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
      {d.draft && <EditDiffSection id={id} version={d.draft.version} />}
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
      <Section flush title="Events">
        {d.events.length === 0 ? (
          <p className="px-4 py-3 text-sm text-muted-foreground">None yet.</p>
        ) : (
          <ol className="divide-y text-sm">
            {d.events.map((e, i) => (
              <li key={i} className="grid gap-x-4 gap-y-0.5 px-4 py-2.5 sm:grid-cols-[11rem_minmax(0,1fr)]">
                <time dateTime={e.at} className="text-xs text-muted-foreground tabular-nums sm:pt-0.5">
                  {fmtTime(e.at)}
                </time>
                <div className="min-w-0">
                  <span className="font-medium">{e.kind}</span>
                  <div className="mt-0.5 font-mono text-xs break-all text-muted-foreground/80">{JSON.stringify(e.details)}</div>
                </div>
              </li>
            ))}
          </ol>
        )}
      </Section>
    </Page>
  );
}