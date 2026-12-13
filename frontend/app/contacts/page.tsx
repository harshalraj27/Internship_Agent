"use client";
// Contacts you found (a source note is required; no approval). Add one, paste a CSV, blacklist,
// and queue an email for the next composition batch.
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { addContact, importContacts, listContacts, listProposedContacts, queueOutreach, setContactStatus, type Contact, type ContactIn, type QueueIn } from "@/lib/api";
import { LoadError, Section, fmtDate } from "@/components/ui";

const EMPTY: ContactIn = { name: "", company: "", source: "", email: null, role: null, source_url: null, found_on: null, relevance_note: null };
const FIELDS: [keyof ContactIn, string][] = [
  ["name", "Name *"], ["company", "Company *"], ["source", "Where you found them *"], ["email", "Email (exactly as published)"],
  ["role", "Role"], ["source_url", "Source URL"], ["found_on", "Found on (YYYY-MM-DD)"], ["relevance_note", "Why this person"],
];

function AddForm() {
  const qc = useQueryClient();
  const [f, setF] = useState<ContactIn>(EMPTY);
  const m = useMutation({
    mutationFn: () => addContact(f),
    onSuccess: () => { setF(EMPTY); qc.invalidateQueries({ queryKey: ["contacts"] }); },
  });
  return (
    <Section title="Add a contact">
      <div className="grid grid-cols-2 gap-2">
        {FIELDS.map(([k, label]) => (
          <label key={k} className="text-sm">
            {label}
            <input className="mt-1 w-full rounded border px-2 py-1" value={(f[k] as string | null) ?? ""}
              onChange={(e) => setF({ ...f, [k]: e.target.value || (k === "name" || k === "company" || k === "source" ? "" : null) })} />
          </label>
        ))}
      </div>
      <button className="rounded bg-primary px-3 py-1 text-sm text-primary-foreground disabled:opacity-40"
        disabled={m.isPending || !f.name || !f.company || !f.source} onClick={() => m.mutate()}>Add</button>
      {m.error && <p className="text-sm text-destructive">{(m.error as Error).message}</p>}
    </Section>
  );
}

function CsvImport() {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const m = useMutation({ mutationFn: () => importContacts(text), onSettled: () => qc.invalidateQueries({ queryKey: ["contacts"] }) });
  return (
    <Section title="Paste a CSV">
      <p className="text-xs text-muted-foreground">Columns: company, contact_name, email, role, source, found_on, relevance_note (source required; rows without email are kept but never emailed). Re-importing is safe.</p>
      <textarea className="w-full rounded border px-2 py-1 font-mono text-xs" rows={4} value={text} onChange={(e) => setText(e.target.value)} />
      <button className="rounded border px-3 py-1 text-sm disabled:opacity-40" disabled={!text.trim() || m.isPending} onClick={() => m.mutate()}>Import</button>
      {m.data && <p className="text-sm">added {m.data.added.length}, skipped {m.data.skipped.length}, failed {m.data.failed.length}{m.data.failed.length ? `: ${m.data.failed.join("; ")}` : ""}</p>}
      {m.error && <p className="text-sm text-destructive">{(m.error as Error).message}</p>}
    </Section>
  );
}

function QueueForm({ c }: { c: Contact }) {
  const qc = useQueryClient();
  const [kind, setKind] = useState<QueueIn["kind"]>("speculative");
  const [job, setJob] = useState("");
  const [override, setOverride] = useState("");
  const m = useMutation({
    mutationFn: () => queueOutreach({
      contact_id: c.id, kind,
      opportunity_id: kind === "speculative" ? null : Number(job) || null,
      company_id: kind === "speculative" ? c.company_id : null,
      override_reason: override.trim() || null,
    }),
    onSettled: () => qc.invalidateQueries(),
  });
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <select className="rounded border px-1 text-xs" value={kind} onChange={(e) => setKind(e.target.value as QueueIn["kind"])}>
        {["speculative", "cold", "referral", "application", "x_dm"].map((k) => <option key={k}>{k}</option>)}
      </select>
      {kind !== "speculative" && kind !== "x_dm" && <input className="w-16 rounded border px-1 text-xs" placeholder="job id" value={job} onChange={(e) => setJob(e.target.value)} />}
      <input className="w-28 rounded border px-1 text-xs" placeholder="override reason" value={override} onChange={(e) => setOverride(e.target.value)} />
      <button className="rounded border px-2 text-xs" disabled={m.isPending} onClick={() => m.mutate()}>Queue</button>
      {m.data && <Link href={`/outreach/${m.data.id}`} className="text-xs text-success underline">queued #{m.data.id}</Link>}
      {m.error && <span className="text-xs text-destructive">{(m.error as Error).message}</span>}
    </span>
  );
}

