"use client";
// Command Centre. The briefing sentence is the page: every clause in it is a link to the work it names.
// Under it the season (Almanac), then the pipeline, then what needs you beside what the tool did.
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { ArrowRight, ChevronDown, FilePen, MailCheck, PackageOpen, Play, RefreshCw, Star } from "lucide-react";
import { Action, MenuAction } from "@/components/action";
import { ActivitySection } from "@/components/activity";
import { ApprovalQueue, ApprovedList, GmailBanner, ReconnectGmail } from "@/components/approvals";
import { Almanac, useAlmanac } from "@/components/almanac";
import { Closes } from "@/components/closes";
import { CopyButton } from "@/components/contacts";
import { FollowupsDue, LogManualButton, ManualList, RepliesInbox } from "@/components/inbox";
import { StatusBadge } from "@/components/outreach";
import { useMoveRole } from "@/components/job";
import { CountUp } from "@/components/motion";
import { PeopleToReach } from "@/components/people";
import { ReplyMoment, useReadIds } from "@/components/reply-moment";
import { ReviewMode } from "@/components/review-mode";
import { RunTrace } from "@/components/run-trace";
import { statusLines } from "@/components/status-dots";
import { Count, Dot, Empty, LoadError, Notice, Pips, Score, Section, Segmented, relDate } from "@/components/ui";
import { useDeadlines } from "@/components/use-deadlines";
import { Verdict } from "@/components/verdict";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { exportOutreach, getDigest, getToday, getTodayExtra, listApplications, listManual, listOpportunities, listOutreach, pushDrafts, syncGmail, type ManualOut, type OpportunityRow, type OutreachRow, type Today, type TodayExtra } from "@/lib/api";
import { daysTo, type Deadline } from "@/lib/deadlines";
import { runErrors } from "@/lib/automation";
import { isFresh, shortPlace } from "@/lib/roles";
import { STAGES, buildPipeline, byMatch, ruledOut, type Item } from "@/lib/stages";
import { cn } from "@/lib/utils";

const n = (k: number, one: string, many: string) => `${k} ${k === 1 ? one : many}`;
type Clause = { text: string; href: string; onClick?: () => void };

// The briefing: one plain sentence from the numbers on this page (a fixed template, never generated
// text). Every clause goes to the thing it names. At most three, in the order they should be done.
function clauses(t: Today, unread: number, closing: { o: OpportunityRow; days: number }[], review: () => void): Clause[] {
  const drafts = t.awaiting_approval.length;
  const fups = t.followups_due.filter((f) => f.due && !f.followup_id).length;
  const write = t.pending_batches.reduce((a, b) => a + b.items, 0);
  const soon = closing[0];
  const out: (Clause | false)[] = [
    drafts > 0 && { text: n(drafts, "draft to approve", "drafts to approve"), href: "#review", onClick: review },
    unread > 0 && { text: n(unread, "reply to read", "replies to read"), href: "#reply" },
    !!soon && { text: `${soon.o.company_name} closing ${soon.days === 0 ? "today" : soon.days === 1 ? "tomorrow" : `in ${soon.days} days`}`, href: `/opportunities/${soon.o.id}` },
    t.needs_attention.length > 0 && { text: n(t.needs_attention.length, "email to check", "emails to check"), href: "#check" },
    fups > 0 && { text: n(fups, "follow-up due", "follow-ups due"), href: "#followups" },
    write > 0 && { text: n(write, "email to write", "emails to write"), href: "#batches" },
  ];
  return out.filter((c): c is Clause => !!c).slice(0, 3);
}

