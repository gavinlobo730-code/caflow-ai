import test from "node:test";
import assert from "node:assert/strict";
import { applicable, describeSaved, inForce, NAME_MAX, readSavedFilters, SAVED_MAX, withoutSaved, withSaved, type SavedFilter } from "./savedFilters.ts";
import type { FilterDef } from "./types.ts";

const DEFS: FilterDef<unknown>[] = [
  { key: "status", label: "Status", type: "select", accessor: () => null, options: [{ value: "pending", label: "pending" }, { value: "filed", label: "filed" }] },
  { key: "due", label: "Due Date", type: "dateRange", accessor: () => null },
  { key: "who", label: "Assignee", type: "select", accessor: () => null, options: [{ value: "u1", label: "Asha" }] },
];
const NOW = { search: " gupta ", filters: { status: "pending", due: { from: "2026-12-01", to: "2026-12-31" }, who: "" }, sort: { key: "due", dir: "asc" as const } };

test("a saved filter keeps the search, the filters that say something and the sort, and is read back", () => {
  const got = withSaved([], "  December   work ", NOW);
  assert.ok("list" in got);
  assert.deepEqual(got.list, [{ name: "December work", search: "gupta", filters: { status: "pending", due: { from: "2026-12-01", to: "2026-12-31" } }, sort: { key: "due", dir: "asc" } }]);
  assert.deepEqual(readSavedFilters(JSON.stringify(got.list)), got.list);
  assert.equal(inForce(got.list, NOW)?.name, "December work", "an emptied box and one never touched are the same filter");
  assert.equal(inForce(got.list, { ...NOW, search: "" }), undefined);
  assert.equal(describeSaved(got.list[0], DEFS), "Status: pending · Due Date: 01 Dec 2026 to 31 Dec 2026 · Search: gupta");
});

test("a name is needed, one of the same name is replaced, nothing is saved of nothing, and the list has an end", () => {
  const one = withSaved([], "Late", NOW) as { list: SavedFilter[] };
  assert.match((withSaved([], " ", NOW) as { problem: string }).problem, /name/);
  assert.match((withSaved([], "x".repeat(NAME_MAX + 1), NOW) as { problem: string }).problem, /40 characters/);
  assert.match((withSaved([], "All", { search: "", filters: { status: "" }, sort: null }) as { problem: string }).problem, /nothing to save/);
  const again = withSaved(one.list, "late", { ...NOW, search: "" }) as { list: SavedFilter[] };
  assert.deepEqual(again.list.map((x) => [x.name, x.search]), [["late", ""]]);
  const full = Array.from({ length: SAVED_MAX }, (_, i) => ({ ...one.list[0], name: `f${i}` }));
  assert.match((withSaved(full, "one more", NOW) as { problem: string }).problem, /20 are kept/);
  assert.ok("list" in withSaved(full, "f3", NOW), "replacing one is not one more");
  assert.deepEqual(withoutSaved(one.list, "LATE"), []);
});

test("a part the list cannot show in its own boxes is left out and named, never applied unseen", () => {
  const saved: SavedFilter = { name: "Mine", search: "", filters: { status: "filed", who: "u9", type: "gstr1" }, sort: null };
  assert.deepEqual(applicable(saved, DEFS, { type: "Type" }), { search: "", filters: { status: "filed" }, sort: null, leftOut: ["Assignee", "Type"] });
  assert.deepEqual(applicable({ ...saved, filters: { status: ["filed", "gone"] } }, DEFS), { search: "", filters: { status: ["filed"] }, sort: null, leftOut: ["Status"] });
  assert.match(describeSaved(saved, DEFS), /Assignee: a choice not on this list now/);
});

test("storage that is not a list of saved filters is read as none", () => {
  for (const raw of [null, "", "{", "{}", "[1,null,{\"name\":3}]", "[{\"name\":\"a\",\"search\":\"\",\"filters\":[]}]"]) assert.deepEqual(readSavedFilters(raw), [], String(raw));
});
