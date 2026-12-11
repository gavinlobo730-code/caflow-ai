import test from "node:test";
import assert from "node:assert/strict";
import { addMyReport, myReportHref, myReportsKey, nameProblem, readMyReports, removeMyReport, shapeQuery, MY_REPORT_NAME_MAX } from "./myReports.ts";

test("a person's saved reports are kept under their own key", () => {
  assert.equal(myReportsKey("u1"), "practicesync.myReports.u1");
  assert.notEqual(myReportsKey("u1"), myReportsKey("u2"));
  assert.equal(myReportsKey(null), "practicesync.myReports.signed-out");
});

test("what the browser holds is read as saved reports only, and a year is never kept", () => {
  const raw = JSON.stringify([
    { id: "a", name: " Sales by customer ", report: "sales-register", query: "group=party&fy=2025-26&report=x" },
    { id: "a", name: "duplicate id", report: "sales-register", query: "" },
    { id: "b", name: "", report: "sales-register", query: "" },
    { id: "c", name: "no report", report: "", query: "" },
    { id: 4, name: "id not text", report: "pl", query: "" },
    "not an object",
  ]);
  assert.deepEqual(readMyReports(raw), [{ id: "a", name: "Sales by customer", report: "sales-register", query: "group=party" }]);
  assert.deepEqual(readMyReports("not json"), []);
  assert.deepEqual(readMyReports(JSON.stringify({ id: "a" })), []);
  assert.deepEqual(readMyReports(null), []);
});

test("the shape is the address less the report, the year and the old view name", () => {
  assert.equal(shapeQuery(new URLSearchParams("report=sales-register&fy=2026-27&group=party&cols=total,igst&compare=previous")),
    "group=party&cols=total%2Cigst&compare=previous");
});

test("a name must be given, short, and not repeat one of the same report's", () => {
  const list = [{ id: "a", name: "By customer", report: "sales-register", query: "" }];
  assert.equal(nameProblem("  ", list, "sales-register"), "Give it a name.");
  assert.match(nameProblem("x".repeat(MY_REPORT_NAME_MAX + 1), list, "sales-register") ?? "", /characters or fewer/);
  assert.match(nameProblem("by CUSTOMER", list, "sales-register") ?? "", /already has that name/);
  assert.equal(nameProblem("By customer", list, "purchase-register"), null);
});

test("saving, replacing and removing, and the address a saved report opens", () => {
  let list = addMyReport([], { id: "a", name: " One ", report: "pl", query: "" });
  list = addMyReport(list, { id: "a", name: "One again", report: "pl", query: "" });
  assert.deepEqual(list.map((r) => r.name), ["One again"]);
  list = removeMyReport(list, "a");
  assert.deepEqual(list, []);
  assert.equal(myReportHref("c1", { report: "sales-register", query: "group=party" }), "/clients/c1/reports?group=party&report=sales-register");
});