function Briefing({ list, t }: { list: Clause[]; t: Today }) {
  const link = "rounded-sm text-left underline decoration-signal decoration-[0.05em] underline-offset-[0.12em] transition-[text-decoration-thickness,color] duration-150 hover:text-signal hover:decoration-[0.09em]";
  const calm = t.approved.length ? `Nothing to review. ${n(t.approved.length, "approved email is", "approved emails are")} waiting to send.` : "Nothing needs you right now.";
  return (
    <h1 className="display max-w-[17ch] text-[clamp(2.6rem,5.2vw,4.75rem)] leading-[0.98] tracking-[-0.022em] text-balance">
      {!list.length && calm}
      {list.map((c, i) => (
        <span key={c.text} className="rise inline" style={{ "--i": i * 2 } as React.CSSProperties}>
          {c.href.startsWith("/") ? <Link href={c.href} className={link}>{c.text}</Link> : <a href={c.href} className={link} onClick={c.onClick && ((e) => { e.preventDefault(); c.onClick!(); })}>{c.text}</a>}
          {i === list.length - 1 ? "." : i === list.length - 2 ? " and " : ", "}
        </span>
      ))}
    </h1>
  );
}

// The strongest role you have not decided on yet; when all are decided, the strongest one.
function LeadRole({ rows }: { rows: OpportunityRow[] }) {
  const o = rows.find((r) => r.status === "NEW") ?? rows[0];
  const move = useMoveRole();
  if (!o) return null;
  return (
    <aside aria-label="Strongest role" className="rise relative w-full self-end rounded-[20px] bg-card p-5 shadow-lit backdrop-blur-md lg:max-w-sm" style={{ "--i": 4 } as React.CSSProperties}>
      <p className="text-[13px] text-muted-foreground">{o.status === "NEW" ? "Strongest role you have not decided on" : "Your strongest open role"}</p>
      <div className="mt-3 flex items-start gap-4">
        <Score value={o.score} className="text-6xl" />
        <div className="min-w-0 pt-0.5">
          <h2 className="display text-[19px] leading-tight text-balance"><Link href={`/opportunities/${o.id}`} className="after:absolute after:inset-0 after:rounded-[20px]">{o.title}</Link></h2>
          <p className="mt-1 text-[13px] text-muted-foreground">{o.company_name}, {shortPlace(o.location)}</p>
        </div>
      </div>
      <div className="mt-4 flex items-center gap-2">
        {o.status === "NEW" && <Button size="sm" className="relative" disabled={move.isPending} onClick={() => move.mutate({ id: o.id, status: "SHORTLISTED", title: o.title })}><Star /> Shortlist</Button>}
        {o.status === "NEW" && <Button size="sm" variant="ghost" className="relative" disabled={move.isPending} onClick={() => move.mutate({ id: o.id, status: "SKIPPED", title: o.title })}>Skip</Button>}
        <Verdict value={o.eligibility} className="ml-auto text-xs text-muted-foreground" />
      </div>
    </aside>
  );
}

const STAGE_INK: Record<string, string> = { discovered: "bg-stage-1", shortlisted: "bg-stage-2", preparing: "bg-stage-3", contacted: "bg-stage-4", talking: "bg-stage-5", interview: "bg-stage-6", closed: "bg-stage-7" };

// Everything in play, from far (cool) to close (warm).
function Pipeline({ items }: { items: Item[] | null }) {
  return (
    <nav aria-label="Pipeline by stage" className="grid grid-cols-2 gap-x-1 gap-y-5 sm:grid-cols-3 lg:grid-cols-6">
      {STAGES.filter((s) => s.key !== "closed").map((s, i) => {
        const k = items?.filter((x) => x.stage === s.key).length ?? 0;
        return (
          <Link key={s.key} href={`/applications?stage=${s.key}`} title={s.hint} className="group block">
            <span aria-hidden style={{ "--i": i } as React.CSSProperties} className={cn("grow-x block h-1 rounded-full transition-[height,margin] duration-150 group-hover:-mt-1 group-hover:h-2", STAGE_INK[s.key], !k && "opacity-30")} />
            <span className={cn("figure mt-3.5 block text-4xl leading-none", !k && "text-faint")}><CountUp n={k} /></span>
            <span className="mt-1.5 block text-[13px] text-muted-foreground group-hover:text-foreground">{s.label}</span>
          </Link>
        );
      })}
    </nav>
  );
}

