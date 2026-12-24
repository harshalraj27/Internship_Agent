// Deadlines as the posting words them. The backend does not extract them, so this looks for a
// sentence that states one and quotes it. A date is read only when day, month and year are all given.
export type Deadline = { quote: string; date: string | null };

const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
const M = "(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\\.?";
const STATES = new RegExp(
  "\\b(?:application|submission)s? deadline\\b|\\bdeadline (?:to apply|for (?:applications?|applying))\\b|\\bapplications? (?:will )?(?:close|are due|must be (?:submitted|received) by)\\b" +
    `|\\bapply (?:by|before) (?:\\w+ ){0,2}(?:\\d|${M})|\\brolling basis\\b`, "i");

function dateIn(s: string): string | null {
  const iso = /\b(20\d\d)-(\d\d)-(\d\d)\b/.exec(s);
  if (iso) return iso[0];
  const dmy = new RegExp(`\\b(\\d{1,2})(?:st|nd|rd|th)?(?: of)? ${M},? (20\\d\\d)\\b`, "i").exec(s);
  const mdy = new RegExp(`\\b${M} (\\d{1,2})(?:st|nd|rd|th)?,? (20\\d\\d)\\b`, "i").exec(s);
  const [d, m, y] = dmy ? [dmy[1], dmy[2], dmy[3]] : mdy ? [mdy[2], mdy[1], mdy[3]] : [];
  if (!d || !m || !y || Number(d) > 31) return null;
  return `${y}-${String(MONTHS.indexOf(m.slice(0, 3).toLowerCase()) + 1).padStart(2, "0")}-${d.padStart(2, "0")}`;
}

export function findDeadline(text: string): Deadline | null {
  const hits = text.split(/\n|(?<=[.!?])\s+(?=[A-Z])/).map((s) => s.replace(/^[-•*\s]+/, "").trim()).filter((s) => STATES.test(s));
  const best = hits.find((s) => dateIn(s)) ?? hits[0];
  return best ? { quote: best.slice(0, 240), date: dateIn(best) } : null;
}

// Whole days from today (local) to a date: 0 is today, negative has passed.
export function daysTo(date: string, now: number): number {
  const t = new Date(now);
  return Math.round((new Date(`${date}T00:00:00`).getTime() - new Date(t.getFullYear(), t.getMonth(), t.getDate()).getTime()) / 86_400_000);
}
