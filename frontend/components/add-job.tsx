"use client";
// Add a job by hand: paste the posting, or give a public URL that is fetched once.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Plus } from "lucide-react";
import { toast } from "sonner";
import { Notice } from "@/components/ui";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { addOpportunity, type AddJob } from "@/lib/api";

const EMPTY: AddJob = { company: "", title: "", location: "", url: null, text: null };

export function AddJobButton({ onAdded }: { onAdded?: (id: number) => void }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState<AddJob>(EMPTY);
  const add = useMutation({
    mutationFn: () => addOpportunity(form),
    onSuccess: (d) => {
      toast.success(`Added ${d.title}`, { description: `${(d.verdict ?? "not checked").toLowerCase()}, score ${d.score ?? "—"}` });
      setForm(EMPTY);
      setOpen(false);
      qc.invalidateQueries({ queryKey: ["opportunities"] });
      onAdded?.(d.id);
    },
  });
  const field = (k: keyof AddJob, label: string, placeholder?: string) => (
    <div className="space-y-1.5">
      <Label htmlFor={`job-${k}`}>{label}</Label>
      <Input id={`job-${k}`} placeholder={placeholder} value={(form[k] as string | null) ?? ""} onChange={(e) => setForm({ ...form, [k]: e.target.value || (k === "url" || k === "text" ? null : "") })} />
    </div>
  );
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><Button size="sm"><Plus /> Add job</Button></DialogTrigger>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Add a job</DialogTitle>
          <DialogDescription>
            Paste the description, or give the URL of a public job page. LinkedIn, Unstop and Internshala pages are never fetched: paste their text.
          </DialogDescription>
        </DialogHeader>
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); add.mutate(); }}>
          <div className="grid gap-3 sm:grid-cols-2">
            {field("company", "Company")}
            {field("title", "Title")}
            {field("location", "Location")}
            {field("url", "URL", "Optional if you paste the text")}
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="job-text">Job description</Label>
            <Textarea id="job-text" className="h-40" placeholder="Optional if the URL is a public page" value={form.text ?? ""} onChange={(e) => setForm({ ...form, text: e.target.value || null })} />
          </div>
          {add.error && <Notice tone="danger" title="Not added">{(add.error as Error).message}</Notice>}
          <DialogFooter>
            <Button type="submit" disabled={add.isPending || !form.company || !form.title || !form.location || (!form.url && !form.text)}>{add.isPending ? "Adding…" : "Add job"}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
