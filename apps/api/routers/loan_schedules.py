"""A loan's repayment schedule and the year-end figures it gives (POST-B-240). `services/loan_schedule_service.py` says what is kept and why.

WHO. Reading is `accounting:read`; recording, uploading or removing a schedule is `accounting:write`, the tier that records the loan itself. Each route finds the loan
under the caller's firm and then asks whether the caller reaches its client; the practice's own loans are a Partner's alone (guardrail G1).
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, model_validator

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from domain.loans.schedule import MOST_INSTALMENTS
from models.common import api_response
from models.fy import FYLabel
from services import loan_schedule_service as schedules
from services.audit_service import audited
from services.internal_client_service import assert_partner_for_internal_id

router = APIRouter(prefix="/api/accounting/loans", tags=["accounting"])

_db = db_provider.service_db

Paise = Annotated[int, Field(ge=0, le=10**15)]


class InstalmentIn(BaseModel):
    """One row of the lender's own schedule."""
    instalment_no: Optional[int] = Field(default=None, gt=0, le=10_000)
    due_on: date
    instalment_paise: Paise
    principal_paise: Paise
    interest_paise: Paise
    balance_paise: Paise


class ScheduleIn(BaseModel):
    source: Literal["lenders_own", "worked_out"]
    principal_account_id: UUID
    interest_account_id: UUID
    #: Left out, nobody said. False marks a paid line for the question of tax on the interest.
    lender_is_a_bank: Optional[bool] = None
    #: The lender's own.
    rows: Optional[list[InstalmentIn]] = Field(default=None, max_length=MOST_INSTALMENTS)
    file_name: Optional[str] = Field(default=None, max_length=200)
    #: Worked out: what is still owed, the rate, the next due day, and the instalment or how many are left.
    balance_paise: Optional[int] = Field(default=None, gt=0, le=10**15)
    annual_rate_bps: Optional[int] = Field(default=None, ge=0, lt=100_000)
    first_due_on: Optional[date] = None
    instalment_paise: Optional[int] = Field(default=None, gt=0, le=10**15)
    months: Optional[int] = Field(default=None, ge=1, le=MOST_INSTALMENTS)

    @model_validator(mode="after")
    def _what_each_source_needs(self):
        if self.source == "lenders_own" and not self.rows:
            raise ValueError("Upload the lender's schedule: the file has no instalments.")
        if self.source == "worked_out" and (self.balance_paise is None or self.annual_rate_bps is None or self.first_due_on is None):
            raise ValueError("Enter what is still owed, the interest rate and the day the next instalment is due.")
        return self


def _assert_loan_scope(loan_id: str, current_user: dict) -> dict:
    loan = schedules.loan_of_the_firm(_db(), current_user["firm_id"], loan_id)
    assert_client_access(current_user, str(loan["client_id"]), detail=schedules.LOAN_NOT_FOUND)
    assert_partner_for_internal_id(str(loan["client_id"]), current_user)
    return loan


@router.get("/year-end")
def loans_at_the_year_end(client_id: UUID, financial_year: Annotated[FYLabel, Query(...)], current_user: dict = Depends(rbac("accounting", "read"))):
    """What each of the client's loans owes at the end of the year by its schedule, the part due within twelve months, the year's interest, and the ledgers beside them."""
    assert_client_access(current_user, str(client_id))
    assert_partner_for_internal_id(str(client_id), current_user)
    return api_response(True, schedules.at_the_year_end(_db(), current_user["firm_id"], str(client_id), financial_year))


@router.get("/{loan_id}/schedule")
def read_schedule(loan_id: str, current_user: dict = Depends(rbac("accounting", "read"))):
    """The loan's schedule, and the ledgers one may name."""
    loan = _assert_loan_scope(loan_id, current_user)
    return api_response(True, {**schedules.view(_db(), current_user["firm_id"], loan), "ledgers": schedules.ledger_choices(_db(), current_user["firm_id"], str(loan["client_id"]))})


@router.put("/{loan_id}/schedule")
@audited("loan_schedule", action="update")
def keep_schedule(loan_id: str, body: ScheduleIn, current_user: dict = Depends(rbac("accounting", "write"))):
    loan = _assert_loan_scope(loan_id, current_user)
    return api_response(True, schedules.save(_db(), current_user["firm_id"], loan, body.model_dump(), actor_id=current_user.get("id")))


@router.delete("/{loan_id}/schedule")
@audited("loan_schedule", action="delete")
def remove_schedule(loan_id: str, current_user: dict = Depends(rbac("accounting", "write"))):
    loan = _assert_loan_scope(loan_id, current_user)
    schedules.remove(_db(), current_user["firm_id"], loan)
    return api_response(True, {"id": loan["id"], "client_id": loan["client_id"], "removed": True})
