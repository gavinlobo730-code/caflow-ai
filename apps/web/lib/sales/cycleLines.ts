/** What a line of a quotation, an order, a challan or a goods receipt must say before it is saved. Shared by the sales and the purchase side. */
import { paiseFromRupeeInput, parseQuantity } from "../money/rupeeInput.ts";

/** A typed GST rate as a number, or null while the box is empty or cannot be read. */
export function gstPercentOf(text: string): number | null {
  const t = text.trim();
  return /^\d+(\.\d+)?$/.test(t) ? Number(t) : null;
}

export interface CycleLineBoxes { description: string; quantity: string; rate: string; gst_rate_percent: string }

/** What the described lines leave unsaid, in one sentence, or null. A blank quantity was saved as 1, a blank price as nothing and a blank GST rate as no tax
 *  (POST-A-998). A box that holds something unreadable is the caller's own sentence, given before this one. */
export function linesNotSaid(lines: readonly CycleLineBoxes[], asks: { priced: boolean; taxed: boolean }): string | null {
  const without = lines.flatMap((l, i) => {
    if (!l.description.trim()) return [];
    const missing = [
      ...(l.quantity.trim() === "" || parseQuantity(l.quantity) === null ? ["quantity"] : []),
      ...(asks.priced && (l.rate.trim() === "" || paiseFromRupeeInput(l.rate) === null) ? ["price (0 where there is none)"] : []),
      ...(asks.taxed && gstPercentOf(l.gst_rate_percent) === null ? ["GST rate (0 where no GST is charged)"] : []),
    ];
    return missing.length ? [`Line ${i + 1}: enter the ${missing.length > 1 ? `${missing.slice(0, -1).join(", ")} and ${missing[missing.length - 1]}` : missing[0]}.`] : [];
  });
  return without.length ? without.join(" ") : null;
}
