"use client";
// People still to reach: best-fit companies without an address, X DMs the tool drafted for you to
// send, and founders' X profiles. The tool never opens LinkedIn or X and never sends a DM.
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { AddContactForm } from "@/components/contacts";
import { StatusBadge } from "@/components/outreach";
import { Section, Segmented } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { dmCopy, dmReply, dmSent, getXFounders, xFounderSent, type DmOut, type TodayExtra, type XFounders } from "@/lib/api";
import { WHERE } from "@/lib/roles";

// An X DM the tool drafted. It never sends it: copy, paste in X yourself, then mark it sent.
function DmCard({ d }: { d: DmOut }) {
  const qc = useQueryClient();
  const done = () => qc.invalidateQueries();
  const copy = useMutation({
    mutationFn: async () => {
      const r = await dmCopy(d.id);
      if (r.text) await navigator.clipboard.writeText(r.text);
      return r;
    },
    onSettled: done,
  });
  const sent = useMutation({
    mutationFn: () => dmSent(d.id),
    onSuccess: () => toast.success(`#${d.id} marked as sent in X`),
    onSettled: done,
  });
  const [replying, setReplying] = useState(false);
  const [said, setSaid] = useState("");
  const reply = useMutation({
    mutationFn: () => dmReply(d.id, said.trim()),
    onSuccess: () => {
      toast.success(`Reply logged for #${d.id}`);
      setReplying(false);
      setSaid("");
    },
    onSettled: done,
  });
  const err = copy.error ?? sent.error ?? reply.error;
  return (
    <li className="space-y-2 px-4 py-3.5 text-[13px]">
      <div className="flex items-center gap-2"><StatusBadge value={d.status} /> <Link className="underline" href={`/outreach/${d.id}`}>#{d.id}</Link> <span className="text-muted-foreground">{d.text?.length ?? 0}/280</span></div>
      <p className="whitespace-pre-wrap">{d.text}</p>
      {(d.warnings ?? []).length > 0 && <p className="text-warning">Style warnings: {(d.warnings ?? []).join("; ")}</p>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" onClick={() => copy.mutate()}>{copy.isSuccess ? "Copied ✓" : "Copy"}</Button>
        <Button size="sm" variant="outline" disabled={d.status !== "DRAFTED" || sent.isPending} onClick={() => sent.mutate()}>I sent it in X</Button>
        {!replying && <Button size="sm" variant="ghost" onClick={() => setReplying(true)}>Log reply</Button>}
      </div>
      {replying && (
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (said.trim()) reply.mutate();
          }}
        >
          <Input autoFocus className="h-8 min-w-0 flex-1" placeholder="What did they say? (short)" value={said} onChange={(e) => setSaid(e.target.value)} onKeyDown={(e) => e.key === "Escape" && setReplying(false)} />
          <Button size="sm" type="submit" disabled={!said.trim() || reply.isPending}>Save</Button>
          <Button size="sm" type="button" variant="ghost" onClick={() => setReplying(false)}>Cancel</Button>
        </form>
      )}
      {err && <p className="text-destructive">{(err as Error).message}</p>}
    </li>
  );
}

// Links open in a new tab; the tool itself never fetches LinkedIn or X.
function Links({ links }: { links: { label: string; url: string }[] }) {
  return (
    <>
      {links.map((l) => (
        <a key={l.label + l.url} href={l.url} target="_blank" rel="noopener noreferrer" className="text-muted-foreground underline decoration-border underline-offset-2 hover:text-foreground">
          {l.label}
        </a>
      ))}
    </>
  );
}

function NeedsContactCard({ c }: { c: TodayExtra["needs_contact"][number] }) {
  return (
    <li className="space-y-1.5 px-4 py-4 text-[13px]">
      <p className="flex flex-wrap items-baseline gap-x-3"><Link href={`/companies/${c.company}`} className="font-semibold hover:underline">{c.name}</Link> <Links links={c.links} /></p>
      <p className="text-foreground/85">{c.one_liner}</p>
      <p className="text-xs text-muted-foreground">{[c.location && (WHERE[c.location] ?? c.location), c.domain?.replaceAll("_", " ") ?? "domain not classified", c.skills.join(", ") || "no skills matched"].filter(Boolean).join(" | ")}</p>
      {c.founders.map((f) => (
        <p key={f.name} className="flex flex-wrap gap-x-3">{f.name}{f.title ? ` (${f.title})` : ""} <Links links={f.links} /></p>
      ))}
      {c.elsewhere.map((e) => <p key={e.email} className="text-muted-foreground">Seen, not used (other domain): {e.email}</p>)}
      <div className="pt-1">
        <AddContactForm companyId={c.company} companyName={c.name} names={c.founders.map((f) => ({ name: f.name, title: f.title }))} />
      </div>
    </li>
  );
}

