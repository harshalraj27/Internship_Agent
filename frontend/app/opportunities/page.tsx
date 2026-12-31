"use client";
// The explorer: a scale that shows every match, a list in three bands, and a pane that is part of the
// selected row. On narrower screens a row opens the job's page.
// Keys: j / k move, s shortlist, x skip, / search, Esc close.
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { SearchX, Star } from "lucide-react";
import * as m from "motion/react-m";
import { AddJobButton } from "@/components/add-job";
import { Closes } from "@/components/closes";
import { CompanyIcon } from "@/components/company-icon";
import { JobView, useMoveRole } from "@/components/job";
import { CheckField, Empty, LoadError, Score, SearchField, Segmented, Select } from "@/components/ui";
import { MatchField } from "@/components/match-field";
import { CountUp } from "@/components/motion";
import { useDeadlines } from "@/components/use-deadlines";
import { Verdict } from "@/components/verdict";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useWide } from "@/components/use-wide";
import { listApplications, listOpportunities, listOutreach, type OpportunityRow } from "@/lib/api";
import type { Deadline } from "@/lib/deadlines";
import { familyLabel, isFresh, modeFromLocation, shortPlace } from "@/lib/roles";
import { STAGES, buildPipeline, byMatch, ruledOut, type Item } from "@/lib/stages";
import { cn } from "@/lib/utils";

type Tab = "open" | "NEW" | "SHORTLISTED" | "SKIPPED" | "CLOSED" | "all";
const TABS: { key: Tab; label: string }[] = [
  { key: "open", label: "Open" }, { key: "NEW", label: "New" }, { key: "SHORTLISTED", label: "Shortlisted" },
  { key: "SKIPPED", label: "Skipped" }, { key: "CLOSED", label: "Closed" }, { key: "all", label: "All" },
];
const inTab = (o: OpportunityRow, t: Tab) => t === "all" || (t === "open" ? o.status !== "CLOSED" && o.status !== "SKIPPED" : o.status === t);
type Place = "near" | "abroad" | "all";
const PLACES: { key: Place; label: string }[] = [{ key: "near", label: "India and remote" }, { key: "abroad", label: "Abroad" }, { key: "all", label: "Everywhere" }];
// Your shortlist always shows whole: you chose those roles, wherever they are.
const inPlace = (o: OpportunityRow, p: Place, t: Tab) => p === "all" || t === "SHORTLISTED" || (o.place === "near") === (p === "near");
const SORTS: Record<string, { label: string; fn: (a: OpportunityRow, b: OpportunityRow) => number }> = {
  match: { label: "Best match", fn: byMatch },
  newest: { label: "Newest first", fn: (a, b) => b.first_seen_at.localeCompare(a.first_seen_at) || byMatch(a, b) },
  company: { label: "Company", fn: (a, b) => a.company_name.localeCompare(b.company_name) || byMatch(a, b) },
};

// The list reads in three parts, so a score never has to be judged on its own.
const BANDS = [
  { min: 75, label: "Strong matches" },
  { min: 55, label: "Worth a look" },
  { min: -1, label: "Long shots" },
];
const STAGE_INK: Record<string, string> = { discovered: "bg-stage-1", shortlisted: "bg-stage-2", preparing: "bg-stage-3", contacted: "bg-stage-4", talking: "bg-stage-5", interview: "bg-stage-6", closed: "bg-stage-7" };

