"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { use } from "react";
import { getOpportunity, setOpportunityStatus } from "@/lib/api";
import { Badge, Bar, CompanyLink, LoadError, Section, fmtDate } from "@/components/ui";

const DIMS = ["skill_overlap", "project_relevance", "role_alignment", "experience", "preference"];

function List({ label, items }: { label: string; items: unknown }) {
  const arr = Array.isArray(items) ? items : [];
  if (arr.length === 0) return null;
  return (
    <div>
      <div className="text-xs font-medium text-zinc-500">{label}</div>
      <ul className="list-disc pl-5 text-sm">
        {arr.map((x, i) => (
          <li key={i}>{typeof x === "string" ? x : JSON.stringify(x)}</li>
        ))}
      </ul>
    </div>
  );
}

export default function JobDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["opportunity", id], queryFn: () => getOpportunity(Number(id)) });
  const move = useMutation({
    mutationFn: (status: "SHORTLISTED" | "SKIPPED" | "NEW") => setOpportunityStatus(Number(id), status),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["opportunity", id] });
      qc.invalidateQueries({ queryKey: ["opportunities"] });
    },
  });
  if (q.error) return <LoadError error={q.error} />;
  const o = q.data;
  if (!o) return <main className="p-6 text-sm text-zinc-500">Loading…</main>;
  const ex = (o.extraction?.output ?? {}) as Record<string, unknown>;
  const groups = Array.isArray(ex.skill_groups_one_of) ? (ex.skill_groups_one_of as { quote: string; options: string[] }[]) : [];

  return (
    <main className="mx-auto w-full max-w-6xl p-6 space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold">{o.title}</h1>
        <div className="flex flex-wrap items-center gap-2 text-sm text-zinc-600">
          <CompanyLink id={o.company_id} name={o.company_name} /> · {o.location} · <Badge value={o.status} />
          <Badge value={o.verdict} />
          {o.is_research && <Badge value="research" />}
          <span>score {o.score ?? "—"}</span>
          {o.variant_id && <span>· resume: {o.variant_id}</span>}
        </div>
        <div className="flex gap-2 pt-2">
          {(["SHORTLISTED", "SKIPPED"] as const).map((s) => (
            <button
              key={s}
              className="rounded border px-2 py-0.5 text-sm disabled:opacity-40"
              disabled={o.status === s || o.status === "CLOSED" || move.isPending}
              onClick={() => move.mutate(s)}
            >
              {s === "SHORTLISTED" ? "Shortlist" : "Skip"}
            </button>
          ))}
          {move.error && <span className="text-sm text-red-700">{(move.error as Error).message}</span>}
        </div>
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        <Section title={`Eligibility: ${o.verdict ?? "not checked"} (rules ${o.rules_version ?? "—"})`}>
          <ul className="space-y-2 text-sm">
            {o.reasons.map((r, i) => (
              <li key={i}>
                <Badge value={r.verdict} /> <span className="font-medium">{r.rule}</span>: {r.reason}
                {r.quote && <blockquote className="mt-1 border-l-2 pl-2 text-zinc-600">“{r.quote}”</blockquote>}
              </li>
            ))}
          </ul>
        </Section>

        <Section title={`Score ${o.score ?? "—"} (weights ${o.weights_version ?? "—"})`}>
          <table className="w-full text-sm">
            <tbody>
              {DIMS.filter((d) => o.dims[d]).map((d) => (
                <tr key={d} className="border-t">
                  <td className="py-1 pr-3">{d.replace("_", " ")}</td>
                  <td className="py-1 pr-3">
                    <Bar value={o.dims[d].score} />
                  </td>
                  <td className="py-1 pr-3 tabular-nums">
                    {o.dims[d].score.toFixed(2)} × {o.dims[d].weight}
                  </td>
                  <td className="py-1 text-zinc-500">{o.dims[d].note}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-sm">{o.explanation}</p>
          <List label="Matched" items={o.matched} />
          <List label="Missing" items={o.missing} />
          {o.top_claims.length > 0 && (
            <div>
              <div className="text-xs font-medium text-zinc-500">Confirmed claims that back this match</div>
              <ul className="text-sm">
                {o.top_claims.map((c) => (
                  <li key={c.claim_id}>
                    <span className="font-mono text-xs">{c.claim_id}</span> ({c.project ?? "profile"}): {c.skills.join(", ")}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Section>
      </div>

      <Section
        title={`Extracted requirements${o.extraction ? ` · ${o.extraction.backend}${o.extraction.provisional ? " (provisional)" : ""} · ${o.extraction.prompt_version}` : ""}`}
      >
        {!o.extraction && <p className="text-sm text-zinc-500">Not extracted yet.</p>}
        {o.extraction && (
          <div className="grid gap-3 md:grid-cols-2">
            <List label="Required" items={ex.skills_required} />
            {groups.length > 0 && (
              <div>
                <div className="text-xs font-medium text-zinc-500">Any one of</div>
                <ul className="list-disc pl-5 text-sm">
                  {groups.map((g, i) => (
                    <li key={i}>
                      {g.options.join(" / ")} <span className="text-zinc-500">— “{g.quote}”</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <List label="Preferred" items={ex.skills_preferred} />
            <List label="Mentioned (never counted as missing)" items={ex.skills_mentioned} />
            <List label="Graduation years" items={(ex.graduation_years as number[] | undefined)?.map(String)} />
            <List label="Degree requirements" items={ex.degree_requirements} />
            <List label="Work authorization" items={ex.work_authorization} />
            <List label="Export control" items={ex.export_control} />
            <List label="Locations" items={ex.locations} />
            <div className="text-sm">
              Work mode: {String(ex.work_mode ?? "—")} · Duration: {String(ex.duration_text ?? "—")}
            </div>
          </div>
        )}
      </Section>

      <Section title="Provenance">
        <table className="w-full text-sm">
          <tbody>
            {o.source_rows.map((s) => (
              <tr key={`${s.source}-${s.external_id}`} className="border-t">
                <td className="py-1 pr-3">{s.source}</td>
                <td className="py-1 pr-3 font-mono text-xs">{s.external_id}</td>
                <td className="py-1 pr-3 max-w-96 truncate">
                  {s.url && (
                    <a href={s.url} target="_blank" rel="noreferrer" className="underline">
                      {s.url}
                    </a>
                  )}
                </td>
                <td className="py-1 text-zinc-500">fetched {fmtDate(s.fetched_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="text-xs text-zinc-500">
          first seen {fmtDate(o.first_seen_at)} · last seen {fmtDate(o.last_seen_at)}
        </p>
      </Section>

      <Section title="Job description (as fetched)">
        <pre className="max-h-[32rem] overflow-auto whitespace-pre-wrap text-sm text-zinc-700">{o.jd_text}</pre>
      </Section>
    </main>
  );
}
