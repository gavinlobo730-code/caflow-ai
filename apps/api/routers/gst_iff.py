"""Recording that a month was furnished through the Invoice Furnishing Facility, and taking that record back (POST-A-850).

`services/gst_iff_service` is the work and `domain/gst/iff_furnished` the rule (CGST Rule 59(3)). The month itself is prepared by
`GET /api/gst-workspace/iff/compute`.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Nothing here reaches the portal: the CA furnishes there and records it here.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import rbac
from models.common import api_response
from models.gst_period import PeriodMMYYYY
from services import client_gst_registration_service as regs
from services import gst_iff_service as service
from services.audit_service import log_event

router = APIRouter(prefix="/api/gst-workspace/iff", tags=["gst"])


def _db():
    return db_provider.service_db_or_503("What was furnished through the facility is kept in the database and is unavailable without it.")


class IffFurnishedIn(BaseModel):
    client_id: str
    #: MMYYYY of the calendar month furnished for.
    period: PeriodMMYYYY
    gstin: Optional[str] = None
    furnished_on: date
    arn: Optional[str] = Field(default=None, max_length=50)
    note: Optional[str] = Field(default=None, max_length=500)
    #: The documents that were furnished, by the key the prepared month gave each.
    documents: list[str] = Field(min_length=1, max_length=5000)


class IffTakeBackIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/furnished")
def record_furnished(body: IffFurnishedIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """Record one month as furnished on the portal, with the documents in it. The quarter's file then leaves them out."""
    assert_client_access(current_user, body.client_id)
    firm_id = current_user["firm_id"]
    db = _db()
    registration = regs.resolve(db, firm_id, body.client_id, body.gstin)
    made = service.record(db, firm_id=firm_id, client_id=body.client_id, gstin=registration.gstin, period=body.period,
                          furnished_on=body.furnished_on, arn=(body.arn or "").strip() or None, note=(body.note or "").strip() or None,
                          keys=body.documents, recorded_by=current_user.get("id"))
    log_event(firm_id, "gst_iff_furnished", made["id"], "create", actor_id=current_user.get("auth_user_id"),
              new_data={"client_id": body.client_id, "gstin": registration.gstin, "documents": made["document_count"], "value_paise": made["value_paise"],
                        "period": body.period, "furnished_on": body.furnished_on.isoformat(), "arn": made["arn"]})
    return api_response(True, {"furnished": made})


@router.post("/furnished/{record_id}/take-back")
def take_back_furnished(record_id: str, body: IffTakeBackIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """Take back a record made by mistake, with the reason. What was furnished on the portal is not changed by this."""
    firm_id = current_user["firm_id"]
    db = _db()
    row = service.find(db, firm_id, record_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    assert_client_access(current_user, row["client_id"])
    reason = body.reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="Say why the record is taken back.")
    if row.get("retracted_at") or not service.take_back(db, firm_id=firm_id, row=row, reason=reason, taken_back_by=current_user.get("id")):
        raise HTTPException(status_code=409, detail="This record was already taken back.")
    log_event(firm_id, "gst_iff_furnished", record_id, "update", actor_id=current_user.get("auth_user_id"),
              new_data={"client_id": row["client_id"], "period": row["period"], "taken_back": True, "reason": reason})
    return api_response(True, {"id": record_id, "taken_back": True})
