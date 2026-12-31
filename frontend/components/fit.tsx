"use client";
// Company page, step 8 (decision 028): why a company fits, and how you could reach it.
// Skill chips link to a project only through CONFIRMED claims (the API never returns others).
// The alumni tick is the owner's own knowledge: shown beside the ladder, never part of it.
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { Check, ExternalLink, GraduationCap, Minus } from "lucide-react";
import { getCompanyFit, setCompanyAlumni, type CompanyFit } from "@/lib/api";
import { Pill, Section, Meter, type Tone } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

export const ZONE: Record<string, { label: string; tone: Tone; hint: string }> = {
  email_now: { label: "Email now", tone: "success", hint: "Good fit and a usable address." },
  find_person: { label: "Find a person", tone: "warning", hint: "Good fit, but no usable address yet." },
  skip: { label: "Weak fit", tone: "neutral", hint: "Reachable, but fit is below 3." },
  ignore: { label: "Low priority", tone: "faint", hint: "Fit below 3 and no usable address." },
};

const SIGNAL_LABEL: Record<string, string> = {
  ft_roles_india: "Full-time roles in India",
  india_presence: "India presence",
  intern_history: "Intern history",
  skill_overlap: "Skill overlap",
};

// Bar with its own label and value, so the number is never colour-only.
function MeterRow({ label, value, max, text, faint }: { label: string; value: number; max: number; text: string; faint?: boolean }) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-0.5 sm:grid-cols-[minmax(0,10rem)_auto_minmax(0,1fr)] text-[13px]">
      <span className={cn("truncate", faint && "text-muted-foreground")}>{label}</span>
      <div
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={max}
        aria-valuenow={value}
        aria-valuetext={text}
        className="flex"
      >
        <Meter value={max > 0 ? value / max : 0} tone={faint ? "muted" : "signal"} className="w-24" />
      </div>
      <span className="text-xs text-muted-foreground max-sm:col-span-2 sm:text-right">{text}</span>
    </div>
  );
}

