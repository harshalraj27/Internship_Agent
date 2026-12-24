"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import {
  assignApplicationEmail,
  getDigest,
  listApplications,
  type ApplicationMail,
  type ApplicationRow,
  type JobLine,
} from "@/lib/api";
import { Badge, Count, Empty, LoadError, Page, PageHeader, Section, Select, relDate } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

const GROUPS: [string, string[]][] = [
  ["Ready for your approval", ["READY"]],
  ["Approved: open the form and submit", ["APPROVED"]],
  ["Interviews and offers", ["INTERVIEW", "OFFER"]],
  ["Being prepared", ["PREPARING"]],
  ["Submitted", ["SUBMITTED"]],
  ["Closed", ["REJECTED", "WITHDRAWN", "SKIPPED", "EXPIRED"]],
];

function Jobs({ title, items }: { title: string; items: JobLine[] }) {
  if (items.length === 0) return null;
  return (
    <Section flush title={<>{title} <Count n={items.length} /></>}>
      <ul className="divide-y text-sm">
        {items.map((x) => (
          <li key={x.opportunity_id} className="px-4 py-2.5">
            <Link href={x.application_id ? `/applications/${x.application_id}` : `/opportunities/${x.opportunity_id}`} className="font-medium hover:underline">
              {x.title}
            </Link>{" "}
            <span className="text-muted-foreground">{x.company}</span>
            <div className="truncate text-xs text-muted-foreground" title={x.location}>
              fit {x.score ?? "—"} · {x.note} · {x.location}
            </div>
          </li>
        ))}
      </ul>
    </Section>
  );
}

// An application email the tool could not tie to one job: you pick the application.
function Unlinked({ m, apps }: { m: ApplicationMail; apps: ApplicationRow[] }) {
  const qc = useQueryClient();
  const [job, setJob] = useState("");
  const link = useMutation({
    mutationFn: () => assignApplicationEmail(m.event_id, Number(job)),
    onSuccess: () => qc.invalidateQueries(),
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <li className="space-y-1.5 px-4 py-3 text-sm">
      <p>
        <Badge value={m.kind} /> <span className="font-medium">{m.subject}</span>{" "}
        <span className="text-xs text-muted-foreground">{m.sender} · {relDate(m.at)}</span>
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Select aria-label={`Job for ${m.subject}`} value={job} onChange={(e) => setJob(e.target.value)} className="max-w-full">
          <option value="">Which application?</option>
          {apps.map((a) => (
            <option key={a.id} value={a.opportunity_id}>{a.company}, {a.title}</option>
          ))}
        </Select>
        <Button size="sm" variant="outline" disabled={!job || link.isPending} onClick={() => link.mutate()}>Link</Button>
      </div>
    </li>
  );
}

export default function ApplicationsPage() {
  const apps = useQuery({ queryKey: ["applications"], queryFn: listApplications });
  const digest = useQuery({ queryKey: ["digest"], queryFn: getDigest });
  if (apps.error || digest.error) return <LoadError error={apps.error ?? digest.error} />;
  if (!apps.data || !digest.data)
    return (
      <Page>
        <Skeleton className="h-11 w-96" />
        <Skeleton className="h-64 rounded-lg" />
      </Page>
    );
  const rows = apps.data;
  const d = digest.data;
  return (
    <Page>
      <PageHeader
        title="Approve and submit"
        sub={`${d.ready.length} ready to approve · ${d.to_submit.length} to submit · ${d.interviews.length} interviews · ${d.deadlines.length} deadlines in 10 days`}
      />
      {rows.length === 0 && (
        <Empty title="No applications yet">
          Open a job and choose Prepare application. To let the daily run start the best new jobs by itself, set <code>enabled = true</code> under <code>[apply]</code> in <code>config/settings.toml</code>.
        </Empty>
      )}
      <div className="grid items-start gap-8 lg:grid-cols-[2fr_1fr]">
        <div className="min-w-0 space-y-8">
          {GROUPS.map(([title, statuses]) => {
            const xs = rows.filter((r) => statuses.includes(r.status));
            if (xs.length === 0) return null;
            return (
              <Section key={title} flush title={<>{title} <Count n={xs.length} /></>}>
                <ul className="divide-y text-sm">
                  {xs.map((a) => (
                    <li key={a.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-3">
                      <div className="min-w-0">
                        <Link href={`/applications/${a.id}`} className="font-medium hover:underline">{a.title}</Link>{" "}
                        <span className="text-muted-foreground">{a.company}</span>
                        <div className="text-xs text-muted-foreground">
                          fit {a.score ?? "—"} · {a.urgency_note} · {a.portal} · {a.to_answer} questions need you
                        </div>
                      </div>
                      <Badge value={a.status} />
                    </li>
                  ))}
                </ul>
              </Section>
            );
          })}
        </div>
        <div className="min-w-0 space-y-8">
          {d.unlinked.length > 0 && (
            <Section flush title={<>Emails to link <Count n={d.unlinked.length} /></>}>
              <ul className="divide-y">{d.unlinked.map((m) => <Unlinked key={m.event_id} m={m} apps={rows} />)}</ul>
            </Section>
          )}
          <Jobs title="Deadlines, next 10 days" items={d.deadlines} />
          <Jobs title="New jobs that fit" items={d.new_jobs} />
        </div>
      </div>
    </Page>
  );
}
