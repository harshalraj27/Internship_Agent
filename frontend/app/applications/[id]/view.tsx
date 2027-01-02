"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useState } from "react";
import { toast } from "sonner";
import {
  approveApplication,
  fillApplication,
  getApplication,
  resumeUrl,
  setApplicationAnswer,
  setApplicationStatus,
  setInterviewNote,
  type ApplicationAnswer,
  type ApplicationDetail,
  type ApplicationStatusIn,
} from "@/lib/api";
import { FitReportView } from "@/components/fit-report";
import { Badge, LoadError, Page, Pill, Section, Select, fmtTime } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { Verdict } from "@/components/verdict";

const NEXT: Record<string, ApplicationStatusIn["status"][]> = {
  PREPARING: ["SUBMITTED", "SKIPPED"],
  READY: ["SUBMITTED", "SKIPPED"],
  APPROVED: ["SUBMITTED", "READY", "SKIPPED"],
  SUBMITTED: ["INTERVIEW", "OFFER", "REJECTED", "WITHDRAWN"],
  INTERVIEW: ["OFFER", "REJECTED", "WITHDRAWN"],
  OFFER: ["REJECTED", "WITHDRAWN"],
  REJECTED: ["INTERVIEW"],
  SKIPPED: ["PREPARING"],
  EXPIRED: ["PREPARING"],
};
const ACTION: Record<string, string> = {
  SUBMITTED: "I submitted it",
  READY: "Undo approval",
  SKIPPED: "Skip",
  PREPARING: "Prepare again",
  INTERVIEW: "Interview",
  OFFER: "Offer",
  REJECTED: "Rejected",
  WITHDRAWN: "Withdraw",
};

