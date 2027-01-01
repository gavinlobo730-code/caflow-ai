/** The credit a stock write-off gives back, from the bills the goods came on (POST-B-223, CGST Act s.17(5)(h)). */
import { request, type ApiResp } from "@/lib/api";
import type { Body } from "@/lib/api/contract";

export interface WriteOffCreditAnswer {
  bills: { bill_id: string; bill_no: string; bill_date: string; on_hand: string | null; quantity: string | null; credit_paise: number }[];
  /** The units that came on no bill recorded here, worked at the item's own rate. */
  /** `unsaid_paise`: the tax on those units whose heads wait for where they were bought. */
  at_a_rate: { quantity: string; credit_paise: number; unsaid_paise?: number } | null;
  cgst_paise: number; sgst_paise: number; igst_paise: number; cess_paise: number; total_paise: number;
  said: string[];
}

export interface UnitsOnBill { bill_id: string; quantity: number }

export const writeOffCreditApi = {
  /** Asks only: nothing is recorded. `bills` null takes the oldest units on hand. */
  ask: (itemId: string, body: { client_id: string; quantity: number; bills: UnitsOnBill[] | null; itc_reversal_is_interstate?: boolean }) =>
    request<ApiResp<WriteOffCreditAnswer>>(`/api/inventory/items/${itemId}/write-off-credit`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/inventory/items/{service_catalogue_id}/write-off-credit">), asked: "read" }),
};
