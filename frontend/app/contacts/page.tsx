"use client";
// Contacts you found (a source note is required; no approval). Add one, paste a CSV, blacklist,
// and queue an email for the next composition batch.
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { addContact, importContacts, listContacts, listOpportunities, listProposedContacts, queueOutreach, setContactStatus, type Contact, type ContactIn, type QueueIn } from "@/lib/api";
import { Upload, UserPlus } from "lucide-react";
import { toast } from "sonner";
import { CompanyIcon } from "@/components/company-icon";
import { CopyButton } from "@/components/contacts";
import { Count, Empty, LoadError, Notice, Page, PageHeader, Pill, SearchField, Section, Segmented, Select, fmtDate } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { KIND, byMatch } from "@/lib/stages";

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
    <div className="space-y-4">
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
      {m.error && <p className="text-[13px] text-destructive">{(m.error as Error).message}</p>}
    </div>
  );
}

function CsvImport() {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const m = useMutation({ mutationFn: () => importContacts(text), onSettled: () => qc.invalidateQueries({ queryKey: ["contacts"] }) });
  return (
    <div className="space-y-3">
      <p className="text-xs text-muted-foreground">Columns: company, contact_name, email, role, source, found_on, relevance_note (source required; rows without email are kept but never emailed). Re-importing is safe.</p>
      <Textarea aria-label="CSV rows" className="font-mono text-xs" rows={4} value={text} onChange={(e) => setText(e.target.value)} />
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="outline" disabled={!text.trim() || m.isPending} onClick={() => m.mutate()}>Import</Button>
        {m.data && <span role="status" className="text-[13px]">Added {m.data.added.length}, skipped {m.data.skipped.length}, failed {m.data.failed.length}{m.data.failed.length ? `: ${m.data.failed.join("; ")}` : ""}</span>}
      </div>
      {m.error && <p className="text-[13px] text-destructive">{(m.error as Error).message}</p>}
    </div>
  );
}

function QueueForm({ c }: { c: Contact }) {
  const qc = useQueryClient();
  const [kind, setKind] = useState<QueueIn["kind"]>("speculative");
  const [job, setJob] = useState("");
  const roles = useQuery({ queryKey: ["opportunities"], queryFn: listOpportunities });
  const open = (roles.data ?? []).filter((o) => o.status !== "CLOSED" && o.status !== "SKIPPED").sort(byMatch);
  // Roles at this person's company first.
  const jobs = [...open.filter((o) => o.company_id === c.company_id), ...open.filter((o) => o.company_id !== c.company_id)];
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
  const needsJob = kind !== "speculative" && kind !== "x_dm";
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
      <div className="flex flex-wrap gap-4">
        <div className="space-y-1.5">
          <Label htmlFor="q-kind">Kind of message</Label>
          <Select id="q-kind" value={kind} onChange={(e) => setKind(e.target.value as QueueIn["kind"])}>
            {(["speculative", "cold", "referral", "application", "x_dm"] as const).map((k) => <option key={k} value={k}>{KIND[k]}</option>)}
          </Select>
        </div>
        {needsJob && (
          <div className="min-w-0 flex-1 space-y-1.5">
            <Label htmlFor="q-job">Role</Label>
            <Select id="q-job" className="w-full max-w-xs" required value={job} onChange={(e) => setJob(e.target.value)}>
              <option value="">Pick a role</option>
              {jobs.map((o) => <option key={o.id} value={o.id}>{o.company_name}: {o.title}</option>)}
            </Select>
          </div>
        )}
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="q-why">Override reason</Label>
        <Input id="q-why" placeholder="Only if a rule blocks it, such as a recent contact" value={override} onChange={(e) => setOverride(e.target.value)} />
      </div>
      {m.error && <Notice tone="danger" title="Not queued">{(m.error as Error).message}</Notice>}
      {m.data ? (
        <Notice tone="info" title={`Queued as #${m.data.id}`}>It is written in the next batch. <Link href={`/outreach/${m.data.id}`} className="underline">Open it</Link></Notice>
      ) : (
        <Button type="submit" disabled={m.isPending || (needsJob && !job)}>{m.isPending ? "Queueing…" : "Queue message"}</Button>
      )}
    </form>
  );
}

