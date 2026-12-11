"use client";
// The approval card: the exact email read back from Gmail, why this person, where the contact
// came from, the claims behind each sentence (hover), the attachment, and the one button that
// sends. Used on Today and on the outreach detail page.
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { approveAndSend, cancelOutreach, getOutreach, resetOutreach, type SentenceOut } from "@/lib/api";

const STATUS_COLORS: Record<string, string> = {
  QUEUED: "bg-zinc-100 text-zinc-700",
  AWAITING_AI: "bg-blue-100 text-blue-800",
  READY: "bg-blue-100 text-blue-800",
  DRAFTED: "bg-amber-100 text-amber-800",
  NEEDS_HUMAN_EDIT: "bg-red-100 text-red-800",
  SENDING: "bg-amber-200 text-amber-900",
  NEEDS_MANUAL_CHECK: "bg-red-100 text-red-800",
  SENT: "bg-green-100 text-green-800",
  REPLIED: "bg-emerald-200 text-emerald-900",
  BOUNCED: "bg-red-200 text-red-900",
  CANCELLED: "bg-zinc-200 text-zinc-500",
};

export function StatusBadge({ value }: { value: string }) {
  return (
    <span className={`rounded px-2 py-0.5 text-xs font-medium whitespace-nowrap ${STATUS_COLORS[value] ?? "bg-zinc-100"}`}>
      {value}
    </span>
  );
}

const KIND_STYLE: Record<string, string> = {
  candidate_fact: "border-l-4 border-green-500",
  opportunity_fact: "border-l-4 border-blue-500",
  company_fact: "border-l-4 border-purple-500",
  connective: "border-l-4 border-zinc-200",
  link: "border-l-4 border-green-300",
};

function support(s: SentenceOut): string {
  if (s.kind === "candidate_fact" || s.kind === "link") return (s.claims ?? []).map((c) => `${c.id}: ${c.text}`).join("\n");
  if (s.kind === "opportunity_fact") return `JD quote: “${s.jd_quote}”`;
  if (s.kind === "company_fact") return `Page ${s.page_id} quote: “${s.page_quote}”`;
  return "connective (no facts allowed)";
}

export function Sentences({ sentences }: { sentences: SentenceOut[] }) {
  return (
    <ol className="space-y-1 text-sm">
      {sentences.map((s, i) => (
        <li key={i} className={`pl-2 ${KIND_STYLE[s.kind] ?? ""}`} title={support(s)}>
          {s.text}{" "}
          <span className="text-xs text-zinc-400">
            {s.kind === "candidate_fact" || s.kind === "link" ? `${s.kind === "link" ? "link · " : ""}${(s.claim_ids ?? []).join(", ")}` : s.kind.replace("_", " ")}
          </span>
        </li>
      ))}
    </ol>
  );
}

