"""Tax deducted at source under GST (POST-B-102): a client that deducts it from its suppliers and files FORM GSTR-7, and a client its customers deduct it from. See `services/gst_tds_service` and
`services/gst_tds_credit_service`.

Reads ask `gst.read`, everything that changes a month `gst.compute`, and recording the return filed on the portal `gst.approve`.  Nothing here is sent to any portal.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, field_validator

from core import db_provider
from core.authz import assert_client_access
from core.observability import capture_soft_failure
from core.permissions import can_user, rbac
from models.common import api_response
from models.gst_period import PeriodMMYYYY
from models.iso_date import OptionalIsoDate
from services import gst_return_closes_obligation, gst_tds_credit_service as credits_, gst_tds_service as service
from services.audit_service import log_event
from services.obligation_closure import FROM_COMPLIANCE, NOT_CLOSED, answer as closure_answer

router = APIRouter(prefix="/api/gst-tds", tags=["gst_workspace"])

_db = db_provider.request_db

Gstin = Annotated[str, Field(min_length=15, max_length=15)]
Paise = Annotated[int, Field(ge=0, le=10**15)]
Reason = Literal["contract_within_the_limit", "between_public_bodies", "both_public_sector_undertakings", "not_metal_scrap", "reverse_charge", "other"]


class DeductorIn(BaseModel):
    client_id: str
    gstin: Gstin


class DeductsOnIn(DeductorIn):
    deducts_on: Literal["every_supply", "metal_scrap"]


class FromABillIn(DeductorIn):
    purchase_bill_id: str
    deducted_on: date
    #: Absent: from all of the bill that is left.
    liable_paise: Optional[Annotated[int, Field(gt=0, le=10**15)]] = None


class DocumentIn(DeductorIn):
    """A supplier's document that is not a bill in these books. `inter_state`: it bears integrated tax."""
    vendor_id: str
    document_no: Annotated[str, Field(min_length=1, max_length=40)]
    document_date: date
    document_value_paise: Annotated[int, Field(gt=0, le=10**15)]
    inter_state: bool
    deducted_on: date
    liable_paise: Paise

    @field_validator("document_no")
    @classmethod
    def _trimmed(cls, v: str) -> str:
        said = v.strip()
        if not said:
            raise ValueError("Enter the document's number.")
        return said


class SaidAgainIn(DocumentIn):
    """A row of an earlier month's return as it should have been. `replaces`: the deductions the row is made of. Nothing liable brings it to nil."""
    replaces: Annotated[list[str], Field(min_length=1, max_length=200)]


class NotDueIn(DeductorIn):
    purchase_bill_ids: Annotated[list[str], Field(min_length=1, max_length=200)]
    reason: Reason
    note: Annotated[Optional[str], Field(max_length=400)] = None


class AskAgainIn(BaseModel):
    client_id: str
    purchase_bill_id: str


class MonthIn(DeductorIn):
    period: PeriodMMYYYY


class FiledIn(MonthIn):
    filed_on: date
    #: The acknowledgement number the portal gave.
    arn: Annotated[str, Field(min_length=1, max_length=40)]

    @field_validator("arn")
    @classmethod
    def _a_number(cls, v: str) -> str:
        said = v.strip().upper()
        if not said:
            raise ValueError("Enter the acknowledgement number (ARN) the portal gave.")
        return said


class TaxTakenIn(BaseModel):
    """What a customer deducted (`tds`) or a marketplace collected (`tcs`), off its certificate or statement. `gstin` is the client's own registration that made the sale."""
    client_id: str
    gstin: Gstin
    kind: Literal["tds", "tcs"]
    customer_id: str
    sales_invoice_id: Optional[str] = None
    taken_by_gstin: Optional[Gstin] = None
    taken_on: date
    liable_paise: Annotated[int, Field(gt=0, le=10**15)]
    igst_paise: Paise = 0
    cgst_paise: Paise = 0
    sgst_paise: Paise = 0
    accepted_on: OptionalIsoDate = None

    @field_validator("taken_by_gstin", mode="before")
    @classmethod
    def _upper(cls, v):
        return v.strip().upper() or None if isinstance(v, str) else v


class AcceptedIn(BaseModel):
    client_id: str
    accepted_on: OptionalIsoDate = None


def _said(current_user: dict, client_id: str, what: str, **more) -> None:
    log_event(current_user["firm_id"], "client", client_id, what, actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), new_data=more)


