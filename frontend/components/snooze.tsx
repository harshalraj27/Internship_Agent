"use client";
// Snooze a company (decision 028): `ia daily` skips it until the date, and it leaves the map and
// "Needs a contact". "Also pause follow-ups" (off by default) holds due follow-ups to it until
// then; follow-ups already drafted stay in your review queue.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { AlarmClock, BellOff } from "lucide-react";
import { getCompanyFit, snoozeCompany, unsnoozeCompany, type CompanyFit } from "@/lib/api";
import { CheckField, Pill, fmtDate } from "@/components/ui";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const ahead = (days: number) => {
  const d = new Date();
  d.setDate(d.getDate() + days);
  return iso(d);
};
const QUICK = [
  { label: "1 week", days: 7 },
  { label: "2 weeks", days: 14 },
  { label: "1 month", days: 30 },
  { label: "3 months", days: 90 },
];

export function SnoozeButton({ id, name }: { id: string; name: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["fit", id], queryFn: () => getCompanyFit(id) });
  const [open, setOpen] = useState(false);
  const [until, setUntil] = useState("");
  const [reason, setReason] = useState("");
  const [pause, setPause] = useState(false);
  const done = (r: CompanyFit) => {
    qc.setQueryData(["fit", id], r);
    qc.invalidateQueries({ queryKey: ["map"] });
    qc.invalidateQueries({ queryKey: ["today"] });
  };
  const save = useMutation({
    mutationFn: () => snoozeCompany(id, until, reason.trim(), pause),
    onSuccess: (r) => {
      done(r);
      toast.success(`${name} snoozed until ${fmtDate(until)}`, {
        description: pause ? "Follow-ups to it wait until then." : undefined,
      });
      setOpen(false);
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const wake = useMutation({
    mutationFn: () => unsnoozeCompany(id),
    onSuccess: (r) => {
      done(r);
      toast.success(`${name} is back`);
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const f = q.data;
  if (f?.snoozed_until)
    return (
      <span className="inline-flex max-w-full flex-wrap items-center gap-x-1.5 gap-y-1">
        <Pill tone="info" title={f.snooze_reason ?? undefined}>
          Snoozed until {fmtDate(f.snoozed_until)}
          {f.snooze_followups && " · follow-ups paused"}
        </Pill>
        <Button variant="ghost" size="sm" disabled={wake.isPending} onClick={() => wake.mutate()}>
          Wake now
        </Button>
      </span>
    );
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (o) {
          setUntil(ahead(14));
          setReason("");
          setPause(false);
        }
        setOpen(o);
      }}
    >
      <DialogTrigger asChild>
        <Button variant="outline" size="sm" disabled={!f}>
          <AlarmClock /> Snooze
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Snooze {name}</DialogTitle>
          <DialogDescription>
            Until then, ia daily won&apos;t queue it, and it is left out of the map and &quot;Needs a contact&quot;. Nothing
            already queued is changed.
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            if (reason.trim() && until) save.mutate();
          }}
        >
          <div className="space-y-1.5">
            <Label htmlFor="sz-until">Until</Label>
            <div className="flex flex-wrap items-center gap-2">
              <Input
                id="sz-until"
                type="date"
                required
                min={ahead(1)}
                max={ahead(365)}
                value={until}
                onChange={(e) => setUntil(e.target.value)}
                className="w-44"
              />
              {QUICK.map((x) => (
                <Button
                  key={x.days}
                  type="button"
                  size="xs"
                  variant={until === ahead(x.days) ? "secondary" : "ghost"}
                  aria-pressed={until === ahead(x.days)}
                  onClick={() => setUntil(ahead(x.days))}
                >
                  {x.label}
                </Button>
              ))}
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="sz-reason">Reason</Label>
            <Input
              id="sz-reason"
              required
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="e.g. hiring freeze, revisit after exams"
            />
            <p className="text-xs text-muted-foreground">Kept in the audit log.</p>
          </div>
          <div className="space-y-1">
            <CheckField checked={pause} onChange={setPause}>
              <span className="inline-flex items-center gap-1.5 text-foreground">
                <BellOff aria-hidden className="size-3.5" /> Also pause follow-ups
              </span>
            </CheckField>
            <p className="pl-6 text-xs text-muted-foreground">
              Due follow-ups to {name} wait until the snooze ends. Ones already drafted stay in your review queue.
            </p>
          </div>
          <DialogFooter>
            <Button type="submit" disabled={save.isPending || !reason.trim() || !until}>
              Snooze
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
