"use client";
// The frame around every page. Eight sections in the sidebar (collapsible with "["); the pages
// inside a section are tabs in the top bar, so every older route is still one click away.
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";
import { Suspense, useEffect, useState, useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  BriefcaseBusiness, Building2, FileText, Menu, Moon, PanelLeft, PanelsTopLeft, Send, Settings2, SquareKanban, Sun, Workflow, type LucideIcon,
} from "lucide-react";

import * as m from "motion/react-m";
import { switchTheme } from "@/components/motion";
import { Notifications } from "@/components/notifications";
import { SearchDialog, SearchTrigger, type PageLink } from "@/components/search";
import { StatusDots } from "@/components/status-dots";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { getToday } from "@/lib/api";
import { cn } from "@/lib/utils";

type Section = { label: string; icon: LucideIcon; match: string[]; pages: { href: string; label: string }[] };
const SECTIONS: Section[] = [
  { label: "Command Centre", icon: PanelsTopLeft, match: [], pages: [{ href: "/", label: "Overview" }] },
  {
    label: "Opportunities", icon: BriefcaseBusiness, match: ["/opportunities", "/x"],
    pages: [{ href: "/opportunities", label: "Explorer" }, { href: "/x", label: "Add from X" }],
  },
  { label: "Applications", icon: SquareKanban, match: ["/applications"], pages: [{ href: "/applications", label: "Pipeline" }, { href: "/applications/queue", label: "Approve and submit" }] },
  {
    label: "Company Intelligence", icon: Building2, match: ["/companies", "/map", "/discover"],
    pages: [{ href: "/map", label: "Map" }, { href: "/discover", label: "Discovered" }, { href: "/companies", label: "Hiring signals" }],
  },
  {
    label: "Outreach", icon: Send, match: ["/pipeline", "/outreach", "/contacts", "/results", "/wrapped"],
    pages: [{ href: "/pipeline", label: "Messages" }, { href: "/contacts", label: "Contacts" }, { href: "/results", label: "Results" }, { href: "/wrapped", label: "Weekly" }],
  },
  {
    label: "Resume Studio", icon: FileText, match: ["/resume", "/profile"],
    pages: [{ href: "/resume", label: "Variants" }, { href: "/profile", label: "Claims" }],
  },
  { label: "Automation Centre", icon: Workflow, match: ["/automation"], pages: [{ href: "/automation", label: "Monitor" }] },
  { label: "Settings", icon: Settings2, match: ["/settings"], pages: [{ href: "/settings", label: "Settings" }] },
];

const PAGES: PageLink[] = SECTIONS.flatMap((s) =>
  s.pages.map((p) => ({ href: p.href, icon: s.icon, label: s.pages.length > 1 ? `${s.label}: ${p.label}` : s.label })),
);

const under = (path: string, base: string) => path === base || path.startsWith(`${base}/`);
const sectionOf = (path: string) => SECTIONS.find((s) => s.match.some((m) => under(path, m))) ?? SECTIONS[0];

// Sidebar width is remembered in this browser.
const KEY = "ia.sidebar";
function useCollapsed(): [boolean, () => void] {
  const v = useSyncExternalStore(
    (cb) => {
      window.addEventListener("storage", cb);
      return () => window.removeEventListener("storage", cb);
    },
    () => localStorage.getItem(KEY) === "collapsed",
    () => false,
  );
  return [v, () => {
    localStorage.setItem(KEY, localStorage.getItem(KEY) === "collapsed" ? "open" : "collapsed");
    window.dispatchEvent(new Event("storage"));
  }];
}

type NavProps = { small?: boolean; onNavigate?: () => void };

