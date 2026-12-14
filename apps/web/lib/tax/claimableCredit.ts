// The 26AS credits the tax computation screen offers, as GET /api/form-26as/claimable returns them. Moved out of
// app/clients/[id]/tax/computation/page.tsx on 15-12-2026 to keep that screen under its recorded size.

/** What GET /api/form-26as/claimable returns (IT-31).
 *
 *  FOUR figures, because the return has four lines: TDS is Schedule TDS, TCS
 *  is Schedule TCS under §206C(4), tax the client paid itself is Part C and
 *  its own line, and a refund already received is not a credit at all.
 *  Anything not booked FINAL at TRACES is `provisional_paise` and excluded —
 *  claiming an unmatched credit is what produces a §143(1) demand.
 *
 *  `available: false` is a NAMED absence, never a zero: nobody having
 *  uploaded 26AS and the client having no credit are opposite facts. */
export interface ClaimableCredit {
  available: boolean;
  reason?: string;
  financial_year?: string;
  uploaded_at?: string | null;
  record_count?: number;
  tds_claimable_paise?: number;
  tcs_claimable_paise?: number;
  provisional_paise?: number;
  tax_paid_by_client_paise?: number;
  refund_already_received_paise?: number;
  by_deductor?: {
    deductor_name: string; deductor_tan: string | null; kind: string;
    claimable_paise: number; provisional_paise: number; entry_count: number;
  }[];
  caveats?: string[];
  basis?: string;
}
