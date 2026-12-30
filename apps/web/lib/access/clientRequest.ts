/**
 * A person's own requests for a client, as the client list reads them (POST-B-043). The server answers the caller's own, newest first; this reads that
 * answer without trusting its shape. The name is the person's own words: nothing here or on the server says whether the firm has such a client.
 *
 * Pure: no React and no request.
 */
import { arrayOrEmpty, objectOrNull } from "../api/shape.ts";
import { formatDate } from "../dates/format.ts";

/** The request type the approval engine knows this by. */
export const CLIENT_REQUEST = "client_access";
export const CLIENT_NAME_MAX = 200;
export const CLIENT_NOTE_MAX = 300;

export type ClientAccess = "full" | "read_only";

/** What a person may be given, in the words both screens use. */
export const ACCESS_WORDS: Record<ClientAccess, string> = { full: "Work on it", read_only: "Only look at it" };

export interface MyClientRequest {
  id: string;
  clientName: string;
  status: string;
  /** What became of it, in a sentence. */
  outcome: string;
}

const text = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);

function outcomeOf(row: Record<string, unknown>, status: string): string {
  const day = (v: unknown) => formatDate(text(v));
  if (status === "pending") return `Asked on ${day(row.asked_at)}. A Partner has not decided yet.`;
  if (status === "rejected") return `Declined on ${day(row.decided_at)}.${text(row.reason) ? ` Reason given: ${text(row.reason)}` : ""}`;
  const given = objectOrNull<Record<string, unknown>>(row.given);
  if (status === "approved" && given) {
    return `Given to you${text(given.ends_on) ? ` until ${day(given.ends_on)}` : ""}${given.access === "read_only" ? ", to view only" : ""}.`;
  }
  return status === "cancelled" ? "Withdrawn." : "Decided.";
}

/** The caller's requests, or null when the answer is not the list it should be: "could not be read" is not "nothing asked". */
export function readMyClientRequests(data: unknown): MyClientRequest[] | null {
  const obj = objectOrNull<Record<string, unknown>>(data);
  if (!obj || !Array.isArray(obj.requests)) return null;
  const out: MyClientRequest[] = [];
  for (const raw of arrayOrEmpty<unknown>(obj.requests)) {
    const row = objectOrNull<Record<string, unknown>>(raw);
    const id = text(row?.id), clientName = text(row?.client_name), status = text(row?.status);
    if (!row || !id || !clientName || !status) continue;
    out.push({ id, clientName, status, outcome: outcomeOf(row, status) });
  }
  return out;
}

/** What a request asks for, read off the payload the server stored, for the boxes the Partner starts from. */
export function askedFor(payload: Record<string, unknown> | undefined): { who: string; clientName: string; access: ClientAccess; until: string; note: string } {
  return {
    who: text(payload?.user_name) ?? "The person who asked", clientName: text(payload?.client_name) ?? "", note: text(payload?.note) ?? "",
    access: payload?.access === "read_only" ? "read_only" : "full", until: text(payload?.until) ?? "",
  };
}

const folded = (name: string) => name.trim().replace(/\s+/g, " ").toLowerCase();

/** The one client whose name is exactly the words typed, or "" where none or more than one is: a near name is the Partner's to choose, never offered. */
export function clientNamed(clients: readonly { id: string; client_name?: string | null }[], typed: string): string {
  const same = clients.filter((c) => folded(c.client_name ?? "") === folded(typed) && folded(typed) !== "");
  return same.length === 1 ? same[0].id : "";
}
