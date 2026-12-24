"use client";
// Buttons that run one backend action and show its answer.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import type { LucideIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import type { ActionOut } from "@/lib/api";

export function Action({ icon: Icon, label, title, fn }: { icon: LucideIcon; label: string; title?: string; fn: () => Promise<ActionOut> }) {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: fn,
    onSuccess: (r) => (r.ok ? toast.success(r.message) : toast.warning(r.message)),
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries(),
  });
  return (
    <Button variant="outline" size="sm" title={title} disabled={m.isPending} onClick={() => m.mutate()}>
      <Icon className={m.isPending ? "animate-spin" : ""} /> {label}
    </Button>
  );
}

export function MenuAction({ icon: Icon, label, fn }: { icon: LucideIcon; label: string; fn: () => Promise<ActionOut> }) {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: fn,
    onSuccess: (r) => (r.ok ? toast.success(r.message) : toast.warning(r.message)),
    onError: (e) => toast.error((e as Error).message),
    onSettled: () => qc.invalidateQueries(),
  });
  return (
    <DropdownMenuItem disabled={m.isPending} onSelect={() => m.mutate()}>
      <Icon /> {label}
    </DropdownMenuItem>
  );
}