// Founders' X profiles at companies not contacted yet. You check and send the DM in X yourself.
function XFounderCard({ c }: { c: XFounders["items"][number] }) {
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState<string | null>(null);
  const sent = useMutation({
    mutationFn: (founder: string) => xFounderSent(c.company, founder),
    onSuccess: (_, founder) => {
      toast.success(`Recorded: DM to ${founder} (${c.name})`);
      setConfirm(null);
    },
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries(),
  });
  return (
    <li className="space-y-1.5 px-4 py-3.5 text-[13px]">
      <p><b>{c.name}</b> <span className="text-muted-foreground">{c.one_liner}</span></p>
      <p className="text-xs text-muted-foreground">
        {[c.location ? (WHERE[c.location] ?? c.location) : "location unknown", c.domain.replaceAll("_", " "), c.skills.join(", ") || "no skills matched"].join(" | ")}. Lead with {c.lead_project ?? "any project"}.
      </p>
      {c.founders.map((f) => (
        <p key={f.name} className="flex flex-wrap items-center gap-x-3">
          {f.name}{f.role ? ` (${f.role})` : ""}
          {f.x ? (
            <>
              <a href={f.x} target="_blank" rel="noopener noreferrer" className="underline decoration-border">{f.x.replace("https://x.com/", "@")}</a>
              {f.company_account && <span className="text-muted-foreground">company account</span>}
              {confirm === f.name ? (
                <span className="inline-flex flex-wrap items-center gap-1.5 rounded-md border border-warning/40 bg-warning/10 px-2 py-0.5 text-xs">
                  Record a DM you sent {f.name}? It can&apos;t be undone here.
                  <Button size="sm" className="h-6 px-2 text-xs" disabled={sent.isPending} onClick={() => sent.mutate(f.name)}>Yes, record</Button>
                  <Button size="sm" variant="ghost" className="h-6 px-2 text-xs" onClick={() => setConfirm(null)}>No</Button>
                </span>
              ) : (
                <Button size="sm" variant="outline" className="h-6 px-2 text-xs" onClick={() => setConfirm(f.name)}>Mark sent</Button>
              )}
            </>
          ) : <span className="text-muted-foreground/70">no X link stored</span>}
        </p>
      ))}
      {sent.error && <p className="text-destructive">{(sent.error as Error).message}</p>}
    </li>
  );
}

type Tab = "contact" | "dm" | "x";
const HINT: Record<Tab, string> = {
  contact: "Best fits with no usable address yet. Links open in a new tab.",
  dm: "Copy each one, send it in X yourself, then mark it sent.",
  x: "Best fits you have not contacted, India and remote first. You send each DM in X yourself.",
};
const FIRST = 4;

export function PeopleToReach({ x }: { x: TodayExtra }) {
  const founders = useQuery({ queryKey: ["x-founders"], queryFn: getXFounders });
  const [tab, setTab] = useState<Tab>(x.dms_to_send.length ? "dm" : "contact");
  const [all, setAll] = useState(false);
  const fx = founders.data;
  const list =
    tab === "contact" ? x.needs_contact.map((c) => <NeedsContactCard key={c.company} c={c} />)
    : tab === "dm" ? x.dms_to_send.map((d) => <DmCard key={d.id} d={d} />)
    : (fx?.items ?? []).map((c) => <XFounderCard key={c.company} c={c} />);
  return (
    <Section
      flush
      title="People to reach"
      action={
        <Segmented
          label="People to reach"
          value={tab}
          onChange={(v) => { setTab(v); setAll(false); }}
          items={[
            { key: "contact", label: "Need an address", count: x.needs_contact.length },
            { key: "x", label: "Founders on X", count: fx?.items.length },
            { key: "dm", label: "DMs to send", count: x.dms_to_send.length },
          ]}
        />
      }
    >
      <p className="border-b px-4 py-2.5 text-xs text-muted-foreground">
        {HINT[tab]}{tab === "x" && fx ? ` ${fx.available} companies have a founder link, ${fx.no_x_link} do not.` : ""}
      </p>
      {tab === "x" && founders.error && <p className="px-4 py-3 text-[13px] text-destructive">{(founders.error as Error).message}</p>}
      {list.length === 0 ? (
        <p className="px-4 py-4 text-[13px] text-muted-foreground">{tab === "x" && founders.isLoading ? "Loading…" : "Nobody here right now."}</p>
      ) : (
        <ul className="divide-y">{all ? list : list.slice(0, FIRST)}</ul>
      )}
      {list.length > FIRST && (
        <div className="border-t px-2 py-1.5"><Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${list.length}`}</Button></div>
      )}
    </Section>
  );
}
