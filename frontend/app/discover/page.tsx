"use client";
// Discover: companies found by yc-oss, HN "Who is hiring?", your CSV and X, best first.
// ABROAD_ONSITE companies are kept (eligibility UNCERTAIN: work authorization) but rank lower.
// Hide one and `ia daily` never queues it.
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { hideCompany, listDiscover, type DiscoverRow } from "@/lib/api";
import { LoadError, Section } from "@/components/ui";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

const BUCKETS = ["", "INDIA", "REMOTE_FRIENDLY", "ABROAD_ONSITE"];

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
  const q = useQuery({ queryKey: ["discover", bucket, hidden], queryFn: () => listDiscover(bucket || undefined, hidden) });
  if (q.error) return <LoadError error={q.error} />;
  const rows = q.data ?? [];
  return (
    <main className="mx-auto w-full max-w-6xl space-y-5 p-4 sm:p-6">
      <h1 className="text-2xl font-semibold">Discover</h1>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <select className="rounded border px-2 py-1" value={bucket} onChange={(e) => setBucket(e.target.value)}>
          {BUCKETS.map((b) => <option key={b} value={b}>{b || "all locations"}</option>)}
        </select>
        <label className="inline-flex items-center gap-1">
          <input type="checkbox" checked={hidden} onChange={(e) => setHidden(e.target.checked)} /> hidden only
        </label>
        <span className="text-muted-foreground">Companies with a matched skill come first, then by raw (unclamped) score. `ia daily` queues only with two matched skills (one is enough for a target domain or a careers-page address) and a score at or above the fit threshold.</span>
      </div>
      <Section title={`Companies (${rows.length}${rows.length === 200 ? "+" : ""})`}>
        <div className="overflow-x-auto">
        <table className="w-full min-w-[900px] text-sm">
          <thead>
            <tr className="text-left text-muted-foreground">
              <th>company</th><th>skill overlap</th><th>raw (shown)</th><th>where</th><th>YC</th><th>size</th><th>eligibility</th><th>board</th><th>contacts</th><th></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className="border-t align-top">
                <td className="py-1 pr-2">
                  <Link href={`/companies/${encodeURIComponent(r.id)}`} className="underline decoration-border">{r.name}</Link>
                  <div className="text-xs text-muted-foreground">{r.one_liner}</div>
                  <div className="text-xs text-muted-foreground/70">{r.source}{r.contacted ? " · contacted" : ""}</div>
                </td>
                <td className="pr-2 text-xs">
                  {r.skill_overlap == null ? (
                    <span className="text-muted-foreground/70">no data</span>
                  ) : (
                    <>
                      <span className={r.skills_matched.length ? "font-medium" : "text-muted-foreground/70"}>
                        {r.skills_matched.length}/{r.skills_found}
                      </span>
                      <div className="text-muted-foreground">{r.skills_matched.join(", ") || "none of yours"}</div>
                    </>
                  )}
                </td>
                <td className="pr-2">{r.raw_score ?? "–"}{r.score != null && r.score !== r.raw_score ? <span className="text-xs text-muted-foreground/70"> ({r.score})</span> : null}</td>
                <td className="pr-2 text-xs">{r.bucket}</td>
                <td className="pr-2 text-xs">{r.yc_batch ?? ""}</td>
                <td className="pr-2 text-xs">{r.team_size ?? ""}</td>
                <td className="pr-2 text-xs">{r.eligibility}<div className="text-muted-foreground">{r.eligibility_reason}</div></td>
                <td className="pr-2 text-xs">{r.board ?? ""}</td>
                <td className="pr-2 text-xs">{r.contacts || ""}</td>
                <td><HideButton r={r} /></td>
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      </Section>
    </main>
  );
}
