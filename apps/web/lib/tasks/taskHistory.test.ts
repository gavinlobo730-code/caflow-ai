import { test } from "node:test";
import assert from "node:assert/strict";
import { whatHappened } from "./taskHistory.ts";

const TEAM = [{ id: "u1", full_name: "Asha Rao" }, { id: "u2", full_name: "Ravi" }] as never;
const e = (event_type: string, old_value: Record<string, unknown> | null, new_value: Record<string, unknown> | null) => whatHappened({ event_type, old_value, new_value }, TEAM);

test("a task's history names what changed, from what and to what", () => {
  assert.equal(e("status_changed", { status: "todo" }, { status: "in_progress" }), "Moved from todo to in progress");
  assert.equal(e("reassigned", { assigned_to: "u1" }, { assigned_to: "u2" }), "Moved from Asha Rao to Ravi");
  assert.equal(e("assigned", null, { assigned_to: "gone" }), "Given to A colleague (name not read)");
  assert.equal(e("unassigned", { assigned_to: "u1" }, { assigned_to: null }), "Taken from Asha Rao");
  assert.equal(e("checklist_item_ticked", null, { item_id: "i", done: false }), "Checklist item unticked");
  assert.equal(e("tagged", null, { tag: "urgent" }), "Label added: urgent");
});

test("an event this screen does not know is said and not dropped", () => {
  assert.equal(e("due_date_moved", null, null), "Due date moved");
  assert.equal(e("", null, null), "Something changed");
});
