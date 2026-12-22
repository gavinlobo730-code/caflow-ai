import assert from "node:assert/strict";
import { test } from "node:test";
import { cessBearingCodes, cessNoticeOf, cessQuestion } from "./cessInForce.ts";

test("only a line with a cess figure is asked about, and a line with no code is still asked about", () => {
  assert.deepEqual(cessBearingCodes([
    { hsn_sac: "8703", cessPercent: "22" },
    { hsn_sac: "2701", cessPerUnit: "400" },
    { hsn_sac: "9983" },
    { hsn_sac: "6109", cessPercent: "0", cessPerUnit: "0.00" },
    { hsn_sac: null, cessPercent: "0.5" },
  ]), ["8703", "2701", ""]);
});

test("nothing is asked without a cess-bearing line or before the date is whole", () => {
  assert.equal(cessQuestion("2026-03-05", [], "sale"), null);
  assert.equal(cessQuestion("2026-03", ["8703"], "sale"), null);
  assert.equal(cessQuestion("", ["8703"], "sale"), null);
});

test("the question names the date, the side and each code once, a blank one included", () => {
  const q = new URLSearchParams(cessQuestion("2026-03-05", ["8703", "8703", ""], "purchase") ?? "");
  assert.equal(q.get("on"), "2026-03-05");
  assert.equal(q.get("side"), "purchase");
  assert.deepEqual(q.getAll("hsn"), ["8703", ""]);
});

test("an answer with no sentence, or of another shape, says nothing", () => {
  assert.equal(cessNoticeOf({ notice: "Compensation cess is Nil." }), "Compensation cess is Nil.");
  for (const other of [{ notice: null }, { notice: " " }, {}, [], null, "x", 3]) assert.equal(cessNoticeOf(other), null);
});
