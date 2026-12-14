"use client";
// Contacts you found (a source note is required; no approval). Add one, paste a CSV, blacklist,
// and queue an email for the next composition batch.
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { addContact, importContacts, listContacts, listProposedContacts, queueOutreach, setContactStatus, type Contact, type ContactIn, type QueueIn } from "@/lib/api";
import { Count, LoadError, Page, PageHeader, Pill, Section, Select, fmtDate } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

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
      <div className="grid gap-3 sm:grid-cols-2">
        {FIELDS.map(([k, label]) => (
          <div key={k} className="space-y-1.5">
            <Label htmlFor={`ct-${k}`}>{label}</Label>
            <Input id={`ct-${k}`} value={(f[k] as string | null) ?? ""}
              onChange={(e) => setF({ ...f, [k]: e.target.value || (k === "name" || k === "company" || k === "source" ? "" : null) })} />
          </div>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button disabled={m.isPending || !f.name || !f.company || !f.source} onClick={() => m.mutate()}>Add contact</Button>
        <span className="text-xs text-muted-foreground">* required. Only an address you saw published, never a guessed one.</span>
      </div>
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
      <Textarea aria-label="CSV rows" className="font-mono text-xs" rows={4} value={text} onChange={(e) => setText(e.target.value)} />
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="outline" disabled={!text.trim() || m.isPending} onClick={() => m.mutate()}>Import</Button>
        {m.data && <span role="status" className="text-sm">Added {m.data.added.length}, skipped {m.data.skipped.length}, failed {m.data.failed.length}{m.data.failed.length ? `: ${m.data.failed.join("; ")}` : ""}</span>}
      </div>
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
    <span className="inline-flex flex-wrap items-center justify-end gap-1.5">
      <Select aria-label={`Kind of message to ${c.name}`} className="h-7 px-1.5 text-xs" value={kind} onChange={(e) => setKind(e.target.value as QueueIn["kind"])}>
        {["speculative", "cold", "referral", "application", "x_dm"].map((k) => <option key={k}>{k}</option>)}
      </Select>
      {kind !== "speculative" && kind !== "x_dm" && <Input aria-label="Job id" className="h-7 w-16 px-1.5 text-xs" placeholder="job id" value={job} onChange={(e) => setJob(e.target.value)} />}
      <Input aria-label="Override reason" className="h-7 w-32 px-1.5 text-xs" placeholder="override reason" value={override} onChange={(e) => setOverride(e.target.value)} />
      <Button size="xs" variant="outline" disabled={m.isPending} onClick={() => m.mutate()}>Queue</Button>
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
    <Section flush title={<>Proposed by the tool <Count n={rows.length} /></>}>
      {rows.length === 0 ? (
        <p className="px-4 py-3 text-sm text-muted-foreground">Nothing proposed. Run <code>uv run ia contact propose</code>.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="data-table min-w-[820px]">
            <thead>
              <tr><th>Company</th><th>Name</th><th>Email</th><th>Priority</th><th>Seen at (verbatim)</th></tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.id}>
                  <td className="font-medium">{c.company_name}</td>
                  <td>{c.name}{c.role ? <div className="text-xs text-muted-foreground">{c.role}</div> : null}</td>
                  <td className="font-mono text-xs">{c.email ?? <span className="font-sans text-muted-foreground/70">no address: not sendable</span>}</td>
                  <td className="text-muted-foreground">{c.priority}</td>
                  <td className="max-w-md space-y-1 text-xs">
                    {c.evidence.map((e, i) => (
                      <div key={i}>
                        <a href={e.url} className="underline decoration-border underline-offset-2 hover:decoration-foreground" target="_blank" rel="noreferrer">{e.source_kind}</a>{" "}
                        <span className="text-muted-foreground">“{e.quote.slice(0, 160)}”</span>
                      </div>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}

export default function ContactsPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["contacts"], queryFn: () => listContacts() });
  const status = useMutation({
    mutationFn: (x: { id: number; s: "active" | "blacklisted" }) => setContactStatus(x.id, x.s),
    onSettled: () => qc.invalidateQueries({ queryKey: ["contacts"] }),
  });
  if (q.error) return <LoadError error={q.error} />;
  const rows = q.data ?? [];
  return (
    <Page width="wide">
      <PageHeader title="Contacts" sub="People you found, each with where you found them. Queue an email or blacklist from here." />
      <Tabs defaultValue="mine" className="gap-6">
        <TabsList variant="line" className="w-full justify-start gap-4 border-b px-0 pb-px">
          <TabsTrigger value="mine" className="flex-none px-0.5 after:bg-primary">All contacts</TabsTrigger>
          <TabsTrigger value="proposed" className="flex-none px-0.5 after:bg-primary">Proposed</TabsTrigger>
        </TabsList>
        <TabsContent value="proposed" className="min-w-0"><Proposed /></TabsContent>
        <TabsContent value="mine" className="min-w-0 space-y-8">
          <Section flush title={<>Contacts <Count n={q.data ? rows.length : "…"} /></>}>
            {q.data && rows.length === 0 ? (
              <p className="px-4 py-3 text-sm text-muted-foreground">No contacts yet. Add one below.</p>
            ) : (
              <div className="max-h-[calc(100dvh-16rem)] overflow-auto">
                <table className="data-table min-w-[960px]">
                  <thead className="sticky top-0 z-10 bg-card">
                    <tr><th>Name</th><th>Email</th><th>Company</th><th>Source and why</th><th>Last sent</th><th className="text-right">Queue</th></tr>
                  </thead>
                  <tbody>
                    {rows.map((c) => (
                      <tr key={c.id} className={c.status === "blacklisted" ? "text-muted-foreground" : undefined}>
                        <td>
                          <span className="font-medium">{c.name}</span>
                          {c.role ? <div className="text-xs text-muted-foreground">{c.role}</div> : null}
                          {c.status === "blacklisted" && <div className="mt-1"><Pill tone="danger">blacklisted</Pill></div>}
                        </td>
                        <td className="font-mono text-xs">{c.email ?? <span className="font-sans text-muted-foreground/70">no email</span>}</td>
                        <td>{c.company_name}</td>
                        <td className="max-w-64 text-xs">
                          {c.source}{c.found_on ? <span className="text-muted-foreground"> ({c.found_on})</span> : ""}
                          {c.relevance_note && <div className="mt-0.5 text-muted-foreground">{c.relevance_note}</div>}
                        </td>
                        <td className="text-xs whitespace-nowrap">{c.last_sent_at ? fmtDate(c.last_sent_at) : ""}</td>
                        <td className="w-80 text-right">
                          <div className="flex flex-col items-end gap-1">
                            {(c.sendable || (c.source === "x_post" && c.status === "active")) && <QueueForm c={c} />}
                            <Button size="xs" variant="ghost" className="text-muted-foreground"
                              onClick={() => status.mutate({ id: c.id, s: c.status === "blacklisted" ? "active" : "blacklisted" })}>
                              {c.status === "blacklisted" ? "Un-blacklist" : "Blacklist"}
                            </Button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Section>
          <div className="grid gap-8 lg:grid-cols-[3fr_2fr]">
            <AddForm />
            <CsvImport />
          </div>
        </TabsContent>
      </Tabs>
    </Page>
  );
}
