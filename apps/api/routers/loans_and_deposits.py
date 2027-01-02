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

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access, filter_by_client
from core.permissions import rbac
from domain.loans import deposit_maturity
from models.common import api_response
from models.said import fact
from services import idempotency
from services import loans_and_deposits_service as records
from services.internal_client_service import assert_partner_for_internal_id

router = APIRouter(prefix="/api/accounting", tags=["accounting"])

#: NUMERIC(5,2): a rate above nil with at most two decimals, under 1000.
Rate = Annotated[Decimal, Field(gt=Decimal("0"), lt=Decimal("1000"), max_digits=5, decimal_places=2)]


#: The deposit's own terms, off its receipt (`domain/loans/deposit_maturity.py`).
InterestTerms = Literal["paid_out", "at_maturity", "compounded"]
CompoundingMonths = Literal[1, 3, 6, 12]
DaysLeft = Literal["simple_365", "simple_actual", "none"]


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
    #: The amount printed on the deposit receipt, and nothing else: an amount the terms give is worked out by the server (POST-A-266).
    maturity_amount_paise: Optional[int] = Field(default=None, gt=0)
    #: Sent by a page opened before that change, with an amount it had worked out itself. True means the amount is not the receipt's, so it
    #: is not kept.
    maturity_amount_is_estimate: Optional[bool] = None
    interest_terms: Optional[InterestTerms] = None
    compounding_months: Optional[CompoundingMonths] = None
    days_left_terms: Optional[DaysLeft] = None
    is_auto_renewed: bool = fact(False)
    tds_applicable: bool = fact(True)
    notes: Optional[str] = Field(default=None, max_length=2000)


#: The key a file's row carries, so that the file run again records nothing twice (POST-B-213, `services/idempotency.run_once`).
SaveKey = Annotated[Optional[str], Header(alias=idempotency.HEADER)]


def _once(key: Optional[str], operation: str, body: BaseModel, current_user: dict, make):
    return idempotency.run_once(idempotency.store(), key=key, current_user=current_user, operation=operation, body=body.model_dump(mode="json"), make=make)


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
def record_loan(body: LoanIn, current_user: dict = Depends(rbac("accounting", "write")), idempotency_key: SaveKey = None):
    assert_client_access(current_user, str(body.client_id), detail=records.CLIENT_NOT_FOUND)
    assert_partner_for_internal_id(str(body.client_id), current_user)
    return _once(idempotency_key, "loan.create", body, current_user, lambda: _record_loan(body, current_user))


def _record_loan(body: LoanIn, current_user: dict) -> dict:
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


@router.get("/fixed-deposits/maturity")
def fixed_deposit_maturity(
    principal_paise: Annotated[int, Query(gt=0, le=10**15)],
    annual_rate_bps: Annotated[int, Query(gt=0, lt=100_000)],
    start_date: date,
    maturity_date: date,
    interest_terms: InterestTerms,
    compounding_months: Annotated[Optional[int], Query()] = None,
    days_left_terms: Optional[DaysLeft] = None,
    current_user: dict = Depends(rbac("accounting", "read")),
):
    """What the terms typed on the form give, by the rule the record is made with. Refused in words where a term is still needed."""
    try:
        out = deposit_maturity.work_out(principal_paise, Decimal(annual_rate_bps) / 100, start_date, maturity_date, interest_terms=interest_terms,
                                        compounding_months=compounding_months, days_left=days_left_terms)
    except deposit_maturity.TermNeeded as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    return api_response(True, {"maturity_amount_paise": out.amount_paise, "whole_periods": out.whole_periods, "days_left": out.days_left,
                               "worked": out.worked})


@router.post("/fixed-deposits")
def record_fixed_deposit(body: DepositIn, current_user: dict = Depends(rbac("accounting", "write")), idempotency_key: SaveKey = None):
    assert_client_access(current_user, str(body.client_id), detail=records.CLIENT_NOT_FOUND)
    assert_partner_for_internal_id(str(body.client_id), current_user)
    return _once(idempotency_key, "fixed_deposit.create", body, current_user, lambda: _record_fixed_deposit(body, current_user))


def _record_fixed_deposit(body: DepositIn, current_user: dict) -> dict:
    try:
        made = records.record_deposit(_reader(), _writer(), current_user["firm_id"], body.model_dump())
    except records.RecordRefused as e:
        raise HTTPException(status_code=e.status_code, detail=e.sentence) from None
    return api_response(True, {"deposit": made})
