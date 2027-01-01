"use client";

/**
 * Data loading for the Purchase Bill editor route — mirrors
 * lib/invoices/editorContext.ts. Focused reads: active vendors, expense/
 * asset accounts and the client's name. Which GST the bill bears is asked of
 * the server (lib/gst/useTaxHeads), by the function the bill is saved by.
 */
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import type { PurchaseVendor } from "@/components/purchases/PurchaseBillEditor";
import type { PurchaseBillDetail } from "@/lib/purchases/billDetail";
import type { AccountLike } from "@/components/lookups/AccountLookup";
import { apiGet, getAuthToken } from "@/lib/invoices/shared";
import { objectWithLists } from "@/lib/api/shape";
import type { Data } from "@/lib/api/contract";

export interface PurchaseBillEditorContext {
  vendors: PurchaseVendor[];
  accounts: AccountLike[];
  clientName: string;
}

/** The ledgers a bill's line may be posted to: the client's own and the firm's, in use. */
export function readBillAccounts(clientId: string) {
  const supabase = getSupabaseClient();
  return selectAll(() => supabase
    .from("chart_of_accounts")
    .select("id, account_code, account_name")
    .or(`client_id.eq.${clientId},client_id.is.null`)
    .in("account_type", ["Expense", "Asset"])
    .eq("is_active", true)
    .order("account_code")
    .order("id"));
}

export async function loadPurchaseBillEditorContext(clientId: string): Promise<PurchaseBillEditorContext> {
  const supabase = getSupabaseClient();
  const [{ data: vendorData }, { data: accData }, { data: clientData }] = await Promise.all([
    selectAll(() => supabase
      .from("vendors")
      .select("id, name, gstin, pan, email, phone, state_code, tds_applicable, tds_section, tds_rate_bps, is_active")
      .eq("client_id", clientId)
      .eq("is_active", true)
      .order("name")
      .order("id")),
    readBillAccounts(clientId),
    supabase.from("clients").select("client_name").eq("id", clientId).maybeSingle(),
  ]);
  const c = clientData as { client_name: string | null } | null;
  return {
    vendors: (vendorData as PurchaseVendor[]) ?? [],
    accounts: (accData as AccountLike[]) ?? [],
    clientName: c?.client_name ?? "",
  };
}

/** Load a single purchase bill's full detail (Edit route). Returns null when not found. */
export async function loadPurchaseBillDetail(billId: string): Promise<PurchaseBillDetail | null> {
  const token = await getAuthToken();
  const r = await apiGet<Data<"GET /api/purchase-bills/{bill_id}">>(`/api/purchase-bills/${billId}`, token);
  // A detail that came back without its lines is no detail (POST-A-149): the editor reads `.lines.length` off it.
  return r.success ? objectWithLists(r.data, "lines") : null;
}