# ── A client that deducts ────────────────────────────────────────────────────

@router.get("/month")
def month(client_id: Annotated[str, Query(...)], gstin: Annotated[str, Query(...)], period: Annotated[PeriodMMYYYY, Query(...)], current_user: dict = Depends(rbac("gst", "read"))):
    """The bills to look at, what was deducted, what a person said is not due, and the return's tables."""
    assert_client_access(current_user, client_id)
    return api_response(True, service.month_answer(_db(), current_user["firm_id"], client_id, gstin, period))


@router.get("/entries/{source_id}")
def where_an_entry_belongs(source_id: str, client_id: Annotated[str, Query(...)], current_user: dict = Depends(rbac("gst", "read"))):
    """Which registration and month a ledger entry's deduction is in, so that its row opens it."""
    assert_client_access(current_user, client_id)
    return api_response(True, service.where_it_belongs(_db(), current_user["firm_id"], client_id, source_id))


@router.post("/deducts-on")
def record_deducts_on(body: DeductsOnIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """What this registration deducts from: every taxable supply, or metal scrap alone."""
    assert_client_access(current_user, body.client_id)
    out = service.say_what_it_deducts_from(db_provider.privileged_for(_db()), current_user["firm_id"], body.client_id, body.gstin, body.deducts_on)
    _said(current_user, body.client_id, "gst_deductor_says_what_it_deducts_from", **out)
    return api_response(True, out)


@router.post("/deductions/bill")
def deduct_from_bill(body: FromABillIn, current_user: dict = Depends(rbac("gst", "compute"))):
    assert_client_access(current_user, body.client_id)
    out = service.deduct_from_a_bill(_db(), current_user["firm_id"], body.client_id, body.gstin, body.purchase_bill_id, on=body.deducted_on.isoformat(), liable_paise=body.liable_paise,
                                     by=current_user.get("id"))
    _said(current_user, body.client_id, "gst_deducted_from_supplier", **out)
    return api_response(True, out)


@router.post("/deductions/document")
def deduct_from_document(body: DocumentIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """Deduct from an advance, or from a document that is not in these books."""
    assert_client_access(current_user, body.client_id)
    out = service.deduct_from_a_typed_document(
        _db(), current_user["firm_id"], body.client_id, body.gstin, vendor_id=body.vendor_id, number=body.document_no, dated=body.document_date.isoformat(), value_paise=body.document_value_paise,
        inter_state=body.inter_state, on=body.deducted_on.isoformat(), liable_paise=body.liable_paise, by=current_user.get("id"))
    _said(current_user, body.client_id, "gst_deducted_from_supplier", **out)
    return api_response(True, out)


@router.post("/deductions/correct")
def correct_filed_row(body: SaidAgainIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """Say again, whole, a row of an earlier month's return (Table 4)."""
    assert_client_access(current_user, body.client_id)
    out = service.say_a_filed_row_again(
        _db(), current_user["firm_id"], body.client_id, body.gstin, body.replaces, on=body.deducted_on.isoformat(), vendor_id=body.vendor_id, number=body.document_no,
        dated=body.document_date.isoformat(), value_paise=body.document_value_paise, inter_state=body.inter_state, liable_paise=body.liable_paise, by=current_user.get("id"))
    _said(current_user, body.client_id, "gst_deduction_corrected", replaces=body.replaces, **out)
    return api_response(True, out)


@router.post("/deductions/{deduction_id}/take-back")
def take_back_deduction(deduction_id: str, client_id: Annotated[str, Query(...)], current_user: dict = Depends(rbac("gst", "compute"))):
    assert_client_access(current_user, client_id)
    out = service.take_back_a_deduction(_db(), current_user["firm_id"], client_id, deduction_id, current_user.get("id"))
    _said(current_user, client_id, "gst_deduction_taken_back", **out)
    return api_response(True, out)


@router.post("/not-due")
def record_not_due(body: NotDueIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """Why no tax is deducted from these bills."""
    assert_client_access(current_user, body.client_id)
    out = service.say_nothing_is_due(_db(), current_user["firm_id"], body.client_id, body.gstin, body.purchase_bill_ids, reason=body.reason, note=body.note, by=current_user.get("id"))
    _said(current_user, body.client_id, "gst_deduction_not_due", **out)
    return api_response(True, out)


@router.post("/not-due/ask-again")
def ask_again(body: AskAgainIn, current_user: dict = Depends(rbac("gst", "compute"))):
    assert_client_access(current_user, body.client_id)
    out = service.ask_about_a_bill_again(_db(), current_user["firm_id"], body.client_id, body.purchase_bill_id)
    _said(current_user, body.client_id, "gst_deduction_asked_again", **out)
    return api_response(True, out)


@router.post("/filed")
def record_filed(body: FiledIn, current_user: dict = Depends(rbac("gst", "approve"))):
    """Record the GSTR-7 filed on the portal.  # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: nothing is sent from here."""
    assert_client_access(current_user, body.client_id)
    db, firm_id = _db(), current_user["firm_id"]
    out = service.record_the_month_filed(db, firm_id, body.client_id, body.gstin, body.period, filed_on=body.filed_on.isoformat(), arn=body.arn, by=current_user.get("id"))
    _said(current_user, body.client_id, "gst_tds_return_recorded_filed", **out)
    try:
        out["obligation"] = gst_return_closes_obligation.close_for_filed_return(
            db, firm_id=firm_id, client_id=body.client_id, obligation_type="GSTR7", period=body.period, frequency="monthly", filed_date=body.filed_on.isoformat(), arn=body.arn,
            actor=current_user, may_write_compliance=can_user(current_user, "compliance", "write"))
    except Exception as exc:  # noqa: BLE001 - the return IS filed, and what stopped its deadline closing is said and not raised
        capture_soft_failure(exc, operation="gst_tds.close_obligation", firm_id=firm_id, client_id=body.client_id)
        out["obligation"] = closure_answer(NOT_CLOSED, f"The filing is recorded. Its deadline could not be closed. {FROM_COMPLIANCE}")
    return api_response(True, out)


@router.post("/filed/take-back")
def take_back_filed(body: MonthIn, current_user: dict = Depends(rbac("gst", "approve"))):
    """Take off a filing recorded by mistake."""
    assert_client_access(current_user, body.client_id)
    out = service.take_back_the_filing(_db(), current_user["firm_id"], body.client_id, body.gstin, body.period)
    _said(current_user, body.client_id, "gst_tds_return_record_taken_back", **out)
    return api_response(True, out)


# ── A client whose customers deduct ──────────────────────────────────────────

@router.get("/credits")
def credits(client_id: Annotated[str, Query(...)], current_user: dict = Depends(rbac("gst", "read"))):
    """Tax customers deducted from this client and marketplaces collected, the latest first."""
    assert_client_access(current_user, client_id)
    return api_response(True, credits_.tax_taken_from(_db(), current_user["firm_id"], client_id))


@router.post("/credits")
def record_credit(body: TaxTakenIn, current_user: dict = Depends(rbac("gst", "compute"))):
    assert_client_access(current_user, body.client_id)
    out = credits_.record_tax_taken(
        _db(), current_user["firm_id"], body.client_id, body.gstin, kind=body.kind, customer_id=body.customer_id, invoice_id=body.sales_invoice_id, taken_by_gstin=body.taken_by_gstin,
        taken_on=body.taken_on.isoformat(), liable_paise=body.liable_paise, igst_paise=body.igst_paise, cgst_paise=body.cgst_paise, sgst_paise=body.sgst_paise,
        accepted_on=str(body.accepted_on) if body.accepted_on else None, by=current_user.get("id"))
    _said(current_user, body.client_id, "gst_taken_by_customer_recorded", **out)
    return api_response(True, out)


@router.post("/credits/{credit_id}/accepted")
def record_accepted(credit_id: str, body: AcceptedIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """The day it was accepted on the portal, or none where that was recorded by mistake."""
    assert_client_access(current_user, body.client_id)
    out = credits_.record_it_accepted(_db(), current_user["firm_id"], body.client_id, credit_id, str(body.accepted_on) if body.accepted_on else None)
    _said(current_user, body.client_id, "gst_taken_by_customer_accepted", **out)
    return api_response(True, out)


@router.post("/credits/{credit_id}/take-back")
def take_back_credit(credit_id: str, client_id: Annotated[str, Query(...)], current_user: dict = Depends(rbac("gst", "compute"))):
    assert_client_access(current_user, client_id)
    out = credits_.take_back_tax_taken(_db(), current_user["firm_id"], client_id, credit_id, current_user.get("id"))
    _said(current_user, client_id, "gst_taken_by_customer_taken_back", **out)
    return api_response(True, out)
