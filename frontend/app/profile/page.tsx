"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  API_URL,
  confirmClaim,
  confirmGroup,
  editClaim,
  listClaims,
  listConflicts,
  listProjects,
  rejectClaim,
  type Claim,
  type Conflict,
} from "@/lib/api";

import { Badge, Count, Empty, Page, PageHeader, Pill, SearchField, Section, Segmented } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";

const isSelfAttested = (c: Claim) =>
  c.status === "PROPOSED" && c.project_id === null && c.source_kind === "resume" &&
  (c.kind === "education" || c.kind === "achievement");

export default function ProfilePage() {
  const qc = useQueryClient();
  const claims = useQuery({ queryKey: ["claims"], queryFn: listClaims });
  const conflicts = useQuery({ queryKey: ["conflicts"], queryFn: listConflicts });
  const projects = useQuery({ queryKey: ["projects"], queryFn: listProjects });
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [state, setState] = useState("all");

  const refresh = () => {
    setError(null);
    qc.invalidateQueries({ queryKey: ["claims"] });
    qc.invalidateQueries({ queryKey: ["variants"] });
  };
  const group = useMutation({ mutationFn: confirmGroup, onSuccess: refresh, onError: (e: Error) => setError(e.message) });

  const loadError = claims.error ?? conflicts.error ?? projects.error;
  if (loadError) {
    return (
      <Page>
        <p className="text-[13px] text-destructive">
          Cannot load the profile from {API_URL}: {(loadError as Error).message}. Start the API with{" "}
          <code>uv run ia serve</code> in backend/.
        </p>
      </Page>
    );
  }

  const all = claims.data ?? [];
  const counts = all.reduce<Record<string, number>>((acc, c) => ({ ...acc, [c.status]: (acc[c.status] ?? 0) + 1 }), {});
  const selfAttested = all.filter(isSelfAttested);
  const byProject = new Map<string, Claim[]>();
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = all.filter((c) => (state === "all" || c.status === state) && words.every((w) => `${c.id} ${c.text} ${c.skills.join(" ")} ${c.project_id ?? ""}`.toLowerCase().includes(w)));
  for (const c of shown) {
    const key = c.project_id ?? "Education, achievements and skills";
    byProject.set(key, [...(byProject.get(key) ?? []), c]);
  }

  const open = (conflicts.data ?? []).filter((c) => c.status === "open");
  const settled = (conflicts.data ?? []).filter((c) => !open.includes(c));

  return (
    <Page>
      <PageHeader
        title="Claims"
        sub="Facts about you that emails and resumes may use, and only after you confirm them. Every action here goes to the audit log."
      >
        <SearchField value={text} onChange={setText} placeholder="Search claims, ids or skills" />
      </PageHeader>
      {error && <p role="alert" className="rounded-md bg-destructive/10 px-3 py-2 text-[13px] text-destructive">{error}</p>}

      {selfAttested.length > 0 && (
        <div className="flex flex-wrap items-center gap-3 rounded-[14px] bg-card shadow-lit px-4 py-3 text-[13px]">
          <Pill tone="info">waiting</Pill>
          <span className="min-w-0">
            {selfAttested.length} self-attested resume claims (education, achievements):{" "}
            <span className="font-mono text-xs text-muted-foreground">{selfAttested.map((c) => c.id).join(", ")}</span>
          </span>
          <Button size="sm" className="ml-auto" disabled={group.isPending} onClick={() => group.mutate()}>
            Confirm all {selfAttested.length}
          </Button>
        </div>
      )}



      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="min-w-0 space-y-6">
          <Segmented label="Claim state" value={state} onChange={setState} items={[{ key: "all", label: "All", count: all.length }, ...Object.entries(counts).map(([k, v]) => ({ key: k, label: k.charAt(0) + k.slice(1).toLowerCase(), count: v }))]} />
          {claims.isLoading && <Skeleton className="h-96" />}
          {all.length > 0 && shown.length === 0 && <Empty title="No claim matches">Try fewer words, or another state.</Empty>}
      {[...byProject.entries()].map(([project, list]) => (
        <Section
          key={project}
          flush
          className="scroll-mt-6 target:[&>div:last-child]:ring-2 target:[&>div:last-child]:ring-signal/40"
          id={`project-${project}`}
          title={<>{projects.data?.find((p) => p.id === project)?.name ?? project} <Count n={list.length} /></>}
        >
          <div className="divide-y">
            {list.map((c) => (
              <ClaimCard key={c.id} c={c} onDone={refresh} onError={setError} />
            ))}
          </div>
        </Section>
      ))}
        </div>
        <div className="min-w-0 space-y-6">
      <Section flush title={<>Projects <Count n={projects.data?.length ?? "…"} /></>}>
          <ul className="divide-y text-[13px]">
            {(projects.data ?? []).map((p) => (
              <li key={p.id} className="space-y-1 px-4 py-3">
                <p className="font-medium">{p.name}{p.removed && " (removed)"}</p>
                <p className="text-xs text-muted-foreground">{p.kind}, {p.status}</p>
                {p.repo && <p className="font-mono text-xs break-all text-muted-foreground">{p.repo} @ {(p.last_sha ?? "not synced").slice(0, 12)}</p>}
              </li>
            ))}
          </ul>
        </Section>
        <Section flush title={<>Conflicts <Count n={conflicts.data ? open.length : "…"} /></>} action={<span className="text-xs text-muted-foreground">You resolve these, never the tool</span>}>
          {open.length === 0 ? (
            <p className="px-4 py-3 text-[13px] text-muted-foreground">No open conflict.</p>
          ) : (
            <div className="divide-y">{open.map((c) => <ConflictRow key={c.key} c={c} />)}</div>
          )}
          {settled.length > 0 && (
            <details className="border-t">
              <summary className="cursor-pointer px-4 py-2.5 text-[13px] text-muted-foreground hover:text-foreground">{settled.length} settled</summary>
              <div className="divide-y border-t">{settled.map((c) => <ConflictRow key={c.key} c={c} />)}</div>
            </details>
          )}
        </Section>
        </div>
      </div>
      {all.length === 0 && !claims.isLoading && (
        <Section title="Claims">
          <p className="text-[13px] text-muted-foreground">
            No claims yet. Pending extraction batches appear in <code>uv run ia batch list</code>; tell Claude Code{" "}
            <code>process batch &lt;id&gt;</code> for each.
          </p>
        </Section>
      )}
    </Page>
  );
}

