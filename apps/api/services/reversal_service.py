"""Reverse-receipt / reverse-payment cascades (task #102).

cancel_invoice / cancel_purchase_bill refuse to cancel a document once a
receipt/payment has been applied to it ("Reverse the receipt(s)/payment(s)
first") — this module is that missing reversal path. Each function:
  1. undoes the sub-ledger effect on every invoice/bill the receipt/payment
     touched (CAS-guarded: a compare-and-set on the bill's paid amount, retried),
  2. reverses the posted GL journal through the kernel (append-only —
     phase2_journal_service.reverse_entry), and
  3. marks the receipt/payment row is_reversed (append-only — the row itself
     is never deleted, preserving audit history; migration 215).

A reversed receipt's receipt_allocations rows are marked is_voided rather
than deleted, for the same audit-history reason — and so
customer_statement_service's AR-relief calculation (task #102) stops
counting them.
"""
import logging
from datetime import datetime, timezone
from typing import Optional

from core.db_provider import privileged_for
from domain.money_sentence import rupee_text
from services import foreign_advance_service
from services.document_header_writer import update_header

from fastapi import HTTPException

from services.period_validation_service import period_validation_service

_logger = logging.getLogger("caflow.reversal")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _rollback_invoice_paid(db, firm_id: str, client_id: str, invoice_id: str, amount_paise: int,
                           txn_amount: int = 0, max_retries: int = 5, *, actor: dict | None = None) -> None:
    """CAS-decrement a sales invoice's paid_paise by exactly amount_paise (an
    allocation being undone) and recompute status. Raises on CAS
    exhaustion — a user-initiated reversal must not silently no-op the
    sub-ledger side.

    task #227: also decrements paid_txn by txn_amount (default 0 — a no-op for
    a plain-INR invoice, which never has a nonzero paid_txn to begin with).
    create_foreign_receipt tracks a foreign invoice's cumulative SETTLED
    FOREIGN amount on paid_txn separately from the base-currency paid_paise so
    partial FX settlements never drift; without this, reversing a receipt that
    touched a foreign invoice left paid_txn permanently inflated, understating
    that invoice's true outstanding in its billing currency forever after. The
    CAS guard stays on paid_paise only — every write path updates paid_paise
    and paid_txn together, so guarding one guards both."""
    for _attempt in range(max_retries):
        rows = (db.table("client_sales_invoices")
                .select("total_paise, paid_paise, credited_paise, debit_note_paise, paid_txn, status")
                .eq("id", invoice_id).eq("firm_id", firm_id).eq("client_id", client_id)
                .limit(1).execute().data or [])
        if not rows:
            return
        inv = rows[0]
        raw_paid = inv.get("paid_paise")
        total = int(inv.get("total_paise") or 0) + int(inv.get("debit_note_paise") or 0)
        credited = int(inv.get("credited_paise") or 0)
        reverted = max(int(raw_paid or 0) - amount_paise, 0)
        reverted_txn = max(int(inv.get("paid_txn") or 0) - txn_amount, 0)
        status = ("paid" if (total > 0 and reverted + credited >= total)
                  else "partially_paid" if reverted > 0 else "issued")
        result = update_header(
            db, "client_sales_invoices", invoice_id,
            {"paid_paise": reverted, "paid_txn": reverted_txn, "status": status},
            firm_id=firm_id, client_id=client_id, actor=actor, expect={"paid_paise": raw_paid},
            before={"paid_paise": int(raw_paid or 0), "paid_txn": int(inv.get("paid_txn") or 0), "status": inv.get("status")},
            reason="a receipt's allocation was undone")
        if result.data:
            return
    raise HTTPException(status_code=409, detail=f"Invoice {invoice_id} is being updated concurrently — please retry.")


