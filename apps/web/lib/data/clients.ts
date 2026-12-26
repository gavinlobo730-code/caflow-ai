/**
 * Client data layer — READS directly from Supabase (firm isolation by RLS, firm_id = get_my_firm_id()); every WRITE goes
 * through the FastAPI backend (create and edit since POST-A-619; archive, restore and delete before), so permissions,
 * audit logging and dependency checks are enforced server-side.
 */
import { getSupabaseClient } from "@/lib/supabase/client";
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
  /** The day it ended, where it was cancelled or surrendered (POST-A-851). Same clearing rule. */
  gst_registration_end_date?: string | null;
  /** What the main GSTIN is under CGST s.25 (regular, composition, casual, ...); the server's list is the only one. Absent leaves it as it is. */
  gst_registration_type?: string;
  /** Which s.10 rate a composition registration pays; null on an edit takes a recorded one away. */
  composition_category?: string | null;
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

type ClientAnswer = { success?: boolean; data?: { client?: Client } | null; error?: string | null };

function savedClient(res: unknown, fallback: string): Client {
  const a = res as ClientAnswer | null;
  const client = a?.data?.client;
  if (!a?.success || !client) throw new Error(a?.error || fallback);
  return client;
}

/**
 * A client is created and edited THROUGH THE SERVER (POST-A-619, 12-12-2026, IST). Both used to write `clients` over
 * PostgREST, so rbac() and the person's own permission grid never ran, the PAN and GSTIN reached the row unchecked by
 * the server, and an edit that switched the GST filing frequency left the compliance calendar on the old frequency (the
 * server's edit reconciles it). The server's edit changes only the fields sent and clears a box sent empty.
 */
export async function createClient(input: CreateClientInput): Promise<Client> {
  const client = savedClient(await api.clients.create(input), "The client was not saved.");
  forgetReads("clients");
  return client;
}

export async function updateClient(id: string, input: Partial<CreateClientInput>): Promise<Client> {
  const client = savedClient(await api.clients.update(id, input), "The client was not changed.");
  forgetReads("clients");
  return client;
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
