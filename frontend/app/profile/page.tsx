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
  listVariants,
  rejectClaim,
  type Claim,
  type Conflict,
  type Variant,
} from "@/lib/api";

import { Badge, Count, Page, PageHeader, Pill, Section } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

const isSelfAttested = (c: Claim) =>
  c.status === "PROPOSED" && c.project_id === null && c.source_kind === "resume" &&
  (c.kind === "education" || c.kind === "achievement");

export default function ProfilePage() {
  const qc = useQueryClient();
  const claims = useQuery({ queryKey: ["claims"], queryFn: listClaims });
  const conflicts = useQuery({ queryKey: ["conflicts"], queryFn: listConflicts });
  const variants = useQuery({ queryKey: ["variants"], queryFn: listVariants });
  const projects = useQuery({ queryKey: ["projects"], queryFn: listProjects });
  const [error, setError] = useState<string | null>(null);

  const refresh = () => {
    setError(null);
    qc.invalidateQueries({ queryKey: ["claims"] });
    qc.invalidateQueries({ queryKey: ["variants"] });
  };
  const group = useMutation({ mutationFn: confirmGroup, onSuccess: refresh, onError: (e: Error) => setError(e.message) });

  const loadError = claims.error ?? conflicts.error ?? variants.error ?? projects.error;
  if (loadError) {
    return (
      <Page>
        <p className="text-sm text-destructive">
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
  for (const c of all) {
    const key = c.project_id ?? "profile (education, achievements, skills)";
    byProject.set(key, [...(byProject.get(key) ?? []), c]);
  }

  return (
    <Page>
      <PageHeader
        title="Profile"
        sub={
          <>
            {all.length} claims ·{" "}
            {Object.entries(counts)
              .map(([k, v]) => `${v} ${k.toLowerCase()}`)
              .join(" · ") || "none yet"}
          </>
        }
      />
      <p className="-mt-4 max-w-[80ch] text-sm text-muted-foreground">
        Claims are proposed by extraction batches and are used nowhere until you confirm them. Every action here is recorded in the
        audit log as an owner action.
      </p>
      {error && <p role="alert" className="rounded-md bg-destructive/10 px-3 py-2 text-sm text-destructive">{error}</p>}

      {selfAttested.length > 0 && (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border bg-card px-4 py-3 text-sm shadow-panel">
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

      <Section flush title={<>Projects <Count n={projects.data?.length ?? "…"} /></>}>
          <div className="overflow-x-auto">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Project</th>
                  <th>Status</th>
                  <th>Kind</th>
                  <th>Repo @ pinned commit</th>
                </tr>
              </thead>
              <tbody>
                {(projects.data ?? []).map((p) => (
                  <tr key={p.id} className={p.removed ? "text-muted-foreground" : undefined}>
                    <td className="font-medium">
                      {p.id}
                      {p.removed && " (removed)"}
                    </td>
                    <td>{p.status}</td>
                    <td className="text-muted-foreground">{p.kind}</td>
                    <td className="font-mono text-xs">{p.repo ? `${p.repo} @ ${(p.last_sha ?? "not synced").slice(0, 12)}` : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>

        <Section flush title={<>Conflicts <Count n={conflicts.data?.length ?? "…"} /></>} action={<span className="text-xs text-muted-foreground">listed, never auto-resolved</span>}>
          {(conflicts.data ?? []).length === 0 ? (
            <p className="px-4 py-3 text-sm text-muted-foreground">No conflicts.</p>
          ) : (
            <div className="divide-y">{(conflicts.data ?? []).map((c) => <ConflictRow key={c.key} c={c} />)}</div>
          )}
        </Section>

      {(variants.data ?? []).map((v) => <VariantCoverage key={v.id} v={v} />)}

      {[...byProject.entries()].map(([project, list]) => (
        <Section
          key={project}
          flush
          className="scroll-mt-6 target:[&>div:last-child]:ring-2 target:[&>div:last-child]:ring-primary/40"
          id={`project-${project}`}
          title={<>Claims · {project} <Count n={list.length} /></>}
        >
          <div className="divide-y">
            {list.map((c) => (
              <ClaimCard key={c.id} c={c} onDone={refresh} onError={setError} />
            ))}
          </div>
        </Section>
      ))}
      {all.length === 0 && !claims.isLoading && (
        <Section title="Claims">
          <p className="text-sm text-muted-foreground">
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
    <div className="px-4 py-3 text-sm">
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

function VariantCoverage({ v }: { v: Variant }) {
  const ok = v.coverage.filter((r) => r.status === "OK").length;
  return (
    <Section flush title={<>Resume variant {v.id} <span className="font-normal text-muted-foreground">· {v.file}</span></>}>
      <p className="border-b px-4 py-2.5 text-xs text-muted-foreground">
        pages {v.page_count ?? "not compiled"}
        {v.owner_page_count != null && ` · your PDF ${v.owner_page_count} page(s), text similarity ${v.owner_text_similarity}`}
        {v.derived_from && ` · derived from ${v.derived_from}, reorder-only ${v.reorder_only ? "PASS" : "FAIL"}`}
        {" · "}
        {ok}/{v.coverage.length} lines backed by confirmed claims
        {v.flagged && <span className="text-warning"> · FLAGGED: {v.flag_reason}</span>}
      </p>
      <div className="max-h-[32rem] overflow-auto">
      <table className="data-table min-w-[640px]">
        <tbody>
          {v.coverage.map((r) => (
            <tr key={r.line}>
              <td className="font-mono text-xs text-muted-foreground">L{r.line}</td>
              <td>
                <Badge value={r.status} />
                {r.uncovered_numbers.length > 0 && (
                  <div className="text-xs text-warning">unbacked: {r.uncovered_numbers.join(", ")}</div>
                )}
              </td>
              <td className="font-mono text-xs text-muted-foreground">{r.claims.join(" ") || "—"}</td>
              <td>{r.text}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
    </Section>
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
    <div className="px-4 py-3.5 text-sm" data-testid={`claim-${c.id}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-xs">{c.id}</span>
        <Badge value={c.status} />
        <span className="text-xs text-muted-foreground">
          {c.kind}
          {c.qualifier && ` · ${c.qualifier}`}
          {c.resume_lines.length > 0 && ` · backs resume ${c.resume_lines.map((l) => `L${l}`).join(", ")}`}
          {c.skills.length > 0 && ` · skills: ${c.skills.join(", ")}`}
          {c.caveats.length > 0 && ` · caveats: ${c.caveats.join(", ")}`}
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