def _rollback_bill_paid(db, firm_id: str, client_id: str, bill_id: str, amount_paise: int,
                        txn_amount: int = 0, max_retries: int = 5, *, actor: dict | None = None) -> None:
    """CAS-decrement a purchase bill's paid_paise by exactly amount_paise (the
    payment's true AP relief being undone) and recompute status. Same shape as
    _rollback_invoice_paid.

    task #227: also decrements paid_txn by txn_amount — see
    _rollback_invoice_paid's docstring for the full rationale (AP mirror of
    the same gap)."""
    for _attempt in range(max_retries):
        rows = (db.table("purchase_bills")
                .select("net_payable_paise, paid_paise, credit_note_paise, debited_paise, paid_txn, status")
                .eq("id", bill_id).eq("firm_id", firm_id).eq("client_id", client_id)
                .limit(1).execute().data or [])
        if not rows:
            return
        bill = rows[0]
        raw_paid = bill.get("paid_paise")
        effective_payable = int(bill.get("net_payable_paise") or 0) + int(bill.get("credit_note_paise") or 0)
        debited = int(bill.get("debited_paise") or 0)
        reverted = max(int(raw_paid or 0) - amount_paise, 0)
        reverted_txn = max(int(bill.get("paid_txn") or 0) - txn_amount, 0)
        status = ("paid" if reverted + debited >= effective_payable
                  else "partially_paid" if reverted > 0 else "received")
        result = update_header(
            db, "purchase_bills", bill_id,
            {"paid_paise": reverted, "paid_txn": reverted_txn, "status": status},
            firm_id=firm_id, client_id=client_id, actor=actor, expect={"paid_paise": raw_paid},
            before={"paid_paise": int(raw_paid or 0), "paid_txn": int(bill.get("paid_txn") or 0), "status": bill.get("status")},
            reason="a payment's allocation was undone")
        if result.data:
            return
    raise HTTPException(status_code=409, detail=f"Bill {bill_id} is being updated concurrently — please retry.")


def _payment_ap_relief(db, firm_id: str, client_id: str, payment: dict) -> int:
    """A payment's TRUE AP relief — amount_paise for a domestic payment; for a
    foreign payment, amount_paise (the CASH-rate total) is NOT what was debited
    from AP (the journal debits AP at the bill's frozen BOOKED rate) — the
    correction is fx_adjustments.base_delta_paise, exactly as
    vendor_statement_service derives it (task #102)."""
    amount = int(payment.get("amount_paise") or 0)
    fx_rows = (db.table("fx_adjustments").select("base_delta_paise")
               .eq("firm_id", firm_id).eq("client_id", client_id)
               .eq("document_type", "purchase_payment").eq("document_id", payment["id"])
               .execute().data or [])
    fx_delta = sum(int(r.get("base_delta_paise") or 0) for r in fx_rows)
    return amount + fx_delta


def _refuse_what_was_paid_back(row: dict, number: Optional[str], what: str) -> None:
    """A receipt or a payment part of which was refunded (POST-A-969) is not reversed over the refund: the refund would then have paid back money the books say was never there."""
    if int(row.get("refunded_paise") or 0) > 0:
        raise HTTPException(status_code=409, detail=(
            f"{rupee_text(int(row['refunded_paise']))} of {number or 'this ' + what} has been paid back, so it cannot be reversed. Undo the refund first, on the statement of "
            f"{'the customer' if what == 'receipt' else 'the supplier'}, and then reverse the {what}. Nothing was changed."))


