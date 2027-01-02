"""The TDS statement file: who signs it, and the file itself (POST-B-132).

`GET` says what is recorded and what is still to be asked, `PUT /person` records the person responsible for deducting tax, `PUT /supplier` what the
statement of payments to non-residents asks of one supplier, `PUT /customer` what the one of tax collected asks of a buyer, and `POST` builds the file from the same books the Compute screen reads. A file that cannot be built whole is not offered: the answer names what stops it.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to TRACES or any government portal. Nothing here transmits.
"""
from __future__ import annotations

import re
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from core import db_provider
from core.authz import assert_client_access
from core.ist_clock import ist_today
from core.permissions import can_user, rbac
from domain.pan import is_pan
from domain.tds import deductor
from domain.tds.statement_file import formats
from domain.tds.statement_pack import no_file_because
from models.answers import answers
from models.common import api_response
from models.fy import FYLabel
from models.tcs_answers import KeptCustomer
from models.said import fact
from services.tds_deductor_service import deductor_sources

router = APIRouter(prefix="/api/tds/statement-file", tags=["TDS statement file"])

ReturnType = Literal["24Q", "26Q", "27Q", "27EQ"]
Quarter = Literal["Q1", "Q2", "Q3", "Q4"]

_db = db_provider.request_db


class PersonIn(BaseModel):
    """The person responsible for deducting tax, as the statement file names them. Every field is one the format makes compulsory."""
    client_id: str
    name: str
    designation: str
    pan: str
    address: str
    city: str
    state: str
    pincode: str
    email: str
    mobile: str
    deductor_category: Optional[str] = None

    @field_validator("name", "designation", "address", "city")
    @classmethod
    def _said(cls, v: str, info) -> str:
        text, most = " ".join(v.split()), {"name": 75, "designation": 20, "address": 100, "city": 25}[info.field_name]
        if not text:
            raise ValueError(f"Enter the {info.field_name} of the person responsible for deducting tax.")
        if len(text) > most:
            raise ValueError(f"The {info.field_name} can have at most {most} letters in the statement.")
        return text

    @field_validator("pan")
    @classmethod
    def _a_pan(cls, v: str) -> str:
        pan = v.strip().upper()
        if not is_pan(pan):
            raise ValueError("Enter the person's own PAN: five letters, four digits and a letter.")
        return pan

    @field_validator("state")
    @classmethod
    def _a_state(cls, v: str) -> str:
        if formats.state_code(v) is None:
            raise ValueError("Choose the person's State from the list.")
        return " ".join(v.split())

    @field_validator("pincode")
    @classmethod
    def _a_pincode(cls, v: str) -> str:
        if not re.fullmatch(r"[1-9][0-9]{5}", v.strip()):
            raise ValueError("A pincode has six digits.")
        return v.strip()

    @field_validator("email")
    @classmethod
    def _an_email(cls, v: str) -> str:
        if len(v.strip()) > 75 or not re.fullmatch(r"[^\s@^]+@[^\s@^]+\.[^\s@^]+", v.strip()):
            raise ValueError("Enter an email address, such as name@example.com.")
        return v.strip()

    @field_validator("mobile")
    @classmethod
    def _a_mobile(cls, v: str) -> str:
        digits = re.sub(r"\D", "", v)
        digits = digits[2:] if len(digits) == 12 and digits.startswith("91") else digits
        if len(digits) != 10:
            raise ValueError("A mobile number has ten digits.")
        return digits

    @field_validator("deductor_category")
    @classmethod
    def _a_category(cls, v: Optional[str]) -> Optional[str]:
        if v and v not in formats.CATEGORIES:
            raise ValueError("Choose the kind of deductor from the list.")
        return v or None


class SupplierAnswersIn(BaseModel):
    """What the CA says of a non-resident supplier. One left out stays as it is recorded."""
    client_id: str
    vendor_id: str
    status: Optional[int] = Field(default=None, ge=1, le=10)
    opts_out: Optional[bool] = None
    grossed_up: Optional[bool] = None


class CustomerAnswersIn(BaseModel):
    """What the CA says of a buyer tax is collected from. One left out stays as it is recorded."""
    client_id: str
    customer_id: str
    status: Optional[int] = Field(default=None, ge=1, le=10)
    opts_out: Optional[bool] = None