function NavList({ small, onNavigate, current, waiting }: NavProps & { current?: Section; waiting: number }) {
  return (
    <ul className="space-y-px">
      {SECTIONS.map((s, i) => {
        const on = s === current;
        const count = s.label === "Outreach" ? waiting : 0;
        const link = (
          <Link
            href={s.pages[0].href}
            onClick={onNavigate}
            aria-current={on ? "page" : undefined}
            aria-label={small ? s.label : undefined}
            className={cn(
              "relative flex h-9 items-center gap-3 rounded-lg text-[13px] transition-colors duration-100",
              small ? "w-9 justify-center" : "px-2.5",
              on ? "font-medium text-foreground" : "text-sidebar-foreground hover:text-foreground",
            )}
          >
            {on && <m.span aria-hidden layoutId={`nav${onNavigate ? "-sheet" : ""}`} initial={false} className="absolute inset-0 rounded-lg bg-sidebar-accent shadow-lit" />}
            <s.icon aria-hidden strokeWidth={1.75} className={cn("relative size-4 shrink-0 transition-colors", on && "text-signal")} />
            {!small && <span className="page-in relative truncate">{s.label}</span>}
            {!small && count > 0 && <span className="relative ml-auto text-xs font-medium text-signal" title="Drafts waiting for your approval">{count}</span>}
          </Link>
        );
        return (
          <li key={s.label} className={cn(i === SECTIONS.length - 2 && "mt-4 border-t pt-4")}>
            {small ? (
              <Tooltip>
                <TooltipTrigger asChild>{link}</TooltipTrigger>
                <TooltipContent side="right" sideOffset={8}>{s.label}</TooltipContent>
              </Tooltip>
            ) : (
              link
            )}
          </li>
        );
      })}
    </ul>
  );
}

function Nav(p: NavProps) {
  const t = useQuery({ queryKey: ["today"], queryFn: getToday, refetchInterval: 60_000 });
  const waiting = t.data?.awaiting_approval.length ?? 0;
  return (
    <nav aria-label="Sections" className="flex min-h-0 flex-1 flex-col">
      <Suspense fallback={<NavList {...p} waiting={waiting} />}>
        <ActiveNav {...p} waiting={waiting} />
      </Suspense>
      <div className="mt-auto pt-4">
        <StatusDots small={p.small} />
      </div>
    </nav>
  );
}

// Only these leaves read the path; they sit in <Suspense> so pages with dynamic params still
// prerender their shell (Next 16: usePathname suspends while those are unknown).
function ActiveNav(p: NavProps & { waiting: number }) {
  return <NavList {...p} current={sectionOf(usePathname())} />;
}

function SectionTabs({ className }: { className?: string }) {
  const path = usePathname();
  const s = sectionOf(path);
  if (s.pages.length < 2) return null;
  // The longest address wins: "/applications/queue" is also under "/applications".
  const here = s.pages.filter((p) => under(path, p.href)).sort((a, b) => b.href.length - a.href.length)[0];
  return (
    <nav aria-label={`${s.label} pages`} className={cn("h-full items-stretch gap-5 overflow-x-auto [scrollbar-width:none]", className)}>
      {s.pages.map((p) => {
        const on = p === here || (p.href === "/pipeline" && under(path, "/outreach"));
        return (
          <Link
            key={p.href}
            href={p.href}
            aria-current={on ? "page" : undefined}
            className={cn(
              "relative flex items-center text-[13px] whitespace-nowrap transition-colors duration-100",
              on ? "font-medium text-foreground " : "text-muted-foreground hover:text-foreground",
            )}
          >
            {p.label}
            {on && <m.span aria-hidden layoutId={`tab${className}`} initial={false} className="absolute inset-x-0 bottom-0 h-0.5 rounded-full bg-signal" />}
          </Link>
        );
      })}
    </nav>
  );
}

function SectionName() {
  return <span className="display truncate text-[17px]">{sectionOf(usePathname()).label}</span>;
}

