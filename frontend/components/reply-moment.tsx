"use client";
// A real reply arrived: pin it at the top of Today until you mark it read. Only REPLIED emails
// count, and auto-replies never become REPLIED (sync records them as events), so an out-of-office
// never triggers this. The tool keeps no reply text, so the card shows who, when, and a link to
// the Gmail thread. Next steps are fixed per outcome tag; nothing here writes or sends a reply.
// "Read" is remembered in this browser only (localStorage).
import Link from "next/link";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";
import { toast } from "sonner";
import { Check, ExternalLink, MessageSquareReply } from "lucide-react";

import { Button } from "@/components/ui/button";
import { OutcomeChips } from "@/components/review";
import { relDate } from "@/components/ui";
import { setReplyOutcome, type Outcome, type OutreachRow } from "@/lib/api";

const KEY = "ia.repliesRead";
const EVENT = "ia-replies-read";

function readIds(): string {
  return localStorage.getItem(KEY) ?? "[]";
}

export function useReadIds(): number[] | null {
  const raw = useSyncExternalStore(
    (cb) => {
      window.addEventListener("storage", cb);
      window.addEventListener(EVENT, cb);
      return () => {
        window.removeEventListener("storage", cb);
        window.removeEventListener(EVENT, cb);
      };
    },
    readIds,
    () => null, // server: render nothing, so the first paint never flashes a card
  );
  if (raw === null) return null;
  try {
    return JSON.parse(raw) as number[];
  } catch {
    return [];
  }
}

function markRead(id: number) {
  let ids: number[] = [];
  try {
    ids = JSON.parse(readIds()) as number[];
  } catch {}
  localStorage.setItem(KEY, JSON.stringify([...new Set([...ids, id])].slice(-200)));
  window.dispatchEvent(new Event(EVENT));
}

// Fixed suggestions per outcome tag. Plain advice about what to do next, never generated text.
const NEXT: Record<Outcome | "untagged", string[]> = {
  untagged: ["Read it in Gmail.", "Tag what they said, so the next step and the Results page stay right."],
  interested: ["Reply within a day while it is fresh.", "Ask what the next step on their side is (a call, a task, a form)."],
  call: ["Propose two or three times, with your time zone (IST).", "Confirm the time and the link in one short email."],
  referred: [
    "Thank them.",
    "Add the person they named as a contact, with their reply as the source, then queue an email to them.",
  ],
  not_now: ["Thank them, and ask when it would make sense to check back.", "Note that date in the company's notes."],
  rejected: ["A one-line thank-you is enough.", "Nothing else to do for this company now."],
  no_reply: ["This tag is for emails with no answer; pick the outcome that matches the reply."],
};

function ReplyCard({ r }: { r: OutreachRow }) {
  const qc = useQueryClient();
  const tag = useMutation({
    mutationFn: (o: Outcome | null) => setReplyOutcome(r.id, o),
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries({ queryKey: ["today"] }),
  });
  const outcome = (r.reply_outcome as Outcome | null) ?? null;
  const steps = NEXT[outcome ?? "untagged"];
  return (
    <section
      aria-labelledby={`reply-${r.id}`}
      className="reply-moment overflow-hidden rounded-[14px] border border-success/40 bg-card"
    >
      <div className="flex flex-wrap items-start gap-x-4 gap-y-2 border-b bg-success/[0.06] px-4 py-3">
        <MessageSquareReply aria-hidden className="mt-0.5 size-5 shrink-0 text-success" />
        <div className="min-w-0 flex-1 basis-56">
          <h2 id={`reply-${r.id}`} className="text-[13px] font-semibold tracking-tight">
            {r.contact_name} replied
            <span className="font-normal text-muted-foreground">
              {" "}· <Link href={`/outreach/${r.id}`} className="hover:underline">{r.company_name}</Link>
              {r.replied_at ? ` · ${relDate(r.replied_at)}` : ""}
            </span>
          </h2>
          <p className="text-xs text-muted-foreground">
            A real reply (auto-replies don&apos;t show here). The text stays in Gmail; the tool doesn&apos;t store it.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 max-sm:pl-9">
          {r.thread_url && (
            <Button asChild size="sm">
              <a href={r.thread_url} target="_blank" rel="noopener noreferrer">
                Open in Gmail <ExternalLink />
              </a>
            </Button>
          )}
          <Button size="sm" variant="outline" onClick={() => markRead(r.id)}>
            <Check /> Mark read
          </Button>
        </div>
      </div>
      <div className="grid gap-4 px-4 py-3.5 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div className="space-y-2">
          <div className="text-xs font-medium text-muted-foreground">What did they say?</div>
          <OutcomeChips value={r.reply_outcome} pending={tag.isPending} onChange={(o) => tag.mutate(o)} />
        </div>
        <div className="space-y-1.5">
          <div className="text-xs font-medium text-muted-foreground">Next step</div>
          <ul className="list-disc space-y-0.5 pl-4 text-[13px]">
            {steps.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}

export function ReplyMoment({ replies }: { replies: OutreachRow[] }) {
  const read = useReadIds();
  if (read === null) return null;
  const fresh = replies.filter((r) => !read.includes(r.id));
  if (!fresh.length) return null;
  return (
    <div className="space-y-3">
      {fresh.slice(0, 3).map((r) => (
        <ReplyCard key={r.id} r={r} />
      ))}
      {fresh.length > 3 && (
        <p className="text-xs text-muted-foreground">{fresh.length - 3} more new replies in the Replies list below.</p>
      )}
    </div>
  );
}
