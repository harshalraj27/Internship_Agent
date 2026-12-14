"use client";

import { useEffect, useState } from "react";
import { API_URL, getDoctor, getHealth, type DoctorCheck, type Health } from "@/lib/api";
import { Page, PageHeader, Pill, Section, type Tone } from "@/components/ui";

const TONE: Record<DoctorCheck["status"], Tone> = { OK: "success", WARN: "warning", FAIL: "danger", SKIP: "faint" };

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
              <dd className="mt-0.5 text-xs">{new Date(health.time).toLocaleString()}</dd>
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
    </Page>
  );
}
