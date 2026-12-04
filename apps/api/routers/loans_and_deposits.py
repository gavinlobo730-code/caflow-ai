"""A client's loans and fixed deposits, under rbac() (POST-B-014). `services/loans_and_deposits_service.py` says what was wrong.

WHO
    Reading is `accounting:read` and recording one is `accounting:write` (Executive and above, migration 346's tier for both
    tables). The lists are narrowed to the clients the caller reaches, a new row is refused for a client they do not reach in the
    words of a client that does not exist, and the practice's own record is a Partner's alone (guardrail G1).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access, filter_by_client
from core.permissions import rbac
from models.common import api_response
from services import loans_and_deposits_service as records
from services.internal_client_service import assert_partner_for_internal_id

router = APIRouter(prefix="/api/accounting", tags=["accounting"])

#: NUMERIC(5,2): a rate above nil with at most two decimals, under 1000.
Rate = Annotated[Decimal, Field(gt=Decimal("0"), lt=Decimal("1000"), max_digits=5, decimal_places=2)]


class LoanIn(BaseModel):
    client_id: UUID
    loan_type: Literal["term_loan", "overdraft", "cc", "home_loan", "vehicle_loan", "personal_loan", "other"]
    lender_name: str = Field(min_length=1, max_length=200)
    account_number: Optional[str] = Field(default=None, max_length=64)
    principal_paise: int = Field(gt=0)
    outstanding_paise: int = Field(ge=0)
    interest_rate_percent: Rate
    emi_paise: Optional[int] = Field(default=None, ge=0)
    disbursement_date: date
    maturity_date: Optional[date] = None
    notes: Optional[str] = Field(default=None, max_length=2000)


class DepositIn(BaseModel):
    client_id: UUID
    bank_name: str = Field(min_length=1, max_length=200)
    fd_number: Optional[str] = Field(default=None, max_length=64)
    principal_paise: int = Field(gt=0)
    interest_rate_percent: Rate
    start_date: date
    maturity_date: date
    maturity_amount_paise: int = Field(gt=0)
    #: Whether the amount is the screen's estimate rather than the bank's receipt (migration 521). Required: an absent flag would
    #: read as a receipt figure.
    maturity_amount_is_estimate: bool
    is_auto_renewed: bool = False
    tds_applicable: bool = True
    notes: Optional[str] = Field(default=None, max_length=2000)


def _reader():
    return db_provider.service_db()


def _writer():
    return db_provider.privileged_for(db_provider.service_db())


@router.get("/loans")
def list_loans(current_user: dict = Depends(rbac("accounting", "read"))):
    """The firm's loans the caller reaches, newest first."""
    rows = records.list_loans(_reader(), current_user["firm_id"], allowed_client_ids=None)
    return api_response(True, {"loans": filter_by_client(current_user, rows)})


@router.post("/loans")
def record_loan(body: LoanIn, current_user: dict = Depends(rbac("accounting", "write"))):
    assert_client_access(current_user, str(body.client_id), detail=records.CLIENT_NOT_FOUND)
    assert_partner_for_internal_id(str(body.client_id), current_user)
    try:
        made = records.record_loan(_reader(), _writer(), current_user["firm_id"], body.model_dump())
    except records.RecordRefused as e:
        raise HTTPException(status_code=e.status_code, detail=e.sentence) from None
    return api_response(True, {"loan": made})


@router.get("/fixed-deposits")
def list_fixed_deposits(current_user: dict = Depends(rbac("accounting", "read"))):
    """The firm's fixed deposits the caller reaches, newest first."""
    rows = records.list_deposits(_reader(), current_user["firm_id"], allowed_client_ids=None)
    return api_response(True, {"deposits": filter_by_client(current_user, rows)})


@router.post("/fixed-deposits")
def record_fixed_deposit(body: DepositIn, current_user: dict = Depends(rbac("accounting", "write"))):
    assert_client_access(current_user, str(body.client_id), detail=records.CLIENT_NOT_FOUND)
    assert_partner_for_internal_id(str(body.client_id), current_user)
    try:
        made = records.record_deposit(_reader(), _writer(), current_user["firm_id"], body.model_dump())
    except records.RecordRefused as e:
        raise HTTPException(status_code=e.status_code, detail=e.sentence) from None
    return api_response(True, {"deposit": made})
