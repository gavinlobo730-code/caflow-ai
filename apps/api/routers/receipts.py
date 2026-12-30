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
from core.permissions import rbac
from core.authz import assert_client_access, can_access_client
from core.query_day import query_day
from services.audit_service import log_event
from services import foreign_advance_service, receipt_service
from services import cheque_return_service, reversal_service
# Re-exported for backward compat — collections_service and tests import these here.
from services.receipt_service import MOCK_RECEIPTS, MOCK_RECEIPT_ALLOCATIONS
from domain.accounting.payment_account import stamp as _stamp_posting_account, stamp_all as _stamp_posting_accounts
from services import idempotency  # POST-B-279: a save sent again with the same key makes no second document

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.receipts")

router = APIRouter(prefix="/api/receipts", tags=["receipts"])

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


@router.patch("/{receipt_id}/allocate")
def update_allocations(
    receipt_id: str,
    data: ReceiptAllocationsUpdateIn,
    current_user: dict = Depends(rbac("accounting", "write")),
):
    """
    Say which invoices a rupee receipt settles, and by how much each: what is asked for replaces what it is on now, in one database transaction
    (`receipt_service.update_allocations_core`). Body: {allocations: [{sales_invoice_id, allocated_paise}]}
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
        return api_response(True, receipt_service.update_allocations_core(current_user["firm_id"], rcpt["id"], allocations, current_user, db))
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
            db, current_user["firm_id"], receipt_id, data.reversal_date, created_by=current_user.get("id"))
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
