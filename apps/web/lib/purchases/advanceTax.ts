/**
 * What a payment to a supplier withholds as an advance, and what leaves the bank, asked of the server before the payment is saved (POST-B-136).
 *
 * A sum paid before any bill bears its TDS on the day it is paid, so the supplier is sent less than the amount typed. Which part of a payment is an
 * advance, which section charges it and at what rate are facts this screen does not hold, so nothing is worked out here: the answer is the one the save
 * will use, or the sentence it will refuse with (`lib/api/useServerPreview`).
 */
import type { Body } from "@/lib/api/contract";
import { useServerPreview, type Preview } from "@/lib/api/useServerPreview";

export interface AdvanceTax {
  currency: string;
  minor_unit: number;
  /** In the payment's own currency, in its minor units: the part no bill has credited, what is held back of it, and what the supplier is sent. */
  advance: number;
  withheld: number;
  supplier_receives: number;
  leaves_bank_paise: number;
  tds_paise: number;
  tds_section: string | null;
  tds_rate_bps: number | null;
  why: string | null;
  /** The supplier is outside India and the payment is in a foreign currency, so the rate the law names for the tax may be recorded. */
  asks_for_the_tds_rate: boolean;
}

export type AdvanceTaxState = Preview<AdvanceTax>;

/** `body` is what the save would send, or null while the form is not ready to be asked about. */
export function useAdvanceTax(body: Body<"POST /api/purchase-payments/tds-preview"> | null): AdvanceTaxState {
  return useServerPreview<AdvanceTax>("/api/purchase-payments/tds-preview", body satisfies Body<"POST /api/purchase-payments/tds-preview"> | null, "The TDS on this payment could not be worked out.");
}
