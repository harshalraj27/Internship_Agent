"use client";
// Ctrl+K (⌘K on a Mac): jump to a page, a company, a contact or an outreach #id, or run an
// action (start review, switch theme, queue an email to a contact). Arrow keys move, Enter
// opens, Esc closes. Queueing an email always asks for confirmation first, and queueing never
// sends anything: the email is drafted and waits for your approval.
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTheme } from "next-themes";
import * as m from "motion/react-m";
import { toast } from "sonner";
import { switchTheme } from "@/components/motion";
import { Building2, FileText, Play, Search as SearchIcon, Send, SunMoon, User, type LucideIcon } from "lucide-react";
import { queueOutreach, search, type SearchHit } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

export type PageLink = { href: string; label: string; icon: LucideIcon };
type Hit = {
  key: string;
  label: string;
  sub?: string | null;
  href?: string;
  run?: () => void;
  queue?: SearchHit; // a contact: confirm, then queue a speculative email
  icon: LucideIcon;
  group: string;
};

const KIND: Record<SearchHit["kind"], { icon: LucideIcon; group: string }> = {
  outreach: { icon: FileText, group: "Outreach" },
  company: { icon: Building2, group: "Companies" },
  contact: { icon: User, group: "Contacts" },
};

function useDebounced(v: string, ms: number) {
  const [d, setD] = useState(v);
  useEffect(() => {
    const t = setTimeout(() => setD(v), ms);
    return () => clearTimeout(t);
  }, [v, ms]);
  return d;
}

// One dialog for the whole app (the shell mounts it once); triggers only open it.
export function SearchDialog({ pages, open, setOpen }: { pages: PageLink[]; open: boolean; setOpen: (o: boolean | ((o: boolean) => boolean)) => void }) {
  // Esc inside the queue confirmation goes back to the list instead of closing the dialog.
  const escRef = useRef<(() => boolean) | null>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setOpen]);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent
          className="top-[14%] translate-y-0 gap-0 overflow-hidden p-0 sm:max-w-2xl"
          showCloseButton={false}
          onEscapeKeyDown={(e) => {
            if (escRef.current?.()) e.preventDefault();
          }}
        >
          <DialogTitle className="sr-only">Search</DialogTitle>
          <DialogDescription className="sr-only">Pages, companies, contacts, outreach by #id, and actions</DialogDescription>
          {open && <Palette pages={pages} close={() => setOpen(false)} escRef={escRef} />}
        </DialogContent>
      </Dialog>
  );
}

export function SearchTrigger({ onOpen, className, compact }: { onOpen: () => void; className?: string; compact?: boolean }) {
  return (
    <button
      type="button"
      onClick={onOpen}
      aria-label="Search (Ctrl K)"
      className={cn(
        "flex items-center gap-2 rounded-md text-[13px] text-muted-foreground transition-colors hover:text-foreground",
        compact ? "size-8 justify-center" : "h-8 border border-input px-2.5 hover:bg-muted",
        className,
      )}
    >
      <SearchIcon className={compact ? "size-4" : "size-3.5"} />
      {!compact && (
        <>
          Search <kbd className="ml-auto text-[11px] font-sans text-faint">Ctrl K</kbd>
        </>
      )}
    </button>
  );
}

