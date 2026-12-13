"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { addOpportunity, listOpportunities, type AddJob } from "@/lib/api";
import { Badge, CompanyLink, LoadError, Section, fmtDate } from "@/components/ui";

const EMPTY: AddJob = { company: "", title: "", location: "", url: null, text: null };

export default function OpportunitiesPage() {
  const qc = useQueryClient();
  const opps = useQuery({ queryKey: ["opportunities"], queryFn: listOpportunities });
  const [status, setStatus] = useState("open");
  const [verdict, setVerdict] = useState("all");
  const [source, setSource] = useState("all");
  const [research, setResearch] = useState(false);
  const [form, setForm] = useState<AddJob>(EMPTY);
  const [msg, setMsg] = useState<string | null>(null);

  const add = useMutation({
    mutationFn: addOpportunity,
    onSuccess: (d) => {
      setMsg(`Added #${d.id}: ${d.verdict}, score ${d.score}`);
      setForm(EMPTY);
      qc.invalidateQueries({ queryKey: ["opportunities"] });
    },
    onError: (e: Error) => setMsg(e.message),
  });

  if (opps.error) return <LoadError error={opps.error} />;
  const all = opps.data ?? [];
  const sources = [...new Set(all.flatMap((o) => o.sources))].sort();
  const rows = all.filter(
    (o) =>
      (status === "all" || (status === "open" ? o.status !== "CLOSED" : o.status === status)) &&
      (verdict === "all" || o.verdict === verdict) &&
      (source === "all" || o.sources.includes(source)) &&
      (research || !o.is_research),
  );
  const field = (k: keyof AddJob, placeholder: string) => (
    <input
      className="rounded border px-2 py-1 text-sm"
      placeholder={placeholder}
      value={(form[k] as string | null) ?? ""}
      onChange={(e) => setForm({ ...form, [k]: e.target.value || (k === "url" || k === "text" ? null : "") })}
    />
  );

  return (
    <main className="mx-auto w-full max-w-6xl p-6 space-y-6">
      <div className="flex flex-wrap items-baseline gap-3">
        <h1 className="text-2xl font-semibold">Opportunities</h1>
        <span className="text-sm text-muted-foreground">
          {rows.length} shown of {all.length} · intern postings in target role families, from boards and manual adds
        </span>
      </div>

      <div className="flex flex-wrap gap-3 text-sm">
        <select className="rounded border px-2 py-1" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="open">Not closed</option>
          <option value="all">All statuses</option>
          {["NEW", "SHORTLISTED", "SKIPPED", "CLOSED"].map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <select className="rounded border px-2 py-1" value={verdict} onChange={(e) => setVerdict(e.target.value)}>
          <option value="all">Any eligibility</option>
          {["ELIGIBLE", "UNCERTAIN", "INELIGIBLE"].map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <select className="rounded border px-2 py-1" value={source} onChange={(e) => setSource(e.target.value)}>
          <option value="all">Any source</option>
          {sources.map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <label className="flex items-center gap-1">
          <input type="checkbox" checked={research} onChange={(e) => setResearch(e.target.checked)} /> show research
          roles
        </label>
      </div>

      <Section title="Jobs">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-muted-foreground">
              <th className="py-1 pr-3">Score</th>
              <th className="py-1 pr-3">Eligibility</th>
              <th className="py-1 pr-3">Title</th>
              <th className="py-1 pr-3">Company</th>
              <th className="py-1 pr-3">Location</th>
              <th className="py-1 pr-3">Source</th>
              <th className="py-1 pr-3">Status</th>
              <th className="py-1">Seen</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((o) => (
              <tr key={o.id} className="border-t align-top">
                <td className="py-1 pr-3 tabular-nums">{o.score ?? "—"}</td>
                <td className="py-1 pr-3 space-x-1">
                  <Badge value={o.verdict} />
                  {o.is_research && <Badge value="research" />}
                </td>
                <td className="py-1 pr-3">
                  <Link href={`/opportunities/${o.id}`} className="underline decoration-border hover:decoration-foreground">
                    {o.title}
                  </Link>
                </td>
                <td className="py-1 pr-3">
                  <CompanyLink id={o.company_id} name={o.company_name} />
                </td>
                <td className="py-1 pr-3 max-w-56 truncate" title={o.location}>
                  {o.location}
                </td>
                <td className="py-1 pr-3">{o.sources.join(", ")}</td>
                <td className="py-1 pr-3">
                  <Badge value={o.status} />
                </td>
                <td className="py-1 text-muted-foreground">{fmtDate(o.last_seen_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.length === 0 && <p className="text-sm text-muted-foreground">No opportunities match. Run `uv run ia scout`.</p>}
      </Section>

      <Section title="Add job">
        <p className="text-sm text-muted-foreground">
          Paste the JD text, or give the URL of a public job page (it is fetched once). LinkedIn, Unstop and Internshala
          pages are never fetched: paste their text instead.
        </p>
        <div className="flex flex-wrap gap-2">
          {field("company", "Company")}
          {field("title", "Title")}
          {field("location", "Location")}
          {field("url", "URL (optional)")}
        </div>
        <textarea
          className="h-32 w-full rounded border p-2 text-sm"
          placeholder="Pasted JD text (optional if the URL is a public page)"
          value={form.text ?? ""}
          onChange={(e) => setForm({ ...form, text: e.target.value || null })}
        />
        <div className="flex items-center gap-3">
          <button
            className="rounded bg-primary px-3 py-1 text-sm text-primary-foreground disabled:opacity-50"
            disabled={add.isPending || !form.company || !form.title || !form.location || (!form.url && !form.text)}
            onClick={() => {
              setMsg(null);
              add.mutate(form);
            }}
          >
            {add.isPending ? "Adding…" : "Add"}
          </button>
          {msg && <span className="text-sm">{msg}</span>}
        </div>
      </Section>
    </main>
  );
}
