// Run with `npm test` (Node's own runner; Node strips the types).
import assert from "node:assert/strict";
import test from "node:test";
import { applicationStage, buildPipeline, byMatch, outreachStage } from "./stages.ts";

const mail = (id, x = {}) => ({ id, kind: "speculative", status: "SENT", parent_id: null, opportunity_id: null, company_id: "c", company_name: "C",
  role_title: null, reply_outcome: null, sent_at: "2026-12-01T00:00:00", replied_at: null, updated_at: "2026-12-01T00:00:00", ...x });
const role = (id, x = {}) => ({ id, title: "Intern", status: "NEW", company_id: "c", company_name: "C", verdict: "UNCERTAIN", score: 50,
  is_research: false, first_seen_at: "2026-12-01T00:00:00", ...x });

const app = (id, job, status) => ({ id, opportunity_id: job, status, title: "Intern", company: "C", location: "", score: 50, urgency_note: "", portal: "", to_answer: 0,
  updated_at: "2026-12-02T00:00:00" });

test("a follow-up joins its first email, and its reply moves the whole thread", () => {
  const waiting = buildPipeline([], [mail(1), mail(2, { kind: "followup", parent_id: 1 })], [], []);
  assert.equal(waiting.length, 1);
  assert.deepEqual([waiting[0].stage, waiting[0].note], ["contacted", "No reply after 1 follow-up"]);
  const replied = buildPipeline([], [mail(1), mail(2, { kind: "followup", parent_id: 1, status: "REPLIED", reply_outcome: "call" })], [], []);
  assert.deepEqual([replied.length, replied[0].stage], [1, "interview"]);
});

test("a job with outreach appears once, in the outreach stage; a cancelled email leaves the job alone", () => {
  const one = buildPipeline([role(7, { status: "SHORTLISTED" })], [mail(1, { opportunity_id: 7, status: "DRAFTED" })], [], []);
  assert.deepEqual(one.map((i) => i.stage), ["preparing"]);
  const two = buildPipeline([role(7, { status: "SHORTLISTED" })], [mail(1, { opportunity_id: 7, status: "CANCELLED" })], [], []);
  assert.deepEqual(two.map((i) => i.stage).sort(), ["closed", "shortlisted"]);
});

test("every outreach status has a stage, and an unsure send is never shown as closed", () => {
  for (const s of ["QUEUED", "AWAITING_AI", "READY", "DRAFTED", "APPROVED", "NEEDS_HUMAN_EDIT"]) assert.equal(outreachStage(s, null).stage, "preparing");
  for (const s of ["SENDING", "NEEDS_MANUAL_CHECK", "SENT"]) assert.equal(outreachStage(s, null).stage, "contacted");
  assert.equal(outreachStage("REPLIED", "not_now").stage, "closed");
});

test("an ineligible role never outranks one you can take", () => {
  assert.deepEqual([role(1, { verdict: "INELIGIBLE", score: 100 }), role(2, { score: 60 }), role(3, { score: 90 })].sort(byMatch).map((o) => o.id), [3, 2, 1]);
});

test("every application status has a stage", () => {
  const stages = Object.fromEntries(["PREPARING", "READY", "APPROVED", "SUBMITTED", "INTERVIEW", "OFFER", "REJECTED", "WITHDRAWN", "SKIPPED", "EXPIRED"].map((s) => [s, applicationStage(s).stage]));
  assert.deepEqual(stages, { PREPARING: "preparing", READY: "preparing", APPROVED: "preparing", SUBMITTED: "contacted", INTERVIEW: "interview", OFFER: "interview",
    REJECTED: "closed", WITHDRAWN: "closed", SKIPPED: "closed", EXPIRED: "closed" });
});

test("a job with an application shows once, and a skipped application leaves the job alone", () => {
  const jobs = [role(7, { status: "SHORTLISTED" })];
  const only = buildPipeline(jobs, [], [], [app(3, 7, "READY")]);
  assert.deepEqual(only.map((i) => [i.stage, i.href]), [["preparing", "/applications/3"]]);
  assert.deepEqual(buildPipeline(jobs, [], [], [app(3, 7, "SKIPPED")]).map((i) => i.stage), ["shortlisted"]);
  // The list of roles can be filtered: the application must still be there.
  assert.deepEqual(buildPipeline([], [], [], [app(3, 7, "SUBMITTED")]).map((i) => [i.stage, i.company]), [["contacted", "C"]]);
});

test("a job with an email and an application shows once, at the one that says more", () => {
  const both = (m, a) => buildPipeline([role(7)], [mail(1, { opportunity_id: 7, ...m })], [], [app(3, 7, a)]).map((i) => [i.stage, i.href]);
  assert.deepEqual(both({}, "READY"), [["contacted", "/outreach/1"]]);
  assert.deepEqual(both({}, "INTERVIEW"), [["interview", "/applications/3"]]);
  assert.deepEqual(both({}, "REJECTED"), [["closed", "/applications/3"]]);
  assert.deepEqual(both({ status: "BOUNCED" }, "READY"), [["preparing", "/applications/3"]]);
  assert.deepEqual(both({ status: "REPLIED", reply_outcome: "call" }, "REJECTED"), [["interview", "/outreach/1"]]);
  assert.deepEqual(both({ status: "CANCELLED" }, "READY").sort(), [["closed", "/outreach/1"], ["preparing", "/applications/3"]]);
});
