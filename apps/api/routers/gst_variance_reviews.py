"""The differences between a client's books and GSTR-2B, and what was decided about each (POST-B-096). See `services/gst_2b_variance_service`."""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access
from core.permissions import can_user, rbac
from domain.gst import variance_review as rule
from models.common import api_response
from models.gst_period import PeriodMMYYYY
from services import gst_2b_variance_service as service
from services.audit_service import log_event

router = APIRouter(prefix="/api/gst-workspace", tags=["gst_workspace"])

_db = db_provider.request_db

SIGN_OFF_NEEDS_APPROVAL = ("Accepting a difference is a sign-off, and needs permission to approve GST returns. You can still record a note, or say who has to put it right.")


class VarianceDecisionIn(BaseModel):
    client_id: str
    period: PeriodMMYYYY
    gstin: Optional[str] = Field(None, max_length=15)
    #: Addresses the server gave with the list. The figures are never the request's.
    keys: Annotated[list[Annotated[str, Field(min_length=1, max_length=200)]], Field(min_length=1, max_length=200)]
    decision: Literal["accepted", "with_supplier", "correct_the_books", "note"]
    note: Optional[str] = Field(None, max_length=rule.MAX_NOTE)


@router.get("/gstr2b/reconciled-months")
def reconciled_months(client_id: Annotated[str, Query(...)], current_user: dict = Depends(rbac("gst", "read"))):
    """The months this client's GSTR-2B has been reconciled for, one entry for each registration."""
    assert_client_access(current_user, client_id)
    return api_response(True, {"months": service.reconciled_months(_db(), current_user["firm_id"], client_id)})


@router.get("/gstr2b/differences")
def differences(client_id: Annotated[str, Query(...)], period: Annotated[PeriodMMYYYY, Query(...)],
                gstin: Annotated[Optional[str], Query(description="Which registration's; omit for the main one")] = None,
                current_user: dict = Depends(rbac("gst", "read"))):
    """The month's differences, with what has been decided about each."""
    assert_client_access(current_user, client_id)
    return api_response(True, service.differences(_db(), current_user["firm_id"], client_id, period, gstin))


@router.post("/gstr2b/differences/decisions")
def decide(body: VarianceDecisionIn, current_user: dict = Depends(rbac("gst", "compute"))):
    """Record a decision on one or more differences. Evidence only: it changes no credit, no bill and no return."""
    assert_client_access(current_user, body.client_id)
    if rule.BY_KEY[body.decision].signs_off and not can_user(current_user, "gst", "approve"):
        raise HTTPException(status_code=403, detail=SIGN_OFF_NEEDS_APPROVAL)
    firm_id = current_user["firm_id"]
    out = service.record(_db(), firm_id, body.client_id, body.period, body.gstin, keys=body.keys, decision=body.decision, note=body.note, by=current_user.get("id"))
    log_event(firm_id, "client", body.client_id, "gstr2b_differences_decided", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data={"period": body.period, "decision": body.decision, "rows": len(set(body.keys))})
    return api_response(True, out)
