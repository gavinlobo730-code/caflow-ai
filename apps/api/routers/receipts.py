"""Customer receipts — partial receipts, allocation against invoices, outstanding tracking.

The receipt-creation engine lives in services.receipt_service (create_receipt_core);
this router is a thin wrapper over it so that online payments (Phase 4.6) reuse the
identical engine — no duplicated receipt math, no parallel AR.
"""
import os
import logging
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from models.answers import answers
from models.money_answers import ReceiptDetail, ReceiptRow
from models.common import api_response
from models.invoices import ReceiptIn, ReceiptAllocationsUpdateIn
from models.accounting import ChequeReturnedIn, JournalReversalIn
from core.exceptions import document_failure_detail, document_failure_status, log_door_failure
from core.db_provider import privileged_for
from core.permissions import rbac
from core.authz import assert_client_access, can_access_client
from core.query_day import query_day
from services.audit_service import log_event
from services.document_header_writer import update_header
from services import foreign_advance_service, receipt_service
from services import cheque_return_service, reversal_service
# Re-exported for backward compat — collections_service and tests import these here.
from services.receipt_service import MOCK_RECEIPTS, MOCK_RECEIPT_ALLOCATIONS
from domain.accounting.payment_account import stamp as _stamp_posting_account, stamp_all as _stamp_posting_accounts
from domain.money_sentence import rupee_text
from services import idempotency  # POST-B-279: a save sent again with the same key makes no second document

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.receipts")

router = APIRouter(prefix="/api/receipts", tags=["receipts"])

#: What a person reads when they try to re-allocate a receipt in a foreign currency (POST-A-576): re-allocation moves rupees only.
FOREIGN_RECEIPT_IS_NOT_REALLOCATED = (
    "This receipt is in {currency}. What is left of it is put against an invoice in {currency}, not in rupees: use Apply on the receipt. To take it "
    "off an invoice it already settled, reverse the receipt and record it again. Nothing was changed.")


def _currency_of(row: dict) -> str:
    return (str(row.get("txn_currency") or "").strip() or "INR").upper()


def _refuse_a_foreign_receipt(receipt: dict) -> None:
    """Re-allocation moves rupees only, so a receipt in a foreign currency is refused in words (POST-A-576)."""
    if _currency_of(receipt) != "INR":
        raise HTTPException(status_code=422, detail=FOREIGN_RECEIPT_IS_NOT_REALLOCATED.format(currency=_currency_of(receipt)))


def _refuse_a_receipt_that_wrote_off(receipt: dict) -> None:
    """A receipt that wrote part of an invoice off (POST-B-172) wrote off the rest of THOSE invoices; moving its allocations would move
    the write-off onto invoices it was never about, or leave it as a credit the customer holds. It is reversed and recorded again."""
    if int(receipt.get("writeoff_paise") or 0):
        raise HTTPException(status_code=422, detail=(
            "This receipt wrote part of an invoice off, so its allocations are not moved: the write-off belongs to the invoices it "
            "settled. Reverse the receipt and record it again to apply it differently."))


def _refuse_a_foreign_invoice(invoice: dict, invoice_id: str) -> None:
    """A rupee receipt is not re-allocated onto an invoice billed in a foreign currency (POST-A-576)."""
    if _currency_of(invoice) != "INR":
        raise HTTPException(status_code=422, detail=receipt_service.rupee_receipt_against_a_foreign_invoice(
            invoice.get("invoice_no") or invoice_id, _currency_of(invoice)))


def _refuse_another_customers_invoice(invoice: dict, invoice_id: str, receipt: dict) -> None:
    """A receipt is not re-allocated onto an invoice issued to another customer of the same client (POST-A-580)."""
    if receipt.get("customer_id") and invoice.get("customer_id") != receipt.get("customer_id"):
        raise HTTPException(status_code=422, detail=receipt_service.invoice_of_another_customer(
            invoice.get("invoice_no") or invoice_id, "changed"))


