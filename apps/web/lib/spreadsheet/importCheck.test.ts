import test from "node:test";
import assert from "node:assert/strict";
import { checkCounts, checkedRows, verdictsByRow } from "./importCheck.ts";

test("a server verdict is put on the rows it is about, and one nobody knows is a refusal", () => {
  assert.deepEqual(checkedRows([4, 5], "would_create", [], "on the books"), [{ row: 4, verdict: "new", says: undefined }, { row: 5, verdict: "new", says: undefined }]);
  assert.deepEqual(checkedRows([6], "already_recorded", null, "on the books"), [{ row: 6, verdict: "there", says: "on the books" }]);
  assert.deepEqual(checkedRows([7], "rejected", ["No ledger called Rnet.", "It does not balance."], ""), [{ row: 7, verdict: "refused", says: "No ledger called Rnet. It does not balance." }]);
  assert.equal(checkedRows([8], "held", undefined, "")[0].verdict, "refused");
  assert.equal(checkedRows([8], "rejected", undefined, "")[0].says, "The server would not take this row.");
});

test("a row told of twice keeps its refusal, and a row the server says nothing about is counted apart", () => {
  const by = verdictsByRow({ rows: [{ row: 1, verdict: "refused", says: "x" }, { row: 1, verdict: "new" }, { row: 2, verdict: "new" }, { row: 3, verdict: "there" }] });
  assert.equal(by.get(1)?.verdict, "refused");
  assert.deepEqual(checkCounts([1, 2, 3, 4], by), { new: 1, there: 1, refused: 1, unanswered: 1 });
});
