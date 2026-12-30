/**
 * The practice's teams as the Teams screen reads them (POST-B-043). The server answers the teams this person may see, with only the clients they have themselves; this reads that answer
 * without trusting its shape, and says who may lead a team and who may be in one, so the form offers nobody the server would refuse.
 *
 * Pure: no React and no request.
 */
import { arrayOrEmpty, objectOrNull } from "../api/shape.ts";

export type TeamAccess = "full" | "read_only";
export interface TeamPerson { id: string; name: string; role?: string | null; is_active: boolean }
export interface TeamClient {
  client_id: string; client_name: string; access: TeamAccess; ends_on: string | null; ended: boolean;
  /** One member of the team, where it was given to them alone; null for the whole team. */
  to: TeamPerson | null;
  given_by: string | null;
  /** This person may change it or take it back. */
  yours_to_change: boolean;
}
export interface StaffTeam {
  id: string; name: string; lead: TeamPerson | null; members: TeamPerson[]; clients: TeamClient[];
  /** Clients of the team that are not this person's own: how many, and never which. */
  more_clients: number;
  may: { change: boolean; give: boolean };
}
/** One person as the firm's staff list (`GET /api/team`) gives them. */
export interface StaffPerson { id: string; full_name?: string | null; email?: string | null; role?: string | null; is_active?: boolean | null }

export interface TeamsAnswer { teams: StaffTeam[]; mayMakeTeams: boolean }

/** The teams, or null when the answer is not the list it should be: "could not be read" is not "no team". */
export function readTeams(data: unknown): TeamsAnswer | null {
  const answer = objectOrNull<Record<string, unknown>>(data);
  if (!answer || !Array.isArray(answer.teams)) return null;
  const teams = arrayOrEmpty<Partial<StaffTeam>>(answer.teams).filter((t) => typeof t?.id === "string" && typeof t.name === "string").map((t) => ({
    id: t.id as string, name: t.name as string, lead: t.lead ?? null, members: arrayOrEmpty<TeamPerson>(t.members), clients: arrayOrEmpty<TeamClient>(t.clients),
    more_clients: typeof t.more_clients === "number" ? t.more_clients : 0, may: { change: t.may?.change === true, give: t.may?.give === true },
  }));
  return { teams, mayMakeTeams: answer.may_make_teams === true };
}

export const nameOfPerson = (p: StaffPerson): string => p.full_name?.trim() || p.email || "A member";
const byName = (a: StaffPerson, b: StaffPerson) => nameOfPerson(a).localeCompare(nameOfPerson(b));

/** Who may lead a team: a Manager or a Partner who is active. */
export const whoMayLead = (people: readonly StaffPerson[]): StaffPerson[] => people.filter((p) => p.is_active !== false && (p.role === "Manager" || p.role === "Partner")).sort(byName);

/** Who may be in one: anybody active but a Partner, who has every client already. */
export const whoMayBeIn = (people: readonly StaffPerson[]): StaffPerson[] => people.filter((p) => p.is_active !== false && p.role !== "Partner").sort(byName);

/** "Esha, Meera and Ravi", or that nobody is in it. */
export function memberWords(members: readonly TeamPerson[]): string {
  if (members.length === 0) return "Nobody is in it yet";
  const names = members.map((m) => m.name);
  return names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** What is said where a client was taken from somebody who had given it on, or who still has it through a team (`still_have_it`, `still_through_a_team`). */
export function stillHaveIt(answer: unknown, clientName: string, memberName: string): string | null {
  const said = objectOrNull<Record<string, unknown>>(answer);
  const names = arrayOrEmpty<unknown>(said?.still_have_it).filter((n): n is string => typeof n === "string");
  const parts: string[] = [];
  if (said?.still_through_a_team === true) parts.push(`${memberName} still has ${clientName} through a team. Take it from the team too if they should not have it.`);
  if (names.length > 0) {
    const who = names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
    parts.push(`${who[0].toUpperCase()}${who.slice(1)} still ${names.length === 1 ? "has" : "have"} ${clientName}, because ${memberName} gave it to them.`);
  }
  return parts.length > 0 ? parts.join(" ") : null;
}
