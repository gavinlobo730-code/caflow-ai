"""An employee's voluntary provident fund contribution: recorded, stopped and removed (POST-A-806).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits anything or posts anything: a payroll run takes the choice in when it is computed.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from domain.payroll import voluntary_pf
from models.calendar_month import MonthLabel, OptionalMonthLabel
from models.common import api_response
from services import personal_data_access, voluntary_pf_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services.payroll_access_service import assert_payroll_enabled, employee_of_client as _employee_of_client

_db = db_provider.service_db_or_none
router = APIRouter(prefix="/api/payroll/voluntary-pf", tags=["payroll"])


class VoluntaryPfIn(BaseModel):
    client_id: str
    employee_id: str
    first_month: MonthLabel
    last_month: OptionalMonthLabel = None
    #: Basis points of the wages above the wage ceiling (1,200 is 12%), or a fixed amount a month. One of the two.
    rate_bps: Optional[int] = None
    amount_paise: Optional[int] = None
    note: Optional[str] = None


class StopVoluntaryPfIn(BaseModel):
    client_id: str
    last_month: MonthLabel


@router.get("")
def list_voluntary_pf(client_id: str, employee_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """One employee's recorded choices, the earliest first, and what the screen says about them."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"rows": [], "notes": voluntary_pf.NOTES, "from_month": voluntary_pf.FROM_MONTH})
    assert_practice_payroll_is_the_partners(client_id, current_user)
    _employee_of_client(db, current_user, employee_id, client_id)
    rows = voluntary_pf_service.rows(db, current_user["firm_id"], client_id, employee_id)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="an employee's voluntary provident fund contribution",
                                route="/api/payroll/voluntary-pf", client_id=client_id)
    return api_response(True, {"rows": rows, "notes": voluntary_pf.NOTES, "from_month": voluntary_pf.FROM_MONTH})


@router.post("")
def record_voluntary_pf(body: VoluntaryPfIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _db()
    if not db:
        return api_response(True, {"saved": 1})
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    employee = _employee_of_client(db, current_user, body.employee_id, body.client_id,
                                   "id, name, pf_applicable, pf_on_actual_wages, pf_on_actual_wages_from")
    return api_response(True, voluntary_pf_service.record(
        db, firm_id=current_user["firm_id"], client_id=body.client_id, employee=employee, values=body.model_dump(), current_user=current_user))


@router.post("/{choice_id}/stop")
def stop_voluntary_pf(choice_id: str, body: StopVoluntaryPfIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _db()
    if not db:
        return api_response(True, {"saved": 1})
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    return api_response(True, voluntary_pf_service.stop(
        db, firm_id=current_user["firm_id"], client_id=body.client_id, choice_id=choice_id, last_month=body.last_month, current_user=current_user))


@router.delete("/{choice_id}")
def remove_voluntary_pf(choice_id: str, client_id: str, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"removed": 0})
    assert_practice_payroll_is_the_partners(client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], client_id)
    return api_response(True, voluntary_pf_service.remove(
        db, firm_id=current_user["firm_id"], client_id=client_id, choice_id=choice_id, current_user=current_user))
