/**
 * The rate a customer's price list gives an item just picked on a line (accounting-20, and since POST-B-205 on every sales document's editor).
 *
 * Which list applies, and whether any does, is the server's answer (`apps/api/domain/sales/price_list.py`). A rate comes back only when it came from
 * a list: the catalogue's own rate is already in the box. A failed read changes nothing, for the same reason.
 */
import { api } from "@/lib/api";
import { rupeeInputFromPaise } from "@/lib/money/rupeeInput";

export interface PriceListAnswer {
  /** The rate to put in the box, or null to leave the catalogue's. */
  rate: string | null;
  /** Said whenever a list was involved: the rate applied, or why the catalogue's stands in for it. */
  note: string | null;
}

export async function priceListRate(clientId: string, customerId: string, itemId: string): Promise<PriceListAnswer> {
  try {
    const r = await api.priceLists.resolve(clientId, customerId, itemId);
    const got = r.success ? r.data : null;
    if (!got) return { rate: null, note: null };
    return {
      rate: got.source === "price_list" && got.rate_paise != null ? rupeeInputFromPaise(got.rate_paise) : null,
      note: got.price_list_id && got.note ? got.note : null,
    };
  } catch {
    return { rate: null, note: null };
  }
}
