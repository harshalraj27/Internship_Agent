// How a job is worded in lists. Everything here is a reading of text the board published.
import { parseTs } from "@/components/ui";
import type { OpportunityRow } from "./api";

// Boards repeat places ("London, England | London, UK"). Keep each part once, in order.
export function places(location: string): string[] {
  const parts = location.split(/\s*[|;•]\s*/).map((p) => p.trim()).filter(Boolean);
  return parts.filter((p, i) => !parts.some((q, j) => j !== i && (q.length > p.length || (q === p && j < i)) && q.toLowerCase().includes(p.toLowerCase())));
}
export function shortPlace(location: string): string {
  const p = places(location);
  return p.length > 1 ? `${p[0]} +${p.length - 1}` : (p[0] ?? "Location not given");
}

// Only when the location text says so; the exact work mode comes from the extracted posting.
export function modeFromLocation(location: string): "Remote" | "Hybrid" | null {
  if (/\bhybrid\b/i.test(location)) return "Hybrid";
  return /\bremote\b/i.test(location) ? "Remote" : null;
}

export const FAMILY: Record<string, string> = {
  sde: "Software", ml: "Machine learning", data_science: "Data science", backend: "Backend", ml_systems: "ML systems", genai: "GenAI",
};
export const familyLabel = (f: string) => FAMILY[f] ?? f.replaceAll("_", " ");
export const variantLabel = (v: string) => v.split("_").map((w) => (/^(ml|sde|ai)$/i.test(w) ? w.toUpperCase() : w === "genai" ? "GenAI" : w.charAt(0).toUpperCase() + w.slice(1))).join(" / ");

export const WHERE: Record<string, string> = { INDIA: "India", REMOTE_FRIENDLY: "Remote friendly", ABROAD_ONSITE: "Abroad, on site", unknown: "Location unknown" };

const DAY = 86_400_000;
export const isFresh = (o: OpportunityRow, now: number) => o.status !== "CLOSED" && now - parseTs(o.first_seen_at).getTime() < 7 * DAY;