function ConflictRow({ c }: { c: Conflict }) {
  return (
    <div className="px-4 py-3 text-[13px]">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <Badge value={c.status} />
        <span className="min-w-0 font-mono text-xs break-all text-muted-foreground">{c.key}</span>
        <span className="text-xs text-muted-foreground/70">{c.kind}</span>
      </div>
      <p className="mt-1">{c.summary}</p>
      {c.resolution_note && <p className="mt-1 text-muted-foreground">Resolution: {c.resolution_note}</p>}
    </div>
  );
}

function ClaimCard({ c, onDone, onError }: { c: Claim; onDone: () => void; onError: (m: string) => void }) {
  const [mode, setMode] = useState<"view" | "edit" | "reject">("view");
  const [text, setText] = useState(c.text);
  const [reason, setReason] = useState("");
  const opts = { onSuccess: () => { setMode("view"); onDone(); }, onError: (e: Error) => onError(e.message) };
  const confirm = useMutation({ mutationFn: () => confirmClaim(c.id), ...opts });
  const reject = useMutation({ mutationFn: () => rejectClaim(c.id, reason), ...opts });
  const edit = useMutation({ mutationFn: () => editClaim(c.id, text), ...opts });
  const busy = confirm.isPending || reject.isPending || edit.isPending;

  return (
    <div className="px-4 py-3.5 text-[13px]" data-testid={`claim-${c.id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-xs">{c.id}</span>
        <Badge value={c.status} />
        <span className="text-xs text-muted-foreground">
          {[
            c.kind.replaceAll("_", " "),
            c.qualifier,
            c.resume_lines.length > 0 && `resume ${c.resume_lines.length === 1 ? "line" : "lines"} ${c.resume_lines.join(", ")}`,
            c.skills.length > 0 && `skills: ${c.skills.join(", ")}`,
            c.caveats.length > 0 && `caveats: ${c.caveats.join(", ")}`,
          ].filter(Boolean).join("; ")}
        </span>
        {c.caveat_for.length > 0 && (
          <span title="Context, never a selling point: never cited alone in an email (SPEC §4.1)">
            <Pill tone="warning">caveat for {c.caveat_for.join(", ")}</Pill>
          </span>
        )}
        <div className="ml-auto flex gap-1.5">
          {c.status !== "CONFIRMED" && c.status !== "REJECTED" && (
            <Button size="xs" disabled={busy} onClick={() => confirm.mutate()}>
              Confirm
            </Button>
          )}
          {c.status !== "REJECTED" && (
            <>
              <Button size="xs" variant="outline" aria-expanded={mode === "edit"} onClick={() => setMode(mode === "edit" ? "view" : "edit")}>
                Edit
              </Button>
              <Button size="xs" variant="ghost" aria-expanded={mode === "reject"} onClick={() => setMode(mode === "reject" ? "view" : "reject")}>
                Reject
              </Button>
            </>
          )}
        </div>
      </div>
      {mode === "edit" ? (
        <div className="mt-2 flex gap-2">
          <Textarea aria-label={`Text of claim ${c.id}`} rows={2} value={text} onChange={(e) => setText(e.target.value)} />
          <Button size="sm" className="self-start" disabled={busy} onClick={() => edit.mutate()}>
            Save
          </Button>
        </div>
      ) : (
        <p className="mt-1.5 max-w-[90ch] leading-relaxed">{c.text}</p>
      )}
      {mode === "reject" && (
        <div className="mt-2 flex gap-2">
          <Input aria-label={`Reason to reject claim ${c.id}`} placeholder="Reason (required)" value={reason} onChange={(e) => setReason(e.target.value)} />
          <Button size="sm" variant="destructive" disabled={busy || !reason.trim()} onClick={() => reject.mutate()}>
            Reject
          </Button>
        </div>
      )}
      <blockquote className="mt-2 max-w-[90ch] border-l-2 pl-3 text-xs text-muted-foreground">
        “{c.source_quote}”
        <div className="mt-0.5 font-mono break-all text-muted-foreground/70">{c.source_ref}</div>
      </blockquote>
      {(c.notes || c.stale_reason) && <p className="mt-1 text-xs text-muted-foreground">{c.stale_reason ?? c.notes}</p>}
    </div>
  );
}
