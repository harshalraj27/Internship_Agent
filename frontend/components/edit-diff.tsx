"use client";
// Your edits to a composed email: the words you added and removed since Claude's last version.
// "Save as style example" copies your version into config/style_examples/ (gitignored), and only
// when you click it. Future emails borrow its voice; facts still come from confirmed claims.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { BookmarkPlus, Check } from "lucide-react";
import { getOutreachDiff, saveStyleExample, type EditDiff } from "@/lib/api";
import { Section } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type Op = EditDiff["body"][number];

function Ops({ ops, final }: { ops: Op[]; final: boolean }) {
  return (
    <>
      {ops.map((o, i) =>
        o.op === "equal" ? (
          <span key={i}>{o.text}</span>
        ) : o.op === "insert" ? (
          final ? (
            <span key={i}>{o.text}</span>
          ) : (
            <ins key={i} className="rounded-sm bg-success/15 text-foreground decoration-success/60 [text-decoration-line:underline] underline-offset-2">
              {o.text}
            </ins>
          )
        ) : final ? null : (
          <del key={i} className="rounded-sm bg-destructive/10 text-muted-foreground decoration-destructive/70">
            {o.text}
          </del>
        ),
      )}
    </>
  );
}

export function EditDiffSection({ id, version }: { id: number; version: number }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["outreach-diff", id, version], queryFn: () => getOutreachDiff(id) });
  const [final, setFinal] = useState(false);
  const save = useMutation({
    mutationFn: () => saveStyleExample(id),
    onSuccess: (r) => {
      toast.success("Saved as a style example", { description: r.file });
      qc.invalidateQueries({ queryKey: ["outreach-diff", id] });
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const d = q.data;
  if (!d) return null;
  const compared = d.before_version != null;
  return (
    <Section
      title={compared ? <>Your edits <span className="font-normal text-muted-foreground">· v{d.before_version} → v{d.after_version}</span></> : "Written by you"}
      action={
        compared && (
          <div role="radiogroup" aria-label="Show" className="inline-flex rounded-md border p-0.5 text-xs">
            {[
              [false, "Changes"],
              [true, "Final text"],
            ].map(([v, label]) => (
              <button
                key={String(v)}
                type="button"
                role="radio"
                aria-checked={final === v}
                onClick={() => setFinal(v as boolean)}
                className={cn("rounded px-2 py-0.5", final === v ? "bg-muted font-medium" : "text-muted-foreground hover:text-foreground")}
              >
                {label as string}
              </button>
            ))}
          </div>
        )
      }
    >
      {compared && !final && (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
          <span>
            {d.changed} {d.changed === 1 ? "word" : "words"} changed
          </span>
          <span className="inline-flex items-center gap-1">
            <ins className="rounded-sm bg-success/15 px-1 text-foreground [text-decoration-line:underline] decoration-success/60">added</ins>
          </span>
          <span className="inline-flex items-center gap-1">
            <del className="rounded-sm bg-destructive/10 px-1 decoration-destructive/70">removed</del>
          </span>
        </p>
      )}
      <p className="text-sm">
        <span className="text-muted-foreground">Subject </span>
        <Ops ops={d.subject} final={final} />
      </p>
      <div className="rounded-md border bg-subtle/50 p-3 text-sm leading-relaxed whitespace-pre-wrap [overflow-wrap:anywhere]">
        <Ops ops={d.body} final={final} />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t pt-3">
        <p className="max-w-[60ch] text-xs text-muted-foreground">
          A style example teaches future emails your voice. Facts in them still come only from confirmed claims. It is
          saved in config/style_examples/, which is never committed.
        </p>
        <Button size="sm" variant={d.example_saved ? "ghost" : "outline"} disabled={save.isPending} onClick={() => save.mutate()}>
          {d.example_saved ? <Check /> : <BookmarkPlus />}
          {d.example_saved ? "Saved · save again" : "Save as style example"}
        </Button>
      </div>
    </Section>
  );
}
