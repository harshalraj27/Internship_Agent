"use client";
// Sidebar footer: three quiet status lines, each a dot plus words (never colour alone).
//   Daily run   from the last `ia daily` record
//   Approvals   when the approvals poller last finished a cycle (its heartbeat file)
//   Gmail       days left on the Testing-mode token
// Shares the ["today", "extra"] query with Today, so it costs no extra request there.
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

import { Dot, fmtTime, parseTs, relDate, type Tone } from "@/components/ui";
import { getTodayExtra, type TodayExtra } from "@/lib/api";
import { GMAIL_WARN_DAYS } from "@/components/approvals";

type Line = { label: string; tone: Tone; text: string; title: string };

function localDate(d = new Date()) {
  return d.toLocaleDateString("en-CA"); // YYYY-MM-DD in the browser's zone
}

export function statusLines(x: TodayExtra, now = Date.now()): Line[] {
  const out: Line[] = [];
  const run = x.daily;
  const today = localDate(new Date(now));
  const yesterday = localDate(new Date(now - 86_400_000));
  if (!run) out.push({ label: "Daily run", tone: "neutral", text: "never", title: "No `ia daily` run recorded yet." });
  else {
    const when = run.run_date === today ? "today" : run.run_date === yesterday ? "yesterday" : run.run_date;
    const stale = run.run_date !== today && run.run_date !== yesterday;
    const tone: Tone = run.status === "error" ? "danger" : run.status === "running" ? "info" : stale || run.status === "partial" ? "warning" : "success";
    out.push({ label: "Daily run", tone, text: `${when}, ${run.status}`, title: `Last \`ia daily\`: ${run.run_date} (${run.status})` });
  }
  const p = x.poller;
  if (!p.enabled) out.push({ label: "Approvals", tone: "neutral", text: "off", title: "Email approvals are turned off in discovery.yaml." });
  else if (!p.at) out.push({ label: "Approvals", tone: "neutral", text: "not run yet", title: "The approvals poller runs inside `ia serve` (or `ia approvals poll`)." });
  else {
    const age = (now - parseTs(p.at).getTime()) / 1000;
    const late = age > Math.max(3 * p.every_s, 600);
    const tone: Tone = !p.ok ? "danger" : late ? "warning" : "success";
    const text = !p.ok ? `failed ${relDate(p.at, now)}` : relDate(p.at, now);
    out.push({
      label: "Approvals",
      tone,
      text,
      title: `Last check ${fmtTime(p.at)}${p.error ? ` (${p.error})` : ""}. Runs every ${Math.round(p.every_s / 60)} min while \`ia serve\` is up.`,
    });
  }
  const g = x.gmail_days_left;
  if (g == null) out.push({ label: "Gmail", tone: "neutral", text: "not connected", title: "Run `uv run ia gmail auth`." });
  else
    out.push({
      label: "Gmail",
      tone: g <= 0 ? "danger" : g <= GMAIL_WARN_DAYS ? "warning" : "success",
      text: g <= 0 ? "expired" : `${g} day${g === 1 ? "" : "s"} left`,
      title: "Testing-mode access lasts 7 days; Re-connect on Today renews it.",
    });
  return out;
}

export function StatusDots({ small }: { small?: boolean }) {
  const q = useQuery({ queryKey: ["today", "extra"], queryFn: getTodayExtra, refetchInterval: 60_000 });
  if (!q.data) return null;
  const lines = statusLines(q.data);
  return (
    <Link
      href="/automation"
      aria-label={`Automation status. ${lines.map((l) => `${l.label}: ${l.text}`).join("; ")}`}
      className={`block rounded-md py-2 text-xs hover:bg-sidebar-accent/60 ${small ? "space-y-2.5" : "space-y-1.5 px-2.5"}`}
    >
      {lines.map((l) => (
        <span key={l.label} title={small ? `${l.label}: ${l.text}` : l.title} className={`flex items-center gap-2 ${small ? "justify-center" : ""}`}>
          <Dot tone={l.tone} />
          {!small && (
            <>
              <span className="text-muted-foreground">{l.label}</span>
              <span className="ml-auto truncate text-foreground/80">{l.text}</span>
            </>
          )}
        </span>
      ))}
    </Link>
  );
}