export function ApprovalCard({ id }: { id: number }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["outreach", id], queryFn: () => getOutreach(id) });
  const [confirming, setConfirming] = useState(false);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["outreach", id] });
    qc.invalidateQueries({ queryKey: ["today"] });
  };
  const sendIt = useMutation({
    mutationFn: (hash: string) => approveAndSend(id, hash),
    onSettled: refresh,
  });
  const reset = useMutation({ mutationFn: () => resetOutreach(id), onSettled: refresh });
  const cancel = useMutation({ mutationFn: () => cancelOutreach(id, "cancelled on Today"), onSettled: refresh });

  if (q.isLoading) return <div className="rounded-lg border bg-white p-4 text-sm text-zinc-500">Loading email {id}…</div>;
  if (q.error || !q.data) return <div className="rounded-lg border bg-white p-4 text-red-700">{(q.error as Error)?.message}</div>;
  const d = q.data;
  const r = d.review;
  return (
    <article className="rounded-lg border bg-white p-4 space-y-3">
      <header className="flex flex-wrap items-baseline gap-2">
        <StatusBadge value={d.status} />
        <span className="text-xs uppercase text-zinc-500">{d.kind}</span>
        <Link href={`/outreach/${d.id}`} className="font-medium underline decoration-zinc-300">
          {d.contact_name} · {d.company_name}
          {d.role_title ? ` · ${d.role_title}` : ""}
        </Link>
      </header>
      <dl className="grid grid-cols-[9rem_1fr] gap-x-3 gap-y-1 text-sm">
        <dt className="text-zinc-500">Recipient</dt>
        <dd>
          {d.contact.name} &lt;{d.contact.email}&gt; {d.contact.role ? `· ${d.contact.role}` : ""}
        </dd>
        <dt className="text-zinc-500">Why this person</dt>
        <dd>{d.contact.relevance_note ?? <span className="text-zinc-400">no note</span>}</dd>
        <dt className="text-zinc-500">Contact source</dt>
        <dd>
          {d.contact.source}
          {d.contact.found_on ? ` (${d.contact.found_on})` : ""}
          {d.contact.source_url ? ` · ${d.contact.source_url}` : ""}
        </dd>
        {d.draft && (
          <>
            <dt className="text-zinc-500">Attachment</dt>
            <dd>
              {d.draft.attachment_name ?? "none"}
              {d.draft.attachment_sha256 ? ` · sha256 ${d.draft.attachment_sha256.slice(0, 12)}… · variant ${d.variant_id ?? "?"}` : ""}
            </dd>
          </>
        )}
      </dl>
      {d.draft && (
        <div>
          <div className="text-xs text-zinc-500 pb-1">
            Sentences (hover for the claim or quote behind each; green = about you, blue = JD, purple = company page)
          </div>
          <Sentences sentences={d.draft.sentences} />
          {d.draft.errors.length > 0 && (
            <ul className="mt-2 list-disc pl-5 text-sm text-red-700">
              {d.draft.errors.map((e, i) => (
                <li key={i}>{e}</li>
              ))}
            </ul>
          )}
          {d.draft.warnings.length > 0 && (
            <div className="mt-2 text-sm text-amber-700">
              Style warnings (you can still send):
              <ul className="list-disc pl-5">
                {d.draft.warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </div>
          )}
          {d.draft.override_reason && <p className="text-sm text-amber-700">Override: {d.draft.override_reason}</p>}
        </div>
      )}
      {r && (
        <div className="space-y-2">
          <div className="rounded border bg-zinc-50 p-3 text-sm">
            <div className="text-zinc-500">Subject: <span className="text-zinc-900">{r.subject}</span></div>
            <pre className="mt-2 whitespace-pre-wrap font-sans">{r.body}</pre>
          </div>
          <p className="text-sm font-medium">{r.what_happens}</p>
          {!r.matches_validated && (
            <p className="text-sm text-red-700">
              The Gmail draft differs from the validated version (edited in Gmail?). Reset it, or edit here.
            </p>
          )}
          <div className="flex flex-wrap items-center gap-2">
            {!confirming ? (
              <button
                className="rounded bg-zinc-900 px-3 py-1 text-sm text-white disabled:opacity-40"
                disabled={!r.matches_validated || sendIt.isPending}
                onClick={() => setConfirming(true)}
              >
                Approve &amp; send…
              </button>
            ) : (
              <>
                <span className="text-sm">Send this exact email now?</span>
                <button
                  className="rounded bg-green-700 px-3 py-1 text-sm text-white disabled:opacity-40"
                  disabled={sendIt.isPending}
                  onClick={() => sendIt.mutate(r.live_hash)}
                >
                  Yes, send
                </button>
                <button className="rounded border px-3 py-1 text-sm" onClick={() => setConfirming(false)}>
                  No
                </button>
              </>
            )}
            {!r.matches_validated && (
              <button className="rounded border px-3 py-1 text-sm" onClick={() => reset.mutate()}>
                Reset Gmail draft
              </button>
            )}
            <button className="rounded border px-3 py-1 text-sm text-zinc-600" onClick={() => cancel.mutate()}>
              Cancel email
            </button>
            <span className="text-xs text-zinc-400" title={r.live_hash}>
              hash {r.live_hash.slice(0, 8)}
            </span>
          </div>
          {sendIt.data && <p className="text-sm text-green-800">{sendIt.data.message}</p>}
          {sendIt.error && <p className="text-sm text-red-700">{(sendIt.error as Error).message}</p>}
        </div>
      )}
      {d.review_error && <p className="text-sm text-red-700">Gmail: {d.review_error}</p>}
    </article>
  );
}
