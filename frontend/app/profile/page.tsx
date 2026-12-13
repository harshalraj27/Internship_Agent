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

const STATUS: Record<string, string> = {
  PROPOSED: "bg-info/15 text-info",
  CONFIRMED: "bg-success/15 text-success",
  REJECTED: "bg-muted text-muted-foreground",
  STALE: "bg-warning/15 text-warning",
  OK: "bg-success/15 text-success",
  UNMAPPED: "bg-destructive/15 text-destructive",
  NUMBERS_UNBACKED: "bg-warning/15 text-warning",
  open: "bg-destructive/15 text-destructive",
  resolved: "bg-success/15 text-success",
  withdrawn: "bg-muted text-muted-foreground",
};

function Badge({ value }: { value: string }) {
  return (
    <span className={`rounded px-2 py-0.5 text-xs font-medium whitespace-nowrap ${STATUS[value] ?? "bg-muted"}`}>
      {value}
    </span>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border bg-card p-4 space-y-3">
      <h2 className="font-medium">{title}</h2>
      {children}
    </section>
  );
}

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
      <main className="mx-auto w-full max-w-6xl p-6">
        <p className="text-destructive">
          Cannot load the profile from {API_URL}: {(loadError as Error).message}. Start the API with{" "}
          <code>uv run ia serve</code> in backend/.
        </p>
      </main>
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
    <main className="mx-auto w-full max-w-6xl p-6 space-y-6">
      <div className="flex flex-wrap items-baseline gap-3">
        <h1 className="text-2xl font-semibold">Profile</h1>
        <span className="text-sm text-muted-foreground">
          {all.length} claims ·{" "}
          {Object.entries(counts)
            .map(([k, v]) => `${v} ${k.toLowerCase()}`)
            .join(" · ") || "none yet"}
        </span>
      </div>
      <p className="text-sm text-muted-foreground">
        Claims are proposed by extraction batches and are used nowhere until you confirm them. Every action here is
        recorded in the audit log as an owner action.
      </p>
      {error && <p className="rounded bg-destructive/10 p-2 text-sm text-destructive">{error}</p>}

      {selfAttested.length > 0 && (
        <div className="flex items-center gap-3 rounded-lg border border-info/40 bg-info/10 p-3 text-sm">
          <span>
            {selfAttested.length} self-attested resume claims (education, achievements) are waiting:{" "}
            {selfAttested.map((c) => c.id).join(", ")}
          </span>
          <button
            className="ml-auto rounded bg-primary px-3 py-1 text-primary-foreground disabled:opacity-50"
            disabled={group.isPending}
            onClick={() => group.mutate()}
          >
            Confirm all {selfAttested.length}
          </button>
        </div>
      )}

      <Section title="Projects">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-muted-foreground">
              <th className="py-1 pr-3">Project</th>
              <th className="py-1 pr-3">Status</th>
              <th className="py-1 pr-3">Kind</th>
              <th className="py-1">Repo @ pinned commit</th>
            </tr>
          </thead>
          <tbody>
            {(projects.data ?? []).map((p) => (
              <tr key={p.id} className="border-t">
                <td className="py-1 pr-3">{p.id}{p.removed && " (removed)"}</td>
                <td className="py-1 pr-3">{p.status}</td>
                <td className="py-1 pr-3">{p.kind}</td>
                <td className="py-1 font-mono text-xs">{p.repo ? `${p.repo} @ ${(p.last_sha ?? "not synced").slice(0, 12)}` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>

      <Section title="Conflicts (listed, never auto-resolved)">
        {(conflicts.data ?? []).map((c) => <ConflictRow key={c.key} c={c} />)}
      </Section>

      {(variants.data ?? []).map((v) => <VariantCoverage key={v.id} v={v} />)}

      {[...byProject.entries()].map(([project, list]) => (
        <Section key={project} title={`Claims · ${project}`}>
          <div className="space-y-2">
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
    </main>
  );
}

function ConflictRow({ c }: { c: Conflict }) {
  return (
    <div className="border-t pt-2 text-sm first:border-t-0 first:pt-0">
      <div className="flex items-center gap-2">
        <Badge value={c.status} />
        <span className="font-mono text-xs text-muted-foreground">{c.key}</span>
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
    <Section title={`Variant ${v.id} (${v.file})`}>
      <p className="text-sm text-muted-foreground">
        pages {v.page_count ?? "not compiled"}
        {v.owner_page_count != null && ` · your PDF ${v.owner_page_count} page(s), text similarity ${v.owner_text_similarity}`}
        {v.derived_from && ` · derived from ${v.derived_from}, reorder-only ${v.reorder_only ? "PASS" : "FAIL"}`}
        {" · "}
        {ok}/{v.coverage.length} lines backed by confirmed claims
        {v.flagged && <span className="text-warning"> · FLAGGED: {v.flag_reason}</span>}
      </p>
      <table className="w-full text-sm">
        <tbody>
          {v.coverage.map((r) => (
            <tr key={r.line} className="border-t align-top">
              <td className="py-1 pr-2 font-mono text-xs text-muted-foreground">L{r.line}</td>
              <td className="py-1 pr-2">
                <Badge value={r.status} />
                {r.uncovered_numbers.length > 0 && (
                  <div className="text-xs text-warning">unbacked: {r.uncovered_numbers.join(", ")}</div>
                )}
              </td>
              <td className="py-1 pr-2 text-xs text-muted-foreground">{r.claims.join(" ") || "—"}</td>
              <td className="py-1">{r.text}</td>
            </tr>
          ))}
        </tbody>
      </table>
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
    <div className="rounded border p-3 text-sm" data-testid={`claim-${c.id}`}>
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
          <span
            className="rounded bg-warning/15 px-1.5 py-0.5 text-xs text-warning"
            title="Context, never a selling point: never cited alone in an email (SPEC §4.1)"
          >
            caveat for {c.caveat_for.join(", ")}
          </span>
        )}
        <div className="ml-auto flex gap-2">
          {c.status !== "CONFIRMED" && c.status !== "REJECTED" && (
            <button className="rounded bg-success px-2 py-0.5 text-background disabled:opacity-50" disabled={busy} onClick={() => confirm.mutate()}>
              Confirm
            </button>
          )}
          {c.status !== "REJECTED" && (
            <>
              <button className="rounded border px-2 py-0.5" onClick={() => setMode(mode === "edit" ? "view" : "edit")}>
                Edit
              </button>
              <button className="rounded border px-2 py-0.5" onClick={() => setMode(mode === "reject" ? "view" : "reject")}>
                Reject
              </button>
            </>
          )}
        </div>
      </div>
      {mode === "edit" ? (
        <div className="mt-2 flex gap-2">
          <textarea className="w-full rounded border p-1" rows={2} value={text} onChange={(e) => setText(e.target.value)} />
          <button className="self-start rounded bg-foreground/80 px-2 py-0.5 text-background" disabled={busy} onClick={() => edit.mutate()}>
            Save
          </button>
        </div>
      ) : (
        <p className="mt-1">{c.text}</p>
      )}
      {mode === "reject" && (
        <div className="mt-2 flex gap-2">
          <input className="w-full rounded border p-1" placeholder="Reason (required)" value={reason} onChange={(e) => setReason(e.target.value)} />
          <button className="rounded bg-destructive px-2 py-0.5 text-white" disabled={busy || !reason.trim()} onClick={() => reject.mutate()}>
            Reject
          </button>
        </div>
      )}
      <blockquote className="mt-2 border-l-2 pl-2 text-xs text-muted-foreground">
        “{c.source_quote}”
        <div className="mt-0.5 font-mono break-all text-muted-foreground/70">{c.source_ref}</div>
      </blockquote>
      {(c.notes || c.stale_reason) && <p className="mt-1 text-xs text-muted-foreground">{c.stale_reason ?? c.notes}</p>}
    </div>
  );
}