function ThemeToggle() {
  // The icon is chosen by CSS (`dark:`), so the server render and the first client render match.
  const { resolvedTheme, setTheme } = useTheme();
  return (
    <Button variant="ghost" size="icon" aria-label="Switch light or dark theme" onClick={(e) => switchTheme(resolvedTheme === "light" ? "dark" : "light", setTheme, e.currentTarget)}>
      <Sun className="hidden dark:block" />
      <Moon className="dark:hidden" />
    </Button>
  );
}

// The mark: a low sun and the horizon.
function Mark() {
  return (
    <svg aria-hidden viewBox="0 0 20 20" className="size-5 shrink-0">
      <path d="M4 13a6 6 0 0 1 12 0z" className="fill-signal" /><rect x="1" y="14.5" width="18" height="1.5" rx=".75" className="fill-foreground/80" /><rect x="5" y="17.5" width="10" height="1.5" rx=".75" className="fill-foreground/35" />
    </svg>
  );
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const [searching, setSearching] = useState(false);
  const [small, toggle] = useCollapsed();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (e.key !== "[" || e.ctrlKey || e.metaKey || e.altKey || el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) return;
      toggle();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  return (
    <div className="flex min-h-screen">
      <div aria-hidden className="atmosphere" />
      {/* First stop for keyboard users: jump past the sidebar to the page itself. */}
      <a
        href="#content"
        className="sr-only rounded-md bg-popover px-3 py-2 text-[13px] font-medium shadow-float focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50"
      >
        Skip to content
      </a>
      <SearchDialog pages={PAGES} open={searching} setOpen={setSearching} />
      <aside className={cn("sticky top-0 hidden h-dvh shrink-0 z-20 flex-col pb-3 transition-[width] duration-200 ease-out lg:flex", small ? "w-[3.75rem] px-3" : "w-60 px-3")}>
        <div className={cn("mb-3 flex h-14 shrink-0 items-center", small ? "justify-center" : "justify-between pl-2.5")}>
          {!small && (
            <Link href="/" className="flex min-w-0 items-center gap-2.5">
              <Mark />
              <span className="display truncate text-[17px]">Internship Agent</span>
            </Link>
          )}
          <Button variant="ghost" size="icon-sm" className="text-muted-foreground" aria-expanded={!small} aria-label={small ? "Expand sidebar" : "Collapse sidebar"} title={`${small ? "Expand" : "Collapse"} sidebar  [`} onClick={toggle}>
            <PanelLeft />
          </Button>
        </div>
        <Nav small={small} />
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 bg-ground/55 backdrop-blur-xl backdrop-saturate-150">
          <div className="flex h-14 items-center gap-1 px-2 sm:px-4 lg:px-10">
            <Sheet open={open} onOpenChange={setOpen}>
              <SheetTrigger asChild>
                <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Open menu">
                  <Menu />
                </Button>
              </SheetTrigger>
              <SheetContent side="left" className="w-72 bg-ground px-3 py-0 pb-3">
                <SheetHeader className="h-12 justify-center p-0 pl-2.5">
                  <SheetTitle className="flex items-center gap-2.5 text-left">
                    <Mark /> <span className="display text-[13px]">Internship Agent</span>
                  </SheetTitle>
                </SheetHeader>
                <Nav onNavigate={() => setOpen(false)} />
              </SheetContent>
            </Sheet>
            <div className="flex h-full min-w-0 flex-1 items-center gap-6">
              <Suspense>
                <SectionName />
                <SectionTabs className="hidden md:flex" />
              </Suspense>
            </div>
            <SearchTrigger className="hidden w-60 md:flex" onOpen={() => setSearching(true)} />
            <SearchTrigger compact className="md:hidden" onOpen={() => setSearching(true)} />
            <Notifications />
            <ThemeToggle />
          </div>
          <Suspense>
            <SectionTabs className="flex h-10 px-4 md:hidden" />
          </Suspense>
        </header>
        <div id="content" tabIndex={-1} className="flex min-w-0 flex-1 flex-col outline-none">
          {children}
        </div>
      </div>
    </div>
  );
}