// One line per thing the applications side needs; hidden when there is nothing.
function ApplicationsStrip() {
  const d = useQuery({ queryKey: ["digest"], queryFn: getDigest }).data;
  if (!d) return null;
  const bits = ([
    [d.ready.length, "ready to approve"], [d.to_submit.length, "to submit"], [d.interviews.length, "in interviews"],
    [d.deadlines.length, "with a deadline in 10 days"], [d.new_jobs.length, "new jobs that fit"], [d.unlinked.length, "emails to link"],
  ] as const).filter(([k]) => k);
  if (!bits.length) return null;
  return (
    <div className="space-y-1.5 text-sm text-muted-foreground">
      <p>
        <Link href="/applications/queue" className="font-medium text-foreground underline decoration-signal underline-offset-4 hover:text-signal">Applications</Link>: {bits.map(([k, t]) => `${k} ${t}`).join(", ")}.
      </p>
      {d.interviews.map((x) => (
        <p key={x.opportunity_id}>
          <Link href={`/applications/${x.application_id}`} className="font-medium text-foreground underline decoration-signal underline-offset-4 hover:text-signal">Interview with {x.company}</Link>: {x.note}
        </p>
      ))}
    </div>
  );
}

// What to apply to now, above everything the tool found. The count is applications you submitted.
function ApplyNext() {
  const d = useQuery({ queryKey: ["digest"], queryFn: getDigest }).data;
  if (!d || (!d.next_up.length && !d.applied_today)) return null;
  const done = d.applied_today >= d.daily_target;
  return (
    <section aria-labelledby="apply-next">
      <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <h2 id="apply-next" className="display text-[1.75rem] leading-none">Apply to these next</h2>
        <span className={cn("flex items-center gap-2.5 text-[13px]", done ? "text-success" : "text-muted-foreground")}>
          {d.daily_target > 0 && <Pips value={Math.min(d.applied_today, d.daily_target)} max={Math.min(12, d.daily_target)} />}
          {d.applied_today} of {d.daily_target} applied today
        </span>
      </div>
      <ol>
        {d.next_up.map((x) => (
          <li key={x.opportunity_id} className="border-b">
            <Link href={`/opportunities/${x.opportunity_id}`} className="group flex items-center gap-4 py-3">
              <Score value={x.score} className="w-11 text-2xl" />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium decoration-signal underline-offset-4 group-hover:underline">{x.title}, {x.company}</span>
                <span className="block truncate text-[13px] text-muted-foreground">{shortPlace(x.location)} · {x.note}</span>
              </span>
              <ArrowRight aria-hidden className="size-3.5 shrink-0 text-muted-foreground" />
            </Link>
          </li>
        ))}
      </ol>
      <p className="mt-3 text-[13px] text-muted-foreground">Open one, choose Prepare application, and mark it submitted once you have sent it. That is what the count goes by.</p>
    </section>
  );
}