function Row({ o, on, now, onOpen, stage, closes, move }: { o: OpportunityRow; on: boolean; now: number; onOpen: () => void; stage?: Item; closes?: Deadline; move: ReturnType<typeof useMoveRole> }) {
  const ref = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (on) ref.current?.scrollIntoView({ block: "nearest" });
  }, [on]);
  const out = ruledOut(o);
  const mode = modeFromLocation(o.location);
  const s = STAGES.find((x) => x.key === stage?.stage);
  const act = (status: "SHORTLISTED" | "SKIPPED") => move.mutate({ id: o.id, status, title: o.title });
  return (
    <li ref={ref} className="group @container relative scroll-my-40">
      {on && <m.span aria-hidden layoutId="open-role" initial={false} className="absolute inset-0 rounded-xl bg-solid shadow-lit xl:-right-4 xl:rounded-r-none" />}
      <button type="button" onClick={onOpen} aria-current={on || undefined} className={cn("relative flex w-full items-center gap-4 rounded-xl px-3 py-3 text-left -outline-offset-2 transition-colors duration-100", !on && "hover:bg-subtle")}>
        <Score value={o.score} out={out} className="w-10 shrink-0 text-[1.65rem]" />
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-2">
            <span className={cn("truncate text-sm font-medium", out && "text-muted-foreground")}>{o.title}</span>
            {isFresh(o, now) && <span className="shrink-0 text-xs text-cool">New</span>}
          </span>
          <span className="mt-1 flex min-w-0 items-center gap-1.5 text-[13px] text-muted-foreground">
            <CompanyIcon id={o.company_id} name={o.company_name} size="sm" />
            <span className="truncate" title={o.location}>{o.company_name}, {shortPlace(o.location)}{mode && !/remote|hybrid/i.test(shortPlace(o.location)) ? `, ${mode.toLowerCase()}` : ""}</span>
          </span>
        </span>
        <span className={cn("flex shrink-0 flex-col items-end gap-1 text-xs transition-opacity duration-100", o.status === "NEW" && "group-focus-within:opacity-0 group-hover:opacity-0 [@media(hover:none)]:opacity-100!")}>
          {closes ? <Closes d={closes} now={now} /> : <Verdict value={o.eligibility} className="text-muted-foreground @max-sm:hidden" />}
          <span className="flex items-center gap-1.5 text-foreground/85"><span aria-hidden className={cn("size-1.5 rounded-full", STAGE_INK[s?.key ?? "discovered"])} /><span>{s?.label ?? (o.status === "CLOSED" ? "Closed" : "Discovered")}</span></span>
        </span>
      </button>
      {o.status === "NEW" && (
        <span className="absolute top-1/2 right-3 flex -translate-y-1/2 gap-1 opacity-0 transition-opacity duration-100 group-focus-within:opacity-100 group-hover:opacity-100 [@media(hover:none)]:hidden">
          <Button size="sm" variant="outline" className="bg-popover" disabled={move.isPending} onClick={() => act("SHORTLISTED")}><Star /> Shortlist</Button>
          <Button size="sm" variant="ghost" disabled={move.isPending} onClick={() => act("SKIPPED")}>Skip</Button>
        </span>
      )}
    </li>
  );
}

