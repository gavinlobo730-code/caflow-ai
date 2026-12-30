"""
Put what is left of a foreign-currency payment or receipt, or of a credit or debit note, against a bill or an invoice (POST-A-957 and POST-A-585).
Prefix: /api/foreign-advances

    GET  /{kind}/{paid_id}           what is left of it, and the bills or invoices it can go to
    POST /{kind}/{paid_id}/preview   what applying it would do, by the code that will do it; writes nothing
    POST /{kind}/{paid_id}/apply     apply it

`kind` is `payment` (to a supplier), `receipt` (from a customer), `credit_note` (on a customer) or `debit_note` (on a supplier). A rupee advance is applied from its own
row by the two older routes; a note in rupees is applied here. The rules live in `services/foreign_advance_service.py`.
"""
import logging
import os
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core.authz import assert_client_access
from core.exceptions import document_failure_detail, document_failure_status, log_door_failure
from core.permissions import rbac
from models.iso_date import OptionalIsoDate
from models.common import api_response
from services import foreign_advance_service as advances

_USE_MOCK = not os.environ.get("SUPABASE_URL")
_logger = logging.getLogger("caflow.foreign_advances")

router = APIRouter(prefix="/api/foreign-advances", tags=["foreign-advances"])

Kind = Literal["payment", "receipt", "credit_note", "debit_note"]


class AppliedTo(BaseModel):
    document_id: str
    #: in the minor units of the advance's own currency
    amount: int = Field(gt=0)


class ApplyIn(BaseModel):
    allocations: list[AppliedTo] = Field(min_length=1)
    #: today where none is given
    applied_on: OptionalIsoDate = None


def _advance_in_reach(current_user: dict, kind: Kind, paid_id: str):
    """(the database, the side, the payment, receipt or note), of a client this person may open. One in somebody else's client says the same words as a missing one."""
    from core.supabase_client import get_supabase
    db, side = get_supabase(), advances.SIDES[kind]
    paid = advances.paid_row(db, current_user["firm_id"], side, paid_id)
    missing = f"{side.what.capitalize()} not found"
    if not paid:
        raise HTTPException(status_code=404, detail=missing)
    assert_client_access(current_user, paid.get("client_id"), detail=missing)
    return db, side, paid


def _answered(what: str, make):
    try:
        return api_response(True, make())
    except HTTPException:
        raise
    except Exception as e:
        log_door_failure(_logger, e, what)
        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action=what)) from e


@router.get("/{kind}/{paid_id}")
def read_foreign_advance(kind: Kind, paid_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """What is left of the advance and where it can go."""
    if _USE_MOCK:
        return api_response(True, None)
    db, side, paid = _advance_in_reach(current_user, kind, paid_id)
    return _answered("read this advance", lambda: advances.position(db, current_user["firm_id"], side, paid))


@router.post("/{kind}/{paid_id}/preview")
def preview_foreign_advance(kind: Kind, paid_id: str, body: ApplyIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """What applying it would do. Writes nothing."""
    if _USE_MOCK:
        return api_response(True, None)
    db, side, paid = _advance_in_reach(current_user, kind, paid_id)
    return _answered("work out this advance", lambda: advances.said(side, advances.plan(
        db, current_user["firm_id"], side, paid, [a.model_dump() for a in body.allocations], body.applied_on)))


@router.post("/{kind}/{paid_id}/apply")
def apply_foreign_advance(kind: Kind, paid_id: str, body: ApplyIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Apply it: the documents, what is left of the advance and the exchange difference are written together or not at all."""
    if _USE_MOCK:
        return api_response(True, None)
    db, side, _paid = _advance_in_reach(current_user, kind, paid_id)
    return _answered("apply this advance", lambda: advances.apply(
        db, current_user["firm_id"], side, paid_id, [a.model_dump() for a in body.allocations], body.applied_on, current_user))