function Roles({ open, now, loading, deadlines }: { open: OpportunityRow[]; now: number; loading: boolean; deadlines?: Map<number, Deadline> }) {
  const [tab, setTab] = useState<"best" | "new">("best");
  const fresh = open.filter((o) => isFresh(o, now));
  const rows = (tab === "best" ? open : fresh).slice(0, 8);
  return (
    <section aria-labelledby="roles">
      <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
        <h2 id="roles" className="display text-[1.75rem] leading-none">Roles worth your time</h2>
        <Segmented label="Which roles" value={tab} onChange={setTab} items={[{ key: "best", label: "Best match", count: open.length }, { key: "new", label: "New this week", count: fresh.length }]} />
      </div>
      {loading ? <div className="grid gap-4 md:grid-cols-2">{[1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-14" />)}</div>
      : rows.length === 0 ? <Empty title={tab === "new" ? "No new role this week" : "No open role right now"}>The daily run checks every board you follow.</Empty>
      : (
        <ul className="grid grid-cols-1 gap-x-10 md:grid-cols-2">
          {rows.map((o, i) => (
            <li key={`${tab}${o.id}`} className="rise border-b" style={{ "--i": i } as React.CSSProperties}>
              <Link href={`/opportunities/${o.id}`} className="group flex items-center gap-4 py-3">
                <Score value={o.score} className="w-11 text-2xl transition-transform duration-150 group-hover:translate-x-0.5" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium decoration-signal underline-offset-4 group-hover:underline">{o.title}</span>
                  <span className="block truncate text-[13px] text-muted-foreground">{o.company_name}, {shortPlace(o.location)}</span>
                </span>
                <Closes d={deadlines?.get(o.id)} now={now} />
                {o.status === "SHORTLISTED" && <Star aria-label="Shortlisted" className="size-3.5 shrink-0 fill-signal text-signal" />}
              </Link>
            </li>
          ))}
        </ul>
      )}
      <Link href="/opportunities" className="mt-4 inline-flex items-center gap-1.5 text-[13px] text-muted-foreground hover:text-foreground">See all {open.length} <ArrowRight aria-hidden className="size-3.5" /></Link>
    </section>
  );
}

function AutomationPanel({ x, t, now }: { x?: TodayExtra; t: Today; now: number }) {
  const errs = runErrors(x?.daily);
  return (
    <Section title="While you were away" action={<Link href="/automation" className="text-[13px] text-muted-foreground hover:text-foreground">Automation</Link>}>
      {!x ? <Skeleton className="h-28" /> : (
        <>
          {x.daily ? (
            <>
              <p className="text-[13px] text-muted-foreground">Daily run {x.daily.status === "running" ? "is running now" : x.daily.finished_at ? `finished ${relDate(x.daily.finished_at, now)}` : x.daily.run_date}</p>
              <RunTrace run={x.daily} />
            </>
          ) : <p className="text-[13px] text-muted-foreground">No daily run yet. Start one with <code>uv run ia daily</code>.</p>}
          {errs[0] && <p className="text-xs [overflow-wrap:anywhere] text-destructive">{errs[0].text}</p>}
          <ul className="space-y-2 border-t pt-3 text-[13px]">
            {statusLines(x, now).slice(1).map((l) => (
              <li key={l.label} title={l.title} className="flex items-center gap-2.5"><Dot tone={l.tone} className={cn(l.tone === "success" && l.label === "Approvals" && "beat text-success")} /><span className="text-muted-foreground">{l.label === "Approvals" ? "Approvals checked" : l.label}</span><span className="ml-auto">{l.text}</span></li>
            ))}
            <li className="flex items-center gap-2.5" title={`Sending window ${t.send_window.join(" to ")} IST`}>
              <Dot tone={t.in_window ? "success" : "faint"} /><span className="text-muted-foreground">Sent today</span>
              <span className="ml-auto flex items-center gap-2.5"><Pips value={t.sent_today} max={Math.min(12, t.daily_cap)} /> {t.sent_today} of {t.daily_cap}</span>
            </li>
            <li className="pl-4 text-xs text-muted-foreground">Sending is open {t.send_window.join(" to ")} IST{t.in_window ? ", so it is open now" : ""}.{t.next_send ? ` Next send ${t.next_send}.` : ""}</li>
          </ul>
        </>
      )}
    </Section>
  );
}

function Stuck({ rows }: { rows: OutreachRow[] }) {
  return (
    <ul className="divide-y text-[13px]">
      {rows.map((r) => (
        <li key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5">
          <Link href={`/outreach/${r.id}`} className="min-w-0 truncate font-medium hover:underline">{r.company_name}</Link>
          <span className="text-muted-foreground">{r.contact_name}</span>
          <span className="ml-auto"><StatusBadge value={r.status} /></span>
        </li>
      ))}
    </ul>
  );
}

export default function CommandCentre() {
  const q = useQuery({ queryKey: ["today"], queryFn: getToday, refetchInterval: 30_000 });
  const extra = useQuery({ queryKey: ["today", "extra"], queryFn: getTodayExtra });
  const read = useReadIds();
  const waiting = q.data?.awaiting_approval.length ?? 0;
  const [reviewing, setReviewing] = useState(false);
  const roles = useQuery({ queryKey: ["opportunities"], queryFn: listOpportunities });
  const mails = useQuery({ queryKey: ["outreach"], queryFn: listOutreach });
  const manual = useQuery({ queryKey: ["manual"], queryFn: listManual });
  const apps = useQuery({ queryKey: ["applications"], queryFn: listApplications });
  const now = q.dataUpdatedAt;
  const open = useMemo(() => (roles.data ?? []).filter((o) => o.status !== "CLOSED" && o.status !== "SKIPPED" && !ruledOut(o)).sort(byMatch), [roles.data]);
  const deadlines = useDeadlines(roles.data);
  const items = useMemo(
    () => (roles.data && mails.data && manual.data && apps.data ? buildPipeline(roles.data.filter((o) => o.status !== "NEW" || !ruledOut(o)), mails.data, manual.data, apps.data) : null),
    [roles.data, mails.data, manual.data, apps.data],
  );
  // `/#review` opens review mode once the drafts have loaded (a bookmark for "start review").
  useEffect(() => {
    const check = () => {
      if (waiting > 0 && window.location.hash === "#review") setReviewing(true);
    };
    check();
    window.addEventListener("hashchange", check);
    return () => window.removeEventListener("hashchange", check);
  }, [waiting]);
  const review = (v: boolean) => {
    setReviewing(v);
    if (!v && window.location.hash === "#review") history.replaceState(null, "", window.location.pathname);
  };
  useEffect(() => {
    document.title = waiting > 0 ? `(${waiting}) Command Centre | Internship Agent` : "Command Centre | Internship Agent";
    return () => {
      document.title = "Internship Agent";
    };
  }, [waiting]);
  if (q.error) return <LoadError error={q.error} />;
  if (!q.data)
    return (
      <main className="px-4 py-14 sm:px-6 lg:px-10" aria-busy>
        <Skeleton className="h-4 w-40" />
        <Skeleton className="mt-6 h-16 w-3/5" />
        <Skeleton className="mt-3 h-16 w-2/5" />
        <Skeleton className="mt-16 h-32" />
      </main>
    );
  return <Loaded {...{ t: q.data, extra: extra.data, read, waiting, reviewing, setReviewing, review, open, items, deadlines, now }} roles={roles} mails={mails.data} manual={manual.data} failed={roles.error ?? mails.error ?? manual.error ?? apps.error} />;
}

function Loaded({ t, extra, read, waiting, reviewing, setReviewing, review, open, items, deadlines, now, roles, mails, manual, failed }: {
  t: Today; extra?: TodayExtra; read: number[] | null; waiting: number; reviewing: boolean; setReviewing: (v: boolean) => void; review: (v: boolean) => void;
  open: OpportunityRow[]; items: Item[] | null; deadlines?: Map<number, Deadline>; now: number; roles: { data?: OpportunityRow[]; isLoading: boolean }; mails?: OutreachRow[]; manual?: ManualOut[]; failed: unknown;
}) {
  const s = t.setup;
  const missing = [
    !s.owner_address && "IA_OWNER_ADDRESS in .env",
    !s.signature && "your signature in data/candidate/outreach.toml",
    !s.gmail_client && "the Desktop OAuth client JSON in data/secrets/gmail_client.json",
    s.gmail_client && !s.gmail_connected && "run `uv run ia gmail auth`",
  ].filter(Boolean);
  const oldReplies = t.replies.filter((r) => read?.includes(r.id)); // unread ones are pinned at the top
  const closing = open.flatMap((o) => {
    const d = deadlines?.get(o.id)?.date;
    const days = d ? daysTo(d, now) : -1;
    return days >= 0 && days <= 21 ? [{ o, days }] : [];
  }).sort((a, b) => a.days - b.days);
  const list = clauses(t, t.replies.length - oldReplies.length, closing, () => setReviewing(true));
  const days = useAlmanac(roles.data, mails, manual, t, deadlines, now);
  const soon = [...new Set(t.followups_due.filter((f) => !f.followup_id && f.due_in > 0).map((f) => f.due_in))].sort((a, b) => a - b).slice(0, 3)
    .map((d) => ({ d, k: t.followups_due.filter((f) => !f.followup_id && f.due_in === d).length }));
  return (
    <main className="min-w-0">
      <section aria-label="Briefing" className="relative -mt-14 px-4 pt-24 pb-10 sm:px-6 lg:px-10 lg:pt-28">
        {/* Runs on behind the sidebar and melts into the page, so the sky has no edge. */}
        <div aria-hidden className="absolute inset-y-0 right-0 -left-60 -z-10 bg-[image:var(--sky)] [mask-image:linear-gradient(#000_82%,transparent)] max-lg:left-0" />
        <div className="mx-auto max-w-[96rem]">
          <div className="flex flex-col gap-x-12 gap-y-9 lg:flex-row lg:justify-between">
            <div className="min-w-0">
              <p className="mb-5 text-sm text-muted-foreground">{new Date(now).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" })}</p>
              <Briefing list={list} t={t} />
              <div className="rise mt-8 flex flex-wrap items-center gap-2" style={{ "--i": 6 } as React.CSSProperties}>
                {waiting > 0 && <Button onClick={() => setReviewing(true)}><Play /> Start review</Button>}
                {t.queued > 0 && <Action icon={PackageOpen} label={`Export batch (${t.queued})`} fn={exportOutreach} />}
                <Action icon={RefreshCw} label="Sync Gmail" title="Replies, bounces, follow-ups" fn={syncGmail} />
                <LogManualButton />
                <DropdownMenu>
                  <DropdownMenuTrigger asChild><Button variant="ghost" size="sm" aria-label="More actions">More <ChevronDown /></Button></DropdownMenuTrigger>
                  <DropdownMenuContent align="start">
                    <MenuAction icon={FilePen} label="Make Gmail drafts" fn={pushDrafts} />
                    <MenuAction icon={PackageOpen} label={`Export batch (${t.queued})`} fn={exportOutreach} />
                    <DropdownMenuItem asChild><Link href="/wrapped"><MailCheck /> This week in numbers</Link></DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
            </div>
            {roles.data ? <LeadRole rows={open} /> : <Skeleton className="h-44 w-full self-end rounded-[20px] lg:max-w-sm" />}
          </div>
          <div className="mt-8"><Almanac days={days} /></div>
        </div>
      </section>

      <div className="mx-auto max-w-[101rem] space-y-12 px-4 py-9 sm:px-6 lg:px-10">
        {failed ? <Notice tone="danger" title="The pipeline could not be loaded">{(failed as Error).message}</Notice> : <Pipeline items={items} />}
        <ApplyNext />
        <ApplicationsStrip />

        {waiting > 0 && <Section flush id="approvals" title={<>Waiting for your approval <Count n={waiting} /></>}><ApprovalQueue rows={t.awaiting_approval} /></Section>}

        <div className="grid items-start gap-x-10 gap-y-8 xl:grid-cols-[minmax(0,1fr)_24rem]">
          <div className="min-w-0 space-y-6">
            {missing.length > 0 && (
              <Notice title="Gmail drafts cannot be made yet" action={s.gmail_client ? <ReconnectGmail /> : undefined}>
                Still missing: {missing.join("; ")}. <code>uv run ia outreach setup</code> shows the details.
              </Notice>
            )}
            <GmailBanner days={extra?.gmail_days_left} />
            <div id="reply" className="scroll-mt-20 empty:hidden"><ReplyMoment replies={t.replies} /></div>
            {t.needs_attention.length > 0 && <Section flush id="check" title={<>Emails that need a check <Count n={t.needs_attention.length} /></>}><Stuck rows={t.needs_attention} /></Section>}
            {t.approved.length > 0 && <Section flush title={<>Approved, not sent yet <Count n={t.approved.length} /></>} action={<span className="text-xs text-muted-foreground">Undo works until the send starts</span>}><ApprovedList rows={t.approved} /></Section>}
            {(closing.length > 0 || soon.length > 0) && (
              <section aria-labelledby="ahead">
                <h2 id="ahead" className="display mb-1 text-[1.75rem] leading-none">Coming up</h2>
                <ul>
                  {closing.map(({ o, days: d }) => (
                    <li key={o.id} className="border-b">
                      <Link href={`/opportunities/${o.id}`} className="group flex items-center gap-4 py-3.5">
                        <span className="w-20 shrink-0"><span className="figure block text-2xl leading-none text-signal">{d === 0 ? "Today" : d}</span>{d > 0 && <span className="text-xs text-muted-foreground">{d === 1 ? "day left" : "days left"}</span>}</span>
                        <span className="min-w-0"><span className="block text-sm font-medium decoration-signal underline-offset-4 group-hover:underline">{o.title}, {o.company_name}</span><span className="block text-[13px] text-muted-foreground">“{deadlines!.get(o.id)!.quote}”</span></span>
                      </Link>
                    </li>
                  ))}
                  {soon.map(({ d, k }) => <li key={d} className="border-b"><a href="#followups" className="flex items-center gap-4 py-3.5"><span className="w-20 shrink-0"><span className="figure block text-2xl leading-none">{d}</span><span className="text-xs text-muted-foreground">{d === 1 ? "day" : "days"}</span></span><span className="min-w-0"><span className="block text-sm font-medium">{n(k, "follow-up becomes due", "follow-ups become due")}</span><span className="block text-[13px] text-muted-foreground">{k === 1 ? "This company has" : "These companies have"} not answered your first email.</span></span></a></li>)}
                </ul>
              </section>
            )}
            {t.pending_batches.length > 0 && (
              <section id="batches" aria-labelledby="write" className="scroll-mt-20">
                <h2 id="write" className="display text-[1.75rem] leading-none">Emails to write</h2>
                <p className="mt-2 text-[13px] text-muted-foreground">Paste a line into Claude Code and it writes that batch.</p>
                <ul className="mt-2">
                  {t.pending_batches.map((b) => (
                    <li key={b.id} className="flex items-center gap-4 border-b py-2.5"><span className="figure w-20 shrink-0 text-2xl leading-none">{b.items}</span><code className="min-w-0 truncate text-[13px]">{b.command}</code><span className="ml-auto"><CopyButton text={b.command} /></span></li>
                  ))}
                </ul>
              </section>
            )}
          </div>
          <div className="xl:sticky xl:top-20"><AutomationPanel x={extra} t={t} now={now} /></div>
        </div>

        <Roles open={open} now={now} loading={roles.isLoading} deadlines={deadlines} />

        <div className="grid items-start gap-x-10 gap-y-8 xl:grid-cols-[minmax(0,1fr)_24rem]">
          <div className="min-w-0 space-y-8">
            {t.followups_due.length > 0 && <Section id="followups" title={<>Waiting for a reply <Count n={t.followups_due.length} /></>}><FollowupsDue items={t.followups_due} /></Section>}
            {extra && <PeopleToReach x={extra} />}
          </div>
          <div className="min-w-0 space-y-6">
            <ActivitySection />
            {oldReplies.length > 0 && <Section title={<>Replies you have read <Count n={oldReplies.length} /></>}><RepliesInbox rows={oldReplies} /></Section>}
            {t.manual_recent.length > 0 && <Section title={<>Logged by hand <Count n={t.manual_recent.length} /></>}><ManualList items={t.manual_recent} /></Section>}
          </div>
        </div>
      </div>
      <ReviewMode rows={t.awaiting_approval} open={reviewing} onOpenChange={review} />
    </main>
  );
}