def _adjust_invoice_paid(db, firm_id: str, client_id: str, inv_id: str, delta_paise: int,
                         max_retries: int = 5, *, actor: dict | None = None) -> None:
    """Apply a signed delta to an invoice's paid_paise and recompute status.
    Integer paise; paid clamped at >= 0. Used to REVERSE then RE-APPLY a receipt's
    allocations on re-allocation so paid_paise is recomputed from scratch and never
    inflated (H3), and by reversal_service.reverse_receipt to undo a receipt's
    allocations entirely. F1: the lookup AND update are scoped to (firm_id,
    client_id) so a receipt can never read or mutate another firm's/client's invoice.

    task #102: CAS-guarded (a compare-and-set on the invoice's paid amount, retried) — a
    plain read-then-write here raced with any CONCURRENT write to the same
    invoice's paid_paise (a payment/receipt CAS claim, or a second re-allocation
    request), silently losing whichever wrote second.
    """
    if not inv_id or delta_paise == 0:
        return
    for _attempt in range(max_retries):
        inv_resp = (db.table("client_sales_invoices")
                    .select("total_paise,paid_paise,credited_paise,debit_note_paise,status")
                    .eq("id", inv_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute())
        if not inv_resp.data:
            return
        inv = inv_resp.data[0]
        raw_paid = inv.get("paid_paise")  # CAS guard must match this exact stored value
        # Debit notes (CGST Act §34(3)) raise the ceiling; credit notes settle part
        # of it. The settlement threshold is paid + credited >= (total + debit
        # notes), matching create_receipt_core and the settle_receipt_atomic RPC.
        total = int(inv.get("total_paise", 0) or 0) + int(inv.get("debit_note_paise", 0) or 0)
        credited = int(inv.get("credited_paise", 0) or 0)
        new_paid = int(raw_paid or 0) + delta_paise
        if new_paid < 0:
            new_paid = 0
        status = ("paid" if (total > 0 and new_paid + credited >= total)
                  else ("partially_paid" if new_paid > 0 else "issued"))
        result = update_header(
            db, "client_sales_invoices", inv_id, {"paid_paise": new_paid, "status": status},
            firm_id=firm_id, client_id=client_id, actor=actor, expect={"paid_paise": raw_paid},
            before={"paid_paise": int(raw_paid or 0), "status": inv.get("status")})
        if result.data:
            return
        # Lost the race — retry against the now-current paid_paise.
    raise HTTPException(status_code=409, detail=f"Invoice {inv_id} is being updated concurrently — please retry.")


def _assert_receipt_scope(current_user: dict, receipt_id: str) -> dict:
    """Resolve receipt_id to its row and verify the caller's client-assignment
    scope. One fixed 404 covers both a missing row and one outside the
    caller's assigned book (message-oracle), matching the pre-existing
    "Receipt {id} not found" text every handler here already used."""
    if _USE_MOCK:
        rcpt = next((r for r in MOCK_RECEIPTS if r["id"] == receipt_id), None)
        # The mock branch used to check neither the firm NOR the assignment, so
        # it diverged from the real branch below on the very thing this helper
        # exists to enforce — and _USE_MOCK is exactly the mode the in-memory
        # test run uses, so no test could catch it.
        if not rcpt or rcpt.get("firm_id") not in (None, current_user.get("firm_id")):
            raise HTTPException(status_code=404, detail=f"Receipt {receipt_id} not found")
        if not can_access_client(current_user, rcpt.get("client_id")):
            raise HTTPException(status_code=404, detail=f"Receipt {receipt_id} not found")
        return rcpt

    from core.supabase_client import get_supabase
    db = get_supabase()
    resp = db.table("receipts").select("*").eq("id", receipt_id).eq("firm_id", current_user["firm_id"]).limit(1).execute()
    if not resp.data:
        raise HTTPException(status_code=404, detail=f"Receipt {receipt_id} not found")
    receipt = resp.data[0]
    if not can_access_client(current_user, receipt.get("client_id")):
        raise HTTPException(status_code=404, detail=f"Receipt {receipt_id} not found")
    return receipt


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/", responses=answers(list[ReceiptRow]))
def list_receipts(
    client_id: str = Query(..., description="CA client ID — required"),
    customer_id: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None, description="Filter by receipt_date >= from_date (YYYY-MM-DD)"),
    to_date: Optional[str] = Query(None, description="Filter by receipt_date <= to_date (YYYY-MM-DD)"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """List receipts, optionally filtered by customer and date range."""
    assert_client_access(current_user, client_id)
    from_date = query_day(from_date, "from_date")
    to_date = query_day(to_date, "to_date")
    try:
        if _USE_MOCK:
            result = [r for r in MOCK_RECEIPTS if r["client_id"] == client_id]
            if customer_id:
                result = [r for r in result if r.get("customer_id") == customer_id]
            if from_date:
                result = [r for r in result if r.get("receipt_date", "") >= from_date]
            if to_date:
                result = [r for r in result if r.get("receipt_date", "") <= to_date]
            result = result[offset:offset + limit]
            return api_response(True, _stamp_posting_accounts(result))

        from core.supabase_client import get_supabase
        db = get_supabase()
        q = db.table("receipts").select("*").eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
        if customer_id:
            q = q.eq("customer_id", customer_id)
        if from_date:
            q = q.gte("receipt_date", from_date)
        if to_date:
            q = q.lte("receipt_date", to_date)
        resp = q.order("receipt_date", desc=True).range(offset, offset + limit - 1).execute()
        return api_response(True, _stamp_posting_accounts(resp.data or []))
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "list_receipts")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="complete the receipt")) from e


