"use client";

import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { API_URL, getDoctor, getHealth, listSources, type DoctorCheck, type Health } from "@/lib/api";
import { Count, Page, PageHeader, Pill, Section, Select, fmtTime, relDate, type Tone } from "@/components/ui";

const TONE: Record<DoctorCheck["status"], Tone> = { OK: "success", WARN: "warning", FAIL: "danger", SKIP: "faint" };

// Where jobs come from, and which places are not being read.
function Sources() {
  const q = useQuery({ queryKey: ["sources"], queryFn: listSources });
  const [state, setState] = useState("");
  const all = q.data ?? [];
  const states = [...new Set(all.map((s) => s.state))].sort();
  const pick = state || (states.includes("unavailable") ? "unavailable" : states[0]);
  const rows = all.filter((s) => s.state === pick);
  return (
    <Section
      flush
      title={<>Job sources <Count n={all.length} /></>}
      action={
        <Select aria-label="Source state" value={pick ?? ""} onChange={(e) => setState(e.target.value)}>
          {states.map((s) => (
            <option key={s} value={s}>
              {s} ({all.filter((x) => x.state === s).length})
            </option>
          ))}
        </Select>
      }
    >
      {q.error && <p className="px-4 py-3 text-sm text-destructive">{(q.error as Error).message}</p>}
      <div className="max-h-96 overflow-auto">
        <table className="data-table min-w-[560px]">
          <thead>
            <tr><th>Company</th><th>System</th><th className="text-right">Jobs</th><th>Last read</th><th>Detail</th></tr>
          </thead>
          <tbody>
            {rows.map((s) => (
              <tr key={s.company_id}>
                <td className="font-medium">{s.company_name}</td>
                <td>{s.kind}</td>
                <td className="text-right">{s.jobs}</td>
                <td className="text-xs whitespace-nowrap">{s.last_ok ? relDate(s.last_ok) : "never"}</td>
                <td className="text-xs text-muted-foreground">{s.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Section>
  );
}

export default function HealthPage() {
  const [health, setHealth] = useState<Health | null>(null);
  const [checks, setChecks] = useState<DoctorCheck[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([getHealth(), getDoctor()])
      .then(([h, d]) => {
        setHealth(h);
        setChecks(d);
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  const bad = (checks ?? []).filter((c) => c.status === "FAIL" || c.status === "WARN").length;
  return (
    <Page width="narrow">
      <PageHeader
        title="Health"
        sub={checks ? (bad ? `${bad} check(s) need a look` : "Every offline check passes") : "The API and the offline checks from ia doctor"}
      />

      <Section title="API">
        {error && (
          <p className="text-sm text-destructive">
            Cannot reach {API_URL}: {error}. Start it with <code>uv run ia serve</code> in backend/.
          </p>
        )}
        {!error && !health && <p className="text-sm text-muted-foreground">Loading…</p>}
        {health && (
          <dl data-testid="health" className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm sm:grid-cols-4">
            <div>
              <dt className="text-xs text-muted-foreground">Status</dt>
              <dd className="mt-0.5">
                <Pill tone={health.status === "ok" ? "success" : "warning"}>{health.status}</Pill>
              </dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">Version</dt>
              <dd className="mt-0.5 font-mono text-xs">{health.version}</dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">DB revision</dt>
              <dd className="mt-0.5 font-mono text-xs">
                {health.db_revision ?? "none"}
                {health.db_revision !== health.db_head && <span className="text-warning"> (head {health.db_head})</span>}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-muted-foreground">Server time</dt>
              <dd className="mt-0.5 text-xs">{fmtTime(health.time)}</dd>
            </div>
          </dl>
        )}
      </Section>

      <Section flush title={<>ia doctor <span className="font-normal text-muted-foreground">· offline checks</span></>}>
        {!checks && !error && <p className="px-4 py-3 text-sm text-muted-foreground">Loading…</p>}
        {checks && (
          <div className="overflow-x-auto">
            <table className="data-table min-w-[560px]">
              <thead>
                <tr>
                  <th>Check</th>
                  <th>Status</th>
                  <th>Detail</th>
                  <th>Fix</th>
                </tr>
              </thead>
              <tbody>
                {checks.map((c) => (
                  <tr key={c.name}>
                    <td className="font-medium whitespace-nowrap">{c.name}</td>
                    <td>
                      <Pill tone={TONE[c.status]}>{c.status}</Pill>
                    </td>
                    <td className="break-all text-muted-foreground">{c.detail}</td>
                    <td className="text-xs">{c.fix ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
      <Sources />
    </Page>
  );
}
