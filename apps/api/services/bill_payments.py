"""What was paid against each purchase bill, and the day the money moved: the one reader of both shapes a payment is recorded in.

Moved out of `msme_43bh_service` on 26-12-2026 (POST-A-887), when a second rule needed the DATE a bill was paid: section 43B(h) of the Income-tax Act
asks whether it was in time, and sections 12(3) and 13(3) of the CGST Act ask whether it came before the bill.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from core.db_provider import privileged_for
from core.db_paging import fetch_all_in
from domain.gst.gst_tds import tax_deducted_from_bills
from domain.income_tax.section_43b_h import Payment
from services.gst_tds_books_service import deductions_of


def iso_day(value) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        # Not a date. A DATE or timestamp column always reads back as ISO text, so a stored one never lands here: this is an absent value or text that
        # was never a date, and None says there is none.
        return None


def paid_by_bill(db, firm_id: str, bill_ids: list) -> dict:
    """What was paid against each bill, with the DATE the money moved.

    A PAYMENT SETTLES A BILL IN ONE OF TWO SHAPES AND THIS READS BOTH. The
    multi-bill engine (`purchase_payment_service.create_payment_core`, migration
    226) writes a `purchase_payment_allocations` row per bill and leaves
    `purchase_payments.purchase_bill_id` NULL; the single-bill path
    (`routers/purchase_payments.create_purchase_payment`, which is what the
    Purchases screen and the bill drawer have always posted to) writes that
    column and NO allocation row. Reading only the bridge table therefore saw
    nothing at all for a bill paid the ordinary way — and §43B(h) disallows the
    deduction for a sum payable to a micro or small enterprise that was not
    ACTUALLY PAID within the MSMED §15 limit, so a bill paid on time was added
    back to taxable income. Wrong in the direction that costs the client money,
    and invisible, because "no payment found" and "paid late" produce the same
    disallowance.

    The date is on `purchase_payments`, not on the allocation, so the two are
    read together. A VOIDED allocation is a reversed payment and did not settle
    anything — counting it would show a bill as paid in time that was never
    paid at all. The single-bill shape's twin of that is `is_reversed` on the
    payment row itself (`reversal_service.reverse_payment` branches on exactly
    the same column this function does), and both filters run in PYTHON: a row
    lacking the key must read as NOT voided and NOT reversed, which
    `.eq(..., False)` gets backwards.

    A legacy single-bill payment settles the WHOLE of itself against its bill —
    that is what the payment settled of the bill when it was recorded — so
    `amount_paise` is its allocated figure.
    """
    if not bill_ids:
        return {}
    # Every id list below is CHUNKED: a client with hundreds of bills sends
    # an IN list long enough that the gateway refuses the URL (fetch_all_in).
    allocs = fetch_all_in(
        lambda: (db.table("purchase_payment_allocations")
                 .select("id, purchase_payment_id, purchase_bill_id, "
                         "allocated_paise, is_voided")),
        "purchase_bill_id", bill_ids,
        label="bill_payments.allocations")
    allocs = [a for a in allocs if not a.get("is_voided")]
    legacy = [p for p in fetch_all_in(
        lambda: (db.table("purchase_payments")
                 .select("id, purchase_bill_id, payment_date, amount_paise, is_reversed")
                 .eq("firm_id", firm_id)),
        "purchase_bill_id", bill_ids,
        label="bill_payments.single_bill_payments") if not p.get("is_reversed")]
    pay_ids = sorted({str(a.get("purchase_payment_id")) for a in allocs
                      if a.get("purchase_payment_id")})
    dates: dict = {}
    if pay_ids:
        for p in fetch_all_in(
                lambda: (db.table("purchase_payments")
                         .select("id, payment_date")
                         .eq("firm_id", firm_id)),
                "id", pay_ids,
                label="bill_payments.payments"):
            dates[str(p.get("id"))] = iso_day(p.get("payment_date"))
    out: dict = {}
    for a in allocs:
        out.setdefault(str(a.get("purchase_bill_id")), []).append(
            Payment(paid_on=dates.get(str(a.get("purchase_payment_id"))),
                         amount_paise=int(a.get("allocated_paise") or 0)))
    for p in legacy:
        out.setdefault(str(p.get("purchase_bill_id")), []).append(
            Payment(paid_on=iso_day(p.get("payment_date")),
                         amount_paise=int(p.get("amount_paise") or 0)))
    return out


def paid_or_deducted_by_bill(db, firm_id: str, client_id: str, bill_ids: list) -> dict:
    """`paid_by_bill`, with GST deducted at source from a bill counted as paid on the day it was deducted (CGST Act section 51, POST-B-102).

    The supplier has that money: section 51(5) lets it claim the credit in its own electronic cash ledger, so what the client then pays the supplier is short by exactly it and the bill
    would otherwise read as part unpaid for ever. The time of supply on reverse charge (`rcm_timing_service`) goes on asking `paid_by_bill`: section 13(3) speaks of the day of a payment,
    and tax can be deducted on the day a sum is only credited."""
    out, asked = paid_by_bill(db, firm_id, bill_ids), {str(b) for b in bill_ids}
    for bill_id, day, tax in tax_deducted_from_bills(deductions_of(db, firm_id, client_id)[0]) if asked else ():
        if bill_id in asked:
            out.setdefault(bill_id, []).append(Payment(paid_on=iso_day(day), amount_paise=tax))
    return out


def set_off_by_a_note(db, firm_id: str, bill_ids: list) -> set[str]:
    """The bills settled wholly or partly by what was left of a debit note on ANOTHER of the supplier's bills (POST-A-585). `applied_on` tells that from a note's own
    bill, which it makes smaller. The supplier's debt was met without money moving; whether that is a payment is a question of law for the rule that asks, so `paid_by_bill`
    does not count it and a rule that turns on payment names these."""
    rows = fetch_all_in(lambda: privileged_for(db).table("debit_note_allocations").select("id, purchase_bill_id, applied_on, taken_back_on").eq("firm_id", firm_id).not_.is_("applied_on", "null"),
                        "purchase_bill_id", bill_ids, label="bill_payments.set_off_by_a_note") if bill_ids else []
    return {str(r["purchase_bill_id"]) for r in rows if r.get("applied_on") and not r.get("taken_back_on")}
