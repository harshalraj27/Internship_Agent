"use client";
// Add from X: paste a post you saw. The tool never opens X; it keeps your pasted text, adds the
// company (or the job), and the poster as a contact without an email address. Queue an x_dm
// for that contact on the Contacts page; you send the DM yourself in X.
import Link from "next/link";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { addFromX, type XIn } from "@/lib/api";
import { Section } from "@/components/ui";

const EMPTY: XIn = { url: "", text: "", as_: "company", company: "", name: null, website: null, title: null, location: null };

export default function AddFromXPage() {
  const [f, setF] = useState<XIn>(EMPTY);
  const m = useMutation({ mutationFn: () => addFromX(f), onSuccess: () => setF(EMPTY) });
  const field = (k: keyof XIn, label: string) => (
    <label className="text-sm">
      {label}
      <input className="mt-1 w-full rounded border px-2 py-1" value={(f[k] as string | null) ?? ""}
        onChange={(e) => setF({ ...f, [k]: e.target.value || (k === "url" || k === "company" || k === "text" ? "" : null) })} />
    </label>
  );
  return (
    <main className="mx-auto w-full max-w-3xl p-6 space-y-5">
      <h1 className="text-2xl font-semibold">Add from X</h1>
      <Section title="Paste a post">
        <div className="flex gap-3 text-sm">
          {(["company", "opportunity"] as const).map((k) => (
            <label key={k} className="inline-flex items-center gap-1">
              <input type="radio" checked={f.as_ === k} onChange={() => setF({ ...f, as_: k })} />
              {k === "company" ? "a company to write to" : "a hiring post (job)"}
            </label>
          ))}
        </div>
        <div className="grid grid-cols-2 gap-2">
          {field("url", "Post URL * (https://x.com/<handle>/status/<id>)")}
          {field("company", "Company *")}
          {field("name", "Poster's name (for “Hi <name>,”)")}
          {field("website", "Company website")}
          {f.as_ === "opportunity" && field("title", "Job title *")}
          {f.as_ === "opportunity" && field("location", "Location as posted *")}
          {f.as_ === "company" && field("location", "Location (optional)")}
        </div>
        <label className="block text-sm">
          Post text * (pasted exactly; DMs may only quote this)
          <textarea className="mt-1 w-full rounded border px-2 py-1" rows={5} value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })} />
        </label>
        <button className="rounded bg-primary px-3 py-1 text-sm text-primary-foreground disabled:opacity-40"
          disabled={m.isPending || !f.url || !f.company || f.text.trim().length < 20 || (f.as_ === "opportunity" && (!f.title || !f.location))}
          onClick={() => m.mutate()}>Add</button>
        {m.error && <p className="text-sm text-destructive">{(m.error as Error).message}</p>}
        {m.data && (
          <p className="text-sm text-success">
            Added post {m.data.id}: company {m.data.company_id}, contact {m.data.contact_id}
            {m.data.opportunity_id ? <> , <Link className="underline" href={`/opportunities/${m.data.opportunity_id}`}>job {m.data.opportunity_id}</Link></> : null}.
            Queue an <b>x_dm</b> for that contact on <Link className="underline" href="/contacts">Contacts</Link>.
          </p>
        )}
      </Section>
    </main>
  );
}
