"""A client's expense claims and flexible benefits: what its staff may claim for, the claims with their bills, and what a year has left (POST-B-149).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here pays anything: an approved claim is a line of the payroll run a person makes and releases.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from core.uploads import accept_upload
from domain.payroll import claims
from models.calendar_month import MonthLabel
from models.claims import BILL_BYTES, BILL_TYPES, ClaimDecisionIn, FlexibleChoiceIn, Paise
from models.common import api_response
from models.fy import FYLabel
from services import expense_claim_service, personal_data_access
from services.audit_service import audited
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services.payroll_access_service import assert_payroll_enabled, employee_of_client as _employee_of_client

_db = db_provider.service_db_or_none
router = APIRouter(prefix="/api/payroll/claims", tags=["payroll"])


class ClaimKindIn(BaseModel):
    client_id: str
    name: str = Field(max_length=200)
    nature: Literal["work", "tour", "daily", "conveyance", "helper", "academic", "uniform", "telephone", "other"]
    pf_wages: bool
    esi_wages: bool
    tax_free: Literal["both", "old", "none"]
    is_flexible: bool = False
    needs_bill: bool = True
    month_limit_paise: Optional[Annotated[int, Field(gt=0, le=10**13)]] = None
    year_limit_paise: Optional[Annotated[int, Field(gt=0, le=10**13)]] = None
    is_active: bool = True


class ClientClaimDecisionIn(ClaimDecisionIn):
    client_id: str


class ClaimCancelIn(BaseModel):
    client_id: str
    note: str = Field(max_length=500)


class ClaimMonthIn(BaseModel):
    client_id: str
    #: Left out: the next month that is not released.
    pay_month: Optional[MonthLabel] = None


class FlexiblePlanIn(FlexibleChoiceIn):
    client_id: str
    employee_id: str
    financial_year: FYLabel
    total_paise: Paise
    choose_by: Optional[date] = None


def _readable(current_user: dict, client_id: str):
    """The database for a read of this client's claims, or None in mock mode. The handler has asserted the client."""
    db = _db()
    if db:
        assert_practice_payroll_is_the_partners(client_id, current_user)
    return db


def _writable(current_user: dict, client_id: str):
    db = _readable(current_user, client_id)
    if db:
        assert_payroll_enabled(db, current_user["firm_id"], client_id)
    return db


