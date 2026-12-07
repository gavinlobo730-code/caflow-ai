/**
 * Client data layer — reads/writes directly to Supabase from the frontend.
 * Firm isolation is enforced by RLS (firm_id = get_my_firm_id()).
 * Lifecycle mutations (archive/restore/delete) go through the FastAPI backend
 * so audit logging and dependency checks are enforced server-side.
 */
import { getSupabaseClient } from "@/lib/supabase/client";
import { getFirmId } from "./getFirmId";
import { api } from "@/lib/api";
import type { Client } from "@/lib/types";
import { selectAll } from "@/lib/supabase/selectAll";
import { forgetReads, readKey, readStale } from "@/lib/cache/readCache";

export type ClientFilter = "active" | "archived" | "all";

export type CreateClientInput = {
  client_name: string;
  entity_type: string;
  pan: string;
  gstin?: string;
  mobile?: string;
  email?: string;
  city?: string;
  state?: string;
  state_code?: string;
  pincode?: string;
  address_line1?: string;
  gst_filing_frequency: string;
  /** Whether this client's ADVANCES bear GST — GSTR-1 Tables 11A and 11B.
   *
   *  CGST s.13(2) charges an advance for SERVICES when it is received;
   *  Notification 66/2017-Central Tax removed the charge for goods, where the
   *  liability arises at the invoice instead. It is a fact about the client's
   *  business, not about their ledger, so two clients with identical receipts
   *  can owe different tax.
   *
   *  The column has existed since migration 286 and gst_advance_service has
   *  read it since; NOTHING EVER WROTE IT, so Table 11 was empty for every
   *  client and no screen said whether that meant "no advances" or "not
   *  switched on". */
  gst_advance_tax_applicable?: boolean;
  /** The day the primary GST registration took effect (YYYY-MM-DD). The compliance calendar owes no GST return for a month
   *  that ended before it (POST-A-663). "" or absent is not recorded; null on an edit takes a recorded date away. */
  gst_registration_date?: string | null;
  notes?: string;
};

/** Thrown by permanentDeleteClient when the server returns 409 (historical records exist). */
export class DeleteBlockedError extends Error {
  constructor(public readonly blockers: string[]) {
    super("Client cannot be permanently deleted — archive instead");
  }
}

export async function getClients(filter: ClientFilter = "active"): Promise<Client[]> {
  const sb = getSupabaseClient();
  // Paged: this is THE client list every pick-list and dashboard reads, and a firm past PostgREST's ~1000-row cap would otherwise
  // be handed the first thousand with no sign that a client was missing (POST-A-135). The query is rebuilt for each page.
  const { data, error } = await selectAll(() => {
    let q = sb
      .from("clients")
      .select("*")
      .is("deleted_at", null)
      .eq("is_internal", false);   // Guardrail G2: exclude the firm-as-internal-client

    if (filter === "active") q = q.neq("status", "archived");
    else if (filter === "archived") q = q.eq("status", "archived");
    // filter === "all": no additional status constraint

    return q.order("client_name").order("id");   // a unique tiebreaker: an offset-paged read needs a total order
  });
  if (error) throw new Error(error.message);
  return (data ?? []) as Client[];
}

/**
 * The client list for a screen a person RETURNS to, painted from the last answer at once and then read again (POST-A-124, lib/cache/readCache.ts). `onStale`
 * is called with the last answer and when it was read, if there is one; the returned list is always the real read. Pick-lists and anything that feeds a
 * write keep calling `getClients`, which is never cached.
 */
export function getClientsStale(filter: ClientFilter, onStale: (clients: Client[], readAt: number) => void): Promise<Client[]> {
  return readStale(readKey(["clients", filter]), () => getClients(filter), onStale);
}

export async function createClient(input: CreateClientInput): Promise<Client> {
  const sb = getSupabaseClient();

  // One firm-id lookup, cached — this was the last of twelve hand-rolled copies, and
  // it used .single(), which returns a PostgREST error on zero rows rather than
  // null, so a user with no firm got "User not found in firm" where the helper
  // says what to do about it.
  const firmId = await getFirmId();

  const { data, error } = await sb
    .from("clients")
    .insert({
      ...input,
      firm_id: firmId,
      status: "active",
    })
    .select()
    .single();

  if (error) throw new Error(error.message);
  forgetReads("clients");
  return data as Client;
}

export async function updateClient(id: string, input: Partial<CreateClientInput>): Promise<Client> {
  const sb = getSupabaseClient();
  const { data, error } = await sb
    .from("clients")
    .update({ ...input, updated_at: new Date().toISOString() })
    .eq("id", id)
    .select()
    .single();

  if (error) throw new Error(error.message);
  forgetReads("clients");
  return data as Client;
}

export async function getClient(id: string): Promise<Client> {
  const sb = getSupabaseClient();
  const { data, error } = await sb
    .from("clients")
    .select("*")
    .eq("id", id)
    .is("deleted_at", null)
    .single();
  if (error) throw new Error(error.message);
  return data as Client;
}

/** Archive a client — goes through the backend for audit logging (Manager+). */
export async function archiveClient(id: string): Promise<void> {
  try { await api.clients.archive(id); } finally { forgetReads("clients"); }
}

/** Restore an archived client to active status (Manager+). */
export async function restoreClient(id: string): Promise<void> {
  try { await api.clients.restore(id); } finally { forgetReads("clients"); }
}

/**
 * Permanently soft-delete a client (Partner only).
 * Throws DeleteBlockedError if the client has linked records that prevent deletion.
 * The server returns 409 with { detail: { message, blockers } } in that case.
 */
export async function permanentDeleteClient(id: string): Promise<void> {
  try {
    await api.clients.permanentDelete(id);
    forgetReads("clients");
  } catch (e) {
    forgetReads("clients");
    if (e instanceof Error && e.message.startsWith("API error 409:")) {
      const jsonStr = e.message.slice("API error 409: ".length);
      try {
        const body = JSON.parse(jsonStr);
        if (Array.isArray(body?.detail?.blockers)) {
          throw new DeleteBlockedError(body.detail.blockers);
        }
      } catch (inner) {
        if (inner instanceof DeleteBlockedError) throw inner;
      }
    }
    throw e;
  }
}
