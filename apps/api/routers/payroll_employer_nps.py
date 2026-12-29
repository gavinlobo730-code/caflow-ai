"""An employer's National Pension System contribution for an employee: recorded, stopped and removed (POST-B-155).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits anything or posts anything: a payroll run takes the choice in when it is computed.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from models.calendar_month import MonthLabel, OptionalMonthLabel
from models.common import api_response
from services import employer_nps_service, personal_data_access
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services.payroll_access_service import assert_payroll_enabled, employee_of_client as _employee_of_client

_db = db_provider.service_db_or_none
router = APIRouter(prefix="/api/payroll/employer-nps", tags=["payroll"])


class EmployerNpsIn(BaseModel):
    client_id: str
    employee_id: str
    first_month: MonthLabel
    last_month: OptionalMonthLabel = None
    #: Basis points of basic pay and DA (1,000 is 10%), or a fixed amount a month. One of the two.
    rate_bps: Optional[int] = None
    amount_paise: Optional[int] = None
    note: Optional[str] = None


class StopEmployerNpsIn(BaseModel):
    client_id: str
    last_month: MonthLabel


@router.get("")
def list_employer_nps(client_id: str, employee_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """One employee's recorded choices, the earliest first, and what the screen says about them."""
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"rows": [], "notes": employer_nps_service.screen_notes()})
    assert_practice_payroll_is_the_partners(client_id, current_user)
    _employee_of_client(db, current_user, employee_id, client_id)
    rows = employer_nps_service.nps_rows(db, current_user["firm_id"], client_id, employee_id)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="the employer's NPS contribution for an employee",
                                route="/api/payroll/employer-nps", client_id=client_id)
    return api_response(True, {"rows": rows, "notes": employer_nps_service.screen_notes()})


@router.post("")
def record_employer_nps(body: EmployerNpsIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _db()
    if not db:
        return api_response(True, {"saved": 1})
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    _employee_of_client(db, current_user, body.employee_id, body.client_id)
    return api_response(True, employer_nps_service.record_nps(
        db, firm_id=current_user["firm_id"], client_id=body.client_id, employee_id=body.employee_id, values=body.model_dump(), current_user=current_user))


@router.post("/{choice_id}/stop")
def stop_employer_nps(choice_id: str, body: StopEmployerNpsIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _db()
    if not db:
        return api_response(True, {"saved": 1})
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    return api_response(True, employer_nps_service.stop_nps(
        db, firm_id=current_user["firm_id"], client_id=body.client_id, choice_id=choice_id, last_month=body.last_month, current_user=current_user))


@router.delete("/{choice_id}")
def remove_employer_nps(choice_id: str, client_id: str, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"removed": 0})
    assert_practice_payroll_is_the_partners(client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], client_id)
    return api_response(True, employer_nps_service.remove_nps(
        db, firm_id=current_user["firm_id"], client_id=client_id, choice_id=choice_id, current_user=current_user))
