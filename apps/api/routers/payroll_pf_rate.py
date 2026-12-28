"""Whether a client's provident fund contribution is twelve per cent. or ten, and why (POST-A-933).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits or posts anything: a payroll run takes the rate in when it is computed.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from domain.payroll import contribution_rate
from domain.payroll.contribution_rate import Reduced
from models.calendar_month import OptionalMonthLabel
from models.common import api_response
from services import pf_rate_service
from services.audit_service import audited
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services.payroll_access_service import assert_payroll_enabled

_db = db_provider.service_db_or_none
router = APIRouter(prefix="/api/payroll/pf-rate", tags=["payroll"])


class PfRateIn(BaseModel):
    client_id: str
    #: One of `contribution_rate.CLASSES`, or null: the client pays twelve per cent. like everybody not on the list.
    kind: Optional[str] = None
    first_month: OptionalMonthLabel = None
    last_month: OptionalMonthLabel = None


def _answer(reduced: Optional[Reduced]) -> dict:
    return {
        "recorded": {"kind": reduced.kind, "first_month": reduced.first_month, "last_month": reduced.last_month} if reduced else None,
        "kinds": [{"value": k, "label": words} for k, words in contribution_rate.CLASSES.items()],
        "question": contribution_rate.QUESTION, "note": contribution_rate.NOTE, "from_month": contribution_rate.FROM_MONTH,
    }


@router.get("")
def read_pf_rate(client_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """The kind of employer the client was recorded as, and what the notification says about who is on the list."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, _answer(None))
    assert_practice_payroll_is_the_partners(client_id, current_user)
    return api_response(True, _answer(pf_rate_service.of_client(db, current_user["firm_id"], client_id).reduced))


@router.put("")
@audited("payroll_settings", "update")
def record_pf_rate(body: PfRateIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _db()
    if not db:
        return api_response(True, _answer(None))
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    return api_response(True, _answer(pf_rate_service.record(
        db, firm_id=current_user["firm_id"], client_id=body.client_id, kind=body.kind, first_month=body.first_month, last_month=body.last_month,
        user_id=current_user.get("id"))))
