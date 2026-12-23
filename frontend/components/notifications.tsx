"use client";
// The bell: everything that waits for you or is broken, read from the same two queries as the
// Command Centre. Nothing is stored; an entry goes away when its cause does.
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Bell, CircleAlert, FileClock, Inbox, KeyRound, MailWarning, MessageSquareReply, type LucideIcon } from "lucide-react";

import { useReadIds } from "@/components/reply-moment";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { getToday, getTodayExtra, type Today, type TodayExtra } from "@/lib/api";
import { runErrors } from "@/lib/automation";

type Note = { key: string; icon: LucideIcon; tone: string; title: string; detail: string; href: string };
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export function notes(t: Today | undefined, x: TodayExtra | undefined, read: number[]): Note[] {
  const out: Note[] = [];
  const fresh = (t?.replies ?? []).filter((r) => !read.includes(r.id));
  if (fresh.length)
    out.push({ key: "replies", icon: MessageSquareReply, tone: "text-success", title: plural(fresh.length, "new reply", "new replies"), detail: fresh.map((r) => r.company_name).join(", "), href: "/" });
  if (t?.awaiting_approval.length)
    out.push({ key: "drafts", icon: Inbox, tone: "text-signal", title: `${plural(t.awaiting_approval.length, "draft")} to approve`, detail: t.awaiting_approval.map((r) => r.company_name).join(", "), href: "/#review" });
  if (t?.needs_attention.length)
    out.push({ key: "stuck", icon: MailWarning, tone: "text-destructive", title: `${plural(t.needs_attention.length, "email")} need a check`, detail: t.needs_attention.map((r) => r.company_name).join(", "), href: "/pipeline" });
  if (x && x.gmail_days_left != null && x.gmail_days_left <= 2)
    out.push({ key: "gmail", icon: KeyRound, tone: "text-warning", title: x.gmail_days_left <= 0 ? "Gmail access expired" : "Gmail access is about to expire", detail: "Reconnect it in the Automation Centre.", href: "/automation" });
  const errs = runErrors(x?.daily);
  if (errs.length)
    out.push({ key: "run", icon: CircleAlert, tone: "text-warning", title: "The last daily run had problems", detail: errs[0].text, href: "/automation" });
  if (t?.pending_batches.length)
    out.push({ key: "batches", icon: FileClock, tone: "text-info", title: `${plural(t.pending_batches.length, "batch", "batches")} for Claude Code`, detail: "Emails are written once you process them.", href: "/automation#batches" });
  return out;
}

export function Notifications() {
  const t = useQuery({ queryKey: ["today"], queryFn: getToday, refetchInterval: 60_000 });
  const x = useQuery({ queryKey: ["today", "extra"], queryFn: getTodayExtra, refetchInterval: 60_000 });
  const read = useReadIds();
  const list = notes(t.data, x.data, read ?? []);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" className="relative" aria-label={list.length ? `Notifications: ${list.length}` : "Notifications: none"}>
          <Bell />
          {list.length > 0 && (
            <span aria-hidden className="absolute top-0.5 right-0.5 grid h-3.5 min-w-3.5 place-items-center rounded-full bg-signal px-1 text-[9px] leading-none font-semibold text-primary-foreground">
              {list.length}
            </span>
          )}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-[min(22rem,calc(100vw-1.5rem))] p-1">
        <p className="display px-2.5 pt-2 pb-1.5 text-[13px]">Needs you</p>
        {list.length === 0 && <p className="px-2.5 pb-3 text-[13px] text-muted-foreground">Nothing is waiting or broken.</p>}
        {list.map((n) => (
          <DropdownMenuItem key={n.key} asChild>
            <Link href={n.href} className="flex items-start gap-3 px-2.5 py-2">
              <n.icon aria-hidden className={`mt-0.5 size-4 ${n.tone}`} />
              <span className="min-w-0">
                <span className="block text-[13px] font-medium">{n.title}</span>
                <span className="line-clamp-2 text-xs text-muted-foreground">{n.detail}</span>
              </span>
            </Link>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
