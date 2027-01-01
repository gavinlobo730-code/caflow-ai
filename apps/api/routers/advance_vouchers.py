"""Receipt vouchers and refund vouchers for an advance from a customer: CGST Act s.31(3)(d) and (e) (POST-A-770).

A thin surface over `services/advance_voucher_service.py`: which voucher is due, what it says and what stands in the way are all the rule
module's answers.

# CA REVIEW REQUIRED — the preview is confirmed before a voucher is issued. Nothing here transmits anything to any portal.
"""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from domain.gst import advance_vouchers as av
from models.common import api_response
from models.iso_date import OptionalIsoDate
from models.said import fact
from services import advance_voucher_service as svc

router = APIRouter(prefix="/api/advance-vouchers", tags=["advance_vouchers"])


class AdvanceVoucherIn(BaseModel):
    """One voucher for one receipt. `amount_paise` is a refund voucher's alone: a receipt voucher states the advance the receipt holds."""
    client_id: str
    receipt_id: str
    kind: Literal["receipt_voucher", "refund_voucher"]
    amount_paise: Optional[int] = Field(default=None, gt=0)
    description: str = Field(default="", max_length=av.DESCRIPTION_MAX)
    reverse_charge: bool = fact(False)
    document_no: Optional[str] = Field(default=None, max_length=40)
    document_date: OptionalIsoDate = None


def _db():
    return db_provider.request_db_or_503("Vouchers need the database, and none is configured here.")


@router.post("/preview")
def preview_advance_voucher(data: AdvanceVoucherIn, current_user: dict = Depends(rbac("accounting", "read"))):
    """What the voucher would say, or why there is none. Writes nothing; a POST only because it takes what the CA has typed so far."""
    assert_client_access(current_user, data.client_id)
    return api_response(True, svc.voucher_preview(
        _db(), firm_id=current_user.get("firm_id"), client_id=data.client_id, receipt_id=data.receipt_id, kind=data.kind,
        amount_paise=data.amount_paise, description=data.description, reverse_charge=data.reverse_charge, document_no=data.document_no,
        document_date=str(data.document_date) if data.document_date else None))


@router.get("")
def list_advance_vouchers(client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "read"))):
    assert_client_access(current_user, client_id)
    return api_response(True, svc.issued_vouchers_of_a_client(_db(), firm_id=current_user.get("firm_id"), client_id=client_id))


@router.post("")
def issue_advance_voucher(data: AdvanceVoucherIn, current_user: dict = Depends(rbac("accounting", "write"))):
    """Issue the voucher.

    # CA REVIEW REQUIRED — the CA confirms the preview's particulars first.
    """
    assert_client_access(current_user, data.client_id)
    from services.audit_service import log_event
    row = svc.issue_voucher(
        _db(), firm_id=current_user.get("firm_id"), client_id=data.client_id, receipt_id=data.receipt_id, kind=data.kind,
        amount_paise=data.amount_paise, description=data.description, reverse_charge=data.reverse_charge, document_no=data.document_no,
        document_date=str(data.document_date) if data.document_date else None, actor_id=current_user.get("id"))
    log_event(current_user.get("firm_id") or "", "advance_voucher", row.get("id") or "", "issue", actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"),
              new_data={"kind": data.kind, "document_no": row.get("document_no"), "document_date": str(row.get("document_date")),
                        "receipt_id": data.receipt_id, "amount_paise": row.get("amount_paise")})
    return api_response(True, row)


@router.get("/{voucher_id}/pdf")
def advance_voucher_pdf(voucher_id: str, client_id: str = Query(...), current_user: dict = Depends(rbac("accounting", "read"))):
    """The voucher as it was issued, to give to the customer."""
    assert_client_access(current_user, client_id)
    pdf, name = svc.voucher_pdf(_db(), firm_id=current_user.get("firm_id"), client_id=client_id, voucher_id=voucher_id)
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})