class StatementFileRequest(BaseModel):
    """What the file asks that the books do not say. An answer left out is asked for, never assumed."""
    client_id: str
    financial_year: FYLabel
    quarter: Quarter
    return_type: ReturnType = fact("26Q")
    filed_before: Optional[bool] = None
    previous_token: str = ""
    deductor_moved: Optional[bool] = None
    responsible_moved: Optional[bool] = None


@router.get("")
def statement_file_details(client_id: str, financial_year: Annotated[FYLabel, Query()], quarter: Annotated[Quarter, Query()],
                           return_type: ReturnType = "26Q", user: dict = Depends(rbac("tds", "read"))):
    """Who signs this client's statements, what kind of deductor it is, and the last statement furnished before this quarter."""
    from services import tds_statement_file_service as service
    assert_client_access(user, client_id)
    return api_response(True, service.details(_db(), user["firm_id"], client_id, return_type, financial_year, quarter))


@router.put("/person")
def record_the_person_responsible(body: PersonIn, user: dict = Depends(rbac("tds", "compute"))):
    """Record who signs this client's TDS statements."""
    from services import tds_statement_file_service as service
    assert_client_access(user, body.client_id)
    return api_response(True, service.save_signatory(_db(), user, body.client_id, body.model_dump(exclude={"client_id"})))


@router.put("/supplier")
def record_what_the_statement_asks_of_a_supplier(body: SupplierAnswersIn, user: dict = Depends(rbac("tds", "compute"))):
    """Keep on a non-resident supplier's record what kind of person they are, whether they opted out of the new regime, and whether they are paid grossed up."""
    from services import tds_statement_file_service as service
    assert_client_access(user, body.client_id)
    if not service.save_supplier_answers(_db(), user, body.client_id, body.vendor_id, body.model_dump(include={"status", "opts_out", "grossed_up"})):
        raise HTTPException(status_code=404, detail="This client has no such supplier living outside India.")
    return api_response(True, {"vendor_id": body.vendor_id})


@router.put("/customer", responses=answers(KeptCustomer))
def record_what_the_statement_asks_of_a_customer(body: CustomerAnswersIn, user: dict = Depends(rbac("tds", "compute"))):
    """Keep on a customer's record what kind of person they are and whether they opted out of the new regime, which the statement of tax collected asks."""
    from services import tds_statement_file_service as service
    assert_client_access(user, body.client_id)
    if not service.save_customer_answers(_db(), user, body.client_id, body.customer_id, body.model_dump(include={"status", "opts_out"})):
        raise HTTPException(status_code=404, detail="This client has no such customer.")
    return api_response(True, {"customer_id": body.customer_id})


@router.post("")
def build_the_statement_file(req: StatementFileRequest, user: dict = Depends(rbac("tds", "compute"))):
    """The statement file from the books, or what stops it.

    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to TRACES or any government portal.
    """
    from services import tds_statement_file_service as service
    from services.tds_return_service import statement_from_books
    assert_client_access(user, req.client_id)
    why_not = no_file_because(req.return_type, req.financial_year, req.quarter)
    if why_not:
        raise HTTPException(status_code=422, detail=f"{why_not} Use the keying figures on this screen in the Department's own utility.")
    # The salary statement is payroll: every employee, their PAN and their pay. So it asks what `POST /api/tds/24q/from-books` asks beside this route's own pair.
    if req.return_type == "24Q" and not can_user(user, "payroll", "read"):
        raise HTTPException(status_code=403, detail="The salary statement lists employees and their pay, so preparing it also needs permission to view payroll.")
    db, firm_id = _db(), user["firm_id"]
    who, missing = deductor.resolve(*deductor_sources(db, firm_id, req.client_id))
    if who is None:
        raise HTTPException(status_code=422, detail=deductor.refusal_detail(missing))
    try:
        statement = statement_from_books(db, firm_id, req.client_id, req.return_type, req.financial_year, req.quarter, who)
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve)) from ve
    return api_response(True, service.build(
        db, firm_id, req.client_id, statement, who, return_type=req.return_type, filed_before=req.filed_before, previous_token=req.previous_token,
        deductor_moved=req.deductor_moved, responsible_moved=req.responsible_moved, today=ist_today()))