export default function OpportunitiesPage() {
  const q = useQuery({ queryKey: ["opportunities"], queryFn: listOpportunities });
  const router = useRouter();
  const wide = useWide();
  const [tab, setTab] = useState<Tab>("open");
  const [place, setPlace] = useState<Place>("near");
  const [text, setText] = useState("");
  const [verdict, setVerdict] = useState("possible");
  const [family, setFamily] = useState("all");
  const [source, setSource] = useState("all");
  const [research, setResearch] = useState(false);
  const [sort, setSort] = useState("match");
  // undefined: nothing chosen yet, so the pane shows the first role. null: you closed the pane.
  const [chosen, setSel] = useState<number | null | undefined>(undefined);
  const [added, setAdded] = useState<number | null>(null); // a job just added opens even if a filter hides it
  const [dir, setDir] = useState(1);
  const search = useRef<HTMLInputElement>(null);
  const move = useMoveRole();
  const all = useMemo(() => q.data ?? [], [q.data]);
  // Everything except the status tab and the place, so their counts match what you would see.
  const pool = useMemo(() => {
    const words = text.toLowerCase().split(/\s+/).filter(Boolean);
    return all.filter((o) => {
      const hay = `${o.title} ${o.company_name} ${o.location} ${familyLabel(o.role_family)}`.toLowerCase();
      return (
        words.every((w) => hay.includes(w)) &&
        (verdict === "all" || (verdict === "possible" ? o.verdict !== "INELIGIBLE" : o.verdict === verdict)) &&
        (family === "all" || o.role_family === family) &&
        (source === "all" || o.sources.includes(source)) &&
        (research || !o.is_research)
      );
    });
  }, [all, text, verdict, family, source, research]);
  const hiddenResearch = research ? 0 : all.filter((o) => o.is_research && o.verdict !== "INELIGIBLE" && inTab(o, tab) && inPlace(o, place, tab)).length;
  const rows = useMemo(() => pool.filter((o) => inTab(o, tab) && inPlace(o, place, tab)).sort(SORTS[sort].fn), [pool, tab, place, sort]);
  const now = q.dataUpdatedAt;
  const sel = chosen === null || chosen === added || rows.some((o) => o.id === chosen) ? (chosen ?? null) : (rows[0]?.id ?? null);
  const shown = wide ? sel : null;
  const mails = useQuery({ queryKey: ["outreach"], queryFn: listOutreach });
  const apps = useQuery({ queryKey: ["applications"], queryFn: listApplications });
  const stages = useMemo(() => new Map(buildPipeline(all, mails.data ?? [], [], apps.data ?? []).flatMap((i) => (i.role ? [[i.role.id, i] as const] : []))), [all, mails.data, apps.data]);
  const deadlines = useDeadlines(q.data);
  const pick = (id: number) => {
    setDir(rows.findIndex((o) => o.id === id) < rows.findIndex((o) => o.id === sel) ? -1 : 1);
    setSel(id);
  };
  const open = (id: number) => (wide ? pick(id) : router.push(`/opportunities/${id}`));

  const state = useRef({ rows, sel, wide, move, pick, tab });
  useEffect(() => {
    state.current = { rows, sel, wide, move, pick, tab };
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (e.ctrlKey || e.metaKey || e.altKey || document.querySelector('[role="dialog"], [role="menu"]')) return;
      if (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) return;
      const s = state.current;
      const i = s.rows.findIndex((o) => o.id === s.sel);
      const cur = s.rows[i];
      if (e.key === "/") {
        e.preventDefault();
        search.current?.focus();
      } else if (!s.wide) return;
      else if (e.key === "j" || e.key === "k") {
        const next = s.rows[Math.max(0, Math.min(s.rows.length - 1, i + (e.key === "j" ? 1 : -1)))];
        if (next) s.pick(next.id);
      }
      else if (e.key === "Escape") setSel(null);
      else if ((e.key === "s" || e.key === "x") && cur && cur.status !== "CLOSED") {
        const status = e.key === "s" ? "SHORTLISTED" : "SKIPPED";
        if (cur.status === status) return;
        // When the decision takes the role out of this list, go on with the one below it.
        const next = s.rows[i + 1] ?? s.rows[i - 1];
        if (next && !inTab({ ...cur, status }, s.tab)) s.pick(next.id);
        s.move.mutate({ id: cur.id, status, title: cur.title });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  if (q.error) return <LoadError error={q.error} />;
  const uniq = (f: (o: OpportunityRow) => string[]) => [...new Set(all.flatMap(f))].sort();
  const reset = () => { setText(""); setVerdict("all"); setFamily("all"); setSource("all"); setResearch(true); setPlace("all"); setTab("all"); };
  const row = (o: OpportunityRow) => <Row key={o.id} o={o} on={o.id === shown} now={now} onOpen={() => open(o.id)} stage={stages.get(o.id)} closes={deadlines?.get(o.id)} move={move} />;
  // Abroad, a posting that offers visa sponsorship comes before any score.
  const visa = place === "abroad" && tab !== "SHORTLISTED" ? rows.filter((o) => o.place === "visa_offered") : [];
  const rest = visa.length ? rows.filter((o) => o.place !== "visa_offered") : rows;
  const groups = sort === "match" ? [{ label: "Offers visa sponsorship", rows: visa }, ...BANDS.map((b, i) => ({ ...b, rows: rest.filter((o) => (o.score ?? 0) >= b.min && (i === 0 || (o.score ?? 0) < BANDS[i - 1].min)) }))].filter((g) => g.rows.length) : null;
  return (
    <main className="flex min-w-0 flex-1 items-start">
      <div className="min-w-0 flex-1 px-4 pt-7 pb-10 sm:px-6 lg:pl-10 xl:pr-4">
        <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
          <h1 className="display text-4xl leading-none sm:text-[2.75rem]">{q.data ? <><CountUp n={rows.length} /> {rows.length === 1 ? "role" : "roles"}</> : "Roles"}<span className="text-faint">{tab === "open" ? " you could take" : tab === "all" ? " in total" : ` ${TABS.find((t) => t.key === tab)!.label.toLowerCase()}`}</span></h1>
          <AddJobButton onAdded={(id) => { setAdded(id); open(id); }} />
        </header>
        {q.isLoading ? <Skeleton className="mt-6 h-24" /> : rows.length > 1 && <MatchField rows={rows} sel={shown} onPick={open} className="mt-6 max-sm:hidden" />}
        <div className="z-20 -mx-3 mt-4 space-y-2.5 rounded-b-xl bg-background/80 px-3 py-3 backdrop-blur-xl lg:sticky lg:top-14">
          <div className="flex flex-wrap items-center gap-2">
            <Segmented label="Status" value={tab} onChange={setTab} items={TABS.map((t) => ({ ...t, count: q.data ? pool.filter((o) => inTab(o, t.key) && inPlace(o, place, t.key)).length : undefined }))} />
            {tab !== "SHORTLISTED" && <Segmented label="Place" value={place} onChange={setPlace} items={PLACES.map((p) => ({ ...p, count: q.data ? pool.filter((o) => inTab(o, tab) && inPlace(o, p.key, tab)).length : undefined }))} />}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <SearchField inputRef={search} value={text} onChange={setText} placeholder="Search role, company or place" className="min-w-40 flex-1" />
            <Select aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value)}>
              {Object.entries(SORTS).map(([k, s]) => <option key={k} value={k}>{s.label}</option>)}
            </Select>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Select aria-label="Eligibility" value={verdict} onChange={(e) => setVerdict(e.target.value)}>
              <option value="possible">Not ruled out</option><option value="all">Any eligibility</option>
              <option value="ELIGIBLE">Eligible</option><option value="UNCERTAIN">Uncertain</option><option value="INELIGIBLE">Not eligible</option>
            </Select>
            <Select aria-label="Role family" value={family} onChange={(e) => setFamily(e.target.value)}>
              <option value="all">All roles</option>{uniq((o) => [o.role_family]).map((f) => <option key={f} value={f}>{familyLabel(f)}</option>)}
            </Select>
            <Select aria-label="Source" value={source} onChange={(e) => setSource(e.target.value)}>
              <option value="all">All sources</option>{uniq((o) => o.sources).map((s) => <option key={s}>{s}</option>)}
            </Select>
            <CheckField checked={research} onChange={setResearch}>Research roles{hiddenResearch > 0 && ` (${hiddenResearch} hidden)`}</CheckField>
          </div>
        </div>
        {q.isLoading ? (
          <div aria-busy>
            {Array.from({ length: 8 }, (_, i) => (
              <div key={i} className="flex items-center gap-4 px-3 py-3"><Skeleton className="h-7 w-10" /><div className="flex-1 space-y-2"><Skeleton className="h-4 w-1/2" /><Skeleton className="h-3.5 w-1/3" /></div></div>
            ))}
          </div>
        ) : rows.length === 0 ? (
          <Empty icon={<SearchX />} title={all.length ? "No role matches these filters" : "No roles yet"}>
            {all.length ? <Button variant="link" className="h-auto p-0" onClick={reset}>Show all {all.length} roles</Button> : <>Run <code>uv run ia scout</code> to check the job boards, or add a job by hand.</>}
          </Empty>
        ) : groups ? (
          groups.map((g) => (
            <section key={g.label} aria-label={g.label} className="mt-4 first:mt-0">
              <h2 className="flex items-baseline gap-2 pb-1.5 sm:px-3 text-[13px] text-muted-foreground"><span className="display text-[17px] text-foreground">{g.label}</span>{g.rows.length}</h2>
              <ul aria-label={`Roles: ${g.label}`} className="-mx-3 sm:mx-0">{g.rows.map(row)}</ul>
            </section>
          ))
        ) : (
          <ul aria-label="Roles" className="-mx-3 sm:mx-0">{rows.map(row)}</ul>
        )}
        {rows.length > 0 && wide && <p className="flex flex-wrap gap-x-4 gap-y-1 px-3 pt-6 text-xs text-muted-foreground">{[["J K", "move"], ["S", "shortlist"], ["X", "skip"], ["/", "search"], ["Esc", "close the pane"]].map(([k, l]) => <span key={k}><kbd className="font-medium text-foreground">{k}</kbd> {l}</span>)}</p>}
      </div>
      {shown != null && (
        <aside aria-label="Selected role" className="sticky top-14 h-[calc(100dvh-4.25rem)] w-[min(52%,52rem)] shrink-0 overflow-hidden rounded-l-[20px] bg-solid shadow-lit">
          <m.div key={shown} initial={{ opacity: 0, y: 14 * dir }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.2 }} className="h-full overflow-y-auto">
            <JobView id={shown} pane onClose={() => setSel(null)} />
          </m.div>
        </aside>
      )}
    </main>
  );
}
