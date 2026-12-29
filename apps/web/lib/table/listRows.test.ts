/** Search and order for a table that draws its own rows (POST-A-157). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { listRows, nextSort, type ListValues } from "./listRows.ts";

interface Row { client: string | null; fee: number; due: string | null }
const ROWS: Row[] = [
  { client: "Zenith Textiles", fee: 1_000_00, due: "2026-10-05" }, { client: "acme Traders Pvt Ltd", fee: 25_000_00, due: null },
  { client: null, fee: 5_000_00, due: "2026-04-30" }, { client: "Bharat Steel", fee: 200_00, due: "2026-12-31" },
];
const V: ListValues<Row> = { client: (r) => r.client, fee: (r) => r.fee, due: (r) => r.due };
const names = (rows: Row[]) => rows.map((r) => r.client);

test("nothing typed and nothing asked is the list as it came, and the list given is never changed", () => {
  const kept = [...ROWS];
  assert.deepEqual(listRows(ROWS, V, "  ", null), ROWS);
  listRows(ROWS, V, "", { key: "fee", dir: "asc" });
  assert.deepEqual(ROWS, kept);
});

test("a row is found by every word typed, in any order and whatever the capitals, and by a day as it is typed or as the screen shows it", () => {
  assert.deepEqual(names(listRows(ROWS, V, "TRADERS acme", null)), ["acme Traders Pvt Ltd"]);
  assert.deepEqual(names(listRows(ROWS, V, "acme steel", null)), []);
  assert.deepEqual(names(listRows(ROWS, V, "05/10/2026", null)), ["Zenith Textiles"]);
  assert.deepEqual(names(listRows(ROWS, V, "31 dec", null)), ["Bharat Steel"]);
});

test("a sum is not found by its paise, which no screen shows", () => {
  assert.deepEqual(listRows(ROWS, V, "2500000", null), []);
});

test("a sum is ordered as a sum, a name without its capitals, a day as a day, and a blank is last both ways", () => {
  assert.deepEqual(listRows(ROWS, V, "", { key: "fee", dir: "asc" }).map((r) => r.fee), [200_00, 1_000_00, 5_000_00, 25_000_00]);
  assert.deepEqual(names(listRows(ROWS, V, "", { key: "client", dir: "asc" })), ["acme Traders Pvt Ltd", "Bharat Steel", "Zenith Textiles", null]);
  assert.deepEqual(names(listRows(ROWS, V, "", { key: "client", dir: "desc" })), ["Zenith Textiles", "Bharat Steel", "acme Traders Pvt Ltd", null]);
  assert.deepEqual(listRows(ROWS, V, "", { key: "due", dir: "desc" }).map((r) => r.due), ["2026-12-31", "2026-10-05", "2026-04-30", null]);
});

test("a heading pressed again turns the order round, and another heading starts from the small end", () => {
  assert.deepEqual(nextSort(null, "fee"), { key: "fee", dir: "asc" });
  assert.deepEqual(nextSort({ key: "fee", dir: "asc" }, "fee"), { key: "fee", dir: "desc" });
  assert.deepEqual(nextSort({ key: "fee", dir: "desc" }, "client"), { key: "client", dir: "asc" });
});
