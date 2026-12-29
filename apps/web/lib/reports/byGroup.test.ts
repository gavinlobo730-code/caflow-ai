// Run with: node --experimental-strip-types --test lib/reports/byGroup.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { everyGroup, groupRowsForAFile, rowsDrawn, type GroupRow } from "./byGroup.ts";

const row = (r: "group" | "account", id: string, depth: number, under: string | null, d = 0): GroupRow => ({ row: r, id, code: id, name: id, kind: "Asset", depth, under, figures: { d } });
const ROWS = [row("group", "top", 0, null, 2600), row("group", "bank", 1, "top", 1100), row("account", "hdfc", 2, "bank", 1100), row("account", "cash", 1, "top", 1500), row("account", "loose", 0, null, -5)];
const drawn = (...open: string[]) => rowsDrawn(ROWS, new Set(open)).map((r) => r.id);

test("a row is drawn when every group above it is open, and one at the top always is", () => {
  assert.deepEqual(drawn(), ["top", "loose"]);
  assert.deepEqual(drawn("top"), ["top", "bank", "cash", "loose"]);
  assert.deepEqual(drawn("bank"), ["top", "loose"], "a group open inside a closed one stays out of sight");
  assert.deepEqual(rowsDrawn(ROWS, everyGroup(ROWS)).length, ROWS.length);
});

test("the file has every row, set in by its depth, in plain rupees", () => {
  const file = groupRowsForAFile(ROWS, ["d", "none"]);
  assert.deepEqual(file[2], { what: "Account", code: "hdfc", name: "        hdfc", d: "11.00", none: "0.00" });
  assert.equal(file[4].d, "-0.05");
});
