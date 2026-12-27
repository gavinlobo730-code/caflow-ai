/**
 * The firm's people as a screen uses them: who a task, a lead or a mention may be given to, and whose name to show (POST-A-924).
 *
 * The list is the server's (`GET /api/team/people`, read through `getTeamMembers`). The browser used to read `users` itself, where row
 * security shows a signed-in person only their own row, so each person could pick nobody but themselves and a colleague's task read as
 * "Unassigned". Somebody switched off or removed from the team stays in the list so that their name still shows on what they did;
 * `can_be_given_work` is the server's word for who may be offered.
 */
import type { FirmUser } from "@/lib/types";

/** Who a picker offers: the people work can be given to, and the one already named, so an edit never shows them as somebody else. */
export function offeredPeople(people: FirmUser[], heldId?: string | null): FirmUser[] {
  return people.filter((p) => p.can_be_given_work === true || (!!heldId && p.id === heldId));
}

/** What to call the person work is with, or null when it is with nobody. An id the list does not hold (the list was not read) is never
 *  worded as "Unassigned": the work IS with somebody. */
export function assigneeName(assigneeId: string | null | undefined, people: FirmUser[]): string | null {
  if (!assigneeId) return null;
  const person = people.find((p) => p.id === assigneeId);
  return person?.full_name || person?.email || "A colleague (name not read)";
}
