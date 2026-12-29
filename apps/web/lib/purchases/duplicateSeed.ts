"use client";

/**
 * Hand-off for "Duplicate purchase bill" — the exact pattern of
 * lib/invoices/duplicateSeed.ts (see its doc comment for why sessionStorage,
 * not a query param): the copy is never persisted server-side up front. The
 * full source bill is stashed here, the New Bill route is opened, and
 * PurchaseBillEditor pre-fills its (unsaved) form from it. The vendor
 * invoice number is deliberately NOT copied — each vendor bill has its own
 * number, and pre-filling the old one would invite a silent duplicate; the
 * CA types the new bill's number like any other manual entry.
 */
import type { PurchaseBillDetail } from "@/components/purchases/PurchaseBillEditor";
import { objectWithLists } from "../api/shape.ts";

const KEY = "practicesync_purchase_bill_duplicate_seed_v1";

/** `keepOrderLinks` is for a bill raised FROM a purchase order (POST-B-210), whose lines name the order lines they bill. A copy of an existing
 *  bill drops them: it is another purchase, and carrying the links would bill the same order lines again. */
export function billSeedForStorage(bill: PurchaseBillDetail, keepOrderLinks: boolean): PurchaseBillDetail {
  return keepOrderLinks ? bill : { ...bill, lines: (bill.lines ?? []).map((l) => ({ ...l, purchase_order_line_id: null })) };
}

export function writePurchaseBillDuplicateSeed(bill: PurchaseBillDetail, { keepOrderLinks = false }: { keepOrderLinks?: boolean } = {}): void {
  if (typeof window === "undefined") return;
  const seed = billSeedForStorage(bill, keepOrderLinks);
  try {
    window.sessionStorage.setItem(KEY, JSON.stringify(seed));
  } catch {
    // Private-mode / quota errors: the New Bill page just opens blank.
  }
}

/** Reads and immediately clears the seed, so a later genuinely-blank visit
 * to New Bill never resurrects stale data. */
export function readAndClearPurchaseBillDuplicateSeed(): PurchaseBillDetail | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.sessionStorage.getItem(KEY);
    if (!raw) return null;
    window.sessionStorage.removeItem(KEY);
    return objectWithLists<PurchaseBillDetail>(JSON.parse(raw), "lines");
  } catch {
    return null;
  }
}