@router.get("/exchange-differences")
def list_exchange_differences(
    client_id: str = Query(..., description="CA client ID — required"),
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """The realised exchange difference of each of a client's foreign-currency receipts, by receipt (POST-A-752).

    A foreign-currency receipt relieves each invoice at the invoice's own booked rate, and the gap from the rate the money came in at
    goes to the foreign exchange account, written with the receipt in one transaction (`settle_receipt_atomic`, migration 781) as an
    `fx_adjustments` row (kind realized, document type receipt, a gain positive), and so does each part of an advance applied to an invoice later
    (POST-A-957, document type receipt_allocation). So the receipt's Allocated plus Unallocated is not its
    Amount, and the Receipts tab shows this figure beside them. The browser reads no FX record table (POST-A-299), so the figure is
    served here, under the caller's own client scope. A foreign receipt with no row had no difference: the function writes none for a
    nil. Mock mode records no FX row at all, so it answers with none."""
    assert_client_access(current_user, client_id)
    try:
        if _USE_MOCK:
            return api_response(True, {"differences": []})
        from core.supabase_client import get_supabase
        from core.db_paging import fetch_all
        db = get_supabase()
        rows = fetch_all(lambda: db.table("fx_adjustments").select("id, document_id, base_delta_paise")
                         .eq("firm_id", current_user["firm_id"]).eq("client_id", client_id)
                         .eq("document_type", "receipt").eq("kind", "realized"))
        by_receipt: dict[str, int] = {}
        for r in rows:
            if r.get("document_id"):
                by_receipt[r["document_id"]] = by_receipt.get(r["document_id"], 0) + int(r.get("base_delta_paise") or 0)
        for receipt_id, paise in foreign_advance_service.applied_differences(db, current_user["firm_id"], client_id).items():
            by_receipt[receipt_id] = by_receipt.get(receipt_id, 0) + paise
        return api_response(True, {"differences": [{"receipt_id": k, "base_delta_paise": v} for k, v in by_receipt.items()]})
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "list_exchange_differences")
        raise HTTPException(status_code=document_failure_status(e),
                            detail=document_failure_detail(e, action="read the receipts' exchange differences")) from e


@router.post("/")
def create_receipt(
    data: ReceiptIn,
    current_user: dict = Depends(rbac("accounting", "write")),
    idempotency_key: Annotated[Optional[str], Header(alias=idempotency.HEADER)] = None,
):
    """The same save sent again with the same key returns the first answer and makes no second document (POST-B-279,
    `services/idempotency.run_once`); without a key it runs as before. The client's scope is asked before the key is claimed."""
    assert_client_access(current_user, data.client_id)
    return idempotency.run_once(idempotency.store(), key=idempotency_key, current_user=current_user, operation="receipt.create",
                                body=data.model_dump(), make=lambda: _create_receipt(data, current_user))


