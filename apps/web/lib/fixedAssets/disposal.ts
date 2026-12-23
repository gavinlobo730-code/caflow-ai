/**
 * What the server says a disposal would come to, before anybody confirms it (GET /api/fixed-assets/{id}/disposal-preview).
 *
 * Every rupee here is the server's: the days up to the sale (Schedule II Part C Note 2), the tax inside the proceeds, the written-down value and
 * the gain. A figure it cannot know yet, because a month is still to be posted or the day of the sale is still to be decided, comes as null and is
 * shown as not known.
 */
export type Section186Heads = {
  cgst_paise: number; sgst_paise: number; igst_paise: number; total_paise: number;
};
export type Section186Reading = {
  reading: string; elapsed: number; working: string; reduced_credit: Section186Heads; amount_payable: Section186Heads; basis: string;
  excess_over_tax_charged_paise: number;
};
export type SaleReading = {
  day_counted: boolean; days: number; depreciation_paise: number; adjustment_paise: number; wdv_at_disposal: number; gain_loss_paise: number;
};
export type MonthOfSale = {
  month: string; days_in_month: number; already_charged_paise: number; choice_needed: boolean; note: string; readings: SaleReading[];
};
export type DisposalPreview = {
  wdv_at_disposal: number | null;
  gain_loss_paise: number | null;
  tax_charged_paise: number;
  depreciation_months_outstanding: string[];
  blocked: string | null;
  month_of_sale: MonthOfSale | null;
  section_18_6: {
    applies: boolean; readings_agree: boolean; credit_taken: Section186Heads; tax_on_transaction_value: Section186Heads; tax_charged_paise: number;
    readings: Section186Reading[]; caveats: string[]; gaps: string[];
  } | null;
};
/** What the disposal did about the month of the sale (`depreciation_to_the_sale`), or null for an asset that is not depreciated. */
export type DepreciationToTheSale = { days: number; day_counted: boolean; depreciation_paise: number; adjustment_paise: number };

export const days = (n: number): string => `${n} day${n === 1 ? "" : "s"}`;

/** Why the disposal would be refused as it stands, in a sentence, or null. The server refuses it too, in its own words. */
export function whyNotYet(preview: DisposalPreview | null, dayCounted: boolean | null): string | null {
  if (!preview) return null;
  if (preview.blocked) return preview.blocked;
  if (preview.depreciation_months_outstanding.length > 0) {
    return `Post depreciation for ${preview.depreciation_months_outstanding.join(", ")} first. The gain is worked out from the written-down value.`;
  }
  if (preview.month_of_sale?.choice_needed && dayCounted === null) return "Say whether the day of the sale is counted for depreciation.";
  return null;
}
