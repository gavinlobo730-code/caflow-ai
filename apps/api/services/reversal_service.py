"""Undo a customer receipt or a supplier payment (task #102).

cancel_invoice / cancel_purchase_bill refuse to cancel a document once a receipt/payment has been applied to it ("Reverse the receipt(s)/payment(s) first"): this module is that
reversal path.

IT IS ONE DATABASE TRANSACTION (POST-A-971, migration 1009). `reverse_settlement_atomic` gives every invoice or bill back what it was paid, voids the allocations, posts the reversal
and those of the exchange differences recognised on it later, and marks the document reversed. It was several writes, so a request that died in the
middle left the books between the two states. What is asked of the person is asked here, in words, from a read; the function asks the same again under its locks (`services/settlement_door.py`).

A reversed document's row and its allocations stay, the rows marked `is_voided`: they are the record of what was settled and undone (migration 215), and
`customer_statement_service` stops counting them.
"""
import logging
from typing import Any, Callable, Mapping, Optional

from fastapi import HTTPException

from domain.day_text import day_text
from domain.money_sentence import rupee_text
from services import foreign_advance_service
from services.period_validation_service import period_validation_service
from services.settlement_door import PAYMENT, RECEIPT, UNCHANGED, through_the_door

_logger = logging.getLogger("caflow.reversal")


def _refuse_what_was_paid_back(row: dict, number: Optional[str], what: str) -> None:
    """A receipt or a payment part of which was refunded (POST-A-969) is not reversed over the refund: the refund would then have paid back money the books say was never there."""
    if int(row.get("refunded_paise") or 0) > 0:
        raise HTTPException(status_code=409, detail=(
            f"{rupee_text(int(row['refunded_paise']))} of {number or 'this ' + what} has been paid back, so it cannot be reversed. Undo the refund first, on the statement of "
            f"{'the customer' if what == RECEIPT else 'the supplier'}, and then reverse the {what}. Nothing was changed."))


def _refuse_a_day_before_it(day: str, dated: Any, number: Optional[str], what: str) -> None:
    if dated and str(day)[:10] < str(dated)[:10]:
        raise HTTPException(status_code=422, detail=(
            f"{number or 'This ' + what} is dated {day_text(dated)}, so it cannot be reversed on {day_text(day)}. {UNCHANGED}"))


def _undo(db: Any, firm_id: str, kind: str, row_id: str, reversal_date: str, created_by: Optional[str], cheque_returned: Optional[Mapping],
          read: Callable[[], Optional[dict]], allocations_of: Callable[[], list[dict]]) -> tuple[dict, list[dict], dict]:
    """(the row as it was, its allocations as they were, the function's answer). `read` and `allocations_of` are the caller's own reads of its own tables."""
    from services.phase2_journal_service import phase2_journal_service
    kept: dict = {}

    def build() -> tuple[str, dict]:
        row = read()
        if not row:
            raise HTTPException(status_code=404, detail=f"{kind.capitalize()} not found")
        if row.get("is_reversed"):
            raise HTTPException(status_code=422, detail=f"This {kind} has already been reversed")
        number = row.get("receipt_no") or row.get("payment_no")
        _refuse_what_was_paid_back(row, number, kind)
        _refuse_a_day_before_it(reversal_date, row.get("receipt_date") or row.get("payment_date"), number, kind)
        period_validation_service.validate_posting_date(firm_id or "", reversal_date)
        if not row.get("journal_entry_id"):
            raise HTTPException(status_code=422, detail=f"No posted journal found for this {kind} to reverse.")
        allocations = allocations_of()
        entry, lines = phase2_journal_service.mirror_of(
            db, firm_id, row["journal_entry_id"], reversal_date, created_by=created_by,
            narration=(cheque_returned or {}).get("narration") or f"Reversal of {kind} {number or row_id}")
        # What was applied to a document later has an exchange difference of its own, and with the document owed again nothing was settled (POST-A-957).
        exchange = foreign_advance_service.undoing_the_exchange_entries(
            db, firm_id, allocations, reversal_date, created_by=created_by, narration=f"Exchange difference undone with {kind} {number or row_id}")
        kept.update(row=row, allocations=allocations)
        return row["client_id"], {
                "p_undo": {"kind": kind, "id": row_id, "firm_id": firm_id, "client_id": row["client_id"], "reversed_on": str(reversal_date)[:10], "created_by": created_by,
                           "cheque_returned": bool(cheque_returned), "cheque_return_reason": (cheque_returned or {}).get("reason")},
                "p_journal_entry": entry, "p_journal_lines": lines, "p_exchange": exchange}

    done = through_the_door(db, "reverse_settlement_atomic", build, firm_id=firm_id, what=kind)
    return kept["row"], kept["allocations"], done


