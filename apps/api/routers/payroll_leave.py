"""A client's leave: its kinds, holidays and weekly off, each person's balance, and the requests (POST-B-154).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here pays or posts anything: approved leave reaches pay only through the attendance sheet a person saves.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from domain.payroll import leave
from models.calendar_month import MonthLabel
from models.common import api_response
from models.leave import LeaveAskedIn
from services import leave_service, personal_data_access
from services.audit_service import audited
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services.payroll_access_service import assert_payroll_enabled, employee_of_client as _employee_of_client

_db = db_provider.service_db_or_none
router = APIRouter(prefix="/api/payroll/leave", tags=["payroll"])
Year = Annotated[int, Query(ge=2000, le=2100)]


class LeaveSettingsIn(BaseModel):
    client_id: str
    weekly_off: list[int] = Field(max_length=7)
    month_days: Optional[int] = None


class LeaveKindIn(BaseModel):
    client_id: str
    name: str = Field(max_length=200)
    counts_as: Literal["casual", "sick", "earned", "other", "unpaid"]
    gives: Literal["none", "year", "month", "work"]
    days: Optional[Decimal] = None
    work_days: Optional[int] = None
    needs_days: Optional[int] = None
    carries: bool = False
    carry_most: Optional[Decimal] = None
    half_days: bool = True
    holidays_inside_count: bool = False
    counts_as_worked: bool = False
    paid_on_leaving: bool = False
    from_year: int = Field(ge=2000, le=2100)
    #: Read on a change alone: a kind switched off is asked for by nobody new.
    is_active: bool = True


class HolidayIn(BaseModel):
    on_date: date
    name: str = Field(max_length=200)


class HolidaysIn(BaseModel):
    client_id: str
    year: int = Field(ge=2000, le=2100)
    days: list[HolidayIn] = Field(max_length=120)


class LeaveOpeningIn(BaseModel):
    client_id: str
    kind_id: str
    year: int = Field(ge=2000, le=2100)
    days: Optional[Decimal] = None


class LeaveRecordedIn(LeaveAskedIn):
    client_id: str
    employee_id: str
    approve: bool = False
    unpaid_days: Optional[Decimal] = None
    note: Optional[str] = Field(None, max_length=500)


class LeaveDecisionIn(BaseModel):
    client_id: str
    approve: bool
    #: Said where the balance does not cover it. Left out, an uncovered leave is refused with how much is missing.
    unpaid_days: Optional[Decimal] = None
    note: Optional[str] = Field(None, max_length=500)


class LeaveCancelIn(BaseModel):
    client_id: str
    note: Optional[str] = Field(None, max_length=500)


class ReportsToIn(BaseModel):
    client_id: str
    reports_to_employee_id: Optional[str] = None


def _readable(current_user: dict, client_id: str):
    """The database for a read of this client's leave, or None in mock mode. The handler has asserted the client."""
    db = _db()
    if db:
        assert_practice_payroll_is_the_partners(client_id, current_user)
    return db


def _writable(current_user: dict, client_id: str):
    """The database for a change to this client's payroll, or None in mock mode."""
    db = _readable(current_user, client_id)
    if db:
        assert_payroll_enabled(db, current_user["firm_id"], client_id)
    return db


