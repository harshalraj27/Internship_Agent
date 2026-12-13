"use client";
// Add a contact without the CLI (Needs a contact, company page) and the contacts of one company.
// Same rules as `ia contact add`: a source note is required and the address must be one you
// saw published; nothing is guessed. Queueing only creates a QUEUED email for the next batch.
import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Check, Copy, ExternalLink, ListPlus, UserPlus } from "lucide-react";
import { addContact, listContacts, queueOutreach, type Contact, type ContactIn } from "@/lib/api";
import { fmtDate } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

export function CopyButton({ text, label, className }: { text: string; label?: string; className?: string }) {
  const [done, setDone] = useState(false);
  return (
    <Button
      type="button"
      variant="ghost"
      size={label ? "sm" : "icon"}
      className={cn(!label && "size-7", className)}
      aria-label={label ?? `Copy ${text}`}
      title={`Copy ${text}`}
      onClick={() =>
        navigator.clipboard.writeText(text).then(
          () => {
            setDone(true);
            toast.success("Copied", { description: text.length > 80 ? `${text.slice(0, 80)}…` : text });
            setTimeout(() => setDone(false), 1500);
          },
          () => toast.error("Could not copy: the browser blocked the clipboard"),
        )
      }
    >
      {done ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
      {label}
    </Button>
  );
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function blank(company: string): ContactIn {
  return { name: "", company, source: "", email: null, role: null, source_url: null, found_on: null, relevance_note: null };
}

// Inline (no pop-up) so it fits inside a card. `names`: founders we know, one click fills Name.
export function AddContactForm({
  companyId,
  companyName,
  names = [],
  startOpen = false,
}: {
  companyId: string;
  companyName: string;
  names?: { name: string; title?: string | null }[];
  startOpen?: boolean;
}) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(startOpen);
  const [f, setF] = useState<ContactIn>(() => blank(companyId));
  const [added, setAdded] = useState<Contact | null>(null);
  const set = (k: keyof ContactIn, v: string) => setF({ ...f, [k]: k === "name" || k === "source" ? v : v.trim() ? v : null });
  const emailBad = !!f.email && !EMAIL.test(f.email.trim());
  const urlBad = !!f.source_url && !/^https?:\/\//.test(f.source_url.trim());
  // Plain function, not a mutation hook: on Today the card leaves the list once the company has
  // an address, so the toast's button must still work after this component is gone.
  const queueEmail = (c: Contact) =>
    queueOutreach({ contact_id: c.id, kind: "speculative", company_id: c.company_id ?? companyId }).then(
      (o) => {
        toast.success(`Queued #${o.id} for the next batch`, { description: "Export the batch from Today when you are ready." });
        qc.invalidateQueries();
      },
      (e) => toast.error((e as Error).message),
    );
  const add = useMutation({
    mutationFn: () => addContact({ ...f, email: f.email?.trim() || null, source_url: f.source_url?.trim() || null }),
    onSuccess: (c) => {
      toast.success(`Added ${c.name} at ${c.company_name}`, {
        description: c.sendable ? "Queue a speculative email now, or later from Contacts." : "No address: kept, but never emailed.",
        duration: c.sendable ? 12_000 : undefined,
        action: c.sendable ? { label: "Queue email", onClick: () => queueEmail(c) } : undefined,
      });
      setAdded(c);
      setF(blank(companyId));
    },
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries(),
  });
  const [queueing, setQueueing] = useState(false);
  const queue = {
    isPending: queueing,
    mutate: (c: Contact) => {
      setQueueing(true);
      queueEmail(c).finally(() => {
        setQueueing(false);
        setAdded(null);
        setOpen(false);
      });
    },
  };

  if (added)
    return (
      <div className="flex flex-wrap items-center gap-2 rounded-md border border-success/40 bg-success/10 p-2 text-sm">
        <Check className="size-4 text-success" /> Added {added.name}
        {added.email && <span className="text-muted-foreground">{added.email}</span>}
        {added.sendable && (
          <Button size="sm" variant="outline" disabled={queue.isPending} onClick={() => queue.mutate(added)}>
            <ListPlus /> Queue speculative email
          </Button>
        )}
        <Button size="sm" variant="ghost" onClick={() => setAdded(null)}>
          Add another
        </Button>
      </div>
    );
  if (!open)
    return (
      <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
        <UserPlus /> Add contact
      </Button>
    );
  const id = (k: string) => `ac-${companyId}-${k}`;
  return (
    <form
      className="space-y-3 rounded-md border bg-muted/30 p-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (!emailBad && !urlBad) add.mutate();
      }}
    >
      <p className="text-xs text-muted-foreground">
        Adding a contact at <b className="text-foreground">{companyName}</b>. Use an address exactly as you saw it published; never a guessed one.
      </p>
      {names.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <span className="text-muted-foreground">Fill name:</span>
          {names.map((n) => (
            <button
              type="button"
              key={n.name}
              onClick={() => setF({ ...f, name: n.name, role: n.title || f.role })}
              className={cn("rounded-full border px-2 py-0.5", f.name === n.name ? "border-primary bg-primary text-primary-foreground" : "hover:bg-muted")}
            >
              {n.name}
            </button>
          ))}
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor={id("name")}>Name *</Label>
          <Input id={id("name")} required value={f.name} onChange={(e) => set("name", e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor={id("email")}>Email</Label>
          <Input
            id={id("email")}
            type="email"
            inputMode="email"
            aria-invalid={emailBad}
            value={f.email ?? ""}
            onChange={(e) => set("email", e.target.value)}
            placeholder="exactly as published"
          />
          {emailBad && <p className="text-xs text-destructive">Not an email address.</p>}
        </div>
        <div className="space-y-1">
          <Label htmlFor={id("source")}>Where you found it *</Label>
          <Input id={id("source")} required value={f.source} onChange={(e) => set("source", e.target.value)} placeholder="e.g. company blog footer" />
        </div>
        <div className="space-y-1">
          <Label htmlFor={id("url")}>Source URL</Label>
          <Input id={id("url")} aria-invalid={urlBad} value={f.source_url ?? ""} onChange={(e) => set("source_url", e.target.value)} placeholder="https://…" />
          {urlBad && <p className="text-xs text-destructive">Start with https://</p>}
        </div>
        <div className="space-y-1 sm:col-span-2">
          <Label htmlFor={id("role")}>Role</Label>
          <Input id={id("role")} value={f.role ?? ""} onChange={(e) => set("role", e.target.value)} placeholder="optional" />
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" disabled={add.isPending || !f.name.trim() || !f.source.trim() || emailBad || urlBad}>
          <UserPlus /> Add
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

export function CompanyContacts({ id, name }: { id: string; name: string }) {
  const q = useQuery({ queryKey: ["contacts", "company", id], queryFn: () => listContacts(id) });
  const rows = q.data ?? [];
  return (
    <div className="space-y-3">
      {q.isLoading && <p className="text-sm text-muted-foreground">Loading…</p>}
      {q.data && rows.length === 0 && <p className="text-sm text-muted-foreground">No contacts yet.</p>}
      {rows.length > 0 && (
        <ul className="divide-y rounded-md border text-sm">
          {rows.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
              <span className="font-medium">{c.name}</span>
              {c.role && <span className="text-muted-foreground">{c.role}</span>}
              {c.email ? (
                <span className="inline-flex items-center gap-0.5 font-mono text-xs">
                  {c.email}
                  <CopyButton text={c.email} />
                </span>
              ) : (
                <span className="text-xs text-muted-foreground/70">no address</span>
              )}
              {c.status !== "active" && <span className="rounded border px-1.5 text-xs text-muted-foreground">{c.status}</span>}
              <span className="ml-auto inline-flex items-center gap-3 text-xs text-muted-foreground">
                {c.last_sent_at && <span>last sent {fmtDate(c.last_sent_at)}</span>}
                {c.source_url?.startsWith("https://") ? (
                  <a href={c.source_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 underline decoration-border">
                    {c.source} <ExternalLink className="size-3" />
                  </a>
                ) : (
                  <span>{c.source}</span>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
      <AddContactForm companyId={id} companyName={name} />
      <p className="text-xs text-muted-foreground">
        Queue or blacklist from <Link href="/contacts" className="underline">Contacts</Link>.
      </p>
    </div>
  );
}