def _create_receipt(data: ReceiptIn, current_user: dict):
    """
    Create a customer receipt with optional invoice allocations. Thin wrapper over
    services.receipt_service.create_receipt_core — the single receipt engine
    (validation → receipt no → AR update → allocations → journal → audit → timeline).
    All amounts in integer paise.
    """
    assert_client_access(current_user, data.client_id)
    try:
        db = None
        if not _USE_MOCK:
            from core.supabase_client import get_supabase
            db = get_supabase()
        result = receipt_service.create_receipt_core(
            firm_id=current_user.get("firm_id"),
            data=data.model_dump(),
            actor=current_user,
            db=db,
        )
        # D14, 24-09-2026: the CA is told HERE as well as on the row, because
        # this is the moment it is cheapest to fix — the document is open, the
        # account is one field away, and nothing has been reconciled against it
        # yet. `PaymentAccount.is_fallback` and `.reason` have been computed
        # since ACC-03 and reached no caller at all.
        return api_response(True, _stamp_posting_account(result) if isinstance(result, dict) else result)
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "create_receipt")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="complete the receipt")) from e


@router.get("/{receipt_id}", responses=answers(ReceiptDetail))
def get_receipt(
    receipt_id: str,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """Get a receipt with its allocations."""
    try:
        receipt = _assert_receipt_scope(current_user, receipt_id)
        if _USE_MOCK:
            allocs = [a for a in MOCK_RECEIPT_ALLOCATIONS if a.get("receipt_id") == receipt_id]
            return api_response(True, _stamp_posting_account({**receipt, "allocations": allocs}))

        from core.supabase_client import get_supabase
        db = get_supabase()
        allocs_resp = db.table("receipt_allocations").select("*").eq("receipt_id", receipt_id).execute()
        receipt["allocations"] = allocs_resp.data or []
        return api_response(True, _stamp_posting_account(receipt))
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "get_receipt")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="complete the receipt")) from e


def _what_went_back(receipt: dict, settles_paise: int, asked: int) -> int:
    """What was paid back to the customer of a receipt, which is not there to allocate (POST-A-969): refused where the invoices asked for would need it."""
    refunded = int(receipt.get("refunded_paise") or 0)
    if asked > settles_paise - refunded:
        raise HTTPException(status_code=422, detail=(
            f"{rupee_text(refunded)} of this receipt has been paid back to the customer, so {rupee_text(settles_paise - refunded)} of it can go to invoices, and these "
            f"come to {rupee_text(asked)}. Nothing was changed."))
    return refunded


