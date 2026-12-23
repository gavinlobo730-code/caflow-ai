/**
 * How an entry is cited on a screen: by the running voucher number it took when it was posted, with the document's own number after it
 * (POST-B-178).
 *
 * The server says the same in the PDF, the Excel and the lists it words itself (`apps/api/domain/accounting/voucher_numbers.py`), and a
 * test on its side holds the two to one pattern. A reference the product made up only so that a posting is never repeated is left out
 * once there is a voucher number, because nobody can look it up. An entry with no voucher number (a sale, a purchase, an opening entry,
 * a draft, or one posted before the numbers began) is cited by its reference, as it always was.
 */
const MADE_UP_REFERENCE = /^(?:MJ-[0-9A-F]{8}|BANK-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})$/;

/** The document's own number, or "" where there is none or it is only the product's key. */
export function documentNumberOf(voucherNo: string | null | undefined, referenceNo: string | null | undefined): string {
  const reference = referenceNo?.trim() ? referenceNo : "";
  return voucherNo && MADE_UP_REFERENCE.test(reference) ? "" : reference;
}

/** The one line an entry is cited by, or "" for one with neither number. */
export function citedAs(voucherNo: string | null | undefined, referenceNo: string | null | undefined): string {
  return [voucherNo ?? "", documentNumberOf(voucherNo, referenceNo)].filter(Boolean).join(" · ");
}
