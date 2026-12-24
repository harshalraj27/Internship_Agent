"use client";
// Discover: companies found by yc-oss, HN "Who is hiring?", your CSV and X, best first.
// ABROAD_ONSITE companies are kept (eligibility UNCERTAIN: work authorization) but rank lower.
// Hide one and `ia daily` never queues it.
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { hideCompany, listDiscover, type DiscoverRow } from "@/lib/api";
import { Badge, CheckField, Count, LoadError, Page, PageHeader, Pill, SearchField, Section, Segmented, Toolbar } from "@/components/ui";
import { CompanyIcon } from "@/components/company-icon";
import { WHERE } from "@/lib/roles";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Input } from "@/components/ui/input";

const BUCKETS = [{ key: "", label: "All" }, ...["INDIA", "REMOTE_FRIENDLY", "ABROAD_ONSITE"].map((key) => ({ key, label: WHERE[key] }))];
const SOURCE: Record<string, string> = { yc_oss: "Y Combinator", csv: "Your CSV", hn: "Hacker News", x: "X" };

// Hide (or show again) with a reason, typed inline: `ia daily` never queues a hidden company.
function HideButton({ r }: { r: DiscoverRow }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const m = useMutation({
    mutationFn: () => hideCompany(r.id, !r.hidden, reason.trim()),
    onSuccess: () => {
      toast.success(r.hidden ? `${r.name} is shown again` : `${r.name} hidden`, { description: reason.trim() });
      setOpen(false);
      setReason("");
    },
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries({ queryKey: ["discover"] }),
  });
  if (!open)
    return (
      <Button variant="ghost" size="sm" className="h-7 px-2 text-xs text-muted-foreground" onClick={() => setOpen(true)}>
        {r.hidden ? "Show" : "Hide"}
      </Button>
    );
  return (
    <form
      className="flex w-56 flex-col gap-1.5"
      onSubmit={(e) => {
        e.preventDefault();
        if (reason.trim()) m.mutate();
      }}
    >
      <Input
        autoFocus
        className="h-7 text-xs"
        placeholder={r.hidden ? "Why show it again?" : "Why hide it?"}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
      />
      <div className="flex gap-1">
        <Button size="sm" type="submit" className="h-7 px-2 text-xs" disabled={!reason.trim() || m.isPending}>
          {r.hidden ? "Show" : "Hide"}
        </Button>
        <Button size="sm" type="button" variant="ghost" className="h-7 px-2 text-xs" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

export default function DiscoverPage() {
  const [bucket, setBucket] = useState("");
  const [hidden, setHidden] = useState(false);
  const [text, setText] = useState("");
  const q = useQuery({ queryKey: ["discover", bucket, hidden], queryFn: () => listDiscover(bucket || undefined, hidden) });
  if (q.error) return <LoadError error={q.error} />;
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const all = q.data ?? [];
  const rows = all.filter((r) => words.every((w) => `${r.name} ${r.one_liner ?? ""} ${r.skills_matched.join(" ")}`.toLowerCase().includes(w)));
  return (
    <Page>
      <PageHeader title="Discovered companies" sub="From Y Combinator, Hacker News, investor lists, your CSV and X. The best 200 for each location, best fit first." />
      <div className="space-y-3">
        <Toolbar>
          <Segmented label="Location" value={bucket} onChange={setBucket} items={BUCKETS} />
          <SearchField value={text} onChange={setText} placeholder="Search name, skill or product" />
          <CheckField checked={hidden} onChange={setHidden}>
            Hidden only
          </CheckField>
        </Toolbar>
        <p className="max-w-[90ch] text-xs text-muted-foreground">
          Companies with a matched skill come first, then by raw (unclamped) score. <code>ia daily</code> queues only with two matched
          skills (one is enough for a target domain or a careers-page address) and a score at or above the fit threshold.
        </p>
      </div>
      <Section flush title={<>Companies <Count n={rows.length} /></>}>
        {q.isLoading ? (
          <div className="space-y-4 p-4">{Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-12" />)}</div>
        ) : rows.length === 0 ? (
          <p className="px-4 py-3 text-[13px] text-muted-foreground">{all.length ? "No company matches." : <>No companies here. Run <code>uv run ia discover</code>.</>}</p>
        ) : (
          <div className="max-h-[calc(100dvh-16rem)] overflow-auto">
            <table className="data-table min-w-[960px]">
              <thead className="sticky top-0 z-10 bg-solid">
                <tr>
                  <th>Company</th>
                  <th>Skill overlap</th>
                  <th className="text-right">Score</th>
                  <th>Where</th>
                  <th>YC</th>
                  <th className="text-right">Size</th>
                  <th>Eligibility</th>
                  <th>Board</th>
                  <th className="text-right">Contacts</th>
                  <th>
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className={r.hidden ? "text-muted-foreground" : undefined}>
                    <td className="max-w-80">
                      <div className="flex gap-3"><CompanyIcon id={r.id} name={r.name} size="row" /><div className="min-w-0"><Link href={`/companies/${encodeURIComponent(r.id)}`} className="font-medium hover:underline">
                        {r.name}
                      </Link>
                      {r.one_liner && <div className="mt-0.5 line-clamp-2 text-xs text-muted-foreground">{r.one_liner}</div>}
                      <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground/80">
                        {SOURCE[r.source] ?? r.source}
                        {r.contacted && <Pill tone="success">Contacted</Pill>}
                      </div></div></div>
                    </td>
                    <td className="max-w-56 text-xs">
                      {r.skill_overlap == null ? (
                        <span className="text-muted-foreground/70">no data</span>
                      ) : (
                        <>
                          <span className={r.skills_matched.length ? "font-medium text-foreground" : "text-muted-foreground/70"}>
                            {r.skills_matched.length}/{r.skills_found}
                          </span>
                          <div className="text-muted-foreground">{r.skills_matched.join(", ") || "none of yours"}</div>
                        </>
                      )}
                    </td>
                    <td className="text-right whitespace-nowrap">
                      {r.raw_score ?? "–"}
                      {r.score != null && r.score !== r.raw_score ? <span className="text-xs text-muted-foreground/70"> ({r.score})</span> : null}
                    </td>
                    <td className="text-xs whitespace-nowrap">{WHERE[r.bucket] ?? r.bucket}</td>
                    <td className="text-xs whitespace-nowrap">{r.yc_batch ?? ""}</td>
                    <td className="text-right text-xs">{r.team_size ?? ""}</td>
                    <td className="max-w-64 text-xs">
                      <Badge value={r.eligibility} />
                      {r.eligibility_reason && <div className="mt-1 text-muted-foreground">{r.eligibility_reason}</div>}
                    </td>
                    <td className="text-xs">{r.board ?? ""}</td>
                    <td className="text-right text-xs">{r.contacts || ""}</td>
                    <td className="text-right">
                      <HideButton r={r} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
    </Page>
  );
}
