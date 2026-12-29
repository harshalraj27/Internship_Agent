// Reads the summary that `ia daily` stores. Its shape is free-form JSON, so every access is guarded.
import type { TodayExtra } from "./api";

type Run = TodayExtra["daily"] | undefined;
export type RunError = { step: string; text: string; count: number };
const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {});
const list = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);

export const runSteps = (run: Run) => obj(obj(run?.summary).steps);

// One line per distinct problem. The same Gmail failure is recorded once per email ("outreach 12: …"),
// so the per-item prefix is dropped and repeats are counted.
export function runErrors(run: Run): RunError[] {
  const seen = new Map<string, RunError>();
  const add = (step: string, raw: unknown) => {
    const text = String(raw).replace(/^(?:outreach \d+|[a-z_ ]+): /, "").replace(/^NotAuthorized: /, "").trim();
    // The overall error list repeats step errors cut to a fixed length: match on the start.
    const key = text.slice(0, 60);
    const e = seen.get(key);
    if (e) {
      e.count += 1;
      if (text.length > e.text.length) e.text = text;
    } else seen.set(key, { step, text, count: 1 });
  };
  for (const [step, v] of Object.entries(runSteps(run))) {
    const o = obj(v);
    list(o.errors).forEach((e) => add(step, e));
    if (typeof o.error === "string") add(step, o.error);
    list(o.problems).forEach((e) => add(step, e));
  }
  const top = list(obj(run?.summary).errors);
  for (const e of top) {
    const m = /^([a-z_]+): /.exec(String(e));
    const text = String(e).replace(/^[a-z_]+: /, "").replace(/^NotAuthorized: /, "");
    if (![...seen.keys()].some((k) => text.startsWith(k.slice(0, Math.min(40, text.length))))) add(m?.[1] ?? "run", e);
  }
  return [...seen.values()];
}

// What each step of the daily run did, in words. An unknown step is still listed, without a summary.
const n = (v: unknown) => (typeof v === "number" ? v : Array.isArray(v) ? v.length : 0);
const STEPS: Record<string, [string, (o: Record<string, unknown>) => string]> = {
  sync: ["Gmail sync", (o) => `${n(o.replied)} replies, ${n(o.bounced)} bounces, ${n(o.followups_queued)} follow-ups queued`],
  scout: ["Job boards", (o) => `${n(o.boards)} company boards checked`],
  discover: ["New companies", (o) => `${n(o.new)} new from Y Combinator, investor lists and Hacker News`],
  rank: ["Ranking", (o) => `${n(o.posting_open)} companies with an open role, ${n(o.speculative)} without`],
  enrich: ["Company pages", (o) => `${n(o.pages)} pages read, ${n(o.boards)} new boards found, ${n(o.left)} companies left`],
  domains: ["Product domains", (o) => `${n(o.classified)} classified, ${n(o.no_text)} had no text to read`],
  contacts: ["Contacts", (o) => `${n(o.added)} published addresses found at ${n(o.companies)} companies`],
  contacts_deep: ["Contacts, second pass", (o) => `${n(o.added)} addresses added`],
  queue: ["Outreach queue", (o) => `${n(o.queued)} emails queued, ${n(o.below_threshold)} companies below the threshold`],
  batch: ["Batch for Claude Code", (o) => (o.batch ? String(o.batch) : "Nothing to write")],
  needs_contact: ["Missing contacts", (o) => `${n(o.top)} best fits have no address`],
  mail: ["Application emails", (o) => `${n(o.linked)} linked to an application, ${n(o.unlinked)} for you to link`],
  alerts: ["Job-alert emails", (o) => `${n(o.emails)} read, ${n(obj(o.jobs).new)} new internships, ${n(o.unreadable)} emails I could not read`],
  applications: ["Applications", (o) => `${n(o.started)} started, ${n(o.ready)} ready for your approval, ${n(o.expired)} expired`],
  claude: ["Claude Code batches", (o) => { const r = obj(o.run); return `${n(r.tasks)} tasks done${typeof r.stopped === "string" ? `. Stopped: ${r.stopped}` : ""}`; }],
  owner_email: ["Summary email to you", () => "Sent"],
};
export type StepLine = { key: string; label: string; text: string; errors: number; skipped: boolean };
export function stepLines(run: Run): StepLine[] {
  return Object.entries(runSteps(run)).map(([key, v]) => {
    const o = obj(v);
    const errors = n(o.errors) + n(o.problems) + (typeof o.error === "string" ? 1 : 0);
    const [label, text] = STEPS[key] ?? [key.replaceAll("_", " "), () => ""];
    const skipped = typeof o.skipped === "string";
    return { key, label, text: typeof o.error === "string" ? "Not done" : skipped ? `Skipped: ${o.skipped}` : text(o), errors, skipped };
  });
}
