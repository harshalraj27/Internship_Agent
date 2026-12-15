"use client";
// Opportunity map (decision 028): speculative companies you have not contacted, counted by fit
// (target domain + matched skills, 0-4) and by how you could reach them (the ladder, 0-4).
// Darker = more companies. Outlined: "Email now" (fit >= 3, reach >= 2) and "Find a person"
// (fit >= 3, reach < 2). The map only shows; `ia daily` keeps its own rules.
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { GraduationCap, MapPin } from "lucide-react";
import { getOpportunityMap, listMapCompanies, type MapFilter } from "@/lib/api";
import { Count, Empty, LoadError, Page, PageHeader, Pill, Section, Select, Toolbar } from "@/components/ui";
import { ZONE } from "@/components/fit";
import { CompanyIcon } from "@/components/company-icon";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

type Pick = { fit_min: number; fit_max: number; reach_min: number; reach_max: number; label: string };

const FITS = [0, 1, 2, 3, 4];
const LEVELS = [4, 3, 2, 1, 0];
const LOCATION: Record<string, string> = {
  INDIA: "India",
  REMOTE_FRIENDLY: "Remote-friendly",
  ABROAD_ONSITE: "Abroad, on-site",
  unknown: "Location unknown",
};
const pretty = (s: string) => s.replaceAll("_", " ");

// Count -> shade step (1-4); 0 stays an empty cell. Steps are wide because counts run 1..3000.
const step = (n: number) => (n === 0 ? 0 : n <= 5 ? 1 : n <= 30 ? 2 : n <= 200 ? 3 : 4);

function zonePick(z: "email_now" | "find_person", fz: number, rz: number): Pick {
  return z === "email_now"
    ? { fit_min: fz, fit_max: 4, reach_min: rz, reach_max: 4, label: ZONE.email_now.label }
    : { fit_min: fz, fit_max: 4, reach_min: 0, reach_max: rz - 1, label: ZONE.find_person.label };
}

