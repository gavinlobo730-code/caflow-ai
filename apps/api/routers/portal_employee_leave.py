"""An employee's own leave in the portal, and the leave of the colleagues they decide for (POST-B-154).

WHO AND WHAT come from the principal, as on every route of the employee portal: the employee, the client and the firm are never in a request. A colleague's request is
reached only while that colleague reports to the caller, and shows their name, the dates, the kind and the reason, and nothing of their pay.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db_provider
from core.ist_clock import ist_today
from core.portal_auth import get_current_portal_employee
from models.common import api_response
from models.leave import LeaveAskedIn
from services import leave_service
from services.audit_service import log_event

router = APIRouter(prefix="/api/portal/employee/leave", tags=["portal_employee"])


class ColleagueDecisionIn(BaseModel):
    approve: bool
    unpaid_days: Optional[Decimal] = None
    note: Optional[str] = Field(None, max_length=500)


def _portal_db(employee: dict):
    db = db_provider.service_db_or_none()
    if not db:
        raise HTTPException(status_code=503, detail="The employee portal is unavailable in mock mode")
    if not employee.get("client_id"):
        raise HTTPException(status_code=403, detail="Not an employee portal user.")
    return db


def _log(employee: dict, row: dict, action: str) -> None:
    log_event(employee["firm_id"], "payroll_leave_requests", str(row.get("id") or ""), action, actor_id=employee.get("auth_user_id"), actor_email=employee.get("email"),
              new_data={k: row.get(k) for k in ("employee_id", "first_day", "last_day", "days", "unpaid_days", "status")}, metadata={"principal": "PortalEmployee"})


@router.get("")
def my_leave(employee: dict = Depends(get_current_portal_employee)):
    """The caller's balances and requests of this calendar year, the holidays still to come, and what waits for them to decide."""
    db, firm_id, client_id, me = _portal_db(employee), employee["firm_id"], employee["client_id"], str(employee["employee_id"])
    today = ist_today()
    mine = leave_service.leave_of_a_year(db, firm_id, client_id, today.year, employee_ids=[me])
    kinds = [{"id": k["id"], "name": k["name"], "half_days": k["half_days"]} for k in leave_service.leave_kinds(db, firm_id, client_id) if k["is_active"]]
    holidays = [{"on_date": d.isoformat(), "name": n} for d, n in sorted(leave_service.leave_holidays(db, firm_id, client_id).items()) if d >= today and d.year == today.year]
    team = leave_service.team_of(db, firm_id, client_id, me)
    waiting = [r for r in leave_service.leave_of_a_year(db, firm_id, client_id, today.year, employee_ids=team)["requests"] if r["status"] == "asked"] if team else []
    return api_response(True, {"year": today.year, "kinds": kinds, "balances": (mine["people"] or [{"balances": []}])[0]["balances"], "requests": mine["requests"],
                               "holidays": holidays, "decides_for": len(team), "waiting": waiting})


@router.post("/requests")
def ask(body: LeaveAskedIn, employee: dict = Depends(get_current_portal_employee)):
    db = _portal_db(employee)
    row = leave_service.ask_for_leave(db, firm_id=employee["firm_id"], client_id=employee["client_id"], employee_id=str(employee["employee_id"]), kind_id=body.kind_id,
                                      asked=body.days_named(), reason=body.reason)
    _log(employee, row, "create")
    return api_response(True, {"id": row.get("id"), "days": float(row["days"])})


@router.post("/requests/{request_id}/withdraw")
def withdraw(request_id: str, employee: dict = Depends(get_current_portal_employee)):
    db = _portal_db(employee)
    row = leave_service.withdraw_leave(db, firm_id=employee["firm_id"], client_id=employee["client_id"], request_id=request_id, employee_id=str(employee["employee_id"]))
    _log(employee, row, "update")
    return api_response(True, {"status": "withdrawn"})


@router.post("/requests/{request_id}/decide")
def decide_for_a_colleague(request_id: str, body: ColleagueDecisionIn, employee: dict = Depends(get_current_portal_employee)):
    """Approve or refuse a colleague's request. Somebody whose leave the caller does not decide answers as a missing row."""
    db, firm_id, client_id, me = _portal_db(employee), employee["firm_id"], employee["client_id"], str(employee["employee_id"])
    row = leave_service.leave_request(db, firm_id, client_id, request_id)
    if str(row["employee_id"]) not in leave_service.team_of(db, firm_id, client_id, me):
        raise HTTPException(status_code=404, detail="That leave was not found.")
    decided = leave_service.decide_leave(db, firm_id=firm_id, client_id=client_id, request_id=request_id, approve=body.approve, unpaid_days=body.unpaid_days, note=body.note,
                                         by_employee_id=me)
    _log(employee, decided, "update")
    return api_response(True, {"status": decided["status"]})