@router.patch("/{receipt_id}/allocate")
def update_allocations(
    receipt_id: str,
    data: ReceiptAllocationsUpdateIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """
    Add or update allocations for a receipt.
    Body: {allocations: [{sales_invoice_id, allocated_paise}]}
    Validates total allocated does not exceed receipt amount.
    """
    try:
        allocations = [a.model_dump() for a in data.allocations]
        # F1 fix: scope the receipt to the caller's firm AND client-assignment —
        # cannot touch another firm's receipt, nor an unassigned staff member's
        # client's receipt.
        rcpt = _assert_receipt_scope(current_user, receipt_id)

        if _USE_MOCK:
            total_allocated = sum(int(a.get("allocated_paise", 0)) for a in allocations)
            if total_allocated > rcpt["amount_paise"]:
                raise HTTPException(status_code=422, detail="Allocated amount exceeds receipt amount")
            # Update mock allocations
            MOCK_RECEIPT_ALLOCATIONS[:] = [
                a for a in MOCK_RECEIPT_ALLOCATIONS if a.get("receipt_id") != receipt_id
            ]
            for alloc in allocations:
                alloc["receipt_id"] = receipt_id
                MOCK_RECEIPT_ALLOCATIONS.append(alloc)
            return api_response(True, {"receipt_id": receipt_id, "allocations": allocations})

        from core.supabase_client import get_supabase
        db = get_supabase()

        firm_id = current_user.get("firm_id")
        receipt_client_id = rcpt.get("client_id")
        # POST-A-576. Everything below moves RUPEES only (an invoice's paid_paise, never its paid_txn), which is right for a rupee
        # receipt on rupee invoices and wrong for anything in a foreign currency: a foreign receipt's allocations would be reversed
        # and re-applied in rupees with the foreign amounts left where they were. Until re-allocation carries both amounts it
        # refuses a foreign receipt here, and a foreign invoice below, in words.
        _refuse_a_foreign_receipt(rcpt)
        _refuse_a_receipt_that_wrote_off(rcpt)
        amount_paise    = int(rcpt["amount_paise"])
        tds_paise       = int(rcpt.get("tds_paise") or 0)
        total_allocated = sum(int(a.get("allocated_paise", 0)) for a in allocations)
        # Cap at the SETTLEMENT value (cash + customer-deducted TDS), matching
        # the creation path — a §194J receipt of ₹98,000 cash + ₹2,000 TDS
        # settles ₹1,00,000 of invoices; capping at cash alone silently
        # reopened invoices by the TDS on every re-allocation.
        if total_allocated > amount_paise + tds_paise:
            raise HTTPException(status_code=422, detail="Allocated amount exceeds receipt amount")
        refunded = _what_went_back(rcpt, amount_paise + tds_paise, total_allocated)

        # This receipt's PRIOR allocations (reversed below before re-applying)
        # — also needed per invoice so the over-application check measures the
        # invoice's outstanding as it will be AFTER that reversal.
        prior = (db.table("receipt_allocations").select("sales_invoice_id, allocated_paise")
                 .eq("receipt_id", receipt_id).execute().data) or []
        prior_by_invoice: dict = {}
        for old in prior:
            k = old.get("sales_invoice_id")
            prior_by_invoice[k] = prior_by_invoice.get(k, 0) + int(old.get("allocated_paise", 0) or 0)

        # Requested totals per invoice (duplicate rows summed, mirroring the
        # atomic creation RPC's pre-aggregation).
        requested_by_invoice: dict = {}
        for alloc in allocations:
            inv_id = alloc.get("sales_invoice_id")
            amt = int(alloc.get("allocated_paise", 0) or 0)
            if inv_id and amt > 0:
                requested_by_invoice[inv_id] = requested_by_invoice.get(inv_id, 0) + amt

        # F1: every allocation must target an invoice in THIS receipt's
        # firm+client books; and (H3 follow-up) no allocation may exceed the
        # invoice's live outstanding (total − paid − credited, plus whatever
        # THIS receipt already had on it, since that is reversed first) — the
        # old code had no per-invoice cap at all, so a ₹1,00,000 receipt
        # re-allocated onto a ₹50,000 invoice drove paid_paise to double the
        # invoice total.
        for inv_id, req_amt in requested_by_invoice.items():
            chk = (db.table("client_sales_invoices")
                   .select("id, status, total_paise, paid_paise, credited_paise, debit_note_paise, txn_currency, invoice_no, customer_id")
                   .eq("id", inv_id).eq("firm_id", firm_id).eq("client_id", receipt_client_id)
                   .limit(1).execute())
            if not chk.data:
                raise HTTPException(status_code=422, detail=f"Invoice {inv_id} is not part of this client's books.")
            inv = chk.data[0]
            _refuse_another_customers_invoice(inv, inv_id, rcpt)
            if inv.get("status") in ("draft", "cancelled"):
                raise HTTPException(status_code=422,
                    detail=f"Invoice {inv.get('invoice_no') or inv_id} is {inv.get('status')} and cannot receive a payment.")
            _refuse_a_foreign_invoice(inv, inv_id)
            # (total + debit notes) is the true ceiling (CGST Act §34(3)).
            outstanding = (int(inv.get("total_paise") or 0) + int(inv.get("debit_note_paise") or 0)
                           - int(inv.get("paid_paise") or 0)
                           - int(inv.get("credited_paise") or 0)
                           + prior_by_invoice.get(inv_id, 0))
            if req_amt > outstanding:
                raise HTTPException(
                    status_code=422,
                    detail=f"Allocation ({rupee_text(req_amt)}) exceeds the invoice's outstanding ({rupee_text(max(outstanding,0))}).")

        # H3 fix: reverse this receipt's PRIOR allocations before re-applying, so
        # invoice.paid_paise is recomputed from scratch and never inflated by
        # repeated re-allocation. (Previously the old allocation rows were deleted
        # but their amounts were never subtracted from paid_paise.)
        for old in prior:
            _adjust_invoice_paid(db, firm_id, receipt_client_id, old.get("sales_invoice_id"), -int(old.get("allocated_paise", 0) or 0), actor=current_user)
        privileged_for(db).table("receipt_allocations").delete().eq("receipt_id", receipt_id).execute()

        alloc_payloads = []
        for alloc in allocations:
            inv_id    = alloc.get("sales_invoice_id")
            alloc_amt = int(alloc.get("allocated_paise", 0))
            if not inv_id or alloc_amt <= 0:
                continue
            alloc_payloads.append({
                "receipt_id":       receipt_id,
                "sales_invoice_id": inv_id,
                "allocated_paise":  alloc_amt,
            })
            _adjust_invoice_paid(db, firm_id, receipt_client_id, inv_id, alloc_amt, actor=current_user)

        if alloc_payloads:
            privileged_for(db).table("receipt_allocations").insert(alloc_payloads).execute()

        # Update unallocated balance — settlement basis (cash + TDS), matching
        # create_receipt_core's "unallocated_paise = settlement - allocated".
        unallocated = amount_paise + tds_paise - refunded - total_allocated
        privileged_for(db).table("receipts").update({"unallocated_paise": unallocated}).eq("id", receipt_id).eq("firm_id", firm_id).eq("client_id", receipt_client_id).execute()

        log_event(
            current_user.get("firm_id", ""), "receipt", receipt_id,
            "update", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"),
            new_data={"allocations": alloc_payloads, "unallocated_paise": unallocated},
        )
        return api_response(True, {"receipt_id": receipt_id, "allocations": alloc_payloads, "unallocated_paise": unallocated})
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "update_allocations")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="complete the receipt")) from e


