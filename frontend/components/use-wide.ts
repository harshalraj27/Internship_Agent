"use client";
// True from 1280px: wide enough for a list with a reading pane beside it.
import { useSyncExternalStore } from "react";

const WIDE = "(min-width: 1280px)";
export function useWide() {
  return useSyncExternalStore(
    (cb) => {
      const m = window.matchMedia(WIDE);
      m.addEventListener("change", cb);
      return () => m.removeEventListener("change", cb);
    },
    () => window.matchMedia(WIDE).matches,
    () => false,
  );
}