def reverse_receipt(db, firm_id: str, receipt_id: str, reversal_date: str,
                    created_by: Optional[str] = None, *, actor: dict | None = None,
                    cheque_returned: dict | None = None) -> dict:
    """Undo a customer receipt: decrement every allocated invoice's paid_paise
    back down (CAS), void the receipt_allocations rows, reverse the posted
    journal (append-only, through the kernel), and mark the receipt reversed.
    Firm-scoped lookup (mirrors phase2_journal_service.reverse_entry) —
    client_id is read from the receipt row itself, not supplied by the caller.
    `cheque_returned` ({"narration", "reason"}) is given by `cheque_return_service`
    alone: the bank returned the cheque on `reversal_date`, so the row says that
    in the same write that marks it reversed.
    Raises HTTPException: 404 (not found in firm), 422 (already reversed / no
    journal to reverse), 409 (concurrent update / journal already reversed
    elsewhere)."""
    from services.phase2_journal_service import phase2_journal_service

    rows = (db.table("receipts").select("*")
            .eq("id", receipt_id).eq("firm_id", firm_id)
            .limit(1).execute().data or [])
    receipt = rows[0] if rows else None
    if not receipt:
        raise HTTPException(status_code=404, detail="Receipt not found")
    if receipt.get("is_reversed"):
        raise HTTPException(status_code=422, detail="This receipt has already been reversed")
    client_id = receipt["client_id"]
    _refuse_what_was_paid_back(receipt, receipt.get("receipt_no"), "receipt")

    period_validation_service.validate_posting_date(firm_id or "", reversal_date)

    # Python-side is_voided filter (not .eq()) — a row lacking the key
    # (impossible on the real NOT NULL DEFAULT false column, but common in
    # test doubles / any allocation inserted before migration 215) must be
    # treated as not-voided, not silently excluded (task #145/#148's lesson).
    _allocs = (db.table("receipt_allocations").select("*")
               .eq("receipt_id", receipt_id).execute().data or [])
    allocations = [a for a in _allocs if not a.get("is_voided")]
    for alloc in allocations:
        inv_id = alloc.get("sales_invoice_id")
        amt = int(alloc.get("allocated_paise") or 0)
        # task #227: allocated_txn (migration 236) is only ever set for a
        # foreign-currency allocation (create_foreign_receipt) — absent/None
        # for a plain-INR one, which never has a nonzero paid_txn anyway.
        txn_amt = int(alloc.get("allocated_txn") or 0)
        if inv_id and (amt > 0 or txn_amt > 0):
            _rollback_invoice_paid(db, firm_id, client_id, inv_id, amt, txn_amt, actor=actor)
    if allocations:
        privileged_for(db).table("receipt_allocations").update({"is_voided": True}).eq("receipt_id", receipt_id).execute()

    journal_id = receipt.get("journal_entry_id")
    if not journal_id:
        raise HTTPException(status_code=422, detail="No posted journal found for this receipt to reverse.")
    reversal_id = phase2_journal_service.reverse_entry(
        db, firm_id, journal_id, reversal_date,
        narration=(cheque_returned or {}).get("narration") or f"Reversal of receipt {receipt.get('receipt_no') or receipt_id}",
        created_by=created_by,
    )

    # An advance applied to an invoice later has an exchange difference of its own, and with the invoice owed again nothing was settled (POST-A-957).
    foreign_advance_service.reverse_exchange_entries(db, firm_id, foreign_advance_service.SIDES["receipt"], _allocs, reversal_date, created_by=created_by,
                                                     narration=f"Exchange difference undone with receipt {receipt.get('receipt_no') or receipt_id}")

    privileged_for(db).table("receipts").update({
        "is_reversed": True, "updated_at": _now(),
        "cheque_returned_on": reversal_date if cheque_returned else None,
        "cheque_return_reason": (cheque_returned or {}).get("reason"),
    }).eq("id", receipt_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()

    _logger.info("Reversed receipt %s (firm=%s client=%s), %d allocation(s) undone",
                receipt_id, firm_id, client_id, len(allocations))
    return {"id": receipt_id, "reversed": True, "invoices_adjusted": len(allocations), "journal_reversed": journal_id,
            "reversal_journal_id": reversal_id}


def reverse_payment(db, firm_id: str, payment_id: str, reversal_date: str,
                    created_by: Optional[str] = None, *, actor: dict | None = None,
                    cheque_returned: dict | None = None) -> dict:
    """Undo a vendor payment: decrement every settled bill's paid_paise back
    down (CAS), reverse the posted journal, and mark the payment reversed.
    Firm-scoped lookup, client_id read from the payment row itself. Raises
    HTTPException: 404, 422, 409 — same shape as reverse_receipt.

    Two payment shapes, both handled here:
    - Legacy single-bill (purchase_bill_id set): roll back that one bill using
      the payment's TRUE AP relief (booked-rate for a foreign payment, not its
      cash-rate amount_paise — see _payment_ap_relief).
    - Multi-bill (purchase_bill_id NULL, migration 226's
      purchase_payment_allocations): roll back EVERY non-voided allocation's
      bill by its own allocated_paise (already base-currency / booked-rate for
      both domestic and foreign — see purchase_payment_service), then void
      those allocation rows. Mirrors reverse_receipt's receipt_allocations
      handling exactly."""
    from services.phase2_journal_service import phase2_journal_service
    from services import tds_register_service

    rows = (db.table("purchase_payments").select("*")
            .eq("id", payment_id).eq("firm_id", firm_id)
            .limit(1).execute().data or [])
    payment = rows[0] if rows else None
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")
    if payment.get("is_reversed"):
        raise HTTPException(status_code=422, detail="This payment has already been reversed")
    client_id = payment["client_id"]
    _refuse_what_was_paid_back(payment, payment.get("payment_no"), "payment")

    period_validation_service.validate_posting_date(firm_id or "", reversal_date)

    bill_id = payment.get("purchase_bill_id")
    bills_adjusted: list = []
    allocations: list = []
    _allocs: list = []
    if bill_id:
        ap_relief = _payment_ap_relief(db, firm_id, client_id, payment)
        # task #227: for the legacy single-bill FOREIGN payment path
        # (routers/purchase_payments._create_foreign_payment), the ENTIRE
        # payment settles this one bill, so the payment row's own txn_amount
        # (the foreign amount paid) is exactly what was added to the bill's
        # paid_txn — no allocation table involved for this single-bill shape.
        # Absent/None for a plain-INR payment, which never set paid_txn.
        txn_amount = int(payment.get("txn_amount") or 0)
        if ap_relief > 0 or txn_amount > 0:
            _rollback_bill_paid(db, firm_id, client_id, bill_id, ap_relief, txn_amount, actor=actor)
        bills_adjusted = [bill_id]
    else:
        # Python-side is_voided filter (not .eq()) — a row lacking the key must
        # be treated as not-voided, not silently excluded (mirrors
        # reverse_receipt's identical guard, task #145/#148's lesson).
        _allocs = (db.table("purchase_payment_allocations").select("*")
                   .eq("purchase_payment_id", payment_id).execute().data or [])
        allocations = [a for a in _allocs if not a.get("is_voided")]
        for alloc in allocations:
            _bill_id = alloc.get("purchase_bill_id")
            amt = int(alloc.get("allocated_paise") or 0)
            # task #227: allocated_txn (migration 236) is only ever set for a
            # foreign allocation (create_foreign_payment_core) — see
            # reverse_receipt's identical handling.
            txn_amt = int(alloc.get("allocated_txn") or 0)
            if _bill_id and (amt > 0 or txn_amt > 0):
                _rollback_bill_paid(db, firm_id, client_id, _bill_id, amt, txn_amt, actor=actor)
                bills_adjusted.append(_bill_id)
        if allocations:
            privileged_for(db).table("purchase_payment_allocations").update({"is_voided": True}).eq("purchase_payment_id", payment_id).execute()

    journal_id = payment.get("journal_entry_id")
    if not journal_id:
        raise HTTPException(status_code=422, detail="No posted journal found for this payment to reverse.")
    reversal_id = phase2_journal_service.reverse_entry(
        db, firm_id, journal_id, reversal_date,
        narration=(cheque_returned or {}).get("narration") or f"Reversal of payment {payment.get('payment_no') or payment_id}",
        created_by=created_by,
    )

    # As on a receipt: the exchange difference of an advance applied later goes with the payment (POST-A-957).
    foreign_advance_service.reverse_exchange_entries(db, firm_id, foreign_advance_service.SIDES["payment"], _allocs, reversal_date, created_by=created_by,
                                                     narration=f"Exchange difference undone with payment {payment.get('payment_no') or payment_id}")

    privileged_for(db).table("purchase_payments").update({
        "is_reversed": True, "updated_at": _now(),
        "cheque_returned_on": reversal_date if cheque_returned else None,
        "cheque_return_reason": (cheque_returned or {}).get("reason"),
    }).eq("id", payment_id).eq("firm_id", firm_id).eq("client_id", client_id).execute()

    # AND THE REGISTER, because the deduction is undone. An advance withholds
    # under §194/§195 at the moment it is paid (migration 358), so reversing it
    # reverses the TDS credit in the journal above — and a deductee row left
    # behind would be filed on 26Q/27Q for tax that is no longer in the books,
    # which is the mirror of the missing row PUR-10 was about. Never raises: the
    # reversal itself is already committed by this point.
    tds_register_service.sync_for_payment(
        db, firm_id, client_id, {**payment, "is_reversed": True}, None)

    _logger.info("Reversed payment %s (firm=%s client=%s), bills=%s adjusted",
                payment_id, firm_id, client_id, bills_adjusted)
    return {"id": payment_id, "reversed": True, "bill_adjusted": bill_id, "bills_adjusted": bills_adjusted,
            "journal_reversed": journal_id, "reversal_journal_id": reversal_id}
