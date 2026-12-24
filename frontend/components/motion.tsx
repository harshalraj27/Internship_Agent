"use client";
// Motion rules for the whole app. One curve. 140ms for state, 240ms for things that move, and
// entrances only on a page's first paint (CSS .rise in globals.css, so nothing waits for script).
// Motion's features load after the page is usable; until then its elements are simply still.
import { LazyMotion, MotionConfig, animate, useReducedMotion } from "motion/react";
import { useEffect, useRef } from "react";

export const EASE = [0.2, 0.7, 0.2, 1] as const;
const features = () => import("motion/react").then((x) => x.domMax);

export function MotionRoot({ children }: { children: React.ReactNode }) {
  return (
    <LazyMotion features={features} strict>
      <MotionConfig reducedMotion="user" transition={{ duration: 0.24, ease: EASE }}>{children}</MotionConfig>
    </LazyMotion>
  );
}

// Counts from the last shown value to the new one. The real number is in the markup from the start,
// for screen readers and for anyone with reduced motion.
export function CountUp({ n }: { n: number }) {
  const ref = useRef<HTMLSpanElement>(null);
  const from = useRef(0);
  const still = useReducedMotion();
  useEffect(() => {
    const el = ref.current;
    if (!el || still || from.current === n) return;
    const c = animate(from.current, n, { duration: 0.6, ease: EASE, onUpdate: (v) => { el.textContent = String(Math.round(v)); } });
    from.current = n;
    return () => { c.stop(); el.textContent = String(n); };
  }, [n, still]);
  return <><span className="sr-only">{n}</span><span aria-hidden ref={ref}>{n}</span></>;
}

// The new theme spreads from the button that was pressed. Browsers without view transitions just switch.
export function switchTheme(next: "light" | "dark", set: (t: string) => void, from?: Element | null) {
  const apply = () => {
    document.documentElement.classList.toggle("dark", next === "dark");
    document.documentElement.classList.toggle("light", next === "light");
    set(next);
  };
  if (!document.startViewTransition || matchMedia("(prefers-reduced-motion: reduce)").matches) return apply();
  const b = from?.getBoundingClientRect();
  const root = document.documentElement;
  root.style.setProperty("--vx", `${b ? b.x + b.width / 2 : innerWidth / 2}px`);
  root.style.setProperty("--vy", `${b ? b.y + b.height / 2 : 0}px`);
  root.dataset.theming = "";
  document.startViewTransition(apply).finished.finally(() => delete root.dataset.theming);
}
