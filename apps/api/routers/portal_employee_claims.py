"""An employee's own expense claims and flexible benefit in the portal, and the claims of the colleagues they decide for (POST-B-149).

WHO AND WHAT come from the principal, as on every route of the employee portal: the employee, the client and the firm are never in a request. A colleague's claim is reached
only while that colleague reports to the caller, and shows their name, the claim and its bill, and nothing of their pay or of their flexible benefit.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile

from core import db_provider
from core.ist_clock import ist_fy_label
from core.portal_auth import get_current_portal_employee
from core.uploads import accept_upload
from domain.payroll import claims
from models.claims import BILL_BYTES, BILL_TYPES, ClaimDecisionIn, FlexibleChoiceIn
from models.common import api_response
from models.fy import FYLabel
from services import expense_claim_service
from services.audit_service import log_event

router = APIRouter(prefix="/api/portal/employee/claims", tags=["portal_employee"])


def _portal_db(employee: dict):
    db = db_provider.service_db_or_none()
    if not db:
        raise HTTPException(status_code=503, detail="The employee portal is unavailable in mock mode")
    if not employee.get("client_id"):
        raise HTTPException(status_code=403, detail="Not an employee portal user.")
    return db


def _log(employee: dict, table: str, row: dict, action: str) -> None:
    log_event(employee["firm_id"], table, str(row.get("id") or ""), action, actor_id=employee.get("auth_user_id"), actor_email=employee.get("email"),
              new_data={k: row.get(k) for k in ("employee_id", "amount_paise", "approved_paise", "status", "pay_month", "choices") if k in row}, metadata={"principal": "PortalEmployee"})


@router.get("")
def my_claims(employee: dict = Depends(get_current_portal_employee), financial_year: Annotated[Optional[FYLabel], Query()] = None):
    """The caller's claims and flexible benefit of the year, what they may claim for, and the colleagues' claims that wait for them."""
    db, firm_id, client_id, me = _portal_db(employee), employee["firm_id"], employee["client_id"], str(employee["employee_id"])
    fy = financial_year or ist_fy_label()
    told = expense_claim_service.claims_of_a_year(db, firm_id, client_id, fy, employee_ids=[me])
    kinds = [{"id": k["id"], "name": k["name"], "is_flexible": k["is_flexible"], "needs_bill": k["needs_bill"], "month_limit_paise": k["month_limit_paise"],
              "year_limit_paise": k["year_limit_paise"], "tax_words": claims.FREE_WORDS[k["tax_free"]]} for k in expense_claim_service.claim_kinds(db, firm_id, client_id) if k["is_active"]]
    return api_response(True, {"financial_year": fy, "kinds": kinds, "claims": told["claims"], "plan": (told["plans"] or [None])[0], "unclaimed": claims.UNCLAIMED_RULE,
                               **expense_claim_service.claims_waiting_for(db, firm_id, client_id, me)})


@router.post("")
def claim(
    kind_id: Annotated[str, Form()], spent_on: Annotated[date, Form()], amount_paise: Annotated[int, Form(gt=0, le=10**13)], what: Annotated[str, Form(max_length=300)],
    bill: Annotated[Optional[UploadFile], File()] = None, employee: dict = Depends(get_current_portal_employee),
):
    db = _portal_db(employee)
    accepted = accept_upload(bill, max_bytes=BILL_BYTES, allowed=BILL_TYPES, message="A bill can be at most 10 MB.") if bill else None
    row = expense_claim_service.make_claim(db, firm_id=employee["firm_id"], client_id=employee["client_id"], employee_id=str(employee["employee_id"]), kind_id=kind_id,
                                           spent_on=spent_on, amount_paise=amount_paise, what=what, bill=accepted)
    _log(employee, "payroll_claims", row, "create")
    return api_response(True, {"id": row["id"], "status": row["status"]})


@router.put("/flexible")
def choose_my_flexible_benefit(body: FlexibleChoiceIn, financial_year: Annotated[FYLabel, Query()], employee: dict = Depends(get_current_portal_employee)):
    db = _portal_db(employee)
    row = expense_claim_service.choose_flexible_benefit(db, firm_id=employee["firm_id"], client_id=employee["client_id"], employee_id=str(employee["employee_id"]),
                                                        fy=financial_year, choices=body.choices)
    _log(employee, "payroll_flexible_plans", row, "update")
    return api_response(True, {"id": row["id"]})


@router.post("/{claim_id}/withdraw")
def withdraw(claim_id: str, employee: dict = Depends(get_current_portal_employee)):
    db = _portal_db(employee)
    row = expense_claim_service.withdraw_claim(db, firm_id=employee["firm_id"], client_id=employee["client_id"], claim_id=claim_id, employee_id=str(employee["employee_id"]))
    _log(employee, "payroll_claims", row, "update")
    return api_response(True, {"status": row["status"]})


def _a_claim_i_may_see(db, employee: dict, claim_id: str, *, deciding: bool) -> dict:
    """The caller's own claim, or one of a colleague they decide for. Anybody else's answers as a missing row."""
    firm_id, client_id, me = employee["firm_id"], employee["client_id"], str(employee["employee_id"])
    row = expense_claim_service.one_claim(db, firm_id, client_id, claim_id)
    mine = str(row["employee_id"]) == me
    if (deciding or not mine) and str(row["employee_id"]) not in expense_claim_service.who_reports_to(db, firm_id, client_id, me):
        raise HTTPException(status_code=404, detail=expense_claim_service.NO_CLAIM)
    return row


@router.get("/{claim_id}/bill")
def open_my_bill(claim_id: str, employee: dict = Depends(get_current_portal_employee)):
    """A link that opens the bill for five minutes."""
    db = _portal_db(employee)
    row = _a_claim_i_may_see(db, employee, claim_id, deciding=False)
    return api_response(True, {"download_url": expense_claim_service.claim_bill_link(db, employee["firm_id"], employee["client_id"], row)})


@router.post("/{claim_id}/decide")
def decide_for_a_colleague(claim_id: str, body: ClaimDecisionIn, employee: dict = Depends(get_current_portal_employee)):
    """Approve or refuse a colleague's claim. The month that pays it is the next open one: which month is the practice's to choose."""
    db = _portal_db(employee)
    _a_claim_i_may_see(db, employee, claim_id, deciding=True)
    row = expense_claim_service.decide_claim(db, firm_id=employee["firm_id"], client_id=employee["client_id"], claim_id=claim_id, approve=body.approve,
                                             approved_paise=body.approved_paise, pay_month=None, note=body.note, by_employee_id=str(employee["employee_id"]))
    _log(employee, "payroll_claims", row, "update")
    return api_response(True, {"status": row["status"], "pay_month": row.get("pay_month")})