// The confirmation shown before an email is queued: who, where, and what happens next.
function ConfirmQueue({ hit, back, close }: { hit: SearchHit; back: () => void; close: () => void }) {
  const qc = useQueryClient();
  const router = useRouter();
  const cancel = useRef<HTMLButtonElement>(null);
  useEffect(() => cancel.current?.focus(), []); // focus Cancel: a held Enter must not confirm
  const m = useMutation({
    mutationFn: () => queueOutreach({ contact_id: hit.contact_id!, kind: "speculative", company_id: hit.company_id }),
    onSuccess: (o) => {
      qc.invalidateQueries();
      toast.success(`Queued #${o.id} for ${hit.company_name ?? hit.label}`, {
        description: "It is drafted in the next batch and waits for your approval.",
        action: { label: "Open", onClick: () => router.push(`/outreach/${o.id}`) },
      });
      close();
    },
  });
  return (
    <div className="space-y-4 p-4">
      <div className="space-y-1">
        <p className="text-[13px] font-medium">Queue an email to {hit.label}?</p>
        <p className="text-[13px] text-muted-foreground">
          {hit.email} · {hit.company_name ?? "no company"} · speculative
        </p>
      </div>
      <ul className="list-disc space-y-1 pl-5 text-xs text-muted-foreground">
        <li>It joins the queue. Claude writes the draft in the next batch, from confirmed claims only.</li>
        <li>Nothing is sent. You review and approve the exact email before it goes.</li>
        <li>The queue&apos;s rules still apply (cool-down, daily cap), and it may refuse.</li>
      </ul>
      {m.error && (
        <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-[13px] text-destructive">
          Not queued: {(m.error as Error).message}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button ref={cancel} variant="ghost" size="sm" onClick={back}>
          Cancel
        </Button>
        <Button size="sm" disabled={m.isPending || !!m.error} onClick={() => m.mutate()}>
          <Send /> Queue it
        </Button>
      </div>
    </div>
  );
}

function Palette({ pages, close, escRef }: { pages: PageLink[]; close: () => void; escRef: React.RefObject<(() => boolean) | null> }) {
  const router = useRouter();
  const { resolvedTheme, setTheme } = useTheme();
  const [text, setText] = useState("");
  const [sel, setSel] = useState(0);
  const [confirm, setConfirm] = useState<SearchHit | null>(null);
  const q = useDebounced(text.trim(), 180);
  const res = useQuery({ queryKey: ["search", q], queryFn: () => search(q), enabled: q.length > 0, staleTime: 30_000 });
  const hits: Hit[] = useMemo(() => {
    const t = text.trim().toLowerCase();
    const match = (s: string) => !t || s.toLowerCase().includes(t);
    const pageHits = pages
      .filter((p) => match(p.label))
      .map((p) => ({ key: `p${p.href}`, label: p.label, href: p.href, icon: p.icon, group: "Pages" }));
    const data = q ? (res.data ?? []) : [];
    const found = data.map((h, i) => ({ key: `${h.kind}${i}${h.href}`, label: h.label, sub: h.sub, href: h.href, ...KIND[h.kind] }));
    const queue: Hit[] = data
      .filter((h) => h.kind === "contact" && h.sendable && h.contact_id)
      .slice(0, 3)
      .map((h) => ({ key: `q${h.contact_id}`, label: `Queue an email to ${h.label}`, sub: h.company_name, queue: h, icon: Send, group: "Actions" }));
    const actions: Hit[] = [
      { key: "a-review", label: "Start review", sub: "drafts waiting for approval", href: "/#review", icon: Play, group: "Actions" },
      {
        key: "a-theme",
        label: `Switch to ${resolvedTheme === "light" ? "dark" : "light"} theme`,
        run: () => switchTheme(resolvedTheme === "light" ? "dark" : "light", setTheme),
        icon: SunMoon,
        group: "Actions",
      },
    ].filter((a) => match(a.label));
    return [...found, ...queue, ...actions, ...pageHits];
  }, [text, q, pages, res.data, resolvedTheme, setTheme]);
  const cur = Math.min(sel, Math.max(0, hits.length - 1));
  const go = (h: Hit | undefined) => {
    if (!h) return;
    if (h.queue) return setConfirm(h.queue);
    close();
    if (h.run) h.run();
    else if (h.href) router.push(h.href);
  };
  useEffect(() => {
    escRef.current = () => {
      if (!confirm) return false;
      setConfirm(null);
      return true;
    };
    return () => {
      escRef.current = null;
    };
  }, [confirm, escRef]);
  if (confirm) return <ConfirmQueue hit={confirm} back={() => setConfirm(null)} close={close} />;
  let last = "";
  return (
    <div>
      <div className="flex items-center gap-3 border-b px-5">
        <SearchIcon className="size-4 text-muted-foreground" />
        <input
          autoFocus
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            setSel(0);
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") {
              e.preventDefault();
              setSel(Math.min(cur + 1, hits.length - 1));
            } else if (e.key === "ArrowUp") {
              e.preventDefault();
              setSel(Math.max(cur - 1, 0));
            } else if (e.key === "Enter") {
              e.preventDefault();
              go(hits[cur]);
            }
          }}
          placeholder="Company, person, email, #id or page…"
          aria-label="Search"
          className="h-14 w-full bg-transparent text-lg outline-none placeholder:text-muted-foreground"
        />
      </div>
      <ul className="max-h-[26rem] overflow-y-auto p-1.5" role="listbox" aria-label="Results">
        {hits.length === 0 && (
          <li className="px-3 py-6 text-center text-[13px] text-muted-foreground">{res.isFetching ? "Searching…" : "No match."}</li>
        )}
        {hits.map((h, i) => {
          const head = h.group !== last ? h.group : null;
          last = h.group;
          return (
            <li key={h.key} role="option" aria-selected={i === cur}>
              {head && <p className="px-2 pb-1 pt-2 text-xs text-muted-foreground">{head}</p>}
              <button
                type="button"
                onMouseMove={() => setSel(i)}
                onClick={() => go(h)}
                className="relative flex h-11 w-full items-center gap-3 rounded-lg px-3 text-left text-sm"
              >
                {i === cur && <m.span aria-hidden layoutId="found" initial={false} transition={{ duration: 0.12 }} className="absolute inset-0 rounded-lg bg-accent" />}
                <h.icon className={cn("relative size-4 shrink-0", i === cur ? "text-signal" : "text-muted-foreground")} />
                <span className="relative truncate">{h.label}</span>
                {h.sub && <span className="relative ml-auto truncate text-xs text-muted-foreground">{h.sub}</span>}
              </button>
            </li>
          );
        })}
      </ul>
      <p className="flex gap-4 border-t px-5 py-2.5 text-xs text-muted-foreground">{[["↑ ↓", "move"], ["Enter", "open"], ["Esc", "close"]].map(([k, l]) => <span key={k}><kbd className="font-medium text-foreground">{k}</kbd> {l}</span>)}</p>
    </div>
  );
}