function Grid({
  counts,
  levels,
  fz,
  rz,
  pick,
  onPick,
}: {
  counts: Map<string, number>;
  levels: Record<string, string>;
  fz: number;
  rz: number;
  pick: Pick;
  onPick: (p: Pick) => void;
}) {
  // Grid lines: column 1 = level labels, columns 2..6 = fit 0..4; rows 1..5 = level 4..0.
  const col = (fit: number) => fit + 2;
  const row = (lvl: number) => 5 - lvl;
  const zoneBox = (z: "email_now" | "find_person", r0: number, r1: number) => (
    <div
      aria-hidden
      className={cn(
        "pointer-events-none relative -m-1 rounded-lg border-2",
        z === "email_now" ? "border-success" : "border-dashed border-warning",
      )}
      style={{ gridColumn: `${col(fz)} / ${col(4) + 1}`, gridRow: `${row(r0)} / ${row(r1) + 1}` }}
    >
      <span
        className={cn(
          "absolute left-2 bg-card px-1 text-[11px] leading-4 font-medium",
          z === "email_now" ? "-top-2.5" : "-bottom-2.5",
        )}
      >
        {ZONE[z].label}
      </span>
    </div>
  );
  return (
    <div>
      <div
        className="grid gap-1 pt-3"
        style={{ gridTemplateColumns: "minmax(1.75rem, max-content) repeat(5, minmax(2.75rem, 1fr))", gridTemplateRows: "repeat(5, 3.25rem) auto" }}
      >
        {LEVELS.map((lvl) => (
          <div key={`l${lvl}`} className="flex items-center gap-2 pr-2 text-xs text-muted-foreground" style={{ gridColumn: 1, gridRow: row(lvl) }}>
            <span className="font-medium text-foreground tabular-nums">{lvl}</span>
            <span className="hidden max-w-36 leading-tight sm:inline">{levels[lvl]}</span>
          </div>
        ))}
        {LEVELS.flatMap((lvl) =>
          FITS.map((fit) => {
            const n = counts.get(`${fit}:${lvl}`) ?? 0;
            const s = step(n);
            const on = pick.fit_min === fit && pick.fit_max === fit && pick.reach_min === lvl && pick.reach_max === lvl;
            return (
              <button
                key={`${fit}:${lvl}`}
                type="button"
                disabled={n === 0}
                aria-pressed={on}
                aria-label={`Fit ${fit}, reach ${lvl} (${levels[lvl]}): ${n} ${n === 1 ? "company" : "companies"}`}
                title={`Fit ${fit} · ${levels[lvl]} · ${n.toLocaleString()}`}
                onClick={() => onPick({ fit_min: fit, fit_max: fit, reach_min: lvl, reach_max: lvl, label: `Fit ${fit} · ${levels[lvl]}` })}
                className={cn(
                  "grid place-items-center rounded-md text-sm font-semibold tabular-nums transition-[box-shadow,transform] outline-offset-2",
                  s === 0 ? "border border-dashed text-muted-foreground/50" : "cursor-pointer hover:-translate-y-px hover:shadow-md",
                  on && "ring-2 ring-foreground ring-offset-2 ring-offset-card",
                )}
                style={{
                  gridColumn: col(fit),
                  gridRow: row(lvl),
                  ...(s ? { background: `var(--heat-${s})`, color: `var(--heat-ink-${s})` } : {}),
                }}
              >
                {n === 0 ? "·" : n.toLocaleString()}
              </button>
            );
          }),
        )}
        {zoneBox("email_now", 4, rz)}
        {zoneBox("find_person", rz - 1, 0)}
        <span className="self-center pt-3.5 pr-2 text-[11px] text-muted-foreground" style={{ gridColumn: 1, gridRow: 6 }}>
          <span className="hidden sm:inline">reach ↑ · fit →</span>
          <span className="sm:hidden">↑ →</span>
        </span>
        {FITS.map((f) => (
          <span key={f} className="pt-3.5 text-center text-xs font-medium tabular-nums" style={{ gridColumn: col(f), gridRow: 6 }}>
            {f}
          </span>
        ))}
      </div>
      <p className="mt-1 text-right text-xs text-muted-foreground">Fit: 1 for a target domain + matched skills (up to 3)</p>
      <ol className="mt-3 grid gap-x-4 gap-y-0.5 text-xs text-muted-foreground sm:hidden">
        {LEVELS.map((l) => (
          <li key={l}>
            <span className="font-medium text-foreground tabular-nums">{l}</span> {levels[l]}
          </li>
        ))}
      </ol>
      <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-muted-foreground" aria-hidden>
        <span>Fewer</span>
        {[1, 2, 3, 4].map((s) => (
          <span key={s} className="h-3 w-6 rounded-sm" style={{ background: `var(--heat-${s})` }} />
        ))}
        <span>More (1–5, 6–30, 31–200, 200+)</span>
      </div>
    </div>
  );
}

