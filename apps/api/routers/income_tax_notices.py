"""The income-tax notices screen's own doors (POST-B-123). `services/income_tax_notice_service.py` says what was wrong and what each one does.

WHO
    Reading is `income_tax:read`, recording a notice and moving it on `income_tax:compute`, deleting one `income_tax:approve`: the tiers migration 261
    gave the table these notices used to live in. Each is asked for the notice's own client, and the practice's own record is a Partner's alone
    (guardrail G1). A missing notice, another firm's and an unassigned client's answer the same words.

The files on a notice are `routers/it_notice_attachments.py`, under the same address.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access, can_access_client, effective_client_ids
from core.permissions import rbac
from models.common import api_response
from models.fy import OptionalAYLabel
from services import income_tax_notice_service as notices
from services.internal_client_service import assert_partner_for_internal_id

router = APIRouter(prefix="/api/income-tax/notices", tags=["income_tax"])

Status = Literal["open", "in_progress", "responded", "closed", "appeal"]


class NoticeIn(BaseModel):
    """What a CA types from the notice in front of them. An amount left out is not recorded, which is not nil."""
    client_id: UUID
    section: Optional[str] = Field(default=None, max_length=20)
    assessment_year: OptionalAYLabel = None
    received_on: date
    response_due_date: Optional[date] = None
    amount_demanded_paise: Optional[int] = Field(default=None, ge=0, le=10**15)
    reference_no: Optional[str] = Field(default=None, max_length=100)
    notes: Optional[str] = Field(default=None, max_length=1000)
    status: Status = "open"


class StatusIn(BaseModel):
    status: Status


def _reader():
    return db_provider.service_db()


def _writer():
    return db_provider.privileged_for(db_provider.service_db())


def _refuse(e: notices.NoticeRefused) -> HTTPException:
    return HTTPException(status_code=e.status_code, detail=e.sentence)


def _notice(current_user: dict, notice_id: str) -> dict:
    """The notice, if it is an income-tax one in the caller's firm and the caller reaches its client; one fixed 404 otherwise."""
    row = notices.find(_reader(), current_user["firm_id"], notice_id)
    if row is None or not can_access_client(current_user, row.get("client_id")):
        raise HTTPException(status_code=404, detail=notices.NOT_FOUND)
    assert_partner_for_internal_id(row["client_id"], current_user)
    return row


@router.get("")
def list_income_tax_notices(client_id: Annotated[Optional[UUID], Query()] = None, current_user: dict = Depends(rbac("income_tax", "read"))):
    """The firm's income-tax notices the caller reaches, or one client's, newest received first."""
    if client_id is not None:
        assert_client_access(current_user, str(client_id))
    rows = notices.list_notices(_reader(), current_user["firm_id"], allowed_client_ids=effective_client_ids(current_user),
                                client_id=str(client_id) if client_id else None)
    return api_response(True, {"notices": rows})


@router.post("")
def record_income_tax_notice(body: NoticeIn, current_user: dict = Depends(rbac("income_tax", "compute"))):
    """Record a notice the client received. Nothing is sent to the department."""
    assert_client_access(current_user, str(body.client_id))
    assert_partner_for_internal_id(str(body.client_id), current_user)
    try:
        made = notices.record_notice(_reader(), _writer(), current_user, body.model_dump())
    except notices.NoticeRefused as e:
        raise _refuse(e) from None
    return api_response(True, {"notice": made})


@router.patch("/{notice_id}")
def move_income_tax_notice_on(notice_id: str, body: StatusIn, current_user: dict = Depends(rbac("income_tax", "compute"))):
    """Say where a notice stands: answered, closed or under appeal."""
    row = _notice(current_user, notice_id)
    assert_client_access(current_user, row["client_id"], detail=notices.NOT_FOUND)
    try:
        changed = notices.set_status(_reader(), _writer(), current_user, row, body.status)
    except notices.NoticeRefused as e:
        raise _refuse(e) from None
    return api_response(True, {"notice": changed})


@router.delete("/{notice_id}")
def delete_income_tax_notice(notice_id: str, current_user: dict = Depends(rbac("income_tax", "approve"))):
    """Remove a notice and the documents filed on it."""
    row = _notice(current_user, notice_id)
    assert_client_access(current_user, row["client_id"], detail=notices.NOT_FOUND)
    try:
        return api_response(True, notices.remove_notice(_reader(), _writer(), current_user, row))
    except notices.NoticeRefused as e:
        raise _refuse(e) from None