function Pop({ title, note, button, children }: { title: string; note: string; button: React.ReactNode; children: React.ReactNode }) {
  return (
    <Dialog>
      <DialogTrigger asChild>{button}</DialogTrigger>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader><DialogTitle>{title}</DialogTitle><DialogDescription>{note}</DialogDescription></DialogHeader>
        {children}
      </DialogContent>
    </Dialog>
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
        <p className="px-4 py-3 text-[13px] text-muted-foreground">Nothing proposed. Run <code>uv run ia contact propose</code>.</p>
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

const PAGE = 60;
const STATES = [
  { key: "email", label: "Can email" }, { key: "none", label: "No address" }, { key: "blocked", label: "Blocked" }, { key: "all", label: "All" }, { key: "proposed", label: "Found by the tool" },
];
const inState = (c: Contact, s: string) => s === "all" || (s === "blocked" ? c.status === "blacklisted" : s === "email" ? c.sendable : c.status !== "blacklisted" && !c.email);
const SOURCE: Record<string, string> = { "auto: yc_page": "Y Combinator page", "auto: page": "Company website", "auto: hn": "Hacker News post", "auto: github": "GitHub profile", "auto: founder_site": "Founder's website", x_post: "X post" };
const sourceLabel = (s: string) => SOURCE[s] ?? s;

export default function ContactsPage() {
  const [state, setState] = useState("email");
  const [find, setFind] = useState("");
  const [n, setN] = useState(PAGE);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["contacts"], queryFn: () => listContacts() });
  const status = useMutation({
    mutationFn: (x: { id: number; s: "active" | "blacklisted" }) => setContactStatus(x.id, x.s),
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries({ queryKey: ["contacts"] }),
  });
  if (q.error) return <LoadError error={q.error} />;
  const all = q.data ?? [];
  const words = find.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = all.filter((c) => inState(c, state) && words.every((w) => `${c.name} ${c.email ?? ""} ${c.company_name} ${c.role ?? ""}`.toLowerCase().includes(w)));
  const pick = (v: string) => { setState(v); setN(PAGE); };
  return (
    <Page>
      <PageHeader title="Contacts" sub="Everyone you could write to, with where each address was published. Nobody is guessed.">
        <Pop title="Paste a CSV" note="Re-importing is safe." button={<Button variant="outline" size="sm"><Upload /> Import CSV</Button>}><CsvImport /></Pop>
        <Pop title="Add a contact" note="A source is required, so you can always say where you found them." button={<Button size="sm"><UserPlus /> Add contact</Button>}><AddForm /></Pop>
      </PageHeader>
      <div className="flex flex-wrap items-center gap-3">
        <Segmented label="Contacts" value={state} onChange={pick} items={STATES.map((x) => ({ ...x, count: x.key === "proposed" || !q.data ? undefined : all.filter((c) => inState(c, x.key)).length }))} />
        {state !== "proposed" && <SearchField className="sm:ml-auto" value={find} onChange={(v) => { setFind(v); setN(PAGE); }} placeholder="Search name, email or company" />}
      </div>
      {state === "proposed" ? <Proposed /> : !q.data ? <Skeleton className="h-96" /> : rows.length === 0 ? (
        <Empty icon={<UserPlus />} title={all.length ? "No contact matches" : "No contacts yet"}>{all.length ? "Try fewer letters, or another group." : "Add one, or run the daily job to find published addresses."}</Empty>
      ) : (
        <div className="overflow-hidden rounded-[14px] bg-card shadow-lit">
          <ul className="divide-y">
            {rows.slice(0, n).map((c) => (
              <li key={c.id} className="grid grid-cols-[2rem_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 px-4 py-2.5 text-[13px] hover:bg-subtle lg:grid-cols-[2rem_minmax(0,1.1fr)_minmax(0,1.2fr)_minmax(0,1.2fr)_6rem_9rem]">
                <CompanyIcon id={c.company_id} name={c.company_name} size="row" />
                <div className="min-w-0"><p className="truncate font-medium">{c.name}</p><p className="truncate text-xs text-muted-foreground">{[c.role, c.company_name].filter(Boolean).join(", ")}</p></div>
                <div className="flex min-w-0 items-center gap-1 max-lg:col-start-2 max-lg:row-start-2">{c.email ? <><span className="truncate">{c.email}</span><CopyButton text={c.email} /></> : <span className="text-xs text-faint">No address</span>}</div>
                <div className="min-w-0 text-xs text-muted-foreground max-lg:hidden">
                  <p className="truncate" title={c.relevance_note ?? undefined}>{c.source_url?.startsWith("https://") ? <a href={c.source_url} target="_blank" rel="noreferrer" className="underline decoration-border underline-offset-2 hover:text-foreground">{sourceLabel(c.source)}</a> : sourceLabel(c.source)}{c.found_on && `, ${fmtDate(c.found_on)}`}</p>
                  {c.relevance_note && <p className="truncate">{c.relevance_note}</p>}
                </div>
                <span className="text-xs text-muted-foreground max-lg:hidden">{c.status === "blacklisted" ? <Pill tone="danger">Blocked</Pill> : c.last_sent_at ? `Sent ${fmtDate(c.last_sent_at)}` : ""}</span>
                <div className="flex justify-end gap-1 max-lg:col-start-3 max-lg:row-start-1">
                  {(c.sendable || (c.source === "x_post" && c.status === "active")) && (
                    <Pop title={`Write to ${c.name}`} note={`${c.company_name}. Queues a message for the next batch; nothing is sent.`} button={<Button size="xs" variant="outline">Queue</Button>}><QueueForm c={c} /></Pop>
                  )}
                  <Button size="xs" variant="ghost" className="text-muted-foreground" title={c.status === "blacklisted" ? "Allow messages again" : "Never write to this person"} disabled={status.isPending} onClick={() => status.mutate({ id: c.id, s: c.status === "blacklisted" ? "active" : "blacklisted" })}>
                    {c.status === "blacklisted" ? "Unblock" : "Block"}
                  </Button>
                </div>
              </li>
            ))}
          </ul>
          {rows.length > n && <div className="border-t px-2 py-1.5"><Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => setN(n + PAGE)}>Show {Math.min(PAGE, rows.length - n)} more of {rows.length}</Button></div>}
        </div>
      )}
    </Page>
  );
}
