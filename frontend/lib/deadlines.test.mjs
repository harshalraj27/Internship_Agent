import assert from "node:assert/strict";
import { test } from "node:test";
import { daysTo, findDeadline } from "./deadlines.ts";

test("a stated deadline is quoted, with its date only when it is complete", () => {
  assert.deepEqual(findDeadline("Great team.\n- Application deadline: 31 December 2026.\nApply."), { quote: "Application deadline: 31 December 2026.", date: "2026-12-31" });
  assert.equal(findDeadline("Applications close January 5th, 2027. Good luck.").date, "2027-01-05");
  assert.equal(findDeadline("Please apply by March 3.").date, null);
  assert.equal(findDeadline("We hire interns on a rolling basis until all roles are filled.").date, null);
});
test("ordinary uses of the word are not deadlines", () => {
  for (const s of ["You work well under tight deadlines.", "Apply by visiting our careers page.", "You will ship applications before a deadline-driven launch"]) assert.equal(findDeadline(s), null, s);
});
test("days are counted on the local calendar", () => {
  const now = new Date(2026, 11, 23, 23, 50).getTime();
  assert.equal(daysTo("2026-12-31", now), 8);
  assert.equal(daysTo("2026-12-23", now), 0);
});
