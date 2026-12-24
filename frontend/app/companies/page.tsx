"use client";
// Hiring signals: companies ranked by what the tool knows about their hiring, with or without an
// open intern posting.
import { useQuery } from "@tanstack/react-query";
import { useDeferredValue, useState } from "react";
import { SearchX } from "lucide-react";
import { CompanyIcon } from "@/components/company-icon";
import { CompanyLink, Empty, LoadError, Page, PageHeader, SearchField, Section, Segmented, Meter } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { listCompanies, type CompanyRow } from "@/lib/api";

const SIGNALS: [string, string][] = [
  ["ft_roles_india", "Full-time roles in India"], ["india_presence", "India presence"], ["intern_history", "Intern history"], ["skill_overlap", "Skill overlap"],
];
const PAGE = 50;

function Signal({ c, k }: { c: CompanyRow; k: string }) {
  const s = c.signals[k];
  if (!s) return <span className="text-faint" title="No data">–</span>;
  return (
    <span title={`${s.note}${s.share != null ? `. Counts for ${Math.round(s.share * 100)}% of the score.` : ""}`} className="flex items-center gap-2">
      <Meter value={s.value} /><span className="text-xs text-muted-foreground">{Math.round(s.value * 100)}</span>
    </span>
  );
}

export default function CompaniesPage() {
  const q = useQuery({ queryKey: ["companies"], queryFn: listCompanies });
  const [flag, setFlag] = useState<"speculative" | "posting_open">("speculative");
  const [text, setText] = useState("");
  const [n, setN] = useState(PAGE);
  const words = useDeferredValue(text).toLowerCase().split(/\s+/).filter(Boolean);
  if (q.error) return <LoadError error={q.error} />;
  const all = (q.data ?? []).filter((c) => !c.removed);
  const rows = all.filter((c) => c.flag === flag && words.every((w) => c.name.toLowerCase().includes(w))).sort((a, b) => (b.score ?? -1) - (a.score ?? -1));
  return (
    <Page>
      <PageHeader title="Hiring signals" sub="Companies ranked by how likely they are to take an intern with your skills. Point at a value to see where it came from.">
        <SearchField value={text} onChange={(v) => { setText(v); setN(PAGE); }} placeholder="Search companies" />
      </PageHeader>
      <Section
        flush
        title={<span>{q.data ? `${rows.length} companies` : "Companies"}</span>}
        action={<Segmented label="Posting" value={flag} onChange={(v) => { setFlag(v); setN(PAGE); }} items={[{ key: "speculative", label: "No open role", count: q.data && all.filter((c) => c.flag === "speculative").length }, { key: "posting_open", label: "Open role", count: q.data && all.filter((c) => c.flag === "posting_open").length }]} />}
      >
        {!q.data ? <div className="space-y-3 p-4">{Array.from({ length: 8 }, (_, i) => <Skeleton key={i} className="h-7" />)}</div>
        : rows.length === 0 ? <div className="p-4"><Empty icon={<SearchX />} title="No company matches">Try fewer letters.</Empty></div>
        : (
          <div className="overflow-x-auto">
            <table className="data-table min-w-[900px]">
              <thead><tr><th>Company</th><th className="text-right">Score</th>{SIGNALS.map(([k, l]) => <th key={k}>{l}</th>)}<th className="text-right">Size and stage</th>{flag === "posting_open" && <th className="text-right">Intern roles</th>}</tr></thead>
              <tbody>
                {rows.slice(0, n).map((c) => (
                  <tr key={c.id}>
                    <td><span className="flex items-center gap-2.5 font-medium"><CompanyIcon id={c.id} name={c.name} size="sm" /><CompanyLink id={c.id} name={c.name} /></span></td>
                    <td className="text-right font-medium">{c.score == null ? "—" : Math.round(c.score)}</td>
                    {SIGNALS.map(([k]) => <td key={k}><Signal c={c} k={k} /></td>)}
                    <td className="text-right text-xs" title={c.size_stage?.note}>{c.size_stage ? `${c.size_stage.value > 0 ? "+" : ""}${c.size_stage.value}` : <span className="text-faint" title="No data">–</span>}</td>
                    {flag === "posting_open" && <td className="text-right">{c.open_relevant_interns}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {rows.length > n && <div className="border-t px-2 py-1.5"><Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => setN(n + PAGE)}>Show {Math.min(PAGE, rows.length - n)} more</Button></div>}
      </Section>
      <p className="max-w-[90ch] text-xs text-muted-foreground">
        A missing signal is left out and the others count for more. Startups then get a small bonus and very large companies a small penalty, from approved values only. With no posting to check, eligibility for these companies is uncertain.
      </p>
    </Page>
  );
}
