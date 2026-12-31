"""The day a bill is booked on, the supplier's own day, and the time left for its credit (CGST Act s.16(4))."""

from typing import Optional
from fastapi import HTTPException
from domain.purchases import supplier_date
from services.credit_terms import apply_credit_days_due_date, apply_due_date_credit_days
from services.period_validation_service import period_validation_service
from services import period_lock_service
from services.purchase_order_billing import order_a_bill_is_for
from core.ist_clock import ist_today


#: Said after the lock's own sentence: the date is right and the day in the books is what has to move.
_IT_CAN_BE_BOOKED_LATER = (" If this bill came late, keep the supplier's date and give a later day as the date in the books: its credit is then claimed in that month's GSTR-3B "
                           "(CGST Act section 16(4)).")


def _supplier_day(said, books_day) -> Optional[str]:
    """The supplier's date to store on a bill in the books on `books_day`, or a 422 where the two cannot stand together (`supplier_date`)."""
    day = supplier_date.settled(said, books_day)
    refusal = supplier_date.problem(day, str(books_day))
    if refusal:
        raise HTTPException(status_code=422, detail=refusal)
    return day


def _supplier_day_after_the_edit(data: dict, row: dict) -> None:
    """The supplier's date a draft will have after this edit, written onto `data` where the edit moves either day. A received bill never reaches here with one: both
    days are locked content. A draft moved to its invoice's own day is no longer late, so the second date is taken off."""
    if "supplier_invoice_date" not in data and not data.get("bill_date"):
        return
    said = data["supplier_invoice_date"] if "supplier_invoice_date" in data else row.get("supplier_invoice_date")
    data["supplier_invoice_date"] = _supplier_day(said, data.get("bill_date") or row.get("bill_date"))


def _what_the_new_lines_may_claim_and_bill(db, firm_id: str, row: dict, data: dict, figures: dict) -> None:
    """The time for the credit, and the purchase order the new lines bill (POST-B-210), asked before any of them is written."""
    data["purchase_order_id"] = order_a_bill_is_for(db, firm_id, str(row.get("client_id") or ""), row.get("vendor_id"), figures["computed_lines"])
    _late_credit_after_the_edit(db, firm_id, row, data, figures)


def _late_credit_after_the_edit(db, firm_id: str, row: dict, data: dict, figures: dict) -> None:
    """Section 16(4) asked of the draft as it will be after this edit; `figures` holds its tax."""
    after = {**row, **data}
    _late_credit_window(db, firm_id, str(row.get("client_id") or ""), after.get("supplier_invoice_date"), str(after.get("bill_date") or ""), credit_paise=_claimable(figures))


def _keep_the_terms_in_step(data: dict, row: dict) -> None:
    """The due date and the credit days, whichever of the two was edited, counted from the supplier's invoice."""
    if data.get("credit_days") is not None or data.get("due_date"):
        base_date = supplier_date.document_day({**row, **data})
        apply_credit_days_due_date(data, base_date)
        apply_due_date_credit_days(data, base_date)


def _assert_the_edited_days_are_open(db, firm_id: str, row: dict, data: dict) -> None:
    """The year locks and the filed GSTR-3B, asked of the day a bill has and of the day an edit moves it to.

    A bill inside a filed period carries credit already claimed in that GSTR-3B. A DRAFT is in no return and has posted nothing, so one that is being moved is asked about
    the new day alone: a June draft found after June was filed is moved to an open day and keeps its supplier's date (POST-A-964)."""
    draft, moved = row.get("status") == "draft", data.get("bill_date")
    for day in ([moved] if draft and moved else [row.get("bill_date"), moved]):
        if day:
            period_validation_service.validate_posting_date(firm_id, day)
            period_lock_service.assert_open(db, firm_id, row.get("client_id"), day, only_in_gstr3b=True, and_say=_IT_CAN_BE_BOOKED_LATER if draft else "")


def _claimable(computed: dict) -> int:
    """The input tax a bill claims: its tax less what its lines mark as not claimable."""
    return sum(int(computed.get(f"{h}_paise") or 0) - int(computed.get(f"ineligible_itc_{h}_paise") or 0) for h in ("igst", "cgst", "sgst", "cess"))


def _late_credit_window(db, firm_id: str, client_id: str, supplier_day: Optional[str], books_day: str, *, credit_paise: int) -> Optional[dict]:
    """Section 16(4)'s window for a bill that came late, or a 422 where its credit's time ended before the day in the books. Nothing is read for a bill that is not late."""
    if not supplier_day:
        return None
    from services.gst_amendment_service import annual_returns_filed_safely
    window = supplier_date.credit_window(supplier_day, books_day, annual_returns_filed=annual_returns_filed_safely(db, firm_id, client_id))
    refusal = supplier_date.credit_problem(window, credit_paise=credit_paise)
    if refusal:
        raise HTTPException(status_code=422, detail=refusal)
    return window


def _dated_for_the_books(firm_id: str, client_id: str, document_day: str) -> dict:
    """The dates a draft made from a document takes: the document's own day, or, where that day's GSTR-3B is filed or its year closed, today with the document's day
    beside it (POST-A-964). A check that could not run is left to the create door, which refuses in its own words."""
    if not document_day:
        return {"bill_date": document_day}
    from core.supabase_client import get_supabase
    reason = period_lock_service.lock_reason(get_supabase(), firm_id, client_id, document_day, only_in_gstr3b=True)
    if reason is None or reason == period_lock_service.UNVERIFIABLE:
        return {"bill_date": document_day}
    return {"bill_date": ist_today().isoformat(), "supplier_invoice_date": document_day}
