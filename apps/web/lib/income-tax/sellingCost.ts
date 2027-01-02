import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";

/** What a typed cost of selling is: paise, null where the box is blank (nobody has said), undefined where it is not an amount. A blank is never a nil. */
export function sellingCostFrom(text: string): number | null | undefined {
  if (!text.trim()) return null;
  return paiseFromRupeeInput(text) ?? undefined;
}
