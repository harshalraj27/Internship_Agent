"use client";
// Add from X: paste a post you saw. The tool never opens X; it keeps your pasted text, adds the
// company (or the job), and the poster as a contact without an email address. Queue an x_dm
// for that contact on the Contacts page; you send the DM yourself in X.
import Link from "next/link";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { addFromX, type XIn } from "@/lib/api";
import { Page, PageHeader, Section } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

const EMPTY: XIn = { url: "", text: "", as_: "company", company: "", name: null, website: null, title: null, location: null };

export default function AddFromXPage() {
  const [f, setF] = useState<XIn>(EMPTY);
  const m = useMutation({ mutationFn: () => addFromX(f), onSuccess: () => setF(EMPTY) });
  const field = (k: keyof XIn, label: string, hint?: string) => (
    <div className="space-y-1.5">
      <Label htmlFor={`x-${k}`}>{label}</Label>
      <Input
        id={`x-${k}`}
        placeholder={hint}
        value={(f[k] as string | null) ?? ""}
        onChange={(e) => setF({ ...f, [k]: e.target.value || (k === "url" || k === "company" || k === "text" ? "" : null) })}
      />
    </div>
  );
  return (
    <Page width="narrow">
      <PageHeader title="Add from X" sub="Paste a post you saw. The tool never opens X: it keeps your pasted text and adds the poster as a contact without an email address." />
      <Section title="Paste a post">
        <fieldset className="space-y-2">
          <legend className="text-[13px] font-medium">This post is</legend>
          <div className="inline-flex rounded-md border bg-subtle p-0.5 text-[13px]" role="radiogroup">
            {(["company", "opportunity"] as const).map((k) => (
              <label
                key={k}
                className={`cursor-pointer rounded px-3 py-1 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ring ${f.as_ === k ? "bg-popover font-medium" : "text-muted-foreground hover:text-foreground"}`}
              >
                <input type="radio" name="as" className="sr-only" checked={f.as_ === k} onChange={() => setF({ ...f, as_: k })} />
                {k === "company" ? "A company to write to" : "A hiring post (job)"}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="grid gap-3 sm:grid-cols-2">
          {field("url", "Post URL *", "https://x.com/<handle>/status/<id>")}
          {field("company", "Company *")}
          {field("name", "Poster's name", "For “Hi <name>,”")}
          {field("website", "Company website")}
          {f.as_ === "opportunity" && field("title", "Job title *")}
          {f.as_ === "opportunity" && field("location", "Location as posted *")}
          {f.as_ === "company" && field("location", "Location", "Optional")}
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="x-text">Post text *</Label>
          <Textarea id="x-text" rows={5} value={f.text} onChange={(e) => setF({ ...f, text: e.target.value })} />
          <p className="text-xs text-muted-foreground">Pasted exactly: a DM may only quote this text.</p>
        </div>
        <Button
          disabled={m.isPending || !f.url || !f.company || f.text.trim().length < 20 || (f.as_ === "opportunity" && (!f.title || !f.location))}
          onClick={() => m.mutate()}
        >
          {m.isPending ? "Adding…" : "Add post"}
        </Button>
        {m.error && <p className="text-[13px] text-destructive">{(m.error as Error).message}</p>}
        {m.data && (
          <p role="status" className="text-[13px] text-success">
            Added post {m.data.id}: company {m.data.company_id}, contact {m.data.contact_id}
            {m.data.opportunity_id ? <> , <Link className="underline" href={`/opportunities/${m.data.opportunity_id}`}>job {m.data.opportunity_id}</Link></> : null}.
            Queue an <b>x_dm</b> for that contact on <Link className="underline" href="/contacts">Contacts</Link>.
          </p>
        )}
      </Section>
    </Page>
  );
}
