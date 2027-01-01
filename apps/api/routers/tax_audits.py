"""The Tax Audit tracker, under rbac() (POST-B-014). `services/tax_audit_service.py` says what was wrong and what each rule is.

WHO
    Reading the tracker is `income_tax:read`; saving an audit is `income_tax:write` (Executive and above, migration 261's tier for
    the table), and recording one as completed or filed, or changing one that is, also needs `income_tax:approve` (migration
    496's line, asked of the person and not of the role). Every route that names a client or an audit asks whether the caller
    reaches the client; an audit of a client they do not reach is answered with the words of one that does not exist, and the
    practice's own record is a Partner's alone (guardrail G1).

    An audit recorded as FILED closes the calendar's Tax Audit obligation for its year when the caller may write Compliance; the
    answer carries what became of the obligation in a sentence, and the audit is saved whatever it says.
    # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: recording an audit as filed records a report already furnished on the portal.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core import db_provider
from core.authz import assert_client_access, filter_by_client
from core.ist_clock import ist_today
from core.permissions import can_user, rbac
from models.common import api_response
from models.fy import FYLabel
from models.said import fact
from services import tax_audit_service as audits
from services.internal_client_service import assert_partner_for_internal_id

router = APIRouter(prefix="/api/income-tax/tax-audits", tags=["income-tax"])

CLIENT_NOT_FOUND = "Client not found"


class TaxAuditFields(BaseModel):
    """What a save carries. The model bounds the shapes; the service asks the rules and says what to correct."""
    form_type: Literal["3CA-3CD", "3CB-3CD"] = fact("3CB-3CD")
    status: Literal["not_started", "in_progress", "completed", "filed"] = "not_started"
    auditor_name: Optional[str] = Field(default=None, max_length=200)
    audit_date: Optional[date] = None
    filing_date: Optional[date] = None
    udin: Optional[str] = Field(default=None, max_length=40)
    ack_number: Optional[str] = Field(default=None, max_length=60)
    turnover_paise: int = Field(default=0, ge=0)


class TaxAuditIn(TaxAuditFields):
    client_id: UUID
    financial_year: FYLabel


def _reader():
    return db_provider.service_db()


def _writer():
    return db_provider.privileged_for(db_provider.service_db())


def _refused(e: audits.TaxAuditRefused) -> HTTPException:
    return HTTPException(status_code=e.status_code, detail=e.sentence)


def _of_the_firm(current_user: dict, client_id: str, *, detail: str) -> None:
    """The practice's own record is a Partner's (G1), and the client is one of the caller's firm. The caller's client scope is
    asked by each route itself, before this."""
    assert_partner_for_internal_id(client_id, current_user)
    rows = (_reader().table("clients").select("id").eq("firm_id", current_user["firm_id"]).eq("id", client_id).limit(1)
            .execute())
    if not (getattr(rows, "data", None) or []):
        raise HTTPException(status_code=404, detail=detail)


def _obligation(current_user: dict, audit: dict, old_status: Optional[str]) -> Optional[dict]:
    if not audits.becomes_filed(audit.get("status"), old_status):
        return None
    return audits.close_obligation(
        firm_id=current_user["firm_id"], client_id=str(audit["client_id"]), financial_year=str(audit["financial_year"]),
        filing_date=audit.get("filing_date"), ack_number=audit.get("ack_number"), udin=audit.get("udin"), actor=current_user,
        may_write_compliance=can_user(current_user, "compliance", "write"))


@router.get("")
def list_tax_audits(financial_year: Annotated[FYLabel, Query()], current_user: dict = Depends(rbac("income_tax", "read"))):
    """One financial year's audits of the clients the caller reaches, newest first."""
    rows = audits.list_audits(_reader(), current_user["firm_id"], financial_year, allowed_client_ids=None)
    # What the report is called in the row's own year: Form 3CA or 3CB with 3CD, Form No. 26 from tax year 2026-27.
    from domain.income_tax.tax_audit import report_form_name
    named = [{**r, "form_name": report_form_name(r.get("form_type"), str(r.get("financial_year") or financial_year))}
             for r in filter_by_client(current_user, rows)]
    return api_response(True, {"audits": named})


@router.get("/existing")
def existing_tax_audit(client_id: Annotated[UUID, Query()], financial_year: Annotated[FYLabel, Query()],
                       current_user: dict = Depends(rbac("income_tax", "read"))):
    """The audit already recorded for this client and year, or none, so a new audit opens the one that exists."""
    assert_client_access(current_user, str(client_id), detail=CLIENT_NOT_FOUND)
    _of_the_firm(current_user, str(client_id), detail=CLIENT_NOT_FOUND)
    return api_response(True, {"audit": audits.find_for(_reader(), current_user["firm_id"], str(client_id), financial_year)})


@router.post("")
def create_tax_audit(body: TaxAuditIn, current_user: dict = Depends(rbac("income_tax", "write"))):
    """Record a client's tax audit for a year. Refused in words, with nothing written, by the approver rule, the dates, or an
    audit already recorded for the client and year."""
    assert_client_access(current_user, str(body.client_id), detail=CLIENT_NOT_FOUND)
    _of_the_firm(current_user, str(body.client_id), detail=CLIENT_NOT_FOUND)
    try:
        made = audits.create(_reader(), _writer(), current_user["firm_id"], client_id=str(body.client_id),
                             financial_year=body.financial_year,
                             fields=body.model_dump(exclude={"client_id", "financial_year"}),
                             may_approve=can_user(current_user, "income_tax", "approve"), today=ist_today())
    except audits.TaxAuditRefused as e:
        raise _refused(e) from None
    return api_response(True, {"audit": made, "obligation": _obligation(current_user, made, None)})


@router.patch("/{audit_id}")
def update_tax_audit(audit_id: UUID, body: TaxAuditFields, current_user: dict = Depends(rbac("income_tax", "write"))):
    """Change an audit already recorded. Its client and year are its own and do not change."""
    current = audits.get(_reader(), current_user["firm_id"], str(audit_id))
    if current is None:
        raise HTTPException(status_code=404, detail=audits.NOT_FOUND)
    assert_client_access(current_user, str(current["client_id"]), detail=audits.NOT_FOUND)
    _of_the_firm(current_user, str(current["client_id"]), detail=audits.NOT_FOUND)
    try:
        changed = audits.update(_reader(), _writer(), current_user["firm_id"], current, fields=body.model_dump(),
                                may_approve=can_user(current_user, "income_tax", "approve"), today=ist_today())
    except audits.TaxAuditRefused as e:
        raise _refused(e) from None
    return api_response(True, {"audit": changed, "obligation": _obligation(current_user, changed, current.get("status"))})
