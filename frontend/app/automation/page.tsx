"use client";
// Automation Centre: what runs without you, whether it works, and what the last run did.
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { CircleAlert, RefreshCw } from "lucide-react";
import { Action } from "@/components/action";
import { ReconnectGmail } from "@/components/approvals";
import { CopyButton } from "@/components/contacts";
import { Badge, CompanyLink, Empty, LoadError, Notice, Page, PageHeader, Pill, SearchField, Section, Select, fmtDate, fmtTime, parseTs, relDate, sentence, type Tone } from "@/components/ui";
import { Skeleton } from "@/components/ui/skeleton";
import { getToday, getTodayExtra, listBatches, listCompanies, listSources, syncGmail, type JobSource, type Today, type TodayExtra } from "@/lib/api";
import { runErrors, stepLines } from "@/lib/automation";

type State = "Healthy" | "Running" | "Paused" | "Failed" | "Needs attention" | "Not set up";
const TONE: Record<State, Tone> = { Healthy: "success", Running: "info", Paused: "neutral", Failed: "danger", "Needs attention": "warning", "Not set up": "faint" };
type System = { name: string; what: string; state: State; last: string; lastTitle?: string; note?: React.ReactNode };

function systems(x: TodayExtra, t: Today, now: number): System[] {
  const run = x.daily;
  const steps = stepLines(run);
  const scout = steps.find((s) => s.key === "scout");
  const sync = steps.find((s) => s.key === "sync");
  const age = run ? now - parseTs(run.run_date).getTime() : Infinity;
  const ran = run?.finished_at ? { last: relDate(run.finished_at, now), lastTitle: fmtTime(run.finished_at) } : { last: run ? run.run_date : "Never" };
  const p = x.poller;
  const late = p.at ? (now - parseTs(p.at).getTime()) / 1000 > Math.max(3 * p.every_s, 600) : false;
  const g = x.gmail_days_left;
  return [
    {
      name: "Daily run", what: "Finds roles and companies, then queues outreach", ...ran,
      state: !run ? "Not set up" : run.status === "running" ? "Running" : run.status === "error" ? "Failed" : run.status === "partial" || age > 3 * 86_400_000 ? "Needs attention" : "Healthy",
      note: !run ? <>Run <code>uv run ia daily</code></> : run.status === "partial" ? "Finished, with some steps failing" : age > 3 * 86_400_000 ? "Has not run for more than two days" : undefined,
    },
    { name: "Career page monitoring", what: "Reads company job boards for new and closed roles", ...ran, state: !scout ? "Not set up" : scout.errors ? "Needs attention" : "Healthy", note: scout?.errors ? `${scout.errors} boards failed` : scout?.text },
    {
      name: "Gmail", what: "Drafts, sending, replies and bounces", last: sync ? ran.last : "Never", lastTitle: ran.lastTitle,
      state: g != null ? (g <= 0 ? "Failed" : g <= 3 || sync?.errors ? "Needs attention" : "Healthy") : sync?.errors ? "Failed" : "Not set up",
      note: g != null ? `${Math.max(0, g)} days of access left${sync?.errors ? "; the last sync failed" : ""}` : <span className="flex flex-wrap items-center gap-2">Not connected here {t.setup.gmail_client && <ReconnectGmail />}</span>,
    },
    { name: "Approvals by email", what: "Reads your APPROVE and SKIP replies", last: p.at ? relDate(p.at, now) : "Never", lastTitle: p.at ? fmtTime(p.at) : undefined, state: !p.enabled ? "Paused" : !p.at ? "Not set up" : !p.ok ? "Failed" : late ? "Needs attention" : "Healthy", note: p.error ?? (late ? "Runs only while the API server is up" : `Every ${Math.round(p.every_s / 60)} min while the server is up`) },
    { name: "Email writing", what: "Batches you run in Claude Code", last: t.pending_batches[0] ? relDate(t.pending_batches[0].created_at, now) : "None waiting", state: t.pending_batches.length ? "Needs attention" : "Healthy", note: t.pending_batches.length ? `${t.pending_batches.length} waiting for you` : undefined },
  ];
}