// Contacts the tool proposed (Phase 4): an address is used only if it was seen verbatim on a
// fetched page, HN post or public GitHub profile, on the company's own domain. Each row shows
// where. Founder names without an address are listed but can never be emailed.
function Proposed() {
  const q = useQuery({ queryKey: ["contacts", "proposed"], queryFn: listProposedContacts });
  if (q.error) return <LoadError error={q.error} />;
  const rows = q.data ?? [];
  return (
    <Section title={`Proposed by the tool (${rows.length})`}>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-muted-foreground"><th>company</th><th>name</th><th>email</th><th>priority</th><th>seen at (verbatim)</th></tr>
        </thead>
        <tbody>
          {rows.map((c) => (
            <tr key={c.id} className="border-t align-top">
              <td className="py-1 pr-2">{c.company_name}</td>
              <td className="pr-2">{c.name}{c.role ? <div className="text-xs text-muted-foreground">{c.role}</div> : null}</td>
              <td className="pr-2">{c.email ?? <span className="text-muted-foreground/70">no address: not sendable</span>}</td>
              <td className="pr-2 text-muted-foreground">{c.priority}</td>
              <td className="text-xs">
                {c.evidence.map((e, i) => (
                  <div key={i}>
                    <a href={e.url} className="underline decoration-border" target="_blank" rel="noreferrer">{e.source_kind}</a>{" "}
                    <span className="text-muted-foreground">“{e.quote.slice(0, 160)}”</span>
                  </div>
                ))}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Section>
  );
}

export default function ContactsPage() {
  const qc = useQueryClient();
  const [tab, setTab] = useState<"mine" | "proposed">("mine");
  const q = useQuery({ queryKey: ["contacts"], queryFn: () => listContacts() });
  const status = useMutation({
    mutationFn: (x: { id: number; s: "active" | "blacklisted" }) => setContactStatus(x.id, x.s),
    onSettled: () => qc.invalidateQueries({ queryKey: ["contacts"] }),
  });
  if (q.error) return <LoadError error={q.error} />;
  return (
    <main className="mx-auto w-full max-w-6xl p-6 space-y-5">
      <h1 className="text-2xl font-semibold">Contacts</h1>
      <div className="flex gap-2 text-sm">
        {(["mine", "proposed"] as const).map((k) => (
          <button key={k} onClick={() => setTab(k)} className={`rounded border px-3 py-1 ${tab === k ? "bg-primary text-primary-foreground" : ""}`}>
            {k === "mine" ? "All contacts" : "Proposed"}
          </button>
        ))}
      </div>
      {tab === "proposed" ? <Proposed /> : <>
      <Section title={`Contacts (${q.data?.length ?? "…"})`}>
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-muted-foreground"><th>name</th><th>email</th><th>company</th><th>source</th><th>why</th><th>last sent</th><th></th></tr>
          </thead>
          <tbody>
            {(q.data ?? []).map((c) => (
              <tr key={c.id} className={`border-t align-top ${c.status === "blacklisted" ? "text-muted-foreground/70" : ""}`}>
                <td className="py-1 pr-2">{c.name}{c.role ? <div className="text-xs text-muted-foreground">{c.role}</div> : null}</td>
                <td className="pr-2">{c.email ?? <span className="text-muted-foreground/70">no email</span>}</td>
                <td className="pr-2">{c.company_name}</td>
                <td className="pr-2 text-xs">{c.source}{c.found_on ? ` (${c.found_on})` : ""}</td>
                <td className="pr-2 text-xs">{c.relevance_note}</td>
                <td className="pr-2 text-xs">{c.last_sent_at ? fmtDate(c.last_sent_at) : ""}</td>
                <td className="space-y-1">
                  {(c.sendable || (c.source === "x_post" && c.status === "active")) && <QueueForm c={c} />}
                  <button className="block text-xs text-muted-foreground underline"
                    onClick={() => status.mutate({ id: c.id, s: c.status === "blacklisted" ? "active" : "blacklisted" })}>
                    {c.status === "blacklisted" ? "un-blacklist" : "blacklist"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>
      <AddForm />
      <CsvImport />
      </>}
    </main>
  );
}