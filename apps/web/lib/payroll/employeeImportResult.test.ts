import test from "node:test";
import assert from "node:assert/strict";
import { employeeImportResult } from "./employeeImportResult.ts";

test("a re-import says how many it updated, and the server's notices reach the dialog word for word", () => {
  const r = employeeImportResult({ created: 2, updated: 3, notices: ["Row 1: look again"] });
  assert.deepEqual([r.imported, r.skipped, r.errors, r.notes], [2, 3, [], ["Row 1: look again"]]);
  assert.match(r.skippedDetail![0], /^3 existing employee/);
});

test("nothing updated and nothing said is nothing shown", () => {
  const r = employeeImportResult({ created: 1 });
  assert.deepEqual([r.imported, r.skipped, r.skippedDetail, r.notes], [1, 0, undefined, []]);
  assert.equal(employeeImportResult(undefined).imported, 0);
});
