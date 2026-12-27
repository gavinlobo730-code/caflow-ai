import test from "node:test";
import assert from "node:assert/strict";
import { readMyWeek, readTeamWeek, weekFrom } from "./timesheets.ts";

const DAYS = [21, 22, 23, 24, 25, 26, 27].map((d) => ({ day: `2026-12-${d}`, minutes: d === 22 ? 60 : 0, billable_minutes: 0 }));
const WEEK = { week_start: "2026-12-21", week_end: "2026-12-27", status: "returned", status_words: "Sent back", note: "Tuesday was leave", decided_by_name: "Meera",
  minutes: 60, billable_minutes: 0, entries: 1, running: 0, days: DAYS, can_submit: true, why_not: null, can_take_back: false };

test("the member's week is read as the server answers it", () => {
  const week = readMyWeek(WEEK);
  assert.equal(week?.statusWords, "Sent back");
  assert.equal(week?.note, "Tuesday was leave");
  assert.deepEqual([week?.minutes, week?.canSubmit, week?.canTakeBack, week?.days.length], [60, true, false, 7]);
});

test("an answer that is not a week is not drawn as an empty one", () => {
  for (const bad of [null, {}, [], { ...WEEK, minutes: undefined }, { ...WEEK, status: "done" }, { ...WEEK, days: null }, { ...WEEK, days: [{ day: "2026-12-21" }] }]) {
    assert.equal(readMyWeek(bad), null);
  }
});

test("hours the approver may not see are unknown and never nil", () => {
  const member = { user_id: "u1", name: "Ravi", status: "submitted", status_words: "Waiting for approval", minutes: null, billable_minutes: null, can_approve: false, can_send_back: false, why_not: "not assigned" };
  const team = readTeamWeek({ week_start: "2026-12-21", week_end: "2026-12-27", members: [member], waiting: [{ week_start: "2026-12-14", count: 2 }, { week_start: "x", count: 0 }], waiting_more: false });
  assert.equal(team?.members[0].minutes, null);
  assert.equal(team?.members[0].whyNot, "not assigned");
  assert.deepEqual(team?.waiting, [{ weekStart: "2026-12-14", count: 2 }]);
  assert.equal(readTeamWeek({ week_start: "2026-12-21", week_end: "2026-12-27", members: [{ user_id: "u1" }] }), null, "a member who cannot be read is not left out");
});

test("the week before and the week after are seven days away, over a month and a year end", () => {
  assert.equal(weekFrom("2026-12-28", 1), "2027-01-04");
  assert.equal(weekFrom("2027-03-01", -1), "2027-02-22");
});
