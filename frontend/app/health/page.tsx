"use client";

import { useEffect, useState } from "react";
import { API_URL, getDoctor, getHealth, type DoctorCheck, type Health } from "@/lib/api";

const BADGE: Record<DoctorCheck["status"], string> = {
  OK: "bg-success/15 text-success",
  WARN: "bg-warning/15 text-warning",
  FAIL: "bg-destructive/15 text-destructive",
  SKIP: "bg-muted text-muted-foreground",
};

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

  return (
    <main className="mx-auto w-full max-w-4xl p-6 space-y-6">
      <h1 className="text-2xl font-semibold">Internship Agent</h1>

      <section className="rounded-lg border bg-card p-4">
        <h2 className="font-medium mb-2">API health</h2>
        {error && (
          <p className="text-destructive">
            Cannot reach {API_URL}: {error}. Start it with <code>uv run ia serve</code> in backend/.
          </p>
        )}
        {!error && !health && <p className="text-muted-foreground">Loading…</p>}
        {health && (
          <p data-testid="health">
            status <b>{health.status}</b> · version {health.version} · DB revision{" "}
            {health.db_revision ?? "none"} (head {health.db_head}) · {health.time}
          </p>
        )}
      </section>

      <section className="rounded-lg border bg-card p-4">
        <h2 className="font-medium mb-2">ia doctor (offline checks)</h2>
        {checks && (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-muted-foreground">
                <th className="py-1 pr-3">Check</th>
                <th className="py-1 pr-3">Status</th>
                <th className="py-1 pr-3">Detail</th>
                <th className="py-1">Fix</th>
              </tr>
            </thead>
            <tbody>
              {checks.map((c) => (
                <tr key={c.name} className="border-t align-top">
                  <td className="py-1 pr-3 whitespace-nowrap">{c.name}</td>
                  <td className="py-1 pr-3">
                    <span className={`rounded px-2 py-0.5 text-xs font-medium ${BADGE[c.status]}`}>
                      {c.status}
                    </span>
                  </td>
                  <td className="py-1 pr-3 break-all">{c.detail}</td>
                  <td className="py-1">{c.fix ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </main>
  );
}