@router.post("/{receipt_id}/cheque-returned")
def receipt_cheque_returned(
    receipt_id: str,
    data: ChequeReturnedIn,
    current_user: dict = Depends(rbac("accounting", "approve")),
):
    """The bank returned this receipt's cheque unpaid (POST-B-234): the receipt is undone on that day and says why, and its invoices are
    owed again. The same permission a reversal asks, because it is one."""
    if _USE_MOCK:
        return api_response(True, {"id": receipt_id, "reversed": True, "cheque_returned_on": data.returned_on, "mock": True})
    try:
        _assert_receipt_scope(current_user, receipt_id)
        from core.supabase_client import get_supabase
        result = cheque_return_service.return_document(
            get_supabase(), current_user["firm_id"], cheque_return_service.RECEIPT, receipt_id, returned_on=data.returned_on,
            reason=data.reason, charge_paise=data.charge_paise, actor=current_user)
        log_event(
            current_user.get("firm_id", ""), "receipt", receipt_id,
            "cheque_returned", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"), new_data=result,
        )
        return api_response(True, result)
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "receipt_cheque_returned")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="record the returned cheque")) from e


@router.post("/{receipt_id}/reverse")
def reverse_receipt(
    receipt_id: str,
    data: JournalReversalIn,
    current_user: dict = Depends(rbac("accounting", "approve")),
):
    """Reverse a customer receipt — Partner only (task #102). Decrements every
    allocated invoice's paid_paise back down, reverses the posted GL journal
    (append-only), and marks the receipt reversed. This is the missing step
    cancel_invoice's "receipts applied" guard has always pointed callers to."""
    if _USE_MOCK:
        return api_response(True, {"id": receipt_id, "reversed": True, "mock": True})
    try:
        _assert_receipt_scope(current_user, receipt_id)
        from core.supabase_client import get_supabase
        db = get_supabase()
        result = reversal_service.reverse_receipt(
            db, current_user["firm_id"], receipt_id, data.reversal_date, created_by=current_user.get("id"),
            actor=current_user,
        )
        log_event(
            current_user.get("firm_id", ""), "receipt", receipt_id,
            "reverse", actor_id=current_user.get("auth_user_id"),
            actor_email=current_user.get("email"), new_data=result,
        )
        return api_response(True, result)
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, "reverse_receipt")
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action="reverse the receipt")) from e
