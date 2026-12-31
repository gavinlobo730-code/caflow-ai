import { test } from "node:test";
import assert from "node:assert/strict";
import { monthsOfTheRegistration, monthToOpenOn } from "./gstr5Months.ts";

test("the months are the registration's own, newest first", () => {
  assert.deepEqual(monthsOfTheRegistration("2026-12-31", "2026-10-20", null), ["122026", "112026", "102026"]);
  assert.deepEqual(monthsOfTheRegistration("2027-02-03", "2026-11-05", "2027-01-15"), ["012027", "122026", "112026"]);
});

test("with no day recorded every month that can be opened is there", () => {
  assert.equal(monthsOfTheRegistration("2026-12-31", null, null)[0], "122026");
  assert.ok(monthsOfTheRegistration("2026-12-31", null, null).length > 12);
});

test("it opens on the month that has just ended, or on the running one where there is no other", () => {
  assert.equal(monthToOpenOn(["122026", "112026"], "2026-12-31"), "112026");
  assert.equal(monthToOpenOn(["122026"], "2026-12-31"), "122026");
  assert.equal(monthToOpenOn(["112026", "102026"], "2026-12-31"), "112026");
  assert.equal(monthToOpenOn([], "2026-12-31"), "122026");
});