@router.get("/setup")
def leave_setup(client_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """The client's weekly off, kinds of leave and holidays, with the choices and the words the screen shows."""
    assert_client_access(current_user, client_id)
    db = _readable(current_user, client_id)
    if not db:
        return api_response(True, {"settings": {"weekly_off": [6], "month_days": None}, "kinds": [], "holidays": [], **leave.for_the_screen()})
    firm_id = current_user["firm_id"]
    kinds = [{**k, "short_of_the_code": leave.short_of_the_code(leave.kind_of(k))} for k in leave_service.leave_kinds(db, firm_id, client_id)]
    holidays = [{"on_date": d.isoformat(), "name": n} for d, n in sorted(leave_service.leave_holidays(db, firm_id, client_id).items())]
    return api_response(True, {"settings": leave_service.leave_settings(db, firm_id, client_id), "kinds": kinds, "holidays": holidays, **leave.for_the_screen()})


@router.put("/settings")
@audited("payroll_leave_settings", "update")
def save_settings(body: LeaveSettingsIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    if not db:
        return api_response(True, {"saved": 1})
    return api_response(True, leave_service.save_leave_settings(db, firm_id=current_user["firm_id"], client_id=body.client_id, weekly_off=body.weekly_off,
                                                                month_days=body.month_days, user_id=current_user.get("id")))


@router.put("/holidays")
@audited("payroll_leave_holidays", "update")
def save_holidays(body: HolidaysIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    if not db:
        return api_response(True, {"saved": len(body.days), "approved_on_new_holidays": 0})
    return api_response(True, leave_service.save_leave_holidays(db, firm_id=current_user["firm_id"], client_id=body.client_id, year=body.year,
                                                                days=[d.model_dump() for d in body.days], user_id=current_user.get("id")))


@router.post("/kinds")
@audited("payroll_leave_kinds", "create")
def add_kind(body: LeaveKindIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    if not db:
        return api_response(True, {"saved": 1})
    return api_response(True, leave_service.add_leave_kind(db, firm_id=current_user["firm_id"], client_id=body.client_id, values=body.model_dump(), user_id=current_user.get("id")))


@router.put("/kinds/{kind_id}")
@audited("payroll_leave_kinds", "update")
def change_kind(kind_id: str, body: LeaveKindIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    if not db:
        return api_response(True, {"saved": 1})
    return api_response(True, leave_service.change_leave_kind(db, firm_id=current_user["firm_id"], client_id=body.client_id, kind_id=kind_id, values=body.model_dump(),
                                                              user_id=current_user.get("id")))


@router.delete("/kinds/{kind_id}")
@audited("payroll_leave_kinds", "delete")
def remove_kind(kind_id: str, client_id: Annotated[str, Query()], current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, client_id)
    db = _writable(current_user, client_id)
    if not db:
        return api_response(True, {"removed": 0})
    leave_service.remove_leave_kind(db, firm_id=current_user["firm_id"], client_id=client_id, kind_id=kind_id)
    return api_response(True, {"removed": 1})


@router.get("")
def leave_of_the_year(client_id: str, year: Year, current_user: dict = Depends(rbac("payroll", "read"))):
    """Everybody's balance of each kind for a calendar year, and every request of it."""
    assert_client_access(current_user, client_id)
    db = _readable(current_user, client_id)
    if not db:
        return api_response(True, {"year": year, "as_on": None, "people": [], "requests": []})
    answer = leave_service.leave_of_a_year(db, current_user["firm_id"], client_id, year)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="each employee's leave", route="/api/payroll/leave", client_id=client_id)
    return api_response(True, answer)


@router.put("/employee/{employee_id}/opening")
@audited("payroll_leave_openings", "update")
def save_opening(employee_id: str, body: LeaveOpeningIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    if not db:
        return api_response(True, {"days": body.days})
    _employee_of_client(db, current_user, employee_id, body.client_id)
    return api_response(True, leave_service.save_leave_opening(db, firm_id=current_user["firm_id"], client_id=body.client_id, employee_id=employee_id, kind_id=body.kind_id,
                                                               year=body.year, days=body.days, user_id=current_user.get("id")))


@router.put("/employee/{employee_id}/reports-to")
@audited("payroll_employees", "update")
def save_who_decides(employee_id: str, body: ReportsToIn, current_user: dict = Depends(rbac("payroll", "write"))):
    """The colleague who decides this person's leave in the employee portal, or nobody: then the practice decides it."""
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    if not db:
        return api_response(True, {"reports_to_employee_id": body.reports_to_employee_id})
    _employee_of_client(db, current_user, employee_id, body.client_id)
    return api_response(True, leave_service.save_reports_to(db, firm_id=current_user["firm_id"], client_id=body.client_id, employee_id=employee_id,
                                                            reports_to=body.reports_to_employee_id))


@router.post("/requests")
@audited("payroll_leave_requests", "create")
def record_leave(body: LeaveRecordedIn, current_user: dict = Depends(rbac("payroll", "write"))):
    """Leave somebody told the practice about: to be decided, or already given."""
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    if not db:
        return api_response(True, {"saved": 1})
    _employee_of_client(db, current_user, body.employee_id, body.client_id)
    return api_response(True, leave_service.ask_for_leave(
        db, firm_id=current_user["firm_id"], client_id=body.client_id, employee_id=body.employee_id, kind_id=body.kind_id, asked=body.days_named(), reason=body.reason,
        approve=body.approve, unpaid_days=body.unpaid_days, note=body.note, user_id=current_user.get("id")))


@router.post("/requests/{request_id}/decide")
@audited("payroll_leave_requests", "update")
def decide(request_id: str, body: LeaveDecisionIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    if not db:
        return api_response(True, {"saved": 1})
    return api_response(True, leave_service.decide_leave(db, firm_id=current_user["firm_id"], client_id=body.client_id, request_id=request_id, approve=body.approve,
                                                         unpaid_days=body.unpaid_days, note=body.note, user_id=current_user.get("id")))


@router.post("/requests/{request_id}/cancel")
@audited("payroll_leave_requests", "update")
def cancel(request_id: str, body: LeaveCancelIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    if not db:
        return api_response(True, {"saved": 1})
    return api_response(True, leave_service.cancel_leave(db, firm_id=current_user["firm_id"], client_id=body.client_id, request_id=request_id, note=body.note,
                                                         user_id=current_user.get("id")))


@router.get("/attendance")
def sheet_from_leave(client_id: str, month: Annotated[MonthLabel, Query()], current_user: dict = Depends(rbac("payroll", "read"))):
    """The month's attendance as the calendar and the approved leave give it, to check and save on the attendance sheet."""
    assert_client_access(current_user, client_id)
    db = _readable(current_user, client_id)
    if not db:
        return api_response(True, {"month": month, "working_days": None, "holidays": [], "lines": [], "differences": [], "waiting": 0})
    answer = leave_service.attendance_from_leave(db, current_user["firm_id"], client_id, month)
    personal_data_access.record(current_user, kind="payroll", what="the month's leave of each employee", route="/api/payroll/leave/attendance", client_id=client_id)
    return api_response(True, answer)


@router.get("/employee/{employee_id}/on-leaving")
def owed_on_leaving(employee_id: str, client_id: str, left_on: Annotated[date, Query()], current_user: dict = Depends(rbac("payroll", "read"))):
    """The leave a person is to be paid for on leaving, in days."""
    assert_client_access(current_user, client_id)
    db = _readable(current_user, client_id)
    if not db:
        return api_response(True, {"kinds": []})
    _employee_of_client(db, current_user, employee_id, client_id)
    answer = {"kinds": leave_service.leave_owed_on_leaving(db, current_user["firm_id"], client_id, employee_id, left_on)}
    personal_data_access.record(current_user, kind="payroll", what="an employee's leave owed on leaving", route="/api/payroll/leave/employee/{employee_id}/on-leaving",
                                client_id=client_id)
    return api_response(True, answer)