// Where jobs come from, and which places are not being read.
function Sources() {
  const q = useQuery({ queryKey: ["sources"], queryFn: listSources });
  const companies = useQuery({ queryKey: ["companies"], queryFn: listCompanies });
  const [state, setState] = useState("all");
  const [kind, setKind] = useState("all");
  const [text, setText] = useState("");
  const open = useMemo(() => new Map((companies.data ?? []).map((c) => [c.id, c.open_relevant_interns])), [companies.data]);
  if (q.error) return <p className="px-4 py-3 text-[13px] text-destructive">{(q.error as Error).message}</p>;
  if (!q.data) return <div className="p-4"><Skeleton className="h-40" /></div>;
  const all = q.data;
  const uniq = (f: (s: JobSource) => string) => [...new Set(all.map(f))].sort();
  const words = text.trim().toLowerCase();
  const roles = (s: JobSource) => open.get(s.company_id) ?? 0;
  const rows = all.filter((s) => (state === "all" || s.state === state) && (kind === "all" || s.kind === kind) && s.company_name.toLowerCase().includes(words))
    .sort((a, b) => roles(b) - roles(a) || a.company_name.localeCompare(b.company_name));
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 border-b px-4 py-2.5">
        <Select aria-label="Source state" value={state} onChange={(e) => setState(e.target.value)}>
          <option value="all">Any state ({all.length})</option>{uniq((s) => s.state).map((x) => <option key={x} value={x}>{sentence(x)} ({all.filter((s) => s.state === x).length})</option>)}
        </Select>
        <Select aria-label="Job board" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="all">Any board</option>{uniq((s) => s.kind).map((x) => <option key={x} value={x}>{sentence(x)} ({all.filter((s) => s.kind === x).length})</option>)}
        </Select>
        <SearchField value={text} onChange={setText} placeholder="Search companies" className="sm:w-48" />
      </div>
      <div className="max-h-96 overflow-auto">
        <table className="data-table min-w-[620px]">
          <thead className="sticky top-0 z-10 bg-solid"><tr><th>Company</th><th>Board</th><th>State</th><th className="text-right">Open intern roles</th><th className="text-right">All jobs</th><th>Last read</th></tr></thead>
          <tbody>
            {rows.map((s) => (
              <tr key={s.company_id}>
                <td className="font-medium"><CompanyLink id={s.company_id} name={s.company_name} /></td><td className="text-muted-foreground">{sentence(s.kind)}</td>
                <td><Pill tone={s.state === "monitored" ? "success" : "warning"}>{sentence(s.state)}</Pill>{s.state !== "monitored" && s.detail && <span className="block text-xs text-muted-foreground">{s.detail}</span>}</td>
                <td className="text-right">{roles(s) || <span className="text-faint">0</span>}</td><td className="text-right text-muted-foreground">{s.jobs}</td>
                <td className="text-xs whitespace-nowrap text-muted-foreground">{s.last_ok ? relDate(s.last_ok) : "Never"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Batches() {
  const q = useQuery({ queryKey: ["batches"], queryFn: listBatches });
  if (q.error) return <p className="px-4 py-3 text-[13px] text-destructive">{(q.error as Error).message}</p>;
  if (!q.data) return <div className="p-4"><Skeleton className="h-40" /></div>;
  if (!q.data.length) return <div className="p-4"><Empty title="No batch yet">Export one from the Command Centre when emails are queued.</Empty></div>;
  return (
    <div className="max-h-[28rem] overflow-auto">
      <table className="data-table">
        <thead className="sticky top-0 z-10 bg-solid"><tr><th>Batch</th><th>State</th><th className="text-right">Valid</th><th className="text-right">Made</th></tr></thead>
        <tbody>
          {q.data.map((b) => (
            <tr key={b.id}>
              <td><span className="flex items-center gap-1"><span className="font-mono text-xs whitespace-nowrap">{b.id}</span>{b.status === "EXPORTED" && <CopyButton text={b.command} />}</span><span className="text-xs text-muted-foreground">{b.task_type.replaceAll("_", " ")}</span></td>
              <td>{b.status === "EXPORTED" ? <Pill tone="warning">Waiting for you</Pill> : <Badge value={b.status} />}</td>
              <td className="text-right text-muted-foreground">{b.valid} of {b.items}</td>
              <td className="text-right whitespace-nowrap text-muted-foreground"><time dateTime={b.created_at} title={fmtTime(b.created_at)}>{fmtDate(b.created_at)}</time></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function AutomationPage() {
  const x = useQuery({ queryKey: ["today", "extra"], queryFn: getTodayExtra, refetchInterval: 60_000 });
  const t = useQuery({ queryKey: ["today"], queryFn: getToday, refetchInterval: 60_000 });
  const err = x.error ?? t.error;
  if (err) return <LoadError error={err} />;
  if (!x.data || !t.data) return <Page><Skeleton className="h-8 w-56" /><Skeleton className="h-64" /><Skeleton className="h-64" /></Page>;
  const list = systems(x.data, t.data, x.dataUpdatedAt);
  const bad = list.filter((s) => s.state === "Failed" || s.state === "Needs attention").length;
  const errs = runErrors(x.data.daily);
  const run = x.data.daily;
  return (
    <Page>
      <PageHeader title="Automation Centre" sub={bad ? `${bad} of ${list.length} parts need a look.` : "Everything is running as it should."}>
        <Action icon={RefreshCw} label="Sync Gmail" title="Replies, bounces, follow-ups" fn={syncGmail} />
      </PageHeader>
      <Section flush title="Systems">
        <ul className="divide-y">
          {list.map((s) => (
            <li key={s.name} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-6 gap-y-1 px-4 py-3 text-[13px] lg:grid-cols-[minmax(0,1.3fr)_9rem_7rem_minmax(0,1fr)]">
              <div className="min-w-0"><p className="font-medium">{s.name}</p><p className="text-xs text-muted-foreground">{s.what}</p></div>
              <Pill tone={TONE[s.state]}>{s.state}</Pill>
              <span className="text-xs text-muted-foreground max-lg:order-last max-lg:text-right" title={s.lastTitle}>{s.last}</span>
              <div className="text-xs text-muted-foreground">{s.note}</div>
            </li>
          ))}
        </ul>
      </Section>
      {errs.map((e) => (
        <Notice key={e.text} tone="warning" icon={<CircleAlert />} title={`${stepLines(run).find((s) => s.key === e.step)?.label ?? e.step} failed${e.count > 1 ? `, ${e.count} times for the same reason` : ""}`}>
          <span className="[overflow-wrap:anywhere]">{e.text}</span>
        </Notice>
      ))}
      <div className="grid items-start gap-6 xl:grid-cols-2">
        <div className="min-w-0 space-y-6">
        <Section flush title="Last daily run" action={run && <span className="text-xs text-muted-foreground">{run.finished_at ? `finished ${fmtTime(run.finished_at)}` : run.run_date}</span>}>
          {!run ? <div className="p-4"><Empty title="No run yet">Run <code>uv run ia daily</code> in backend/.</Empty></div> : (
            <ol className="divide-y">
              {stepLines(run).map((s) => (
                <li key={s.key} className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-4 px-4 py-2.5 text-[13px] sm:grid-cols-[10rem_minmax(0,1fr)_auto]">
                  <span>{s.label}</span><span className="text-xs text-muted-foreground max-sm:order-last max-sm:col-span-2">{s.text}</span>
                  <Pill tone={s.errors ? "warning" : s.skipped ? "faint" : "success"}>{s.errors ? `${s.errors} failed` : s.skipped ? "Skipped" : "Done"}</Pill>
                </li>
              ))}
            </ol>
          )}
        </Section>
        <Section title="Discovery">
          <dl className="space-y-2 text-[13px]">
            {([["In India", "INDIA"], ["Remote friendly", "REMOTE_FRIENDLY"], ["Abroad, on site", "ABROAD_ONSITE"]] as const).map(([l, k]) => <div key={k} className="flex justify-between"><dt className="text-muted-foreground">{l}</dt><dd>{x.data.discovered[k] ?? 0} companies</dd></div>)}
            <div className="flex justify-between"><dt className="text-muted-foreground">Founders known, no address</dt><dd>{x.data.proposed_names}</dd></div>
          </dl>
          <p className="text-xs"><Link href="/discover" className="text-signal hover:underline">Browse discovered companies</Link></p>
        </Section>
        </div>
        <div className="min-w-0 space-y-6">
        <Section flush id="batches" title="Batches for Claude Code"><Batches /></Section>
        <Section flush title="Job sources"><Sources /></Section>
        </div>
      </div>
      <p className="text-xs text-faint">The API gives the latest run only. The Windows schedule is managed from the command line: <code>uv run ia schedule status</code>.</p>
    </Page>
  );
}