function CompanyList({ f, pick }: { f: MapFilter; pick: Pick }) {
  const { label, ...range } = pick;
  const q = useQuery({ queryKey: ["map", "companies", f, range], queryFn: () => listMapCompanies({ ...f, ...range }) });
  return (
    <Section flush title={<>{label} <Count n={q.data ? (q.data.length >= 200 ? "200+" : q.data.length) : "…"} /></>}>
      {q.error ? (
        <p className="px-4 py-3 text-sm text-destructive">{(q.error as Error).message}</p>
      ) : !q.data ? (
        <div className="space-y-2 p-4">
          <Skeleton className="h-5" />
          <Skeleton className="h-5" />
        </div>
      ) : q.data.length === 0 ? (
        <div className="p-4">
          <Empty title="No companies here">Pick another cell, or clear a filter.</Empty>
        </div>
      ) : (
        <ul className="divide-y text-sm">
          {q.data.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5">
              <CompanyIcon id={c.id} name={c.name} icon={c.icon} size="sm" />
              <Link href={`/companies/${encodeURIComponent(c.id)}`} className="font-medium hover:underline">
                {c.name}
              </Link>
              <span className="text-xs text-muted-foreground tabular-nums">
                fit {c.fit} · reach {c.reach}
              </span>
              {c.alumni && (
                <span className="inline-flex items-center gap-1 text-xs text-success">
                  <GraduationCap aria-hidden className="size-3.5" /> alumni
                </span>
              )}
              {c.location && (
                <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
                  <MapPin aria-hidden className="size-3" /> {LOCATION[c.location] ?? c.location}
                </span>
              )}
              {c.skills.length > 0 && (
                <span className="ml-auto flex flex-wrap gap-1">
                  {c.skills.slice(0, 4).map((s) => (
                    <span key={s} className="rounded-full border px-2 text-[11px] text-muted-foreground">
                      {s}
                    </span>
                  ))}
                </span>
              )}
              {c.one_liner && <p className="w-full truncate text-xs text-muted-foreground">{c.one_liner}</p>}
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

export default function MapPage() {
  const [f, setF] = useState<MapFilter>({});
  const q = useQuery({ queryKey: ["map", f], queryFn: () => getOpportunityMap(f) });
  const [pick, setPick] = useState<Pick | null>(null);
  if (q.error) return <LoadError error={q.error} />;
  const m = q.data;
  const fz = m?.fit_zone ?? 3;
  const rz = m?.reach_zone ?? 2;
  const current = pick ?? zonePick("email_now", fz, rz);
  const counts = new Map((m?.cells ?? []).map((c) => [`${c.fit}:${c.reach}`, c.count]));
  const levels = (m?.levels ?? {}) as Record<string, string>;
  const ex = m?.excluded ?? {};
  return (
    <Page>
      <PageHeader
        title="Opportunity map"
        sub={
          m
            ? `${m.total.toLocaleString()} companies you have not contacted, by fit and by how you could reach them. ${ex.contacted ?? 0} contacted${ex.snoozed ? ` and ${ex.snoozed} snoozed` : ""} are left out.`
            : "Loading…"
        }
      />
      <div className="grid gap-3 sm:grid-cols-2">
        {(["email_now", "find_person"] as const).map((z) => {
          const p = zonePick(z, fz, rz);
          const on = current.label === p.label && current.fit_min === p.fit_min && current.reach_max === p.reach_max;
          return (
            <button
              key={z}
              type="button"
              aria-pressed={on}
              onClick={() => setPick(p)}
              className={cn(
                "rounded-lg border bg-card px-4 py-3 text-left shadow-panel transition-colors hover:bg-subtle",
                on && "border-foreground/40 ring-1 ring-foreground/20",
              )}
            >
              <span className="flex items-center gap-2 text-xs text-muted-foreground">
                <Pill tone={ZONE[z].tone}>{ZONE[z].label}</Pill>
                {z === "email_now" ? `fit ${fz}+ · reach ${rz}+` : `fit ${fz}+ · reach below ${rz}`}
              </span>
              <span className="mt-1.5 block text-2xl font-semibold tracking-tight tabular-nums">
                {m ? m.zones[z]?.toLocaleString() : "…"}
              </span>
              <span className="block text-xs text-muted-foreground">{ZONE[z].hint}</span>
            </button>
          );
        })}
      </div>

      <Section
        title="Fit × reach"
        action={
          <Toolbar className="sm:justify-end">
            <Select aria-label="Domain" value={f.domain ?? ""} onChange={(e) => setF({ ...f, domain: e.target.value || undefined })}>
              <option value="">All domains</option>
              {(m?.domains ?? []).map((d) => (
                <option key={d.value} value={d.value}>
                  {pretty(d.value)} ({d.count})
                </option>
              ))}
            </Select>
            <Select aria-label="Location" value={f.location ?? ""} onChange={(e) => setF({ ...f, location: e.target.value || undefined })}>
              <option value="">All locations</option>
              {(m?.locations ?? []).map((d) => (
                <option key={d.value} value={d.value}>
                  {LOCATION[d.value] ?? d.value} ({d.count})
                </option>
              ))}
            </Select>
          </Toolbar>
        }
      >
        {m ? (
          <Grid counts={counts} levels={levels} fz={fz} rz={rz} pick={current} onPick={setPick} />
        ) : (
          <Skeleton className="h-80" />
        )}
      </Section>

      <CompanyList f={f} pick={current} />
    </Page>
  );
}
