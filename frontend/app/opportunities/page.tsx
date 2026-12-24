"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { addOpportunity, listOpportunities, type AddJob } from "@/lib/api";
import { DecisionPane } from "@/components/decision";
import { Badge, CheckField, CompanyLink, Count, LoadError, Page, PageHeader, Section, Select, Toolbar, fmtDate } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";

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
  const [picked, setPicked] = useState<number | null>(null);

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
  const field = (k: keyof AddJob, label: string, placeholder?: string) => (
    <div className="space-y-1.5">
      <Label htmlFor={`job-${k}`}>{label}</Label>
      <Input
        id={`job-${k}`}
        placeholder={placeholder}
        value={(form[k] as string | null) ?? ""}
        onChange={(e) => setForm({ ...form, [k]: e.target.value || (k === "url" || k === "text" ? null : "") })}
      />
    </div>
  );

  return (
    <Page width="wide">
      <PageHeader title="Opportunities" sub={`${rows.length} shown of ${all.length} · intern postings in your role families, from job boards and jobs you added`} />

      <Toolbar>
        <Select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="open">Not closed</option>
          <option value="all">All statuses</option>
          {["NEW", "SHORTLISTED", "SKIPPED", "CLOSED"].map((s) => (
            <option key={s} value={s}>
              {s.charAt(0) + s.slice(1).toLowerCase()}
            </option>
          ))}
        </Select>
        <Select aria-label="Eligibility" value={verdict} onChange={(e) => setVerdict(e.target.value)}>
          <option value="all">Any eligibility</option>
          {["ELIGIBLE", "UNCERTAIN", "INELIGIBLE"].map((s) => (
            <option key={s} value={s}>
              {s.charAt(0) + s.slice(1).toLowerCase()}
            </option>
          ))}
        </Select>
        <Select aria-label="Source" value={source} onChange={(e) => setSource(e.target.value)}>
          <option value="all">Any source</option>
          {sources.map((s) => (
            <option key={s}>{s}</option>
          ))}
        </Select>
        <CheckField checked={research} onChange={setResearch}>
          Show research roles
        </CheckField>
      </Toolbar>

      <div className={picked ? "grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_26rem]" : undefined}>
      <Section flush title={<>Jobs <Count n={rows.length} /></>}>
        {opps.isLoading ? (
          <p className="px-4 py-3 text-sm text-muted-foreground">Loading…</p>
        ) : rows.length === 0 ? (
          <p className="px-4 py-3 text-sm text-muted-foreground">
            No jobs match these filters. Run <code>uv run ia scout</code> to check the boards.
          </p>
        ) : (
          <div className="max-h-[calc(100dvh-16rem)] overflow-auto">
            <table className="data-table min-w-[860px]">
              <thead className="sticky top-0 z-10 bg-card">
                <tr>
                  <th className="text-right">Score</th>
                  <th>Role</th>
                  <th>Company</th>
                  <th>Eligibility</th>
                  <th>Source</th>
                  <th>Status</th>
                  <th className="text-right">Seen</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((o) => (
                  <tr key={o.id}>
                    <td className="text-right font-medium">{o.score ?? "—"}</td>
                    <td className="max-w-96">
                      <Link href={`/opportunities/${o.id}`} className="font-medium hover:underline">
                        {o.title}
                      </Link>
                      <div className="mt-0.5 truncate text-xs text-muted-foreground" title={o.location}>
                        {o.location}
                      </div>
                    </td>
                    <td>
                      <CompanyLink id={o.company_id} name={o.company_name} />
                    </td>
                    <td>
                      <span className="flex flex-wrap gap-1.5">
                        <Badge value={o.verdict} />
                        {o.is_research && <Badge value="research" />}
                        <button
                          type="button"
                          aria-label={`Why: ${o.title}`}
                          aria-pressed={picked === o.id}
                          onClick={() => setPicked(picked === o.id ? null : o.id)}
                          className="text-xs underline underline-offset-2"
                        >
                          Why?
                        </button>
                      </span>
                    </td>
                    <td className="text-xs text-muted-foreground">{o.sources.join(", ")}</td>
                    <td>
                      <Badge value={o.status} />
                    </td>
                    <td className="text-right text-xs whitespace-nowrap text-muted-foreground">{fmtDate(o.last_seen_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
      {picked && <DecisionPane id={picked} onClose={() => setPicked(null)} />}
      </div>

      <Section title="Add a job">
        <p className="text-sm text-muted-foreground">
          Paste the job description, or give the URL of a public job page (it is fetched once). LinkedIn, Unstop and Internshala pages are
          never fetched: paste their text instead.
        </p>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {field("company", "Company")}
          {field("title", "Title")}
          {field("location", "Location")}
          {field("url", "URL", "Optional")}
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="job-text">Job description</Label>
          <Textarea
            id="job-text"
            className="h-32"
            placeholder="Pasted text (optional if the URL is a public page)"
            value={form.text ?? ""}
            onChange={(e) => setForm({ ...form, text: e.target.value || null })}
          />
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button
            disabled={add.isPending || !form.company || !form.title || !form.location || (!form.url && !form.text)}
            onClick={() => {
              setMsg(null);
              add.mutate(form);
            }}
          >
            {add.isPending ? "Adding…" : "Add job"}
          </Button>
          {msg && (
            <span role="status" className="text-sm">
              {msg}
            </span>
          )}
        </div>
      </Section>
    </Page>
  );
}