function Answer({ a, appId }: { a: ApplicationAnswer; appId: number }) {
  const qc = useQueryClient();
  const [text, setText] = useState(a.answer ?? "");
  const save = useMutation({
    mutationFn: () => setApplicationAnswer(a.id, text.trim() || null),
    onSuccess: () => {
      toast.success("Answer saved");
      qc.invalidateQueries({ queryKey: ["application", appId] });
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const field = `answer-${a.id}`;
  const changed = text !== (a.answer ?? "");
  return (
    <li className="space-y-2 px-4 py-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Label htmlFor={field} className="leading-snug">
          {a.question}
          {a.required && <span className="text-muted-foreground"> (required)</span>}
        </Label>
        {a.kind === "sensitive" && <Pill tone="danger">answer on the form</Pill>}
        {a.kind !== "sensitive" && !a.answer && <Pill tone="warning">needs you</Pill>}
      </div>
      {a.kind === "sensitive" ? (
        <p className="text-xs text-muted-foreground">Legal, work permit and personal questions are never stored or filled in.</p>
      ) : (
        <div className="flex flex-wrap items-start gap-2">
          {a.options.length > 0 ? (
            <Select id={field} value={text} onChange={(e) => setText(e.target.value)} className="max-w-full">
              <option value="">No answer</option>
              {a.options.map((o) => (
                <option key={o}>{o}</option>
              ))}
            </Select>
          ) : a.kind === "written" ? (
            <Textarea id={field} value={text} rows={5} onChange={(e) => setText(e.target.value)} />
          ) : (
            <Input id={field} value={text} className="max-w-md" onChange={(e) => setText(e.target.value)} />
          )}
          {changed && (
            <Button size="sm" disabled={save.isPending} onClick={() => save.mutate()}>
              Save
            </Button>
          )}
          {a.source && <span className="w-full text-xs text-muted-foreground">from {a.source}</span>}
        </div>
      )}
    </li>
  );
}

function Interview({ d }: { d: ApplicationDetail }) {
  const qc = useQueryClient();
  const [at, setAt] = useState("");
  const save = useMutation({
    mutationFn: () => setApplicationStatus(d.id, { status: "INTERVIEW", interview_at: new Date(at).toISOString() }),
    onSuccess: (x) => qc.setQueryData(["application", d.id], x),
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <span>{d.interview_at ? `Interview: ${fmtTime(d.interview_at)}` : "No interview time recorded."}</span>
      <Label htmlFor="interview-at" className="sr-only">Interview time</Label>
      <Input id="interview-at" type="datetime-local" className="w-56" value={at} onChange={(e) => setAt(e.target.value)} />
      <Button size="sm" variant="outline" disabled={!at || save.isPending} onClick={() => save.mutate()}>
        Save time
      </Button>
    </div>
  );
}

function InterviewNote({ d }: { d: ApplicationDetail }) {
  const qc = useQueryClient();
  const saved = d.notes.find((n) => n.step === "interview")?.text ?? "";
  const [text, setText] = useState(saved);
  const save = useMutation({
    mutationFn: () => setInterviewNote(d.id, text),
    onSuccess: (x) => {
      toast.success("Note saved");
      qc.setQueryData(["application", d.id], x);
      qc.invalidateQueries({ queryKey: ["digest"] });
    },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <Section title="Before the interview">
      <Label htmlFor="interview-note" className="font-normal text-muted-foreground">
        What to read or prepare. Once this reaches Interview, it shows on the home page and in the daily email until the interview.
      </Label>
      <Textarea id="interview-note" rows={3} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
      {text.trim() !== saved && (
        <Button size="sm" disabled={save.isPending} onClick={() => save.mutate()}>Save note</Button>
      )}
    </Section>
  );
}

export default function ApplicationView({ params }: { params: Promise<{ id: string }> }) {
  const id = Number(use(params).id);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["application", id], queryFn: () => getApplication(id) });
  const done = (d: ApplicationDetail) => {
    qc.setQueryData(["application", id], d);
    qc.invalidateQueries({ queryKey: ["applications"] });
    qc.invalidateQueries({ queryKey: ["digest"] });
  };
  const fail = (e: Error) => {
    toast.error(e.message);
    qc.invalidateQueries({ queryKey: ["application", id] });
  };
  const approve = useMutation({ mutationFn: (sha: string) => approveApplication(id, sha), onSuccess: done, onError: fail });
  const move = useMutation({
    mutationFn: (status: ApplicationStatusIn["status"]) => setApplicationStatus(id, { status }),
    onSuccess: done,
    onError: fail,
  });
  const fill = useMutation({
    mutationFn: () => fillApplication(id),
    onSuccess: () => toast.success("A browser window is opening. Check every field, then submit it yourself."),
    onError: fail,
  });
  if (q.error) return <LoadError error={q.error} />;
  const d = q.data;
  if (!d)
    return (
      <Page>
        <Skeleton className="h-11 w-96" />
        <Skeleton className="h-64 rounded-lg" />
      </Page>
    );
  const sha = d.resume.sha256;
  const notes = d.notes.filter((n) => n.step !== "interview");
  return (
    <Page>
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 space-y-1.5">
          <p className="text-xs text-muted-foreground">
            <Link href="/applications" className="hover:text-foreground hover:underline">Applications</Link> / #{d.id}
          </p>
          <h1 className="text-xl font-semibold tracking-tight sm:text-2xl">{d.title}</h1>
          <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-sm text-muted-foreground">
            <span className="font-medium text-foreground">{d.company}</span>
            <span>· {d.location}</span>
            <Badge value={d.status} />
            <Verdict value={d.fit.eligibility} />
            <span>· fit <span className="font-medium text-foreground tabular-nums">{d.score ?? "—"}</span></span>
            <span>· {d.urgency_note}</span>
            <Link href={`/opportunities/${d.opportunity_id}`} className="underline decoration-border">job description</Link>
            {d.portal_url && (
              <a href={d.portal_url} target="_blank" rel="noopener noreferrer" className="underline decoration-border">job page</a>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {d.status === "APPROVED" && (
            <Button disabled={fill.isPending} onClick={() => fill.mutate()}>Open and fill the form</Button>
          )}
          {(NEXT[d.status] ?? []).map((s) => (
            <Button key={s} variant="outline" disabled={move.isPending} onClick={() => move.mutate(s)}>
              {ACTION[s]}
            </Button>
          ))}
        </div>
      </header>

      {d.status === "INTERVIEW" && <Interview d={d} />}
      {["SUBMITTED", "INTERVIEW"].includes(d.status) && <InterviewNote d={d} />}
      {notes.length > 0 && (
        <Section title="Notes">
          <ul className="space-y-1 text-sm">
            {notes.map((n) => (
              <li key={n.step}><span className="font-medium">{n.step}:</span> {n.text}</li>
            ))}
          </ul>
        </Section>
      )}

      <Section
        title={<>Resume <span className="font-normal text-muted-foreground">· {d.resume.kind === "tailored" ? "tailored to this job" : "your fixed resume"}</span></>}
        action={
          d.status === "READY" && sha ? (
            <Button size="sm" disabled={approve.isPending} onClick={() => approve.mutate(sha)}>
              Approve this resume
            </Button>
          ) : undefined
        }
      >
        {d.resume.problems.map((p) => <p key={p} className="text-sm text-warning">{p}</p>)}
        {sha && (
          <>
            <iframe key={sha} title="Resume PDF" src={resumeUrl(d.id, sha)} className="h-[70dvh] w-full rounded-md border" />
            <p className="text-xs text-muted-foreground">
              Approving covers exactly this PDF ({sha.slice(0, 8)}).{" "}
              <a href={resumeUrl(d.id, sha)} target="_blank" rel="noopener noreferrer" className="underline">Open it in a new tab</a>. Nothing is
              submitted: you allow sending in the browser&apos;s Internship Agent tab, then click Submit on the form. Some job sites upload the resume as soon as it is attached to the form.
            </p>
          </>
        )}
        {d.resume.changes && (
          <details className="text-sm">
            <summary className="cursor-pointer text-muted-foreground hover:text-foreground">What changed in this copy</summary>
            <pre className="mt-2 max-h-96 overflow-auto rounded-md bg-subtle p-3 text-xs whitespace-pre-wrap">{d.resume.changes}</pre>
          </details>
        )}
      </Section>

      <Section flush title={<>Form questions <span className="font-normal text-muted-foreground">· {d.to_answer} need you</span></>}>
        <ul className="divide-y">{d.answers.map((a) => <Answer key={`${a.id}:${a.answer}`} a={a} appId={d.id} />)}</ul>
      </Section>

      <Section title="Outreach">
        <p className="text-sm">{d.fit.outreach_strategy}</p>
        {d.email_id && (
          <p className="text-sm">
            <Link href={`/outreach/${d.email_id}`} className="underline decoration-border">Email #{d.email_id}</Link> <Badge value={d.email_status} />
          </p>
        )}
      </Section>

      {d.events.length > 0 && (
        <Section flush title="Emails about this application">
          <ul className="divide-y text-sm">
            {d.events.map((e) => (
              <li key={e.event_id} className="flex flex-wrap items-center gap-2 px-4 py-2.5">
                <Badge value={e.kind} /> <span className="font-medium">{e.subject}</span>
                <span className="text-xs text-muted-foreground">{e.sender} · {fmtTime(e.at)} · {e.reason}</span>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <FitReportView fit={d.fit} />
    </Page>
  );
}