function FitPanel({ f }: { f: CompanyFit }) {
  const skills = Math.min(f.skills.length, 3);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        {f.iit && (
          <p className="basis-full text-[13px]">
            <span className="font-medium">{f.iit.value === "IIT" ? "Founder from an IIT" : `Founder from ${f.iit.value}`}</span>{" "}
            <q className="text-muted-foreground">{f.iit.quote}</q>{" "}
            <a href={f.iit.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 underline underline-offset-2">
              Source <ExternalLink aria-hidden className="size-3" />
            </a>
          </p>
        )}
        <p className="figure text-3xl">
          {f.fit}
          <span className="text-base font-normal text-muted-foreground"> / 4</span>
        </p>
        <Pill tone={ZONE[f.zone]?.tone ?? "neutral"} title={ZONE[f.zone]?.hint}>
          {ZONE[f.zone]?.label ?? f.zone}
        </Pill>
        <span className="text-xs text-muted-foreground">1 for a target domain + matched skills, up to 3</span>
      </div>
      <div className="space-y-2.5">
        <MeterRow
          label="Target domain"
          value={f.domain_target ? 1 : 0}
          max={1}
          text={f.domain ? `${f.domain.replaceAll("_", " ")}${f.domain_target ? "" : " (not a target)"}` : "not classified"}
        />
        <MeterRow label="Matched skills" value={skills} max={3} text={`${f.skills.length} of ${f.skills_found} found`} />
      </div>
      {f.domain_quote && (
        <blockquote className="border-l-2 pl-3 text-xs text-muted-foreground">“{f.domain_quote}”</blockquote>
      )}
      {f.skills.length > 0 && (
        <div className="space-y-1.5">
          <p className="text-xs text-muted-foreground">Matched skills, linked to your confirmed work</p>
          <ul className="flex flex-wrap gap-1.5">
            {f.skills.map((s) => (
              <li key={s.skill}>
                {s.projects.length > 0 ? (
                  <Link
                    href={`/profile#project-${encodeURIComponent(s.projects[0])}`}
                    title={`Confirmed in: ${s.project_names.join(", ")}`}
                    aria-label={`${s.skill}, confirmed in ${s.project_names.join(", ")}`}
                    className="inline-flex h-6 items-center gap-1.5 rounded-md bg-accent px-2 text-xs font-medium hover:bg-signal/20"
                  >
                    {s.skill}
                    <span className="max-w-48 truncate font-normal text-muted-foreground">{s.project_names[0]}</span>
                    {s.project_names.length > 1 && (
                      <span className="font-normal text-muted-foreground">+{s.project_names.length - 1}</span>
                    )}
                  </Link>
                ) : (
                  <span
                    title="Confirmed claim, not tied to a project"
                    className="inline-flex h-6 items-center rounded-md border px-2 text-xs text-muted-foreground"
                  >
                    {s.skill}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
      {f.signals.length > 0 && (
        <div className="space-y-2.5 border-t pt-3.5">
          <p className="text-xs text-muted-foreground">Hiring signals (they rank companies, they are not fit)</p>
          {f.signals
            .filter((s) => s.key !== "skill_overlap")
            .map((s) => (
              <MeterRow
                key={s.key}
                faint
                label={SIGNAL_LABEL[s.key] ?? s.key}
                value={s.value}
                max={1}
                text={s.note ?? s.value.toFixed(2)}
              />
            ))}
        </div>
      )}
    </div>
  );
}

// Which evidence belongs to which level of the ladder.
const LEVEL_RUNGS: Record<number, string[]> = {
  4: ["owner"],
  3: ["person"],
  2: ["general"],
  1: ["founder", "low_inbox", "careers", "github"],
};
const LEVEL_TEXT: Record<number, string> = {
  4: "Address you added",
  3: "Person or hiring address",
  2: "General inbox",
  1: "A way in, no address",
  0: "Nothing yet",
};

function Ladder({ f }: { f: CompanyFit }) {
  const byKey = Object.fromEntries(f.rungs.map((r) => [r.key, r]));
  return (
    <ol className="space-y-1" aria-label={`Reachability level ${f.reach} of 4: ${f.reach_label}`}>
      {[4, 3, 2, 1, 0].map((lvl) => {
        const here = lvl === f.reach;
        const reached = lvl <= f.reach;
        // Level 1 lists every kind of way in, found or not; levels 2-4 only say what was found.
        const ev = (LEVEL_RUNGS[lvl] ?? []).map((k) => byKey[k]).filter((r) => r && (lvl === 1 || r.ok));
        return (
          <li
            key={lvl}
            aria-current={here ? "step" : undefined}
            className={cn("grid grid-cols-[1.5rem_minmax(0,1fr)] gap-x-3 rounded-md px-2 py-1.5", here && "bg-signal/7 ring-1 ring-signal/25")}
          >
            <span
              aria-hidden
              className={cn(
                "mt-0.5 grid size-5 place-items-center rounded-full border text-[11px] font-semibold",
                reached ? "border-signal bg-signal text-primary-foreground" : "text-muted-foreground",
              )}
            >
              {lvl}
            </span>
            <div className="min-w-0 text-[13px]">
              <div className="flex flex-wrap items-center gap-2">
                <span className={cn(here ? "font-medium" : reached ? "" : "text-muted-foreground")}>{LEVEL_TEXT[lvl]}</span>
                {here && <span className="text-xs text-signal">here</span>}
              </div>
              {ev.length > 0 && (
                <ul className="mt-1 space-y-0.5">
                  {ev.map((r) => (
                    <li key={r.key} className="flex min-w-0 items-start gap-1.5 text-xs text-muted-foreground">
                      {r.ok ? (
                        <Check aria-label="yes" className="mt-0.5 size-3 shrink-0 text-success" />
                      ) : (
                        <Minus aria-label="no" className="mt-0.5 size-3 shrink-0 opacity-60" />
                      )}
                      <span className={cn("min-w-0 [overflow-wrap:anywhere]", r.ok && "text-foreground/85")}>
                        {r.label}
                        {r.detail && <span className="text-muted-foreground">: {r.detail}</span>}
                      </span>
                      {r.ok && r.url && (
                        <a
                          href={r.url}
                          target="_blank"
                          rel="noreferrer"
                          aria-label={`Open ${r.label}`}
                          className="ml-auto shrink-0 rounded p-0.5 hover:text-foreground"
                        >
                          <ExternalLink className="size-3" />
                        </a>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

// The owner's alumni tick: a separate badge, with an optional note ("Sam, 2024 batch").
function AlumniBadge({ id, f }: { id: string; f: CompanyFit }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const m = useMutation({
    mutationFn: (on: boolean) => setCompanyAlumni(id, on, on ? note : undefined),
    onSuccess: (r) => {
      qc.setQueryData(["fit", id], r);
      qc.invalidateQueries({ queryKey: ["map"] });
      toast.success(r.alumni ? "Marked: you know an alumnus there" : "Alumni mark removed");
      setOpen(false);
      setNote("");
    },
    onError: (e) => toast.error((e as Error).message),
  });
  if (f.alumni)
    return (
      <span className="inline-flex items-center gap-1.5">
        <span
          title={f.alumni_note ?? "You marked this by hand"}
          className="inline-flex h-6 items-center gap-1 rounded-full border border-success/40 bg-success/10 px-2 text-xs font-medium"
        >
          <GraduationCap aria-hidden className="size-3.5 text-success" /> Alumni
          {f.alumni_note && <span className="max-w-40 truncate font-normal text-muted-foreground">· {f.alumni_note}</span>}
        </span>
        <Button size="xs" variant="ghost" className="text-muted-foreground" disabled={m.isPending} onClick={() => m.mutate(false)}>
          Remove
        </Button>
      </span>
    );
  if (!open)
    return (
      <Button size="xs" variant="ghost" className="text-muted-foreground" onClick={() => setOpen(true)}>
        <GraduationCap /> Mark alumni
      </Button>
    );
  return (
    <form
      className="flex items-center gap-1.5"
      onSubmit={(e) => {
        e.preventDefault();
        m.mutate(true);
      }}
    >
      <Input
        autoFocus
        aria-label="Who (optional)"
        className="h-7 w-36 text-xs"
        placeholder="Who (optional)"
        value={note}
        onChange={(e) => setNote(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
      />
      <Button size="xs" type="submit" disabled={m.isPending}>
        Save
      </Button>
      <Button size="xs" type="button" variant="ghost" onClick={() => setOpen(false)}>
        Cancel
      </Button>
    </form>
  );
}

export function FitAndReach({ id }: { id: string }) {
  const q = useQuery({ queryKey: ["fit", id], queryFn: () => getCompanyFit(id) });
  if (q.error) return <p className="text-[13px] text-destructive">{(q.error as Error).message}</p>;
  const f = q.data;
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Section title="Why it fits">{f ? <FitPanel f={f} /> : <Skeleton className="h-40" />}</Section>
      <Section title="How you can reach them" action={f && <AlumniBadge id={id} f={f} />}>
        {f ? <Ladder f={f} /> : <Skeleton className="h-40" />}
      </Section>
    </div>
  );
}
