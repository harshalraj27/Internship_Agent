"use client";
// Reads the posting of every open role once and keeps the ones that state a deadline. The details
// land in the cache the reading pane uses, so opening a role afterwards is instant.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { getOpportunity, type OpportunityRow } from "@/lib/api";
import { findDeadline, type Deadline } from "@/lib/deadlines";
import { ruledOut } from "@/lib/stages";

const HOUR = 3_600_000;
const KEY = "ia.deadlines";
// Last visit's answer, shown while the postings are read again, so the briefing does not grow a line.
function remembered(): Map<number, Deadline> | undefined {
  try {
    return new Map(JSON.parse(localStorage.getItem(KEY) ?? "[]") as [number, Deadline][]);
  } catch {
    return undefined;
  }
}

export function useDeadlines(rows: OpportunityRow[] | undefined): Map<number, Deadline> | undefined {
  const qc = useQueryClient();
  const ids = (rows ?? []).filter((o) => o.status !== "CLOSED" && o.status !== "SKIPPED" && !ruledOut(o)).map((o) => o.id).sort((a, b) => a - b);
  return useQuery({
    queryKey: ["deadlines", ids.join()],
    enabled: ids.length > 0,
    staleTime: HOUR,
    placeholderData: remembered,
    queryFn: async () => {
      const found = new Map<number, Deadline>();
      const todo = [...ids];
      const work = async () => {
        for (let id = todo.shift(); id !== undefined; id = todo.shift()) {
          const key = id;
          // One posting that cannot be read must not hide the others.
          const o = await qc.fetchQuery({ queryKey: ["opportunity", String(key)], queryFn: () => getOpportunity(key), staleTime: HOUR }).catch(() => null);
          const d = o && findDeadline(o.jd_text);
          if (d) found.set(key, d);
        }
      };
      await Promise.all([work(), work(), work(), work()]);
      try {
        localStorage.setItem(KEY, JSON.stringify([...found]));
      } catch {}
      return found;
    },
  }).data;
}
