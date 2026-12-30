"""
What a customer or a supplier holds in credit, paying it back, and taking an application of it off the document it was put against (POST-A-969).
Prefix: /api/credits-held

    GET  /{party}/{party_id}?client_id=                  what is left of each receipt, payment and note of theirs, what was put where, and what was paid back
    POST /{party}/{party_id}/refund/preview              what paying some of it back would do, by the code that will do it; writes nothing
    POST /{party}/{party_id}/refund                      pay it back
    POST /refunds/{refund_id}/undo                       undo a refund
    POST /applications/{kind}/{allocation_id}/take-back  undo an application

Putting a credit against a document is `routers/foreign_advances.py` (a note, or money in a foreign currency) and `routers/receipts.py` / `routers/purchase_payments.py` (money in
rupees). The rules live in `services/party_refund_service.py`.
"""
import logging
import os
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from core import db_provider
from core.authz import assert_client_access
from core.exceptions import document_failure_detail, document_failure_status, log_door_failure
from core.permissions import rbac
from models.answers import answers
from models.common import api_response
from models.credits_held import ApplicationTakenBack, CreditKind, CreditsHeld, Party, RefundIn, RefundPlan, RefundPlanIn, RefundRecorded, RefundUndone
from services import named_row_ownership, party_refund_service as refunds

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.credits_held")

router = APIRouter(prefix="/api/credits-held", tags=["credits-held"])


_db = db_provider.request_db


def _answered(what: str, make):
    try:
        return api_response(True, make())
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, what)
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action=what)) from e


@router.get("/{party}/{party_id}", responses=answers(Optional[CreditsHeld]))
def read_credits_held(party: Party, party_id: str, client_id: Annotated[str, Query()], current_user: dict = Depends(rbac("accounting", "read"))):
    """What they hold in credit, what of it was put where, and what was paid back."""
    assert_client_access(current_user, client_id)
    if _USE_MOCK:
        return api_response(True, None)
    db, firm_id = _db(), current_user["firm_id"]
    refunds.party_is_the_clients(db, firm_id, client_id, party, party_id)
    return _answered("read what they hold in credit", lambda: refunds.held(db, firm_id, client_id, party, party_id))


@router.post("/{party}/{party_id}/refund/preview", responses=answers(Optional[RefundPlan]))
def preview_a_refund(party: Party, party_id: str, body: RefundPlanIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """What paying this back would do. Writes nothing."""
    assert_client_access(current_user, body.client_id)
    if _USE_MOCK:
        return api_response(True, None)
    db, firm_id = _db(), current_user["firm_id"]
    refunds.party_is_the_clients(db, firm_id, body.client_id, party, party_id)
    return _answered("work out this refund", lambda: refunds.said(refunds.plan(
        db, firm_id, body.client_id, party, party_id, [c.model_dump() for c in body.credits], refund_date=body.refund_date, rupees_paise=body.rupees_paise)))


@router.post("/{party}/{party_id}/refund", responses=answers(Optional[RefundRecorded]))
def record_a_refund(party: Party, party_id: str, body: RefundIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Pay it back: the credits, the bank and the party's account move together or not at all."""
    assert_client_access(current_user, body.client_id)
    if _USE_MOCK:
        return api_response(True, None)
    db, firm_id = _db(), current_user["firm_id"]
    refunds.party_is_the_clients(db, firm_id, body.client_id, party, party_id)
    named_row_ownership.bank_account_is_the_clients(db, firm_id, body.client_id, body.bank_account_id)
    return _answered("record this refund", lambda: refunds.refund(
        db, firm_id, body.client_id, party, party_id, [c.model_dump() for c in body.credits], refund_date=body.refund_date, rupees_paise=body.rupees_paise,
        payment_mode=body.payment_mode, bank_account_id=body.bank_account_id, reference_no=body.reference_no, notes=body.notes, actor=current_user))


@router.post("/refunds/{refund_id}/undo", responses=answers(Optional[RefundUndone]))
def undo_a_refund(refund_id: str, current_user: dict = Depends(rbac("accounting", "approve"))):
    """Undo a refund: the credit has its money again and the entry is reversed."""
    if _USE_MOCK:
        return api_response(True, None)
    db, firm_id = _db(), current_user["firm_id"]
    row = refunds.refund_row(db, firm_id, refund_id)
    if not row:
        raise HTTPException(status_code=404, detail="Refund not found")
    assert_client_access(current_user, row["client_id"], detail="Refund not found")
    return _answered("undo this refund", lambda: refunds.undo_refund(db, firm_id, refund_id, current_user))


@router.post("/applications/{kind}/{allocation_id}/take-back", responses=answers(Optional[ApplicationTakenBack]))
def take_an_application_back(kind: CreditKind, allocation_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    """Take a credit off the document it was put against: the document is open by that much again, and the credit has it to give."""
    if _USE_MOCK:
        return api_response(True, None)
    db, firm_id = _db(), current_user["firm_id"]
    found = refunds.application(db, firm_id, kind, allocation_id)
    if not found:
        raise HTTPException(status_code=404, detail="That application was not found")
    assert_client_access(current_user, found[1]["client_id"], detail="That application was not found")
    return _answered("take this back", lambda: refunds.take_back(db, firm_id, kind, allocation_id, current_user))
