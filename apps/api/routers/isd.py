"""An Input Service Distributor's month: FORM GSTR-6, its documents and what they rest on (POST-B-102). See `services/isd_service` and `services/isd_records_service`.

Reads ask `gst.read`, everything that changes the month `gst.compute`, and recording the return filed on the portal `gst.approve`.  Nothing here is sent to any portal.
# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator, model_validator

from core import db_provider
from core.authz import assert_client_access
from core.observability import capture_soft_failure
from core.permissions import can_user, rbac
from domain.gst import isd as rule
from models.common import api_response
from models.fy import FYLabel
from models.gst_period import PeriodMMYYYY
from models.said import fact
from services import gst_return_closes_obligation, isd_pdf_service, isd_records_service as records, isd_service as service
from services.audit_service import log_event
from services.obligation_closure import NOT_CLOSED, FROM_COMPLIANCE, answer as closure_answer

router = APIRouter(prefix="/api/isd", tags=["gst_workspace"])

_db = db_provider.request_db

Gstin = Annotated[str, Field(min_length=15, max_length=15)]
Paise = Annotated[int, Field(ge=0, le=10**15)]


class MonthIn(BaseModel):
    client_id: str
    gstin: Gstin
    period: PeriodMMYYYY


class RecipientYearIn(BaseModel):
    """What one recipient turned over in its State. `recipient` is a GSTIN, or a State's two digits for an establishment that is not registered."""
    client_id: str
    recipient: Annotated[str, Field(min_length=2, max_length=15)]
    place: Annotated[Optional[str], Field(max_length=80)] = None
    financial_year: FYLabel
    turnover_paise: Optional[Paise] = None
    quarters: Annotated[list[Optional[Paise]], Field(min_length=4, max_length=4)] = [None, None, None, None]
    operating: bool = fact(True)


class PlaceIn(BaseModel):
    client_id: str
    state_code: Annotated[str, Field(pattern=r"^\d{2}$")]


class UsedByIn(BaseModel):
    client_id: str
    gstin: Gstin
    source_kind: Literal["bill", "transfer", "price_increase", "purchase_return"]
    source_id: str
    to_all: bool
    recipients: Annotated[list[Annotated[str, Field(min_length=2, max_length=15)]], Field(max_length=60)] = []


class IssueIn(MonthIn):
    dated: date
    #: Earlier bills, notes and transfers the person ticked, by id.
    also: Annotated[list[str], Field(max_length=500)] = []


class PutRightIn(MonthIn):
    source_id: str
    to_all: bool
    recipients: Annotated[list[Annotated[str, Field(min_length=2, max_length=15)]], Field(max_length=60)] = []
    #: Absent asks what would be issued and writes nothing.
    dated: Optional[date] = None

    @model_validator(mode="after")
    def _somebody(self):
        if self.to_all == bool(self.recipients):
            raise ValueError("Choose who really used this service: everyone, or the recipients you name.")
        return self


class PassIn(BaseModel):
    client_id: str
    gstin: Gstin
    source_kind: Literal["bill", "purchase_return"]
    source_id: str
    dated: date


class ReceivedIn(BaseModel):
    """An ISD invoice or credit note from a distributor whose books are not here. `gstin` is the registration that received it."""
    client_id: str
    gstin: Gstin
    isd_gstin: Gstin
    kind: Literal["invoice", "credit_note"]
    document_no: Annotated[str, Field(pattern=r"^[A-Za-z0-9/-]{1,16}$")]
    document_date: date
    #: The month whose GSTR-2B shows it.
    period: PeriodMMYYYY
    eligible: Annotated[dict[Literal["igst", "cgst", "sgst", "cess"], Paise], Field(max_length=4)] = {}
    ineligible: Annotated[dict[Literal["igst", "cgst", "sgst", "cess"], Paise], Field(max_length=4)] = {}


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