def reverse_receipt(db, firm_id: str, receipt_id: str, reversal_date: str,
                    created_by: Optional[str] = None, *, cheque_returned: dict | None = None) -> dict:
    """Undo a customer receipt, in one database transaction: every invoice it settled is owed again, the entry is reversed, and the receipt says it was undone.
    Firm-scoped lookup (mirrors phase2_journal_service.reverse_entry): client_id is read from the receipt row itself, not supplied by the caller.
    `cheque_returned` ({"narration", "reason"}) is given by `cheque_return_service` alone: the bank returned the cheque on `reversal_date`, so the row says that in the same write.
    Raises HTTPException: 404 (not found in firm), 422 (already reversed / no journal to reverse / a day before the receipt's own), 409 (part of it was paid back / it moved)."""
    def read() -> Optional[dict]:
        rows = db.table("receipts").select("*").eq("id", receipt_id).eq("firm_id", firm_id).limit(1).execute().data or []
        return rows[0] if rows else None

    def allocations_of() -> list[dict]:
        return db.table("receipt_allocations").select("*").eq("receipt_id", receipt_id).execute().data or []

    receipt, allocations, done = _undo(db, firm_id, RECEIPT, receipt_id, reversal_date, created_by, cheque_returned, read, allocations_of)
    adjusted = len([a for a in allocations if not a.get("is_voided")])
    _logger.info("Reversed receipt %s (firm=%s client=%s), %d allocation(s) undone", receipt_id, firm_id, receipt["client_id"], adjusted)
    return {"id": receipt_id, "reversed": True, "invoices_adjusted": adjusted, "journal_reversed": receipt["journal_entry_id"], "reversal_journal_id": done.get("journal_entry_id")}


def reverse_payment(db, firm_id: str, payment_id: str, reversal_date: str,
                    created_by: Optional[str] = None, *, cheque_returned: dict | None = None) -> dict:
    """Undo a supplier payment, in one database transaction: the mirror of `reverse_receipt`.

    A payment is in one of two shapes and the function knows both: one recorded against a single bill (`purchase_bill_id`), which settled it at the bill's own booked rate (the cash, and
    the realised difference between the two), and one that settles several through `purchase_payment_allocations` (migration 226)."""
    from services import tds_register_service

    def read() -> Optional[dict]:
        rows = db.table("purchase_payments").select("*").eq("id", payment_id).eq("firm_id", firm_id).limit(1).execute().data or []
        return rows[0] if rows else None

    def allocations_of() -> list[dict]:
        return db.table("purchase_payment_allocations").select("*").eq("purchase_payment_id", payment_id).execute().data or []

    payment, allocations, done = _undo(db, firm_id, PAYMENT, payment_id, reversal_date, created_by, cheque_returned, read, allocations_of)
    bill_id, client_id = payment.get("purchase_bill_id"), payment["client_id"]
    bills_adjusted = [bill_id] if bill_id else [a["purchase_bill_id"] for a in allocations if a.get("purchase_bill_id") and not a.get("is_voided")]

    # AND THE REGISTER, because the deduction is undone. An advance withholds under §194/§195 at the moment it is paid (migration 358), so reversing it reverses the TDS credit in the
    # entry, and a deductee row left behind would be filed on 26Q/27Q for tax that is no longer in the books, which is the mirror of the missing row PUR-10 was about. Never raises: the
    # reversal itself is already committed by this point, and a row its document no longer carries is named on the register's list.
    tds_register_service.sync_for_payment(db, firm_id, client_id, {**payment, "is_reversed": True}, None)

    _logger.info("Reversed payment %s (firm=%s client=%s), bills=%s adjusted", payment_id, firm_id, client_id, bills_adjusted)
    return {"id": payment_id, "reversed": True, "bill_adjusted": bill_id, "bills_adjusted": bills_adjusted,
            "journal_reversed": payment["journal_entry_id"], "reversal_journal_id": done.get("journal_entry_id")}
