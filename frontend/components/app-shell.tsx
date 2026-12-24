"use client";
// The frame around every page: a grouped sidebar (desktop), a sheet menu (mobile), the theme
// toggle. Nav groups follow the owner's plan: Today · Outreach · Find · Contacts · Profile.
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";
import { Suspense, useState } from "react";
import {
  Activity,
  Building2,
  CalendarCheck,
  CalendarRange,
  ChartColumn,
  ClipboardCheck,
  Compass,
  Map as MapIcon,
  Menu,
  Moon,
  Search,
  Send,
  Star,
  Sun,
  UserRound,
  Users,
  type LucideIcon,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { cn } from "@/lib/utils";
import { SearchDialog, SearchTrigger } from "@/components/search";
import { StatusDots } from "@/components/status-dots";

type Item = { href: string; label: string; icon: LucideIcon };
const GROUPS: { title?: string; items: Item[] }[] = [
  {
    items: [
      { href: "/", label: "Today", icon: CalendarCheck },
      { href: "/applications", label: "Applications", icon: ClipboardCheck },
      { href: "/pipeline", label: "Outreach", icon: Send },
      { href: "/results", label: "Results", icon: ChartColumn },
      { href: "/wrapped", label: "Wrapped", icon: CalendarRange },
    ],
  },
  {
    title: "Find",
    items: [
      { href: "/map", label: "Map", icon: MapIcon },
      { href: "/discover", label: "Discover", icon: Compass },
      { href: "/opportunities", label: "Opportunities", icon: Search },
      { href: "/shortlist", label: "Shortlist", icon: Star },
      { href: "/x", label: "Add from X", icon: Building2 },
    ],
  },
  {
    title: "People",
    items: [
      { href: "/contacts", label: "Contacts", icon: Users },
      { href: "/profile", label: "Profile", icon: UserRound },
    ],
  },
];

const PAGES: Item[] = [...GROUPS.flatMap((g) => g.items), { href: "/health", label: "Health", icon: Activity }];

function active(path: string, href: string) {
  if (href === "/") return path === "/";
  if (href === "/pipeline") return path.startsWith("/pipeline") || path.startsWith("/outreach");
  return path.startsWith(href);
}

type LinkProps = { it: Item; onNavigate?: () => void };

function NavLinkView({ it, onNavigate, on }: LinkProps & { on: boolean }) {
  return (
    <Link
      href={it.href}
      onClick={onNavigate}
      className={cn(
        "flex h-8 items-center gap-2.5 rounded-md px-2.5 transition-colors",
        on
          ? "bg-sidebar-accent font-medium text-sidebar-accent-foreground"
          : "text-sidebar-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-accent-foreground",
      )}
    >
      <it.icon aria-hidden className={cn("size-4", on ? "text-primary" : "text-muted-foreground")} />
      {it.label}
    </Link>
  );
}

// Only this leaf reads the path; it sits in <Suspense> so pages with dynamic params still
// prerender their shell (Next 16: usePathname suspends while those are unknown).
function ActiveNavLink(p: LinkProps) {
  return <NavLinkView {...p} on={active(usePathname(), p.it.href)} />;
}

function Nav({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <nav className="flex flex-1 flex-col gap-6 text-[13px]">
      {GROUPS.map((g, i) => (
        <div key={i} className="space-y-0.5">
          {g.title && (
            <div className="px-2.5 pb-1.5 text-xs font-medium text-muted-foreground">
              {g.title}
            </div>
          )}
          {g.items.map((it) => (
            <Suspense key={it.href} fallback={<NavLinkView it={it} onNavigate={onNavigate} on={false} />}>
              <ActiveNavLink it={it} onNavigate={onNavigate} />
            </Suspense>
          ))}
        </div>
      ))}
      <div className="mt-auto space-y-2 border-t pt-3">
        <StatusDots />
        <Link
          href="/health"
          onClick={onNavigate}
          className="flex h-8 items-center gap-2.5 rounded-md px-2.5 text-muted-foreground hover:text-foreground"
        >
          <Activity aria-hidden className="size-4" /> Health
        </Link>
      </div>
    </nav>
  );
}

function ThemeToggle() {
  // The icon is chosen by CSS (`dark:`), so the server render and the first client render match.
  const { resolvedTheme, setTheme } = useTheme();
  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label="Switch light or dark theme"
      onClick={() => setTheme(resolvedTheme === "light" ? "dark" : "light")}
    >
      <Sun className="hidden size-4 dark:block" />
      <Moon className="size-4 dark:hidden" />
    </Button>
  );
}

function Brand() {
  return (
    <Link href="/" className="flex min-w-0 items-center gap-2.5 px-1.5 text-sm font-semibold tracking-tight">
      <span
        aria-hidden
        className="grid size-6 shrink-0 place-items-center rounded-md bg-primary text-[11px] font-bold text-primary-foreground shadow-sm"
      >
        IA
      </span>
      <span className="truncate">Internship Agent</span>
    </Link>
  );
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  const [searching, setSearching] = useState(false);
  return (
    <div className="flex min-h-screen">
      {/* First stop for keyboard users: jump past the sidebar to the page itself. */}
      <a
        href="#content"
        className="sr-only rounded-md border bg-card px-3 py-2 text-sm font-medium shadow-panel focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50"
      >
        Skip to content
      </a>
      <SearchDialog pages={PAGES} open={searching} setOpen={setSearching} />
      <aside className="sticky top-0 hidden h-screen w-56 shrink-0 flex-col gap-4 border-r bg-sidebar px-3 pt-4 pb-3 lg:flex">
        <div className="flex items-center justify-between">
          <Brand />
          <ThemeToggle />
        </div>
        <SearchTrigger onOpen={() => setSearching(true)} />
        <Nav />
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-12 items-center justify-between border-b bg-background/90 px-2 backdrop-blur lg:hidden">
          <Sheet open={open} onOpenChange={setOpen}>
            <SheetTrigger asChild>
              <Button variant="ghost" size="icon" aria-label="Open menu">
                <Menu className="size-5" />
              </Button>
            </SheetTrigger>
            <SheetContent side="left" className="w-64 bg-sidebar p-4">
              <SheetHeader className="p-0 pb-4">
                <SheetTitle className="text-left">
                  <Brand />
                </SheetTitle>
              </SheetHeader>
              <Nav onNavigate={() => setOpen(false)} />
            </SheetContent>
          </Sheet>
          <span className="text-sm font-semibold tracking-tight">Internship Agent</span>
          <div className="flex items-center gap-1">
            <SearchTrigger compact onOpen={() => setSearching(true)} />
            <ThemeToggle />
          </div>
        </header>
        <div id="content" tabIndex={-1} className="flex min-w-0 flex-1 flex-col outline-none">
          {children}
        </div>
      </div>
    </div>
  );
}
