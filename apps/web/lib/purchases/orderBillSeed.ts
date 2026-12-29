/**
 * The server's "bill this order" answer, in the shape the bill editor seeds from (POST-B-210).
 *
 * THIS DECIDES NOTHING. Which lines, what quantity, which order line each bills and what to read first are the server's
 * (`services/purchase_order_billing.bill_from_an_order`). A quantity the one parser cannot read is refused, never guessed.
 */
import type { PurchaseBillDetail } from "@/components/purchases/PurchaseBillEditor";
import type { OrderBillSeed } from "@/lib/api";
import { parseQuantity } from "../money/rupeeInput.ts";

export function billDetailFromOrderSeed(answer: OrderBillSeed): PurchaseBillDetail | null {
  const lines: PurchaseBillDetail["lines"] = [];
  for (const l of answer.seed.lines) {
    const quantity = parseQuantity(String(l.quantity));
    if (quantity === null) return null;
    lines.push({
      description: l.description, hsn_sac: l.hsn_sac, quantity, unit: l.unit, rate_paise: l.rate_paise, gst_rate_bps: l.gst_rate_bps ?? 0,
      service_catalogue_id: l.service_catalogue_id, expense_account_id: l.expense_account_id, itc_eligible: l.itc_eligible,
      blocked_credit_reason: l.blocked_credit_reason, cess_rate_bps: l.cess_rate_bps, cess_specific_paise_per_unit: l.cess_specific_paise_per_unit,
      purchase_order_line_id: l.purchase_order_line_id,
    });
  }
  return {
    id: `order-${answer.order.id}`, bill_no: "", our_reference: null, bill_date: "", due_date: null, vendor_id: answer.seed.vendor_id ?? "", status: "draft", lines,
    ...(answer.order.currency !== "INR" ? { txn_currency: answer.order.currency } : {}),
  };
}
