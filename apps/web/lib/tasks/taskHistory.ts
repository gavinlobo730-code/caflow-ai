/** A task's history in words (POST-A-162). Each event says what happened; one this file does not know is said by its own name and never dropped. */
import type { TaskEvent } from "@/lib/api";
import type { FirmUser } from "@/lib/types";
import { assigneeName } from "../team/people.ts";

const words = (v: unknown) => (typeof v === "string" && v ? v.replace(/_/g, " ").toLowerCase() : "");

/** What happened, without who or when. A comment and the checklist are on the task's own panels and are named here in a few words only. */
export function whatHappened(e: Pick<TaskEvent, "event_type" | "old_value" | "new_value">, people: FirmUser[]): string {
  const was = e.old_value ?? {};
  const is = e.new_value ?? {};
  const person = (v: unknown) => assigneeName(typeof v === "string" ? v : null, people) ?? "nobody";
  switch (e.event_type) {
    case "created": return "Task created";
    case "status_changed": return `Moved from ${words(was.status) || "no status"} to ${words(is.status) || "no status"}`;
    case "priority_changed": return `Priority changed from ${words(was.priority) || "none"} to ${words(is.priority) || "none"}`;
    case "assigned": return `Given to ${person(is.assigned_to)}`;
    case "reassigned": return `Moved from ${person(was.assigned_to)} to ${person(is.assigned_to)}`;
    case "unassigned": return `Taken from ${person(was.assigned_to)}`;
    case "tagged": return typeof is.tag === "string" && is.tag ? `Label added: ${is.tag}` : "Label added";
    case "dependency_added": return "Made to wait for another task";
    case "checklist_item_added": return "Checklist item added";
    case "checklist_item_ticked": return is.done === false ? "Checklist item unticked" : "Checklist item ticked";
    case "checklist_item_removed": return "Checklist item removed";
    case "comment": return "Comment added";
    default: { const said = words(e.event_type); return said ? said.charAt(0).toUpperCase() + said.slice(1) : "Something changed"; }
  }
}
