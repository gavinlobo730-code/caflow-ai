"""The further terms of an employee's joint option for provident fund: an agreed wage, and pension on higher wages (POST-B-161).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here transmits anything or posts anything: a payroll run takes the terms in when it is computed.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from domain.payroll import pf_terms
from models.calendar_month import OptionalMonthLabel
from models.common import api_response
from services import personal_data_access, pf_terms_service
from services.internal_client_service import assert_practice_payroll_is_the_partners
from services.payroll_access_service import assert_payroll_enabled, employee_of_client as _employee_of_client

_db = db_provider.service_db_or_none
router = APIRouter(prefix="/api/payroll/pf-terms", tags=["payroll"])
_COLUMNS = "id, name, pf_applicable, eps_eligible, pf_on_actual_wages, pf_on_actual_wages_from"


class PfTermsIn(BaseModel):
    """All three are what is kept: a blank takes one away."""
    model_config = ConfigDict(extra="forbid")

    client_id: str
    employee_id: str
    agreed_wage_paise: Optional[int] = Field(default=None, gt=0, le=10**12)
    higher_pension_from: OptionalMonthLabel = None
    higher_pension_reference: Optional[str] = Field(default=None, max_length=pf_terms.REFERENCE_MAX_CHARS)


@router.get("")
def read_pf_terms(client_id: str, employee_id: str, current_user: dict = Depends(rbac("payroll", "read"))):
    assert_client_access(current_user, client_id)
    db = _db()
    if not db:
        return api_response(True, {"has_the_option": False, "notes": pf_terms.NOTES})
    assert_practice_payroll_is_the_partners(client_id, current_user)
    employee = _employee_of_client(db, current_user, employee_id, client_id, _COLUMNS)
    answer = pf_terms_service.terms_for_the_screen(db, current_user["firm_id"], client_id, employee)
    # Who read whose payroll details is kept (POST-B-008): recorded before the answer leaves, or it is not sent.
    personal_data_access.record(current_user, kind="payroll", what="the terms of an employee's joint option for provident fund", route="/api/payroll/pf-terms", client_id=client_id)
    return api_response(True, answer)


@router.put("")
def keep_pf_terms(body: PfTermsIn, current_user: dict = Depends(rbac("payroll", "write"))):
    assert_client_access(current_user, body.client_id)
    db = _db()
    if not db:
        return api_response(True, {"has_the_option": True, "notes": pf_terms.NOTES})
    assert_practice_payroll_is_the_partners(body.client_id, current_user)
    assert_payroll_enabled(db, current_user["firm_id"], body.client_id)
    employee = _employee_of_client(db, current_user, body.employee_id, body.client_id, _COLUMNS)
    terms = pf_terms.Terms(body.agreed_wage_paise, body.higher_pension_from, " ".join((body.higher_pension_reference or "").split()) or None)
    return api_response(True, pf_terms_service.keep_terms(db, firm_id=current_user["firm_id"], client_id=body.client_id, employee=employee, terms=terms, current_user=current_user))