@router.get("/setup")
def claims_setup(client_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """The client's kinds of claim, with the choices and the words the screen shows."""
    assert_client_access(current_user, client_id)
    db = _readable(current_user, client_id)
    kinds = expense_claim_service.claim_kinds(db, current_user["firm_id"], client_id) if db else []
    return api_response(True, {"kinds": kinds, **claims.for_the_screen()})


@router.post("/kinds")
@audited("payroll_claim_kinds", "create")
def add_claim_kind(body: ClaimKindIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    return api_response(True, expense_claim_service.save_claim_kind(db, firm_id=current_user["firm_id"], client_id=body.client_id, values=body.model_dump(exclude={"client_id"}),
                                                                    user_id=current_user.get("id")))


@router.put("/kinds/{kind_id}")
@audited("payroll_claim_kinds", "update")
def change_claim_kind(kind_id: str, body: ClaimKindIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    return api_response(True, expense_claim_service.save_claim_kind(db, firm_id=current_user["firm_id"], client_id=body.client_id, values=body.model_dump(exclude={"client_id"}),
                                                                    user_id=current_user.get("id"), kind_id=kind_id))


@router.delete("/kinds/{kind_id}")
@audited("payroll_claim_kinds", "delete")
def take_a_claim_kind_out(kind_id: str, client_id: Annotated[str, Query()], current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, client_id)
    db = _writable(current_user, client_id)
    gone = expense_claim_service.remove_claim_kind(db, firm_id=current_user["firm_id"], client_id=client_id, kind_id=kind_id)
    return api_response(True, {"id": gone["id"]})


@router.get("")
def list_claims(client_id: str, financial_year: Annotated[FYLabel, Query()], current_user: dict = Depends(rbac("payroll", "read"))):
    """The claims for money spent in the year and each person's flexible benefit. Recorded as a read of the staff's payroll records."""
    assert_client_access(current_user, client_id)
    db = _readable(current_user, client_id)
    if not db:
        return api_response(True, {"financial_year": financial_year, "claims": [], "plans": []})
    told = expense_claim_service.claims_of_a_year(db, current_user["firm_id"], client_id, financial_year)
    if told["claims"] or told["plans"]:
        personal_data_access.record(current_user, kind="payroll", what=f"expense claims and flexible benefits, {financial_year}", route="/api/payroll/claims", client_id=client_id,
                                    record_type="payroll_claims", record_id=client_id)
    return api_response(True, told)


@router.post("")
@audited("payroll_claims", "create")
def record_claim(
    client_id: Annotated[str, Form()], employee_id: Annotated[str, Form()], kind_id: Annotated[str, Form()], spent_on: Annotated[date, Form()],
    amount_paise: Annotated[int, Form(gt=0, le=10**13)], what: Annotated[str, Form(max_length=300)], bill: Annotated[Optional[UploadFile], File()] = None,
    current_user: dict = Depends(rbac("payroll", "write")),
):
    """A claim the practice was handed on paper. It waits to be decided like one the employee makes."""
    assert_client_access(current_user, client_id)
    db = _writable(current_user, client_id)
    _employee_of_client(db, current_user, employee_id, client_id)
    accepted = accept_upload(bill, max_bytes=BILL_BYTES, allowed=BILL_TYPES, message="A bill can be at most 10 MB.") if bill else None
    row = expense_claim_service.make_claim(db, firm_id=current_user["firm_id"], client_id=client_id, employee_id=employee_id, kind_id=kind_id, spent_on=spent_on,
                                           amount_paise=amount_paise, what=what, bill=accepted, user_id=current_user.get("id"))
    return api_response(True, {"id": row["id"], "status": row["status"]})


@router.get("/register")
def expense_register(client_id: str, financial_year: Annotated[FYLabel, Query()], current_user: dict = Depends(rbac("payroll", "read"))):
    """The year's paid work expenses as a file for the employer to sign: the details and the certificate the rule asks for. Recorded as a read of payroll records."""
    assert_client_access(current_user, client_id)
    db = _readable(current_user, client_id)
    if not db:
        return api_response(True, {"rows": 0, "file_name": "", "csv": ""})
    told = expense_claim_service.register_of_a_year(db, current_user["firm_id"], client_id, financial_year)
    if told["rows"]:
        personal_data_access.record(current_user, kind="payroll", what=f"the register of work expenses, {financial_year}", route="/api/payroll/claims/register", client_id=client_id,
                                    record_type="payroll_claims", record_id=client_id)
    return api_response(True, told)


@router.post("/{claim_id}/decide")
@audited("payroll_claims", "update")
def decide_a_claim(claim_id: str, body: ClientClaimDecisionIn, current_user: dict = Depends(rbac("payroll", "write"))):
    """Approve all or part of a claim into a payroll month, or refuse it with why."""
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    row = expense_claim_service.decide_claim(db, firm_id=current_user["firm_id"], client_id=body.client_id, claim_id=claim_id, approve=body.approve,
                                             approved_paise=body.approved_paise, pay_month=body.pay_month, note=body.note, user_id=current_user.get("id"))
    return api_response(True, {"id": row["id"], "status": row["status"], "pay_month": row.get("pay_month")})


@router.post("/{claim_id}/cancel")
@audited("payroll_claims", "update")
def cancel_an_approved_claim(claim_id: str, body: ClaimCancelIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    row = expense_claim_service.cancel_claim(db, firm_id=current_user["firm_id"], client_id=body.client_id, claim_id=claim_id, note=body.note, user_id=current_user.get("id"))
    return api_response(True, {"id": row["id"], "status": row["status"]})


@router.post("/{claim_id}/month")
@audited("payroll_claims", "update")
def choose_the_month(claim_id: str, body: ClaimMonthIn, current_user: dict = Depends(rbac("payroll", "write"))):
    """The payroll month that pays an approved claim, where it is not the one it was approved into or a released payslip left it out."""
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    row = expense_claim_service.pay_claim_in(db, firm_id=current_user["firm_id"], client_id=body.client_id, claim_id=claim_id, pay_month=body.pay_month,
                                             user_id=current_user.get("id"))
    return api_response(True, {"id": row["id"], "pay_month": row["pay_month"]})


@router.get("/{claim_id}/bill")
def open_a_bill(claim_id: str, client_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    """A link that opens the bill for five minutes. Recorded before it leaves."""
    assert_client_access(current_user, client_id)
    db = _readable(current_user, client_id)
    claim = expense_claim_service.one_claim(db, current_user["firm_id"], client_id, claim_id)
    url = expense_claim_service.claim_bill_link(db, current_user["firm_id"], client_id, claim)
    personal_data_access.record(current_user, kind="payroll", what="the bill of an expense claim", route="/api/payroll/claims/{claim_id}/bill", client_id=client_id,
                                record_type="payroll_claims", record_id=claim_id)
    return api_response(True, {"download_url": url})


@router.put("/flexible")
@audited("payroll_flexible_plans", "update")
def save_flexible_benefit(body: FlexiblePlanIn, current_user: dict = Depends(rbac("payroll", "write"))):
    """A person's flexible benefit for a year: the sum, how it is divided, and until when they may divide it themselves."""
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    _employee_of_client(db, current_user, body.employee_id, body.client_id)
    row = expense_claim_service.save_flexible_plan(db, firm_id=current_user["firm_id"], client_id=body.client_id, employee_id=body.employee_id, fy=body.financial_year,
                                                   total_paise=body.total_paise, choices=body.choices, choose_by=body.choose_by, user_id=current_user.get("id"))
    return api_response(True, {"id": row.get("id")})


@router.post("/flexible/{plan_id}/pay-what-is-left")
@audited("payroll_flexible_plans", "update")
def pay_the_unclaimed_part(plan_id: str, body: ClaimMonthIn, current_user: dict = Depends(rbac("payroll", "write"))):
    """Set the payroll month that pays what was not claimed, or take that back (no month)."""
    assert_client_access(current_user, body.client_id)
    db = _writable(current_user, body.client_id)
    return api_response(True, expense_claim_service.pay_what_is_left(db, firm_id=current_user["firm_id"], client_id=body.client_id, plan_id=plan_id, pay_month=body.pay_month,
                                                                     user_id=current_user.get("id")))
