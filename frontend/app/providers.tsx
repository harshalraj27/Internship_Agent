"use client";

// TanStack Query: caches API reads per key and refetches them after a mutation
// invalidates the key, so the Profile page never shows stale claim states.
// next-themes: dark first; `?theme=light|dark` in the URL sets it (used by scripts/shots.sh).
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider, useTheme } from "next-themes";
import { useEffect, useState } from "react";

import { Toaster } from "@/components/ui/sonner";
import { MotionRoot } from "@/components/motion";
import { TooltipProvider } from "@/components/ui/tooltip";

function ThemeFromUrl() {
  const { setTheme } = useTheme();
  useEffect(() => {
    const t = new URLSearchParams(window.location.search).get("theme");
    if (t === "light" || t === "dark") setTheme(t);
  }, [setTheme]);
  return null;
}

export default function Providers({ children }: { children: React.ReactNode }) {
  const [client] = useState(
    () => new QueryClient({ defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } } }),
  );
  return (
    <ThemeProvider attribute="class" defaultTheme="dark" enableSystem disableTransitionOnChange>
      <ThemeFromUrl />
      <QueryClientProvider client={client}>
        <TooltipProvider delayDuration={200}>
          <MotionRoot>{children}</MotionRoot>
          <Toaster position="bottom-right" richColors closeButton />
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
}