def _said(current_user: dict, client_id: str, what: str, **more) -> None:
    log_event(current_user["firm_id"], "client", client_id, what, actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"), new_data=more)


# ── The month ────────────────────────────────────────────────────────────────

@router.get("/month")
def month(client_id: Annotated[str, Query(...)], gstin: Annotated[str, Query(...)], period: Annotated[PeriodMMYYYY, Query(...)], current_user: dict = Depends(rbac("gst", "read"))):
    """Who shares the credit, what came in, what is ready or waits, what was issued, and the return's tables."""
    assert_client_access(current_user, client_id)
    return api_response(True, records.isd_month_on_screen(_db(), current_user["firm_id"], client_id, gstin, period))


@router.get("/runs/{run_id}")
def month_of_a_run(run_id: str, client_id: Annotated[str, Query(...)], current_user: dict = Depends(rbac("gst", "read"))):
    """Which distributor's month a ledger entry belongs to, so that its row opens it."""
    assert_client_access(current_user, client_id)
    return api_response(True, records.isd_month_of_a_run(_db(), current_user["firm_id"], client_id, run_id))


@router.post("/recipient-year")
def record_recipient_year(body: RecipientYearIn, current_user: dict = Depends(rbac("gst", "compute"))):
    assert_client_access(current_user, body.client_id)
    out = records.record_an_isd_recipients_year(_db(), current_user["firm_id"], body.client_id, recipient=body.recipient, place=body.place, financial_year=body.financial_year,
                                                turnover_paise=body.turnover_paise, quarters=body.quarters, operating=body.operating, by=current_user.get("id"))
    _said(current_user, body.client_id, "isd_recipient_year_recorded", **out)
    return api_response(True, out)


@router.post("/recipient/remove")
def remove_recipient(body: PlaceIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """Take off an establishment that is not registered, recorded by mistake."""
    assert_client_access(current_user, body.client_id)
    out = records.forget_an_unregistered_recipient(_db(), current_user["firm_id"], body.client_id, body.state_code)
    _said(current_user, body.client_id, "isd_recipient_removed", **out)
    return api_response(True, out)


@router.post("/used-by")
def record_used_by(body: UsedByIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """Who used one service: everyone, or the recipients named."""
    assert_client_access(current_user, body.client_id)
    out = records.record_who_used_an_isd_service(_db(), current_user["firm_id"], body.client_id, body.gstin, source_kind=body.source_kind, source_id=body.source_id,
                                                 to_all=body.to_all, recipients=body.recipients, by=current_user.get("id"))
    _said(current_user, body.client_id, "isd_service_users_recorded", **out)
    return api_response(True, out)


@router.post("/issue")
def issue(body: IssueIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """Issue the month's Input Service Distributor invoices and credit notes."""
    assert_client_access(current_user, body.client_id)
    out = service.issue_isd_month(_db(), current_user["firm_id"], body.client_id, body.gstin, body.period, dated=body.dated.isoformat(), also=body.also, by=current_user.get("id"))
    _said(current_user, body.client_id, "isd_documents_issued", gstin=body.gstin, period=body.period, documents=[d["document_no"] for d in out["documents"]])
    return api_response(True, out)


@router.post("/take-back")
def take_back(body: MonthIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """Cancel every document of a month whose GSTR-6 is not recorded as filed."""
    assert_client_access(current_user, body.client_id)
    out = service.take_back_isd_month(_db(), current_user["firm_id"], body.client_id, body.gstin, body.period, current_user.get("id"))
    _said(current_user, body.client_id, "isd_documents_taken_back", gstin=body.gstin, period=body.period, documents=out["documents"])
    return api_response(True, out)


@router.post("/put-right")
def put_right(body: PutRightIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """A bill that went to the wrong recipients, shared again (Rule 39(2) and (3)). With no date it says what would be issued."""
    assert_client_access(current_user, body.client_id)
    keep = body.dated is not None
    out = service.set_an_isd_bill_right(_db(), current_user["firm_id"], body.client_id, body.gstin, body.period, source_id=body.source_id, used_by=body.recipients,
                                        dated=body.dated.isoformat() if body.dated else None, by=current_user.get("id"), keep=keep)
    if keep:
        _said(current_user, body.client_id, "isd_bill_put_right", gstin=body.gstin, period=body.period, source_id=body.source_id, documents=[d["document_no"] for d in out["documents"]])
    return api_response(True, out)


# ── Credit handed over from a reverse-charge bill ────────────────────────────

@router.post("/transfers")
def pass_credit(body: PassIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """Issue the Rule 54(1A) document that hands a reverse-charge bill's credit to the distributor."""
    assert_client_access(current_user, body.client_id)
    out = records.pass_credit_to_an_isd(_db(), current_user["firm_id"], body.client_id, body.gstin, source_kind=body.source_kind, source_id=body.source_id,
                                        dated=body.dated.isoformat(), by=current_user.get("id"))
    _said(current_user, body.client_id, "isd_credit_passed_on", **out)
    return api_response(True, out)


@router.post("/transfers/{transfer_id}/take-back")
def take_back_transfer(transfer_id: str, client_id: Annotated[str, Query(...)], current_user: dict = Depends(rbac("gst", "compute"))):
    assert_client_access(current_user, client_id)
    out = records.take_back_passed_credit(_db(), current_user["firm_id"], client_id, transfer_id, current_user.get("id"))
    _said(current_user, client_id, "isd_credit_passed_on_taken_back", **out)
    return api_response(True, out)


# ── Documents from a distributor kept elsewhere ──────────────────────────────

@router.get("/received")
def received(client_id: Annotated[str, Query(...)], gstin: Annotated[str, Query(...)], current_user: dict = Depends(rbac("gst", "read"))):
    """The ISD invoices and credit notes this registration received, the latest first: from the client's own distributor, and typed from one kept elsewhere."""
    assert_client_access(current_user, client_id)
    return api_response(True, records.isd_documents_received(_db(), current_user["firm_id"], client_id, gstin))


@router.post("/received")
def record_received(body: ReceivedIn, current_user: dict = Depends(rbac("gst", "compute"))):
    assert_client_access(current_user, body.client_id)
    out = records.record_a_received_isd_document(
        _db(), current_user["firm_id"], body.client_id, body.gstin, isd_gstin=body.isd_gstin, kind=body.kind, document_no=body.document_no, document_date=body.document_date.isoformat(),
        period=body.period, eligible=rule.Credit(**body.eligible), ineligible=rule.Credit(**body.ineligible), by=current_user.get("id"))
    _said(current_user, body.client_id, "isd_document_received", **out)
    return api_response(True, out)


@router.post("/received/{document_id}/take-back")
def take_back_received(document_id: str, client_id: Annotated[str, Query(...)], current_user: dict = Depends(rbac("gst", "compute"))):
    assert_client_access(current_user, client_id)
    out = records.take_back_a_received_isd_document(_db(), current_user["firm_id"], client_id, document_id, current_user.get("id"))
    _said(current_user, client_id, "isd_document_received_taken_back", **out)
    return api_response(True, out)


# ── The return as filed ──────────────────────────────────────────────────────

@router.post("/filed")
def record_filed(body: FiledIn, current_user: dict = Depends(rbac("gst", "approve"))):
    """Record the GSTR-6 filed on the portal.  # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: nothing is sent from here."""
    assert_client_access(current_user, body.client_id)
    db, firm_id = _db(), current_user["firm_id"]
    out = records.record_an_isd_month_filed(db, firm_id, body.client_id, body.gstin, body.period, filed_on=body.filed_on.isoformat(), arn=body.arn, by=current_user.get("id"))
    _said(current_user, body.client_id, "isd_return_recorded_filed", gstin=body.gstin, period=body.period, arn=body.arn, filed_on=body.filed_on.isoformat())
    try:
        out["obligation"] = gst_return_closes_obligation.close_for_filed_return(
            db, firm_id=firm_id, client_id=body.client_id, obligation_type="GSTR6", period=body.period, frequency="monthly", filed_date=body.filed_on.isoformat(), arn=body.arn,
            actor=current_user, may_write_compliance=can_user(current_user, "compliance", "write"))
    except Exception as exc:  # noqa: BLE001 - the return IS filed, and what stopped its deadline closing is said and not raised
        capture_soft_failure(exc, operation="isd.close_obligation", firm_id=firm_id, client_id=body.client_id)
        out["obligation"] = closure_answer(NOT_CLOSED, f"The filing is recorded. Its deadline could not be closed. {FROM_COMPLIANCE}")
    return api_response(True, out)


@router.post("/filed/take-back")
def take_back_filed(body: MonthIn, current_user: dict = Depends(rbac("gst", "approve"))):
    """Take off a filing recorded by mistake."""
    assert_client_access(current_user, body.client_id)
    out = records.take_back_an_isd_filing(_db(), current_user["firm_id"], body.client_id, body.gstin, body.period)
    _said(current_user, body.client_id, "isd_return_record_taken_back", gstin=body.gstin, period=body.period)
    return api_response(True, out)


# ── The papers ───────────────────────────────────────────────────────────────

def _page(content: bytes, name: str) -> Response:
    return Response(content=content, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name.replace("/", "-")}.pdf"'})


@router.get("/documents/{document_id}/pdf")
def document_pdf(document_id: str, client_id: Annotated[str, Query(...)], current_user: dict = Depends(rbac("gst", "read"))):
    """An Input Service Distributor invoice or credit note, with Rule 54(1)'s particulars."""
    assert_client_access(current_user, client_id)
    return _page(*isd_pdf_service.isd_document_page(_db(), current_user["firm_id"], client_id, document_id))


@router.get("/transfers/{transfer_id}/pdf")
def transfer_pdf(transfer_id: str, client_id: Annotated[str, Query(...)], current_user: dict = Depends(rbac("gst", "read"))):
    """The invoice or credit note of Rule 54(1A)."""
    assert_client_access(current_user, client_id)
    return _page(*isd_pdf_service.rule_54_1a_page(_db(), current_user["firm_id"], client_id, transfer_id))
