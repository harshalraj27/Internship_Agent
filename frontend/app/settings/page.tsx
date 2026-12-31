"use client";
// Settings: how the dashboard looks, what is set up, and the system checks from `ia doctor`.
import { useQuery } from "@tanstack/react-query";
import { useTheme } from "next-themes";
import { useSyncExternalStore } from "react";
import { Check, CircleAlert, Monitor, Moon, Sun } from "lucide-react";
import { Page, PageHeader, Pill, Section, Segmented, Notice, fmtTime, type Tone } from "@/components/ui";
import { ReconnectGmail } from "@/components/approvals";
import { Skeleton } from "@/components/ui/skeleton";
import { API_URL, getDoctor, getHealth, getToday, type DoctorCheck } from "@/lib/api";
import { cn } from "@/lib/utils";

const STATUS: Record<DoctorCheck["status"], [Tone, string]> = { OK: ["success", "OK"], WARN: ["warning", "Warning"], FAIL: ["danger", "Failed"], SKIP: ["faint", "Skipped"] };
const KEYS: [string, string][] = [
  ["Ctrl K", "Search everything"], ["[", "Collapse or expand the sidebar"], ["/", "Search roles, in Opportunities"],
  ["J, K", "Next, previous role or draft"], ["S, X", "Shortlist or skip the selected role"], ["?", "All keys for reviewing drafts"],
];

function Row({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-3 text-[13px]">
      <div className="min-w-0"><p>{label}</p>{hint && <p className="text-xs text-muted-foreground">{hint}</p>}</div>
      <div>{children}</div>
    </div>
  );
}

function Theme() {
  const { theme, setTheme } = useTheme();
  const ready = useSyncExternalStore(() => () => {}, () => true, () => false); // the stored theme is known only in the browser
  return (
    <Segmented label="Theme" value={ready ? (theme ?? "dark") : ""} onChange={setTheme} items={[{ key: "dark", label: <><Moon aria-hidden /> Dark</> }, { key: "light", label: <><Sun aria-hidden /> Light</> }, { key: "system", label: <><Monitor aria-hidden /> System</> }]} />
  );
}

export default function SettingsPage() {
  const health = useQuery({ queryKey: ["health"], queryFn: getHealth });
  const doctor = useQuery({ queryKey: ["doctor"], queryFn: getDoctor });
  const today = useQuery({ queryKey: ["today"], queryFn: getToday });
  const h = health.data;
  const t = today.data;
  const setup: [string, boolean, string][] = t ? [
    ["Your email address", t.setup.owner_address, "IA_OWNER_ADDRESS in .env"], ["Email signature", t.setup.signature, "data/candidate/outreach.toml"],
    ["Google OAuth client", t.setup.gmail_client, "data/secrets/gmail_client.json"], ["Gmail connected", t.setup.gmail_connected, t.setup.gmail_account ?? "uv run ia gmail auth"],
  ] : [];
  const bad = (doctor.data ?? []).filter((c) => c.status === "FAIL" || c.status === "WARN").length;
  return (
    <Page width="narrow">
      <PageHeader title="Settings" sub="Rules and limits are set in the files under config/. This page shows what is in effect." />
      {health.error && <Notice tone="danger" title={`Cannot reach ${API_URL}`}>{(health.error as Error).message}. Start it with <code>uv run ia serve</code> in backend/.</Notice>}
      <Section flush title="Appearance"><Row label="Theme" hint="Remembered in this browser"><Theme /></Row></Section>
      <Section flush title="Outreach">
        {!t ? <div className="p-4"><Skeleton className="h-32" /></div> : (
          <div className="divide-y">
            {setup.map(([l, ok, where]) => (
              <Row key={l} label={l} hint={where}><span className="inline-flex items-center gap-1.5">{ok ? <Check aria-hidden className="size-3.5 text-success" /> : <CircleAlert aria-hidden className="size-3.5 text-warning" />}{ok ? "Set" : "Missing"}</span></Row>
            ))}
            {t.setup.gmail_client && <Row label="Renew Gmail access" hint="Google ends test access after 7 days"><ReconnectGmail /></Row>}
            <Row label="Daily limit"><span>{t.daily_cap} emails</span></Row>
            <Row label="Sending window" hint="Approved emails wait for it, and for the recipient's morning if we know it"><span>{t.send_window.join(" to ")} IST</span></Row>
          </div>
        )}
      </Section>
      <Section flush title="Keyboard">
        <dl className="grid gap-x-8 px-4 py-2 text-[13px] sm:grid-cols-2">{KEYS.map(([k, v]) => <div key={k} className="flex items-center justify-between gap-4 py-1.5"><dt className="text-muted-foreground">{v}</dt><dd><kbd className="font-sans text-xs font-medium">{k}</kbd></dd></div>)}</dl>
      </Section>
      <Section flush title="System checks" action={doctor.data && <span className={cn("text-xs", bad ? "text-warning" : "text-muted-foreground")}>{bad ? `${bad} to look at` : "All pass"}</span>}>
        {doctor.error && <p className="px-4 py-3 text-[13px] text-destructive">{(doctor.error as Error).message}</p>}
        {doctor.isLoading && <div className="p-4"><Skeleton className="h-48" /></div>}
        <ul className="divide-y">
          {(doctor.data ?? []).map((c) => (
            <li key={c.name} className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-6 px-4 py-2.5 text-[13px]">
              <span>{c.name}</span><Pill tone={STATUS[c.status][0]}>{STATUS[c.status][1]}</Pill>
              <span className="text-xs [overflow-wrap:anywhere] text-muted-foreground">{c.detail}{c.fix && <span className="block text-foreground/85">Fix: {c.fix}</span>}</span>
            </li>
          ))}
        </ul>
      </Section>
      {h && (
        <dl data-testid="health" className="flex flex-wrap gap-x-6 gap-y-1 text-xs text-muted-foreground">
          <div className="flex gap-1.5"><dt>API</dt><dd className={h.status === "ok" ? "text-success" : "text-warning"}>{h.status}</dd></div>
          <div className="flex gap-1.5"><dt>Version</dt><dd>{h.version}</dd></div>
          <div className="flex gap-1.5"><dt>Database</dt><dd className="font-mono">{h.db_revision ?? "none"}{h.db_revision !== h.db_head && <span className="text-warning"> (latest is {h.db_head})</span>}</dd></div>
          <div className="flex gap-1.5"><dt>Server time</dt><dd>{fmtTime(h.time)}</dd></div>
        </dl>
      )}
    </Page>
  );
}
